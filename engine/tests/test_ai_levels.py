"""Computer players: every level finishes games legally, and harder levels win more."""
import unittest
from collections import Counter

from engine import codec
from engine.ai.driver import BotDriver
from engine.ai.levels import DEFAULT_LEVEL, LEVEL_NAMES, LEVELS, make_level_bot
from engine.sim.runner import Simulation, replay
from engine.tests.fixtures import make_seats, make_settings

MAX_MS = 4 * 3600 * 1000
TICK_MS = 200


class Paced:
    """Adapter so the simulation runner calls each bot at its level's pace (via BotDriver)."""

    def __init__(self, driver: BotDriver, bot) -> None:  # type: ignore[no-untyped-def]
        self.driver, self.bot, self.seat = driver, bot, bot.seat

    def decide(self, state):  # type: ignore[no-untyped-def]
        if not self.driver.look(self.bot, state.now_ms):
            return []
        wishes = self.bot.decide(state)
        if wishes and self.driver.actions_per_look(self.bot) == 1:
            self.driver.acted(self.bot, state.now_ms)   # the runner cannot tell us whether it was accepted
            return wishes[:1]
        return wishes


def play(levels: list[str], seed: int, check: bool = False, settings=None):  # type: ignore[no-untyped-def]
    bots = [make_level_bot(lv, i, seed * 10 + i) for i, lv in enumerate(levels)]
    driver = BotDriver(bots)
    sim = Simulation(settings or make_settings(), make_seats(len(levels)), seed, [Paced(driver, b) for b in bots],
                     think_ms=TICK_MS, check=check)
    return sim.run(MAX_MS)


def wins(levels: list[str], seeds: range) -> Counter:
    """Winner level per game; the seating rotates so no level always sits first."""
    out: Counter = Counter()
    for seed in seeds:
        k = seed % len(levels)
        order = levels[k:] + levels[:k]
        r = play(order, seed)
        out[order[r.state.winner] if r.state.winner is not None else None] += 1
    return out


class LevelTableTest(unittest.TestCase):
    def test_levels(self) -> None:
        self.assertEqual(LEVEL_NAMES, ("easy", "medium", "hard", "extra_hard"))
        self.assertIn(DEFAULT_LEVEL, LEVELS)
        think = [LEVELS[n].think_ms for n in LEVEL_NAMES]
        self.assertEqual(think, sorted(think, reverse=True), "harder bots think faster")
        mistakes = [LEVELS[n].mistake_pct for n in LEVEL_NAMES]
        self.assertEqual(mistakes, sorted(mistakes, reverse=True))

    def test_driver_staggers_and_reschedules(self) -> None:
        bots = [make_level_bot("hard", s, s) for s in range(4)]
        step = LEVELS["hard"].think_ms // 4
        d = BotDriver(bots, start_ms=1000)
        self.assertEqual(sorted(d.next_ms.values()), [1000 + i * step for i in range(4)])
        self.assertEqual(d.next_wakeup(), 1000)
        self.assertEqual([b.seat for b in d.due(1000 + step)], [0, 1])
        self.assertEqual(d.next_ms[0], 1000 + step + LEVELS["hard"].think_ms)
        self.assertEqual(d.due(1000 + step), [])

    def test_easier_bots_sometimes_look_away(self) -> None:
        for name in LEVEL_NAMES:
            bot = make_level_bot(name, 0, 3)
            d = BotDriver([bot])
            looks = 0
            for k in range(200):
                d.next_ms[0] = k
                looks += d.look(bot, k)
            idle = LEVELS[name].idle_pct
            if idle == 0:
                self.assertEqual(looks, 200, name)
            else:
                self.assertLess(looks, 200, name)
                self.assertGreater(looks, 0, name)
        idles = [LEVELS[n].idle_pct for n in LEVEL_NAMES]
        self.assertEqual(idles, sorted(idles, reverse=True), "easier bots are more distracted")
        self.assertFalse(BotDriver([]))

    def test_paced_bots_wait_between_actions(self) -> None:
        for name in ("easy", "medium", "hard"):
            lv = LEVELS[name]
            self.assertFalse(lv.batch)
            self.assertGreaterEqual(lv.action_ms, 1000, name)
            bot = make_level_bot(name, 0, 7)
            d = BotDriver([bot])
            self.assertEqual(d.actions_per_look(bot), 1)
            for _ in range(50):
                d.acted(bot, 10_000)
                self.assertGreaterEqual(d.next_ms[0], 10_000 + lv.action_ms)
                self.assertLessEqual(d.next_ms[0], 10_000 + lv.action_ms + lv.action_jitter_ms)

    def test_extra_hard_is_the_old_hard(self) -> None:
        hard, extra = LEVELS["hard"], LEVELS["extra_hard"]
        self.assertTrue(extra.batch)
        self.assertEqual(extra.think_ms, 800)
        self.assertIsNone(BotDriver.actions_per_look(make_level_bot("extra_hard", 0, 1)))
        same = ("mistake_pct", "trade_pct", "variety_bonus", "harbor_bonus", "spend_before_seven",
                "max_age", "age_trades", "max_dev_tier", "megacity_trades")
        self.assertEqual([getattr(hard, f) for f in same], [getattr(extra, f) for f in same])
        self.assertIsNone(BotDriver([]).next_wakeup())


class LevelGamesTest(unittest.TestCase):
    def test_every_level_finishes_with_invariants(self) -> None:
        for level in LEVEL_NAMES:
            with self.subTest(level=level):
                r = play([level] * 3, 5, check=True)
                self.assertTrue(r.finished, [p.points for p in r.state.players])

    def test_bot_games_replay_from_the_log(self) -> None:
        r = play(["easy", "medium", "hard"], 11)
        again = replay(make_settings(), make_seats(3), 11, r.log, until_ms=r.state.now_ms)
        self.assertEqual(codec.state_hash(again), codec.state_hash(r.state))

    def test_harder_levels_win_more(self) -> None:
        seeds = range(20)
        vs_easy = wins(["easy", "medium"], seeds)
        self.assertGreaterEqual(vs_easy["medium"], 14, vs_easy)
        hard_easy = wins(["easy", "hard"], seeds)
        self.assertGreaterEqual(hard_easy["hard"], 14, hard_easy)
        hard_medium = wins(["medium", "hard"], range(60))
        self.assertGreater(hard_medium["hard"], hard_medium["medium"], hard_medium)


class AgesLevelsTest(unittest.TestCase):
    def test_levels_play_the_ages(self) -> None:
        from engine.rules import age_state
        from engine.settings import load_preset
        settings = load_preset("ages", {}, implemented_stage=3)
        reached = {level: 1 for level in LEVEL_NAMES}
        for seed in (2, 5, 6):
            r = play(list(LEVEL_NAMES), seed, check=True, settings=settings)
            self.assertTrue(r.finished)
            for seat, level in enumerate(LEVEL_NAMES):
                reached[level] = max(reached[level], age_state.age_of(r.state, seat))
        self.assertLessEqual(reached["easy"], LEVELS["easy"].max_age)
        self.assertGreaterEqual(max(reached["medium"], reached["hard"]), 2, reached)


if __name__ == "__main__":
    unittest.main()
