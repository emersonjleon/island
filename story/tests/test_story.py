from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from engine.story import available_missions, load_mission
from gamehost import store
from lobby.models import Game, GameStatus
from lobby.services import LobbyError, play_again
from story import services, texts
from story.models import StoryProgress


def shape(value):
    """The keys of a text file, without its words."""
    if isinstance(value, dict):
        return {k: shape(v) for k, v in value.items()}
    if isinstance(value, list):
        return [shape(v) for v in value]
    return bool(value)


class TextTests(SimpleTestCase):
    def test_languages_have_the_same_texts(self):
        english = shape(texts.load("en"))
        for language in texts.LANGUAGES:
            self.assertEqual(shape(texts.load(language)), english, language)

    def test_every_mission_and_objective_has_words(self):
        words = texts.load("en")
        self.assertEqual(list(words["missions"]), available_missions())
        for mission_id, m in words["missions"].items():
            self.assertEqual(list(m["steps"]), [o["id"] for o in load_mission(mission_id).objectives])
            for line in m["intro"] + m["won"] + m["lost"]:
                self.assertIn(line["who"], words["speakers"])


class StoryTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("nerea", password="pw-story-1")
        self.client.force_login(self.user)
        patcher = patch("story.services._tell_host")
        self.tell_host = patcher.start()
        self.addCleanup(patcher.stop)

    def win(self, mission_id: str, at: int = 1000) -> Game:
        game = services.start_mission(self.user, mission_id)
        core = store.create_core(game)
        core.intent(0, {"seat": 0, "payload": {"a": "resume"}})
        done = core.state.ext["mission"]["done"]
        done[:] = [True] * len(done)
        core.state.now_ms = at
        core.intent(at, {"seat": 0, "payload": {"a": "pause"}})     # any command: the engine sees all is done
        store.finish_game(core)
        return game

    def test_only_the_first_mission_is_open(self):
        page = self.client.get(reverse("story:map"))
        rows = page.context["chapters"][0]["missions"]
        self.assertEqual([m["open"] for m in rows], [True] + [False] * 6)
        self.assertEqual(len(rows), services.MISSIONS_PER_CHAPTER)
        self.assertEqual([len(c["missions"]) for c in page.context["chapters"]], [7, 0, 0, 0])
        self.client.post(reverse("story:start", args=["c1m2"]))
        self.assertFalse(Game.objects.exists())

    def test_pages_need_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("story:map")).status_code, 302)

    def test_start_opens_the_game(self):
        reply = self.client.post(reverse("story:start", args=["c1m1"]))
        game = Game.objects.get()
        self.assertRedirects(reply, reverse("story:opening", args=[game.code]))
        self.assertEqual((game.mission, game.status, game.players.count()), ("c1m1", GameStatus.STARTING, 1))
        self.tell_host.assert_called_once_with({"type": "game.start", "game_id": game.pk})
        self.client.post(reverse("story:start", args=["c1m1"]))           # a second click: the same game
        self.assertEqual(Game.objects.count(), 1)
        core = store.create_core(game)
        self.assertEqual(core.state.ext["mission"]["id"], "c1m1")
        page = self.client.get(reverse("story:opening", args=[game.code]), follow=True)
        story = page.context["config"]["story"]
        self.assertEqual(story["title"], "Dry land")
        self.assertEqual(story["nextUrl"], reverse("story:start", args=["c1m2"]))
        self.assertEqual(page.context["config"]["lobbyUrl"], reverse("story:map"))

    def test_winning_opens_the_next_mission_and_keeps_the_best(self):
        slow = load_mission("c1m1").star_ms[0] + 1
        self.win("c1m1", at=slow)
        row = StoryProgress.objects.get()
        self.assertEqual((row.mission, row.stars, row.best_ms), ("c1m1", 2, slow))
        self.assertIn("c1m2", services.unlocked(services.progress_of(self.user)))
        self.win("c1m1", at=5000)
        self.win("c1m1", at=slow + 5)
        row.refresh_from_db()
        self.assertEqual((StoryProgress.objects.count(), row.stars, row.best_ms), (1, 3, 5000))

    def test_losing_keeps_the_next_mission_closed(self):
        game = services.start_mission(self.user, "c1m1")
        core = store.create_core(game)
        core.intent(0, {"seat": 0, "payload": {"a": "resign"}})
        store.finish_game(core)
        self.assertFalse(StoryProgress.objects.exists())
        self.assertNotIn("c1m2", services.unlocked(services.progress_of(self.user)))

    def test_all_seven_in_order_and_the_rival(self):
        for mission_id in available_missions():
            game = self.win(mission_id)
        self.assertEqual([p.display_name for p in game.players.filter(user=None)], ["Voss (bot)"])
        page = self.client.get(reverse("story:map"))
        self.assertIsNone(page.context["following"])
        self.assertEqual(page.context["stars"], 21)

    def test_another_mission_gives_up_the_one_under_way(self):
        self.win("c1m1")
        first = services.start_mission(self.user, "c1m1")
        self.tell_host.reset_mock()
        services.start_mission(self.user, "c1m2")
        sent = [c.args[0] for c in self.tell_host.call_args_list]
        self.assertEqual([m["type"] for m in sent], ["game.intent", "game.start"])
        self.assertEqual((sent[0]["game_id"], sent[0]["payload"]), (first.pk, {"a": "resign"}))

    def test_missions_stay_out_of_the_lobby(self):
        game = self.win("c1m1")
        with self.assertRaises(LobbyError):
            play_again(game, self.user)
        reply = self.client.get(reverse("lobby:detail", args=[game.code]))
        self.assertRedirects(reply, reverse("story:opening", args=[game.code]), fetch_redirect_response=False)

    def test_other_languages(self):
        self.client.post(reverse("accounts:set_language"), {"language": "es", "next": "/"})
        self.assertContains(self.client.get(reverse("story:map")), "Tierra firme")
