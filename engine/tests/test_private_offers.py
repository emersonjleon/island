"""Private trade offers (stage 3, ``trading.private_offers`` and ``visibility.trade_offers``)."""
from __future__ import annotations

import unittest

from engine import game
from engine.errors import RuleError
from engine.events import OfferClosed, OfferPosted
from engine.sim.bots import make_bot
from engine.sim.runner import Simulation
from engine.state import GameState
from engine.tests.fixtures import make_seats, make_settings, standard_board
from engine.tests.test_dice import make_state, set_hand
from engine.views import filter_events, project_state


def state(private: bool = True, visibility: str = "public") -> GameState:
    s = make_state(n=4, overrides={"trading": {"private_offers": private},
                                   "visibility": {"trade_offers": visibility}})
    for p in s.players:
        set_hand(s, p.seat, brick=2, ore=2)
    return s


def post(s: GameState, seat: int, to: list[int] | None) -> list:
    intent: dict = {"a": "post_offer", "give": {"brick": 1}, "get": {"ore": 1}}
    if to is not None:
        intent["to"] = to
    return [e for e in game.apply(s, seat, intent, 100) if isinstance(e, OfferPosted)]


class PrivateOffersTest(unittest.TestCase):
    def code(self, s: GameState, seat: int, intent: dict) -> str:
        with self.assertRaises(RuleError) as cm:
            game.apply(s, seat, intent, 100)
        return cm.exception.code

    def test_only_the_named_players_may_accept(self) -> None:
        s = state()
        oid = post(s, 0, [2, 1])[0].offer
        self.assertEqual(s.ext["trade_board"]["offers"][str(oid)]["to"], [1, 2])
        self.assertEqual(self.code(s, 3, {"a": "accept_offer", "offer": oid}), "offer.not_for_you")
        events = game.apply(s, 2, {"a": "accept_offer", "offer": oid}, 100)
        self.assertEqual(next(e for e in events if isinstance(e, OfferClosed)).by, 2)

    def test_rejects(self) -> None:
        self.assertEqual(self.code(state(private=False), 0, {"a": "post_offer", "give": {"brick": 1}, "get": {"ore": 1},
                                                        "to": [1]}), "offer.private_disabled")
        s = state()
        for to in ([0], [7]):
            self.assertEqual(self.code(s, 0, {"a": "post_offer", "give": {"brick": 1}, "get": {"ore": 1}, "to": to}),
                             "offer.bad_recipient")
        s.players[1].resigned_at = 1
        self.assertEqual(self.code(s, 0, {"a": "post_offer", "give": {"brick": 1}, "get": {"ore": 1}, "to": [1]}),
                         "offer.bad_recipient")

    def test_public_visibility_shows_the_offer_to_everyone(self) -> None:
        s = state()
        events = post(s, 0, [1])
        self.assertEqual(filter_events(events, 3, s)[0]["to"], [1])
        self.assertEqual(len(project_state(s, 3)["trade_board"]["offers"]), 1)

    def test_private_visibility_hides_it_from_the_others(self) -> None:
        s = state(visibility="private")
        events = post(s, 0, [1])
        for viewer, seen in ((0, 1), (1, 1), (2, 0), (None, 0)):
            self.assertEqual(len(filter_events(events, viewer, s)), seen, viewer)
            self.assertEqual(len(project_state(s, viewer)["trade_board"]["offers"]), seen, viewer)
        oid = events[0].offer
        closed = [e for e in game.apply(s, 0, {"a": "cancel_offer", "offer": oid}, 100) if isinstance(e, OfferClosed)]
        self.assertIsInstance(closed[0], OfferClosed)
        self.assertEqual(filter_events(closed, 2, s), [])
        self.assertEqual(len(filter_events(closed, 1, s)), 1)
        open_offer = post(s, 0, None)
        self.assertIsInstance(open_offer[0], OfferPosted)
        self.assertEqual(len(filter_events(open_offer, 2, s)), 1)

    def test_bots_leave_offers_meant_for_others(self) -> None:
        s = state()
        oid = post(s, 0, [1])[0].offer
        bot = make_bot("greedy", 2, 1)
        self.assertNotIn({"a": "accept_offer", "offer": oid}, bot.board_trades(s))

    def test_only_the_extra_hard_bot_keeps_offers_from_the_leader(self) -> None:
        from engine.ai.levels import make_level_bot
        s = state()
        for p in s.players:
            set_hand(s, p.seat)
        set_hand(s, 0, brick=3)                       # spare brick, missing one resource of its goal
        s.players[2].points = 4                       # the leader
        hard, extra = make_level_bot("hard", 0, 1), make_level_bot("extra_hard", 0, 1)
        self.assertIsNone(hard._offer_to(s))
        self.assertEqual(extra._offer_to(s), [1, 3])
        s.players[0].points = 5                       # the bot leads: an open offer
        self.assertIsNone(extra._offer_to(s))
        self.assertIsNone(extra._offer_to(state(private=False)))

    def test_a_game_with_private_offers_runs(self) -> None:
        from engine.ai.levels import make_level_bot
        settings = make_settings({"trading": {"private_offers": True}, "visibility": {"trade_offers": "private"},
                                  "victory": {"target": 8}})
        seen: list = []
        sim = Simulation(settings, make_seats(4), 2, [make_level_bot("extra_hard", i, 2 + i) for i in range(4)],
                         board=standard_board(), on_events=seen.extend)
        while not sim.state.finished:
            sim.step()
        self.assertTrue(any(isinstance(e, OfferPosted) and e.to for e in seen))

if __name__ == "__main__":
    unittest.main()
