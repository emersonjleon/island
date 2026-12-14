"""Games must not stay STARTING forever: broken DB connections heal, stale starts are
cancelled, one bad game does not block the rest, and a host that cannot work exits."""
import asyncio
from datetime import timedelta
from unittest import mock

from asgiref.sync import async_to_sync
from channels.layers import InMemoryChannelLayer
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from accounts.models import User
from gamehost import store
from gamehost.clock import ManualClock
from gamehost.db import heal_connections
from gamehost.leases import LocalLeases
from gamehost.runner import GameHost
from lobby import services
from lobby.models import Game, GameStatus

from .test_host import TIMEOUT

_made = 0


def started_lobby_game(players: int) -> Game:
    """A STARTING game with fresh players (several per test)."""
    global _made
    _made += 1
    users = [User.objects.create_user(f"r{_made}p{i}", f"r{_made}p{i}@example.com", "x") for i in range(players)]
    game = services.create_game(users[0], "classic", {"players": {"max": players}})
    for u in users[1:]:
        services.join_game(game, u)
        services.set_ready(game, u, True)
    return services.start_game(game, users[0])


def make_host(layer) -> GameHost:
    return GameHost(layer=layer, leases=LocalLeases(), clock_factory=ManualClock)


class HealConnectionsTests(TransactionTestCase):
    def test_failed_connection_that_no_longer_answers_is_closed(self):
        Game.objects.count()  # open the connection
        connection.errors_occurred = True
        with mock.patch.object(connection, "is_usable", return_value=False), \
                mock.patch.object(connection, "close") as close:
            heal_connections()
        close.assert_called_once()  # the next query opens a new connection

    def test_failed_connection_that_still_answers_is_kept(self):
        Game.objects.count()
        connection.errors_occurred = True
        heal_connections()
        self.assertIsNotNone(connection.connection)
        self.assertFalse(connection.errors_occurred)


@override_settings(GAMEHOST_FLUSH_MS=0, GAMEHOST_MAX_IDLE_MS=20, GAMEHOST_SNAPSHOT_EVERY_ROLLS=0,
                   GAMEHOST_START_TIMEOUT_S=600)
class StuckStartTests(TransactionTestCase):
    def test_start_records_when_start_was_pressed(self):
        game = started_lobby_game(2)
        self.assertEqual(game.status, GameStatus.STARTING)
        self.assertIsNotNone(game.started_at)

    def test_scan_cancels_stale_starts_and_starts_fresh_ones(self):
        stale = started_lobby_game(2)
        Game.objects.filter(pk=stale.pk).update(started_at=timezone.now() - timedelta(hours=2))
        fresh = started_lobby_game(2)
        layer = InMemoryChannelLayer()

        async def run():
            watcher = await layer.new_channel()
            await layer.group_add(stale.group_name, watcher)
            host = make_host(layer)
            with self.assertLogs("gamehost.runner", "WARNING"):
                await host.scan()
            msg = await asyncio.wait_for(layer.receive(watcher), TIMEOUT)
            self.assertEqual(msg, {"type": "lobby.changed"})
            self.assertEqual(set(host.runners), {fresh.pk})
            await host.shutdown()

        async_to_sync(run)()
        self.assertEqual(Game.objects.get(pk=stale.pk).status, GameStatus.ABORTED)
        self.assertEqual(Game.objects.get(pk=fresh.pk).status, GameStatus.RUNNING)

    def test_old_start_without_timestamp_is_cancelled(self):
        game = started_lobby_game(2)
        long_ago = timezone.now() - timedelta(days=1)
        Game.objects.filter(pk=game.pk).update(started_at=None, created_at=long_ago)
        self.assertEqual(store.abort_stale_starts(), [game.group_name])
        self.assertEqual(Game.objects.get(pk=game.pk).status, GameStatus.ABORTED)

    def test_scan_goes_on_after_a_game_that_cannot_be_taken(self):
        bad, good = started_lobby_game(2), started_lobby_game(2)
        real = store.get_game

        def get_game(game_id):
            if game_id == bad.pk:
                raise RuntimeError("boom")
            return real(game_id)

        async def run():
            host = make_host(InMemoryChannelLayer())
            with mock.patch.object(store, "get_game", get_game), self.assertLogs("gamehost.runner", "ERROR"):
                await host.scan()
            self.assertEqual(set(host.runners), {good.pk})
            await host.shutdown()

        async_to_sync(run)()
        self.assertEqual(Game.objects.get(pk=bad.pk).status, GameStatus.STARTING)  # tried again next scan

    def test_game_runs_even_if_the_lobby_cannot_be_told(self):
        game = started_lobby_game(2)

        class DeafLayer(InMemoryChannelLayer):
            async def group_send(self, group, message):
                raise ConnectionError("redis down")

        async def run():
            host = make_host(DeafLayer())
            with self.assertLogs("gamehost.runner", "ERROR"):
                runner = await host.take(game.pk)
            self.assertIn(game.pk, host.tasks)
            self.assertIs(host.runners[game.pk], runner)
            await host.shutdown()

        async_to_sync(run)()
        self.assertEqual(Game.objects.get(pk=game.pk).status, GameStatus.RUNNING)


@override_settings(GAMEHOST_SCAN_S=0, GAMEHOST_MAX_SCAN_FAILURES=3)
class HostGivesUpTests(TransactionTestCase):
    def test_host_exits_after_repeated_scan_failures(self):
        async def run():
            host = make_host(InMemoryChannelLayer())
            with mock.patch.object(store, "games_to_take", side_effect=RuntimeError("db down")), \
                    self.assertLogs("gamehost.runner", "ERROR") as logs:
                ok = await asyncio.wait_for(host.serve(asyncio.Event()), TIMEOUT)
            return ok, logs.output

        ok, output = async_to_sync(run)()
        self.assertFalse(ok)
        self.assertEqual(sum("scan failed" in line for line in output), 3)
