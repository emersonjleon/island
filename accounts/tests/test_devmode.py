from datetime import timedelta

from django.db.models import F
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import devmode, presence
from accounts.templatetags.dev_tags import duration
from accounts.models import User
from chat.models import Channel, ChannelKind, Friendship, Message
from lobby.models import Game, GamePlayer, GameStatus

PASSWORD = "tidal-basalt-91"
DEVS = ["emersonleon", "emer2"]


def make_user(username: str, **extra) -> User:
    return User.objects.create_user(username, f"{username}@example.com", PASSWORD, **extra)


def make_game(host: User, status: str = GameStatus.LOBBY, **fields) -> Game:
    game = Game.objects.create(host=host, status=status, **fields)
    GamePlayer.objects.create(game=game, user=host, colour="red")
    return game


@override_settings(DEVELOPER_USERNAMES=DEVS)
class AccessTests(TestCase):
    def test_developers_by_username(self):
        self.assertTrue(make_user("emersonleon").is_developer)
        self.assertTrue(make_user("Emer2").is_developer)
        self.assertFalse(make_user("ana").is_developer)
        self.assertFalse(make_user("emer3").is_developer)

    def test_inactive_developer_is_not_a_developer(self):
        self.assertFalse(make_user("emer2", is_active=False).is_developer)

    def test_anonymous_is_sent_to_login(self):
        for name in ("accounts:dev_overview", "accounts:dev_users"):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("accounts:login"), response["Location"])

    def test_other_users_get_404(self):
        make_user("ana")
        self.client.login(username="ana", password=PASSWORD)
        for name in ("accounts:dev_overview", "accounts:dev_users"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 404)

    def test_staff_who_is_not_listed_gets_404(self):
        make_user("boss", is_staff=True, is_superuser=True)
        self.client.login(username="boss", password=PASSWORD)
        self.assertEqual(self.client.get(reverse("accounts:dev_overview")).status_code, 404)

    def test_nav_link_only_for_developers(self):
        make_user("ana")
        self.client.login(username="ana", password=PASSWORD)
        self.assertNotContains(self.client.get(reverse("home")), reverse("accounts:dev_overview"))
        make_user("emersonleon")
        self.client.login(username="emersonleon", password=PASSWORD)
        self.assertContains(self.client.get(reverse("home")), reverse("accounts:dev_overview"))


@override_settings(DEVELOPER_USERNAMES=DEVS)
class PanelTests(TestCase):
    def setUp(self):
        self.dev = make_user("emersonleon")
        self.ana = make_user("ana", display_name="Ana")
        self.ben = make_user("ben")
        now = timezone.now()
        finished = make_game(self.ana, GameStatus.FINISHED, started_at=now - timedelta(minutes=30), finished_at=now)
        GamePlayer.objects.create(game=finished, bot_level="easy", bot_name="Ada", colour="blue")
        GamePlayer.objects.filter(game=finished, user=self.ana).update(is_winner=True, final_points=10)
        running = make_game(self.ben, GameStatus.RUNNING)
        GamePlayer.objects.create(game=running, user=self.ana, colour="blue")
        make_game(self.ana)
        channel = Channel.objects.create(kind=ChannelKind.PUBLIC, key="public:es")
        Message.objects.create(channel=channel, sender=self.ana, name="Ana", text="hola")
        Message.objects.create(channel=channel, sender=self.ben, name="ben", text="hi")
        Friendship.objects.create(from_user=self.ana, to_user=self.ben, accepted=True)
        self.client.login(username="emersonleon", password=PASSWORD)

    def test_overview_numbers(self):
        data = devmode.overview()
        self.assertEqual(data["users"]["total"], 3)
        self.assertEqual(data["users"]["never_played"], 1)  # the developer
        games = data["games"]
        self.assertEqual((games["total"], games["finished"], games["running"], games["waiting"]), (3, 1, 1, 1))
        self.assertEqual(games["playing_now"], 2)
        self.assertEqual(games["avg_minutes"], 30)
        self.assertEqual(games["bot_seats"], 1)
        self.assertEqual(games["human_seats"], 4)
        self.assertEqual(data["chat"]["total"], 2)
        self.assertEqual(data["chat"]["friends"], 1)
        self.assertEqual(data["per_day"][-1].count, 3)
        self.assertEqual(data["per_day"][-1].percent, 100)
        self.assertEqual(data["top_players"][0].username, "ana")
        self.assertEqual((data["top_players"][0].games, data["top_players"][0].wins), (3, 1))

    def test_overview_page(self):
        response = self.client.get(reverse("accounts:dev_overview"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ana@example.com")
        self.assertContains(response, Game.objects.first().code)

    def test_overview_in_spanish(self):
        self.dev.preferred_language = "es"
        self.dev.save()
        response = self.client.get(reverse("accounts:dev_overview"), HTTP_ACCEPT_LANGUAGE="es")
        self.assertEqual(response.status_code, 200)

    def test_latest_games_are_newest_first(self):
        base = timezone.now() - timedelta(days=10)
        for i, game in enumerate(Game.objects.order_by("id")):
            Game.objects.filter(pk=game.pk).update(created_at=base + timedelta(days=i))
        expected = list(Game.objects.order_by("-created_at").values_list("code", flat=True))
        self.assertEqual([g.code for g in devmode.recent_games()], expected)
        response = self.client.get(reverse("accounts:dev_overview"))
        self.assertEqual([g.code for g in response.context["recent_games"]], expected)
        self.assertContains(response, reverse("accounts:dev_games"))

    def test_games_page_paginates_older_games(self):
        for _ in range(devmode.GAMES_PER_PAGE + 5):
            make_game(self.ben)
        oldest = Game.objects.order_by("created_at", "id").first()
        newest = Game.objects.order_by("-created_at", "-id").first()
        url = reverse("accounts:dev_games")
        first = self.client.get(url)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.context["page"].paginator.count, devmode.GAMES_PER_PAGE + 8)
        self.assertEqual(first.context["page"].object_list[0].code, newest.code)
        self.assertContains(first, "?page=2")
        last = self.client.get(url, {"page": 2})
        self.assertEqual(list(last.context["page"].object_list)[-1].code, oldest.code)

    def test_games_page_is_developer_only(self):
        self.client.logout()
        self.client.login(username="ben", password=PASSWORD)
        self.assertEqual(self.client.get(reverse("accounts:dev_games")).status_code, 404)

    def test_users_search_and_sort(self):
        response = self.client.get(reverse("accounts:dev_users"), {"q": "an"})
        self.assertEqual([u.username for u in response.context["page"].object_list], ["ana"])
        for sort in list(devmode.USER_SORTS) + ["bogus"]:
            response = self.client.get(reverse("accounts:dev_users"), {"sort": sort})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context["page"].paginator.count, 3)
        response = self.client.get(reverse("accounts:dev_users"), {"sort": "games"})
        self.assertEqual(response.context["page"].object_list[0].username, "ana")

    def test_empty_platform(self):
        Game.objects.all().delete()
        Message.objects.all().delete()
        data = devmode.overview()
        self.assertIsNone(data["games"]["avg_minutes"])
        self.assertEqual(self.client.get(reverse("accounts:dev_overview")).status_code, 200)
        self.assertEqual(self.client.get(reverse("accounts:dev_games")).status_code, 200)


