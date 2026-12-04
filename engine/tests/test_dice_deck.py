"""Dice deck and the pause after a 7 (WP25)."""
from __future__ import annotations

import unittest
from collections import Counter

from engine import codec, views
from engine.rules import dice
from engine.sim.bots import make_bot
from engine.sim.runner import Simulation
from engine.tests.fixtures import make_seats, make_settings, standard_board

SEED = 5


def sim(clock: dict) -> Simulation:
    settings = make_settings({"clock": clock, "victory": {"target": 30}})
    return Simulation(settings, make_seats(2), SEED, [make_bot("greedy", i, SEED * 10 + i) for i in range(2)],
                      board=standard_board())


class DiceDeckTest(unittest.TestCase):
    def test_a_deck_holds_every_combination_once(self) -> None:
        st = sim({"dice_mode": "deck", "deck_reshuffle_at": 0}).state
        rolls = [tuple(dice.roll_dice(st)) for _ in range(36)]
        self.assertEqual(sorted(rolls), sorted((a, b) for a in range(1, 7) for b in range(1, 7)))
        sums = Counter(sum(r) for r in rolls)
        self.assertEqual((sums[7], sums[6], sums[2], sums[12]), (6, 5, 1, 1))

    def test_reshuffles_when_few_cards_are_left(self) -> None:
        st = sim({"dice_mode": "deck", "deck_reshuffle_at": 5}).state
        self.assertEqual(views.project_state(st, None)["dice_deck"], {"left": 36})
        for _ in range(31):
            dice.roll_dice(st)
        self.assertEqual(len(st.ext[dice.DECK_KEY]["left"]), 5)
        dice.roll_dice(st)                       # 5 left: a full new deck, one drawn
        self.assertEqual(len(st.ext[dice.DECK_KEY]["left"]), 35)

    def test_game_with_a_deck_plays_and_survives_a_snapshot(self) -> None:
        s = sim({"dice_mode": "deck"})
        while len(s.state.dice_history) < 40 and not s.state.finished:
            s.step()
        back = codec.load(codec.dump(s.state))
        self.assertEqual(back.ext[dice.DECK_KEY], s.state.ext[dice.DECK_KEY])
        self.assertEqual(dice.roll_dice(back), dice.roll_dice(s.state))

    def test_two_dice_by_default(self) -> None:
        st = sim({}).state
        dice.roll_dice(st)
        self.assertNotIn(dice.DECK_KEY, st.ext)
        self.assertEqual(views.project_state(st, None)["dice_deck"], {})


class PauseAfterSevenTest(unittest.TestCase):
    def test_the_roll_after_a_seven_waits_longer(self) -> None:
        s = sim({"pause_after_seven_ms": 10_000, "roll_interval_ms": 15_000})
        gaps = {}
        while len(s.state.dice_history) < 60 and not s.state.finished:
            before = s.state.next_roll_at
            s.step()
            if s.state.next_roll_at is not None and before is not None and s.state.next_roll_at != before:
                gaps.setdefault(s.state.dice_history[-1] == 7, set()).add(s.state.next_roll_at - before)
        self.assertEqual(gaps.get(True), {25_000})
        self.assertEqual(gaps.get(False), {15_000})


if __name__ == "__main__":
    unittest.main()
