"""Party mode: cards on the hexes for whoever clicks them first."""
from __future__ import annotations

import unittest
from typing import Any

from engine import codec, game, views
from engine.errors import RuleError
from engine.events import Event, Hand, PartyCards, PartyGone, PartyTaken, Produced
from engine.rules import party
from engine.settings.enums import BuildKind, Resource
from engine.state import GameState
from engine.tests.test_dice import make_state, place, set_hand, totals

NOW = 1000
PARTY = {"party": {"enabled": True}}


def new_state(extra: dict[str, Any] | None = None, n: int = 3, walking: bool = False) -> GameState:
    over: dict[str, Any] = {"party": {"enabled": True, **(extra or {})}}
    if walking:
        over["settlers"] = {"leave_after_setup": False}
    s = make_state(n=n, overrides=over, stage=3, clock=False)
    s.phase = "running"
    for p in s.players:
        set_hand(s, p.seat)
        if not walking:
            for sid in p.settler_ids:
                del s.settlers[sid]
            p.settler_ids = []
    return s


def some_hex(s: GameState) -> tuple[int, int]:
    """(hex, roll) of a producing land hex away from the robber whose number no other hex has."""
    gb = s.board
    for h in range(gb.board.land_hex_count):
        tok = gb.token[h]
        if tok is None or h == s.robber_hex or tok == 7:
            continue
        if len(gb.producing_hexes(tok)) == 1:
            return h, tok
    raise AssertionError("no unique hex")


def roll(s: GameState, total: int, now: int = NOW) -> list[Event]:
    s.now_ms = now
    return party.on_roll(s, total, now)


def all_cards(s: GameState) -> dict[Resource, int]:
    out = totals(s)
    for p in party.piles(s).values():
        out[Resource(p["res"])] += p["left"]
    return out


def of(events: list[Event], cls: type) -> list[Any]:
    return [e for e in events if isinstance(e, cls)]


def claim(s: GameState, seat: int, token: int, now: int) -> list[Event]:
    events = game.advance(s, now)
    return events + game.apply(s, seat, {"a": "claim_cards", "token": token}, now)


class SpawnTest(unittest.TestCase):
    def test_a_roll_puts_free_cards_and_owners_still_produce(self) -> None:
        s = new_state()
        h, tok = some_hex(s)
        v = s.board.board.hex_vertices[h][0]
        place(s, 1, v)
        before = all_cards(s)
        events = roll(s, tok)
        res = s.board.hex_resource(h)
        self.assertEqual(of(events, Produced)[0].gains, {1: {res: 1}})
        cards = of(events, PartyCards)
        self.assertEqual([(c.hex, c.resource, c.cards, c.expires_at) for c in cards], [(h, res, 1, NOW + 5000)])
        self.assertEqual(all_cards(s), before)
        self.assertEqual(views.project_state(s, None)["party"]["piles"][str(cards[0].token)]["cards"], 1)

    def test_no_cards_on_the_raider(self) -> None:
        s = new_state()
        h, tok = some_hex(s)
        s.robber_hex = h
        self.assertEqual(of(roll(s, tok), PartyCards), [])

    def test_shared_loot_settlement_on_pile_and_city_pays_one(self) -> None:
        s = new_state({"loot": "shared"})
        h, tok = some_hex(s)
        a, b = s.board.board.hex_vertices[h][0], s.board.board.hex_vertices[h][3]
        place(s, 1, a)
        place(s, 2, b, BuildKind.CITY)
        events = roll(s, tok)
        res = s.board.hex_resource(h)
        self.assertEqual(of(events, Produced)[0].gains, {2: {res: 1}})
        pile = of(events, PartyCards)[0]
        self.assertEqual((pile.cards, pile.stake), (3, {1: 1, 2: 1}))


