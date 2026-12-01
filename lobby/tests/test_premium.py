"""Premium mode (docs/AGES_DESIGN.md): who may host which games. Off by default (PREMIUM_FOR_ALL)."""
import datetime

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from lobby import premium, services
from lobby.models import Game, GuestInvite, PremiumGuest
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


@override_settings(PREMIUM_FOR_ALL=False, PREMIUM_FIXED_GUESTS=2, PREMIUM_MONTHLY_INVITES=2)
class GuestTests(TestCase):
    def setUp(self):
        self.host = user("host", 30)
        self.free = user("free")
        self.game = services.create_game(self.host, "expanded", {"players": {"max": 6}})

    def refused(self, fn, *args) -> str:
        with self.assertRaises(LobbyError) as caught:
            fn(*args)
        return caught.exception.code

    def test_free_player_needs_an_invite_for_premium_games(self):
        self.assertEqual(self.refused(services.join_game, self.game, self.free), "lobby.premium_invite_required")
        free_game = services.create_game(self.host, "classic", {"players": {"max": 4}})
        services.join_game(free_game, self.free)             # free games need no invite
        services.join_game(self.game, user("paid", 1))      # premium players need none either

    def test_fixed_guest_joins_every_game_without_spending(self):
        services.add_fixed_guest(self.host, self.free)
        services.join_game(self.game, self.free)
        self.assertEqual(premium.invites_left(self.host), 2)

    def test_fixed_guest_limits(self):
        services.add_fixed_guest(self.host, user("g1"))
        services.add_fixed_guest(self.host, user("g2"))
        self.assertEqual(self.refused(services.add_fixed_guest, self.host, self.free), "lobby.premium_guests_full")
        self.assertEqual(self.refused(services.add_fixed_guest, self.host, self.host), "lobby.premium_guest_self")
        self.assertEqual(self.refused(services.add_fixed_guest, self.free, self.host), "lobby.premium_required")
        services.remove_fixed_guest(self.host, PremiumGuest.objects.first().guest)
        services.add_fixed_guest(self.host, self.free)

    def test_single_invite_is_spent_on_sitting_down_once(self):
        services.invite_guest(self.game, self.host, self.free)
        self.assertEqual(premium.invites_left(self.host), 2)        # not spent by sending it
        services.join_game(self.game, self.free)
        self.assertEqual(premium.invites_left(self.host), 1)
        services.leave_game(self.game, self.free)
        services.join_game(self.game, self.free)                    # coming back costs nothing more
        self.assertEqual(premium.invites_left(self.host), 1)

    def test_invites_run_out_and_come_back_when_the_game_is_cancelled(self):
        for name in ("a", "b"):
            guest = user(name)
            services.invite_guest(self.game, self.host, guest)
            services.join_game(self.game, guest)
        self.assertEqual(premium.invites_left(self.host), 0)
        self.assertEqual(self.refused(services.invite_guest, self.game, self.host, self.free),
                         "lobby.premium_no_invites_left")
        services.cancel_game(self.game, self.host)
        self.assertEqual(premium.invites_left(self.host), 2)

    def test_an_invite_sent_earlier_needs_one_left_to_be_used(self):
        other = services.create_game(self.host, "expanded", {"players": {"max": 6}})
        services.invite_guest(other, self.host, self.free)
        for name in ("a", "b"):
            guest = user(name)
            services.invite_guest(self.game, self.host, guest)
            services.join_game(self.game, guest)
        self.assertEqual(self.refused(services.join_game, other, self.free), "lobby.premium_no_invites_left")

    def test_months_start_over(self):
        services.invite_guest(self.game, self.host, self.free)
        services.join_game(self.game, self.free)
        GuestInvite.objects.update(used_at=timezone.now() - datetime.timedelta(days=40))
        self.assertEqual(premium.invites_left(self.host), 2)

    def test_only_the_host_invites(self):
        self.assertEqual(self.refused(services.invite_guest, self.game, self.free, user("x")), "lobby.not_host")


class GuestsWhilePremiumForAllTests(TestCase):
    def test_anyone_joins_anything(self):
        game = services.create_game(user("host"), "huge", {"players": {"max": 8}})
        services.join_game(game, user("free"))
