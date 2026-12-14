from django.contrib.auth import get_user_model
from django.test import TestCase

from engine.settings import IslandLayout, available_presets, load_preset
from lobby.forms import CreateGameForm
from lobby.prefill import settings_form_data
from lobby.presets import CUSTOM, map_of, preset_names


def custom(**fields) -> CreateGameForm:
    data = {"preset": CUSTOM, "base": "classic", "max_players": "4"} | {k: str(v) for k, v in fields.items()}
    form = CreateGameForm(data)
    assert form.is_valid(), form.errors
    return form


class MapTests(TestCase):
    def test_main_choices_are_four(self):
        self.assertEqual(preset_names(), ["blitz", "classic", "ages", CUSTOM])

    def test_mother_turns_sailing_on_and_adds_its_islets(self):
        form = custom(map="mother")
        s = load_preset(form.chosen_preset(), form.overrides())
        self.assertEqual(s.board.islands.layout, IslandLayout.MOTHER)
        self.assertEqual((s.board.islands.count, s.board.islands.size), (4, 4))
        self.assertTrue(s.navigation.enabled)
        self.assertEqual(s.board.main_island_hexes, 19)
        self.assertEqual(map_of(s), "mother")

    def test_archipelago_is_its_own_layout(self):
        form = custom(map="archipelago")
        s = load_preset(form.chosen_preset(), form.overrides())
        self.assertEqual(s.board.islands.layout, IslandLayout.ARCHIPELAGO)
        self.assertEqual((s.board.islands.count, s.board.land_hexes), (5, 45))
        self.assertTrue(s.navigation.enabled)
        self.assertFalse(s.board.islands.separate_starts)
        self.assertEqual(map_of(s), "archipelago")

    def test_archipelago_with_separate_starts(self):
        form = custom(map="archipelago", separate_starts="on")
        s = load_preset(form.chosen_preset(), form.overrides())
        self.assertTrue(s.board.islands.separate_starts)
        data = settings_form_data(form.chosen_preset(), form.overrides())
        self.assertEqual((data["map"], data["separate_starts"]), ("archipelago", "on"))

    def test_one_island_from_the_islands_type(self):
        form = custom(base="islands", map="single")
        s = load_preset(form.chosen_preset(), form.overrides())
        self.assertEqual(s.board.islands.layout, IslandLayout.SINGLE)
        self.assertFalse(s.navigation.enabled)
        self.assertEqual(s.board.land_hexes, load_preset("islands").board.main_island_hexes)

    def test_typed_size_is_the_whole_land(self):
        form = custom(map="mother", land_hexes=40)
        self.assertEqual(load_preset(form.chosen_preset(), form.overrides()).board.land_hexes, 40)

    def test_blank_map_keeps_the_base_type(self):
        form = custom(base="islands")
        self.assertNotIn("board", form.overrides())
        self.assertNotIn("navigation", form.overrides())

    def test_map_round_trips_through_the_form(self):
        form = custom(map="archipelago")
        data = settings_form_data(form.chosen_preset(), form.overrides())
        self.assertEqual(data["map"], "archipelago")
        again = CreateGameForm(data)
        self.assertTrue(again.is_valid(), again.errors)
        self.assertEqual(load_preset(again.chosen_preset(), again.overrides()),
                         load_preset(form.chosen_preset(), form.overrides()))


class EveryTypeMapTests(TestCase):
    """Blitz, Classic and Ages choose their map too; only Custom changes the other rules."""

    def form(self, preset: str, **fields) -> CreateGameForm:
        data = {"preset": preset, "max_players": "4"} | {k: str(v) for k, v in fields.items()}
        form = CreateGameForm(data)
        self.assertTrue(form.is_valid(), form.errors)
        return form

    def test_every_card_takes_every_map(self):
        for preset in [p for p in preset_names() if p != CUSTOM]:
            for name in ("single", "mother", "archipelago"):
                with self.subTest(preset=preset, map=name):
                    form = self.form(preset, map=name)
                    self.assertEqual(form.chosen_preset(), preset)
                    s = load_preset(form.chosen_preset(), form.overrides())
                    self.assertEqual(map_of(s), name)
                    self.assertEqual(s.navigation.enabled, name != "single")
                    self.assertEqual(s.victory.target, load_preset(preset).victory.target)

    def test_a_custom_size_left_in_the_form_does_not_count(self):
        form = self.form("classic", map="mother", land_hexes=40)
        self.assertEqual(load_preset("classic", form.overrides()).board.land_hexes, 19 + 16)

    def test_no_map_keeps_the_type_as_it_was(self):
        self.assertEqual(self.form("ages").overrides(), {"players": {"max": 4}})

    def test_map_is_shown_for_every_type(self):
        self.client.force_login(get_user_model().objects.create_user("mapper", password="pw-12345!"))
        page = self.client.get("/lobby/").content.decode()
        self.assertIn('class="map-field"', page)
        self.assertIn('name="map"', page)


class PresetPaceTests(TestCase):
    def test_dice_every_12_seconds_but_blitz(self):
        for name in available_presets():
            with self.subTest(preset=name):
                seconds = load_preset(name).clock.roll_interval_ms // 1000
                if name in ("blitz", "ages_blitz"):
                    self.assertLess(seconds, 12)
                else:
                    self.assertEqual(seconds, 12)

    def test_friendly_raider(self):
        s = load_preset("friendly")
        self.assertEqual(s.robber.friendly_min_points, 4)
        self.assertEqual(set(s.economy.bank.per_resource.values()), {40})
