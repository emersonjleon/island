"""Premium mode (docs/AGES_DESIGN.md): who may host which games. Off by default (PREMIUM_FOR_ALL)."""
import datetime

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from lobby import premium, services
from lobby.models import Game
from lobby.services import LobbyError


def user(name: str, premium_days: int | None = None) -> User:
    u = User.objects.create_user(name, f"{name}@example.com", "pw-unused-123")
    if premium_days is not None:
        u.premium_until = timezone.localdate() + datetime.timedelta(days=premium_days)
        u.save(update_fields=["premium_until"])
    return u


class NeedsPremiumTests(TestCase):
    def test_free_types_small_tables_no_changes(self):
        self.assertFalse(premium.needs_premium("classic", {"players": {"max": 4}}))
        self.assertFalse(premium.needs_premium("blitz", {"players": {"max": 2}}))
        self.assertFalse(premium.needs_premium("classic", {}))

    def test_custom_big_tables_and_other_types(self):
        self.assertTrue(premium.needs_premium("classic", {"players": {"max": 5}}))
        self.assertTrue(premium.needs_premium("classic", {"players": {"max": 4}, "victory": {"target": 9}}))
        self.assertTrue(premium.needs_premium("classic", {"players": {"max": 4, "min": 3}}))
        self.assertTrue(premium.needs_premium("expanded", {"players": {"max": 4}}))
        self.assertTrue(premium.needs_premium("ages", {"players": {"max": 4}}))


class PremiumForAllTests(TestCase):
    def test_everyone_is_premium_by_default(self):
        host = user("ana")
        self.assertTrue(host.is_premium)
        game = services.create_game(host, "huge", {"players": {"max": 8}})
        self.assertEqual(game.preset, "huge")


@override_settings(PREMIUM_FOR_ALL=False)
class PremiumOnTests(TestCase):
    def test_premium_until_includes_the_day(self):
        self.assertTrue(user("today", 0).is_premium)
        self.assertFalse(user("expired", -1).is_premium)
        self.assertFalse(user("never").is_premium)

    def test_free_host_creates_free_games_only(self):
        free = user("free")
        services.create_game(free, "classic", {"players": {"max": 4}})
        for preset, overrides in (("classic", {"players": {"max": 6}}), ("ages", {"players": {"max": 4}}),
                                  ("classic", {"players": {"max": 3}, "victory": {"target": 8}})):
            with self.assertRaises(LobbyError) as caught:
                services.create_game(free, preset, overrides)
            self.assertEqual(caught.exception.code, "lobby.premium_required")

    def test_premium_host_creates_anything(self):
        game = services.create_game(user("paid", 30), "ages", {"players": {"max": 4}, "victory": {"target": 15}})
        self.assertEqual(game.preset, "ages")

    def test_free_host_cannot_change_to_premium_settings(self):
        free = user("free")
        game = services.create_game(free, "classic", {"players": {"max": 4}})
        with self.assertRaises(LobbyError) as caught:
            services.change_settings(game, free, "classic", {"players": {"max": 4}, "victory": {"target": 12}})
        self.assertEqual(caught.exception.code, "lobby.premium_required")

    def test_form_shows_the_reason(self):
        free = user("free")
        self.client.force_login(free)
        response = self.client.post(reverse("lobby:list"), {"preset": "expanded", "max_players": "6"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Game.objects.exists())
        self.assertContains(response, "need premium")