@override_settings(DEVELOPER_USERNAMES=DEVS, DEV_LONGEST_GAME_MAX_MINUTES=4000)
class LongestAndDurationTests(TestCase):
    def setUp(self):
        self.dev = make_user("emersonleon")
        now = timezone.now()
        for minutes in (45, 125, 4001):
            make_game(self.dev, GameStatus.FINISHED, started_at=now - timedelta(minutes=minutes), finished_at=now)
        self.client.login(username="emersonleon", password=PASSWORD)

    def test_longest_and_average_leave_out_games_over_the_cap(self):
        games = devmode.overview()["games"]
        self.assertEqual(games["longest_minutes"], 125)
        self.assertEqual(games["avg_minutes"], 85)

    def test_longest_is_empty_when_every_game_is_over_the_cap(self):
        Game.objects.filter(finished_at__lt=F("started_at") + timedelta(minutes=4000)).delete()
        self.assertEqual(Game.objects.count(), 1)
        self.assertIsNone(devmode.overview()["games"]["longest_minutes"])

    def test_game_minutes(self):
        now = timezone.now()
        game = Game(status=GameStatus.RUNNING, started_at=now - timedelta(minutes=12, seconds=30))
        self.assertEqual(devmode.game_minutes(game, now), 12)
        self.assertIsNone(devmode.game_minutes(Game(status=GameStatus.LOBBY), now))

    def test_duration_filter(self):
        self.assertEqual(duration(None), "")
        self.assertEqual(duration(7), "7 min")
        self.assertEqual(duration(125), "2 h 05 min")

    def test_tables_show_duration(self):
        make_game(self.dev)  # waiting: no duration
        for name in ("accounts:dev_overview", "accounts:dev_games"):
            response = self.client.get(reverse(name))
            self.assertContains(response, "2 h 05 min")
            self.assertContains(response, "45 min")
            self.assertContains(response, "Duration")


@override_settings(DEVELOPER_USERNAMES=DEVS, ONLINE_WINDOW_SECONDS=300, LAST_SEEN_EVERY_SECONDS=60)
class OnlineTests(TestCase):
    def setUp(self):
        self.dev = make_user("emersonleon")
        self.ana = make_user("ana")
        self.ben = make_user("ben")

    def test_page_view_stamps_last_seen(self):
        self.client.login(username="ana", password=PASSWORD)
        self.client.get(reverse("home"))
        self.ana.refresh_from_db()
        self.assertIsNotNone(self.ana.last_seen)

    def test_touch_is_throttled(self):
        now = timezone.now()
        presence.touch(self.ana.pk, now)
        presence.touch(self.ana.pk, now + timedelta(seconds=30))
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.last_seen, now)
        presence.touch(self.ana.pk, now + timedelta(seconds=61))
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.last_seen, now + timedelta(seconds=61))

    def test_online_count_uses_the_window(self):
        now = timezone.now()
        User.objects.filter(pk=self.ana.pk).update(last_seen=now - timedelta(minutes=2))
        User.objects.filter(pk=self.ben.pk).update(last_seen=now - timedelta(minutes=6))
        self.assertEqual(devmode.overview(now)["users"]["online"], 1)

    def test_overview_shows_online_now(self):
        self.client.login(username="emersonleon", password=PASSWORD)
        response = self.client.get(reverse("accounts:dev_overview"))
        self.assertEqual(response.context["users"]["online"], 1)  # the developer, just now
        self.assertContains(response, "Online now")


class SocketPresenceTests(TestCase):
    def test_socket_messages_stamp_last_seen(self):
        from asgiref.sync import async_to_sync

        user = make_user("ana")

        async def app(scope, receive, send):
            await receive()
            await receive()

        messages = iter([{"type": "websocket.connect"}, {"type": "websocket.receive", "text": "{}"}])

        async def receive():
            return next(messages)

        async def send(message):
            pass

        async_to_sync(presence.LastSeenSocketMiddleware(app))({"type": "websocket", "user": user}, receive, send)
        user.refresh_from_db()
        self.assertIsNotNone(user.last_seen)
