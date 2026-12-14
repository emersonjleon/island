"""The creator's pause in the game host: the game clock stands still and a pause with other
people in the game ends by itself after ``clock.max_pause_ms`` of wall time."""
import asyncio

from asgiref.sync import async_to_sync
from django.test import TransactionTestCase, override_settings

from gamehost import store
from gamehost.tests.test_host import GameHostTests, started_lobby_game


@override_settings(GAMEHOST_FLUSH_MS=0, GAMEHOST_MAX_IDLE_MS=20, GAMEHOST_SNAPSHOT_EVERY_ROLLS=0)
class PauseHostTests(TransactionTestCase):
    setUp = GameHostTests.setUp
    host = GameHostTests.host
    recv = GameHostTests.recv
    intent = GameHostTests.intent
    settle = GameHostTests.settle

    async def wait_for(self, cond) -> None:
        async def loop():
            while not cond():
                await asyncio.sleep(0.005)

        await asyncio.wait_for(loop(), 5)

    def test_seats_mark_the_creator(self):
        game = started_lobby_game()
        seats = store.seats_for(game)
        self.assertEqual([s.host for s in seats], [s.user_id == game.host_id for s in seats])
        self.assertEqual(sum(s.host for s in seats), 1)

    def test_pause_freezes_the_clock_and_ends_after_the_limit(self):
        game = started_lobby_game()

        async def run():
            host = self.host()
            await host.dispatch({"type": "game.start", "game_id": game.pk})
            runner = host.runners[game.pk]
            state = runner.core.state
            creator = next(p.seat for p in state.players if p.info.host)
            other = next(p.seat for p in state.players if not p.info.host)
            clock = self.clocks[-1]
            clock.advance(500)
            await self.settle(runner)

            self.assertEqual((await self.intent(host, game.pk, other, {"a": "pause"}))["code"], "pause.not_host")
            self.assertEqual((await self.intent(host, game.pk, creator, {"a": "pause"}))["t"], "ack")
            frozen_at = state.now_ms
            await self.wait_for(lambda: clock.frozen)
            limit = state.settings.clock.max_pause_ms
            clock.advance(limit - 1000)
            await asyncio.sleep(0.05)
            self.assertTrue(state.ext["pause"]["paused"])
            self.assertEqual(clock.now(), frozen_at)
            self.assertEqual((await self.intent(host, game.pk, other, {"a": "buy_dev_card"}))["code"], "game.paused")

            clock.advance(1000)
            await self.wait_for(lambda: not state.ext["pause"]["paused"])
            self.assertFalse(clock.frozen)
            self.assertEqual(state.now_ms, frozen_at)  # no game time passed during the pause
            clock.advance(300)
            await self.settle(runner)
            self.assertEqual(state.now_ms, frozen_at + 300)
            await host.shutdown()

        async_to_sync(run)()

    def test_creator_resumes(self):
        game = started_lobby_game()

        async def run():
            host = self.host()
            await host.dispatch({"type": "game.start", "game_id": game.pk})
            runner = host.runners[game.pk]
            creator = next(p.seat for p in runner.core.state.players if p.info.host)
            clock = self.clocks[-1]
            self.assertEqual((await self.intent(host, game.pk, creator, {"a": "pause"}))["t"], "ack")
            await self.wait_for(lambda: clock.frozen)
            self.assertEqual((await self.intent(host, game.pk, creator, {"a": "resume"}))["t"], "ack")
            await self.wait_for(lambda: not clock.frozen)
            await host.shutdown()

        async_to_sync(run)()