class TakeTest(unittest.TestCase):
    def test_first_click_takes_it_and_it_vanishes_unclaimed(self) -> None:
        s = new_state()
        h, tok = some_hex(s)
        res = s.board.hex_resource(h)
        pid = of(roll(s, tok), PartyCards)[0].token
        self.assertEqual(of(claim(s, 0, pid, NOW + 300), PartyTaken), [])
        events = game.advance(s, NOW + 450)
        self.assertEqual(of(events, PartyTaken), [PartyTaken(at=NOW + 450, token=pid, seat=0, resource=res,
                                                             cards=1, left=0)])
        self.assertEqual(s.players[0].hand[res], 1)
        self.assertEqual(party.piles(s), {})
        # a second pile nobody takes goes back to the bank
        before = all_cards(s)
        pid = of(roll(s, tok, NOW + 1000), PartyCards)[0].token
        events = game.advance(s, NOW + 6000)
        self.assertEqual(of(events, PartyGone), [PartyGone(at=NOW + 6000, token=pid, cards=1)])
        self.assertEqual(all_cards(s), before)

    def test_clicks_in_the_window_share_a_draw(self) -> None:
        winners = set()
        for seed in range(12):
            s = new_state()
            s.rng.__init__(seed)
            h, tok = some_hex(s)
            pid = of(roll(s, tok), PartyCards)[0].token
            claim(s, 0, pid, NOW + 100)
            claim(s, 1, pid, NOW + 200)          # within 150 ms
            events = game.advance(s, NOW + 250)
            taken = of(events, PartyTaken)
            with self.assertRaises(RuleError):   # too late: the cards are gone
                claim(s, 2, pid, NOW + 260)
            self.assertEqual(len(taken), 1)
            winners.add(taken[0].seat)
        self.assertEqual(winners, {0, 1})

    def test_shared_owner_takes_more_others_one_per_click(self) -> None:
        s = new_state({"loot": "shared"})
        h, tok = some_hex(s)
        place(s, 1, s.board.board.hex_vertices[h][0])
        res = s.board.hex_resource(h)
        pid = of(roll(s, tok), PartyCards)[0].token        # 1 free + 1 stake
        claim(s, 0, pid, NOW + 10)
        game.advance(s, NOW + 200)
        self.assertEqual(s.players[0].hand[res], 1)
        claim(s, 0, pid, NOW + 300)
        game.advance(s, NOW + 500)
        self.assertEqual(s.players[0].hand[res], 2)        # the stranger took it all, click by click
        self.assertEqual(party.piles(s), {})
        pid = of(roll(s, tok, NOW + 1000), PartyCards)[0].token
        claim(s, 1, pid, NOW + 1010)
        game.advance(s, NOW + 1200)
        self.assertEqual(s.players[1].hand[res], 2)        # the owner takes double in one click

    def test_accumulate_joins_the_pile_and_restarts_its_time(self) -> None:
        s = new_state({"accumulate": True, "token_ms": 20000})
        h, tok = some_hex(s)
        first = of(roll(s, tok), PartyCards)[0]
        again = of(roll(s, tok, NOW + 12000), PartyCards)[0]
        self.assertEqual((again.token, again.cards, again.expires_at), (first.token, 2, NOW + 32000))
        game.advance(s, NOW + 20000)
        self.assertIn(str(first.token), party.piles(s))      # the first timer no longer closes it
        events = game.advance(s, NOW + 32000)
        self.assertEqual(of(events, PartyGone)[0].cards, 2)

    def test_without_accumulate_a_second_pile(self) -> None:
        s = new_state({"token_ms": 20000})
        h, tok = some_hex(s)
        roll(s, tok)
        roll(s, tok, NOW + 12000)
        self.assertEqual(len(party.piles(s)), 2)

    def test_grab_cooldown(self) -> None:
        s = new_state({"grab_cooldown_ms": 3000, "tie_window": 0})
        h, tok = some_hex(s)
        a = of(roll(s, tok), PartyCards)[0].token
        claim(s, 0, a, NOW)
        b = of(roll(s, tok, NOW + 1000), PartyCards)[0].token
        with self.assertRaises(RuleError) as cm:
            claim(s, 0, b, NOW + 1000)
        self.assertEqual((cm.exception.code, cm.exception.params), ("party.cooldown", {"wait_ms": 2000}))
        claim(s, 0, b, NOW + 3000)
        self.assertNotIn(str(b), party.piles(s))

    def test_rejects(self) -> None:
        s = new_state()
        with self.assertRaises(RuleError) as cm:
            game.apply(s, 0, {"a": "claim_cards", "token": 99}, NOW)
        self.assertEqual(cm.exception.code, "party.no_cards")
        off = make_state(overrides={}, stage=3, clock=False)
        with self.assertRaises(RuleError) as cm:
            game.apply(off, 0, {"a": "claim_cards", "token": 1}, NOW)
        self.assertEqual(cm.exception.code, "party.disabled")

    def test_codec_round_trip(self) -> None:
        s = new_state()
        h, tok = some_hex(s)
        roll(s, tok)
        self.assertEqual(codec.dump(codec.load(codec.dump(s))), codec.dump(s))


class SettlerTest(unittest.TestCase):
    def test_a_settler_walks_there_and_takes_it(self) -> None:
        s = new_state(walking=True)
        h, tok = some_hex(s)
        res = s.board.hex_resource(h)
        corners = set(s.board.board.hex_vertices[h])
        sid = sorted(s.players[0].settler_ids)[0]
        far = next(v for v in s.board.board.land_vertices
                   if v not in corners and not set(s.board.board.vertex_hexes[v]) & {h})
        s.settlers[sid].vertex = far
        pid = of(roll(s, tok), PartyCards)[0].token
        claim(s, 0, pid, NOW)
        self.assertTrue(s.settlers[sid].path or s.settlers[sid].step)
        for t in range(NOW, NOW + 30000, 100):
            game.advance(s, t)
            if s.players[0].hand[res] or not party.piles(s):
                break
        self.assertEqual(s.players[0].hand[res], 1)
        self.assertIn(s.settlers[sid].vertex, corners)

    def test_a_settler_on_a_corner_takes_it_at_once(self) -> None:
        s = new_state(walking=True)
        h, tok = some_hex(s)
        res = s.board.hex_resource(h)
        sid = sorted(s.players[0].settler_ids)[0]
        s.settlers[sid].vertex = s.board.board.hex_vertices[h][0]
        pid = of(roll(s, tok), PartyCards)[0].token
        claim(s, 0, pid, NOW)
        game.advance(s, NOW + 150)
        self.assertEqual(s.players[0].hand[res], 1)


if __name__ == "__main__":
    unittest.main()
