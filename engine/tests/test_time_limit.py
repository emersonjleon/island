"""Game time limit (WP25, ``victory.time_limit_ms``): the leader wins when time runs out."""
from __future__ import annotations

import unittest

from engine import codec, game
from engine.events import Event, GameOver
from engine.rules import stats, victory
from engine.sim.bots import make_bot
from engine.sim.runner import Simulation
from engine.tests.fixtures import make_seats, make_settings, standard_board

SEED = 11
LIMIT_MS = 180_000


def sim_with_limit(limit: int | None = LIMIT_MS, target: int = 30) -> tuple[Simulation, list[Event]]:
    seen: list[Event] = []
    settings = make_settings({"victory": {"time_limit_ms": limit, "target": target}})
    sim = Simulation(settings, make_seats(3), SEED, [make_bot("greedy", i, SEED * 100 + i) for i in range(3)],
                     board=standard_board(), on_events=seen.extend)
    return sim, seen


class TimeLimitTest(unittest.TestCase):
    def test_the_leader_wins_when_time_runs_out(self) -> None:
        sim, seen = sim_with_limit()
        while not sim.state.finished:
            sim.step()
        st = sim.state
        self.assertEqual(st.finished_at, LIMIT_MS)
        overs = [e for e in seen if isinstance(e, GameOver)]
        self.assertEqual(len(overs), 1)
        self.assertEqual(overs[0].reason, "time")
        self.assertEqual(st.winner, victory.time_leader(st))
        self.assertEqual(st.players[st.winner].points, max(p.points for p in st.players))
        self.assertIsNone(st.next_roll_at)

    def test_reaching_the_target_first_still_wins(self) -> None:
        sim, seen = sim_with_limit(limit=4 * 3_600_000, target=5)
        while not sim.state.finished:
            sim.step()
        self.assertEqual([e.reason for e in seen if isinstance(e, GameOver)], ["target"])
        self.assertLess(sim.state.finished_at, 4 * 3_600_000)

    def test_no_limit_by_default(self) -> None:
        self.assertIsNone(make_settings().victory.time_limit_ms)
        sim, _ = sim_with_limit(limit=None)
        self.assertFalse(any(t.kind == game.TIMER_TIME_LIMIT for t in sim.state.timers.pending()))

    def test_tie_goes_to_who_got_there_first(self) -> None:
        sim, _ = sim_with_limit()
        st = sim.state
        for p in st.players:
            p.points = 0
        st.players[0].points = st.players[2].points = 5
        stats.record_points(st, 2, 1_000, 5)
        stats.record_points(st, 0, 2_000, 5)
        self.assertEqual(victory.time_leader(st), 2)
        st.players[2].resigned_at = 3_000
        self.assertEqual(victory.time_leader(st), 0)

    def test_limit_survives_a_snapshot(self) -> None:
        sim, _ = sim_with_limit()
        while len(sim.state.dice_history) < 2:
            sim.step()
        back = codec.load(codec.dump(sim.state))
        events = game.advance(back, LIMIT_MS)
        self.assertEqual(back.phase, "finished")
        self.assertEqual([e.reason for e in events if isinstance(e, GameOver)], ["time"])


if __name__ == "__main__":
    unittest.main()
