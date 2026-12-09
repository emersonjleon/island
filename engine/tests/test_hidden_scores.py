"""Scores hidden until the end (WP25, ``visibility.scores = hidden_until_end``)."""
from __future__ import annotations

import unittest

from engine import views
from engine.events import Built, GameOver, Points
from engine.sim.bots import make_bot
from engine.sim.runner import Simulation
from engine.tests.fixtures import make_seats, make_settings, standard_board

SEED = 3


class HiddenScoresTest(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = make_settings({"visibility": {"scores": "hidden_until_end"}})

    def test_offered_in_the_lobby_settings(self) -> None:
        self.assertEqual(self.settings.visibility.scores.value, "hidden_until_end")

    def test_only_the_player_sees_their_points_until_the_end(self) -> None:
        seen: list = []
        sim = Simulation(self.settings, make_seats(3), SEED, [make_bot("greedy", i, SEED + i) for i in range(3)],
                         board=standard_board(), on_events=seen.extend)
        while not any(isinstance(e, Points) and e.points > 0 for e in seen):
            sim.step()
        st = sim.state
        points = next(e for e in seen if isinstance(e, Points) and e.points > 0)
        other = (points.seat + 1) % 3
        self.assertEqual(views.filter_events([points], points.seat, st)[0]["points"], points.points)
        self.assertEqual(views.filter_events([points], other, st), [])
        self.assertEqual(views.filter_events([points], None, st), [])
        players = {p["seat"]: p for p in views.project_state(st, other)["players"]}
        self.assertIn("points", players[other])
        self.assertNotIn("points", players[points.seat])
        while not st.finished:
            sim.step()
        over = next(e for e in seen if isinstance(e, GameOver))
        self.assertEqual(len(views.filter_events([over], other, st)[0]["points"]), 3)
        self.assertTrue(all("points" in p for p in views.project_state(st, other)["players"]))

    def test_built_hides_the_score_from_others(self) -> None:
        b = Built(at=0, seat=1, kind="settlement", target=5, points_after=2)
        hidden = self.settings.visibility
        self.assertEqual(b.view_for(1, hidden)["points_after"], 2)
        self.assertNotIn("points_after", b.view_for(0, hidden))
        self.assertNotIn("points_after", b.view_for(None, hidden))
        self.assertEqual(b.view_for(0)["points_after"], 2)

    def test_shown_by_default(self) -> None:
        p = Points(at=0, seat=1, points=4)
        self.assertEqual(views.filter_events([p], 0, None)[0]["points"], 4)


if __name__ == "__main__":
    unittest.main()
