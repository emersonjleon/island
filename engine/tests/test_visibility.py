"""Growing sight and hidden numbers (WP21): what each player is told."""
import json
import unittest
from typing import Any

from engine import codec, game, sight, views
from engine.settings.enums import BuildKind
from engine.settings import load_preset
from engine.sim.bots import make_bot
from engine.sim.runner import Simulation
from engine.rules.visibility import lift_fog, update_visibility
from engine.events import Built
from engine.state import Building
from engine.tests.fixtures import make_seats, make_settings, standard_board

GROWING = {"visibility": {"map": "growing"}}
GROWING_HIDDEN = {"visibility": {"map": "growing", "hidden_numbers": True}}
LIVE = {"visibility": {"map": "live_fog"}}
EXPLORED = {"visibility": {"map": "explored"}}


def fog_settings(overrides: dict[str, Any] = GROWING):  # type: ignore[no-untyped-def]
    return make_settings(overrides, implemented_stage=3)


def new_state(overrides: dict[str, Any] = GROWING, seats: int = 3):  # type: ignore[no-untyped-def]
    state, events = game.new_game(fog_settings(overrides), make_seats(seats), 7, board=standard_board())
    return state, events


class SightTest(unittest.TestCase):
    def test_sight_ranges(self) -> None:
        gb = standard_board()
        v = gb.board.hex_vertices[9][0]
        self.assertEqual(sight.vertex_sight(gb, v, 0), set())
        self.assertEqual(sight.vertex_sight(gb, v, 1), set(gb.board.vertex_hexes[v]))
        two = sight.vertex_sight(gb, v, 2)
        for h in gb.board.vertex_hexes[v]:
            self.assertTrue(set(gb.board.hex_neighbors[h]) <= two)
        e = gb.board.hex_edges[9][0]
        self.assertEqual(sight.edge_sight(gb, e, 1), set(gb.board.edge_hexes[e]))

    def test_open_map_is_unchanged(self) -> None:
        state, _ = game.new_game(make_settings(), make_seats(3), 7, board=standard_board())
        self.assertEqual(views.board_for(state, 0), state.board.to_dict())
        self.assertNotIn("visibility", state.ext)
        self.assertEqual(views.project_state(state, 0)["visibility"], {"map": "open", "hidden_numbers": False})

    def test_start_sees_landing_area_only(self) -> None:
        state, events = new_state()
        revealed = [e for e in events if e.k == "revealed"]
        self.assertEqual(sorted(e.seat for e in revealed), [0, 1, 2])
        for p in state.players:
            seen = sight.seen_hexes(state, p.seat)
            settler = state.settlers[p.settler_ids[0]]
            self.assertEqual(seen, frozenset(state.board.board.vertex_hexes[settler.vertex]))
            board = views.board_for(state, p.seat)
            self.assertEqual({h["id"] for h in board["hexes"]}, seen)
            self.assertTrue(board["partial"])
        self.assertEqual(len(views.board_for(state, None)["hexes"]), len(state.board.board.hexes))

    def test_seen_never_shrinks_and_buildings_reveal(self) -> None:
        state, _ = new_state()
        before = sight.seen_hexes(state, 0)
        far = next(v for v in state.board.board.land_vertices
                   if not sight.vertex_seen(state.board, before, v))
        state.buildings[far] = Building(0, BuildKind.CITY)
        evs = update_visibility(state, 1)
        rev = [e for e in evs if e.k == "revealed" and e.seat == 0]
        self.assertEqual(len(rev), 1)
        after = sight.seen_hexes(state, 0)
        self.assertTrue(before < after)
        self.assertTrue(sight.vertex_sight(state.board, far, 2) <= after)
        self.assertEqual(rev[0].pieces["buildings"], [{"vertex": far, "seat": 0, "kind": "city"}])
        del state.buildings[far]
        self.assertEqual([e.k for e in update_visibility(state, 2)], ["sight"])   # out of sight, still seen
        self.assertEqual(sight.seen_hexes(state, 0), after)

    def test_other_players_pieces_hidden_on_unseen_land(self) -> None:
        state, _ = new_state()
        seen0 = sight.seen_hexes(state, 0)
        hidden_v = next(v for v in state.board.board.land_vertices
                        if not sight.vertex_seen(state.board, seen0, v))
        state.buildings[hidden_v] = Building(1, BuildKind.SETTLEMENT)
        own_v = next(v for v in state.board.board.land_vertices
                     if not sight.vertex_seen(state.board, seen0, v) and v != hidden_v)
        state.buildings[own_v] = Building(0, BuildKind.SETTLEMENT)
        # before the hook runs, seat 0 has not seen either place
        p0 = views.project_state(state, 0)
        self.assertNotIn({"vertex": hidden_v, "seat": 1, "kind": "settlement"}, p0["buildings"])
        self.assertIn({"vertex": own_v, "seat": 0, "kind": "settlement"}, p0["buildings"])
        spect = views.project_state(state, None)
        self.assertIn({"vertex": hidden_v, "seat": 1, "kind": "settlement"}, spect["buildings"])

    def test_fog_lifts_when_the_game_ends(self) -> None:
        from engine.rules.visibility import lift_fog
        state, _ = new_state(GROWING_HIDDEN)
        self.assertEqual(lift_fog(state, 1), [])
        state.phase = "finished"
        evs = lift_fog(state, 2)
        self.assertEqual(evs[0].k, "numbers_revealed")
        self.assertEqual(sorted(e.seat for e in evs if e.k == "revealed"), [0, 1, 2])
        everything = frozenset(range(len(state.board.board.hexes)))
        for seat in range(3):
            self.assertEqual(sight.seen_hexes(state, seat), everything)
        board = views.board_for(state, 0)
        self.assertEqual({h["id"] for h in board["hexes"]}, everything)
        self.assertTrue(all(h["token"] == state.board.token[h["id"]] for h in board["hexes"]))
        self.assertEqual(lift_fog(state, 3), [])

    def test_snapshot_keeps_seen(self) -> None:
        state, _ = new_state()
        restored = codec.load(json.loads(json.dumps(codec.dump(state))))
        for seat in range(3):
            self.assertEqual(sight.seen_hexes(restored, seat), sight.seen_hexes(state, seat))


class HiddenNumbersTest(unittest.TestCase):
    @staticmethod
    def tokens(state, seat: int) -> dict[int, int]:  # type: ignore[no-untyped-def]
        board = views.board_for(state, seat)
        return {h["id"]: h["token"] for h in board["hexes"] if h["token"] is not None}

    def test_open_map_hidden_numbers_are_per_player(self) -> None:
        overrides = {"visibility": {"hidden_numbers": True}}
        state, _ = new_state(overrides)
        gb = state.board
        board = views.board_for(state, 0)
        self.assertEqual(len(board["hexes"]), len(gb.board.hexes))
        self.assertEqual(views.board_for(state, None), gb.to_dict())
        # at the start each player sees only the numbers under its own settler
        for p in state.players:
            st = state.settlers[p.settler_ids[0]]
            self.assertTrue(set(self.tokens(state, p.seat)) <= set(gb.board.vertex_hexes[st.vertex]))
        v = next(v for v in gb.board.land_vertices
                 if not set(gb.board.vertex_hexes[v]) & set(self.tokens(state, 2))
                 and any(gb.token[h] is not None and gb.hex_resource(h) is not None for h in gb.board.vertex_hexes[v]))
        before0 = self.tokens(state, 0)
        state.buildings[v] = Building(2, BuildKind.SETTLEMENT)
        evs = update_visibility(state, 1)
        self.assertEqual([(e.k, e.seat) for e in evs], [("numbers_revealed", 2)])
        shown = dict(evs[0].tokens)
        self.assertTrue(shown)
        self.assertTrue(set(shown) <= set(gb.board.vertex_hexes[v]))
        self.assertEqual({h: t for h, t in self.tokens(state, 2).items() if h in shown}, shown)
        self.assertEqual(self.tokens(state, 0), before0)   # another player's discovery stays hidden
        self.assertEqual(views.filter_events(evs, 0, state), [])
        self.assertEqual(views.filter_events(evs, None, state), [])

    def test_old_shared_record_still_loads(self) -> None:
        state, _ = new_state({"visibility": {"hidden_numbers": True}})
        state.ext["visibility"]["numbers"] = [0, 1]
        self.assertEqual(sight.shown_numbers(state, 1), frozenset({0, 1}))
        update_visibility(state, 1)
        self.assertIsInstance(state.ext["visibility"]["numbers"], dict)


class LiveFogTest(unittest.TestCase):
    """Any fog (Live fog here; the subclasses run the same checks for the others):
    others' settlers and new buildings show only while in sight. Out of sight, buildings
    and roads stay as last seen under Growing sight and Explored; under Live fog nothing
    of the others shows there."""

    MAP: dict[str, Any] = LIVE

    def setUp(self) -> None:
        self.state, _ = new_state(self.MAP)
        s = self.state
        self.sid = s.players[0].settler_ids[0]
        self.home = s.settlers[self.sid].vertex
        gb = s.board
        seen = sight.seen_hexes(s, 0)
        # a corner next to the settler's sight that seat 0 sees, for seat 1's pieces
        self.spot = next(v for v in gb.board.land_vertices if set(gb.board.vertex_hexes[v]) <= seen)
        # far away: where the settler goes so the spot leaves its sight
        self.far = next(v for v in gb.board.land_vertices
                        if not set(sight.vertex_sight(gb, v, 1)) & set(sight.vertex_sight(gb, self.spot, 2)))

    def remembers(self) -> bool:
        return self.MAP is not LIVE

    def move(self, vertex: int, now: int) -> list:
        self.state.settlers[self.sid].vertex = vertex
        return update_visibility(self.state, now)

    def buildings0(self) -> list:
        return views.project_state(self.state, 0)["buildings"]

    def test_remembers_buildings_and_drops_settlers_out_of_sight(self) -> None:
        s = self.state
        s.buildings[self.spot] = Building(1, BuildKind.SETTLEMENT)
        update_visibility(s, 1)
        other = s.players[1].settler_ids[0]
        s.settlers[other].vertex = self.spot
        self.assertIn({"vertex": self.spot, "seat": 1, "kind": "settlement"}, self.buildings0())
        evs = self.move(self.far, 2)
        sights = [e for e in evs if e.k == "sight" and e.seat == 0]
        self.assertEqual(len(sights), 1)
        self.assertFalse(set(s.board.board.vertex_hexes[self.spot]) & set(sights[0].in_sight))
        # out of sight: the settlement is remembered (not under Live fog), the settler is not shown
        p0 = views.project_state(s, 0)
        remembered = {"vertex": self.spot, "seat": 1, "kind": "settlement"} in p0["buildings"]
        self.assertEqual(remembered, self.remembers())
        self.assertFalse([b for b in p0["buildings"] if b["seat"] != 0 and not self.remembers()])
        self.assertNotIn(other, [x["id"] for x in p0["settlers"]])
        # it becomes a city out of sight: still a settlement for seat 0 (nothing under Live fog)
        s.buildings[self.spot] = Building(1, BuildKind.CITY)
        update_visibility(s, 3)
        remembered = {"vertex": self.spot, "seat": 1, "kind": "settlement"} in self.buildings0()
        self.assertEqual(remembered, self.remembers())
        self.assertNotIn({"vertex": self.spot, "seat": 1, "kind": "city"}, self.buildings0())
        built = views.filter_events([Built(at=3, seat=1, kind=BuildKind.CITY, target=self.spot, points_after=3)], 0, s)
        self.assertEqual(built, [])
        # back in sight: the city shows, sent in a revealed event
        evs = self.move(self.home, 4)
        rev = [e for e in evs if e.k == "revealed" and e.seat == 0]
        self.assertEqual(len(rev), 1)
        self.assertIn({"vertex": self.spot, "seat": 1, "kind": "city"}, rev[0].pieces["buildings"])
        self.assertIn({"vertex": self.spot, "seat": 1, "kind": "city"}, self.buildings0())

    def test_new_building_out_of_sight_is_not_known(self) -> None:
        s = self.state
        self.move(self.far, 1)
        s.buildings[self.spot] = Building(1, BuildKind.SETTLEMENT)
        update_visibility(s, 2)
        self.assertNotIn(self.spot, [b["vertex"] for b in self.buildings0()])
        self.assertIn(self.spot, [b["vertex"] for b in views.project_state(s, None)["buildings"]])

    def test_state_lists_hexes_in_sight(self) -> None:
        vis = views.project_state(self.state, 0)["visibility"]
        self.assertEqual(vis["map"], self.MAP["visibility"]["map"])
        self.assertEqual(set(vis["in_sight"]), set(sight.seat_sight(self.state, 0)))

    def test_games_saved_without_a_memory_remember_what_was_seen(self) -> None:
        s = self.state
        s.buildings[self.spot] = Building(1, BuildKind.SETTLEMENT)
        update_visibility(s, 1)
        s.ext["visibility"].pop("memory", None)
        self.move(self.far, 2)
        remembered = {"vertex": self.spot, "seat": 1, "kind": "settlement"} in self.buildings0()
        self.assertEqual(remembered, self.remembers())

    def test_the_fog_lifts_once(self) -> None:
        s = self.state
        s.phase = "finished"
        self.assertTrue([e for e in lift_fog(s, 1) if e.k == "revealed"])
        self.assertEqual(lift_fog(s, 2), [])


class GrowingSightOnlyTest(LiveFogTest):
    """Growing sight: what happens out of sight is fog too (Emerson, Dec 3, 2026)."""
    MAP = GROWING


class ExploredSightOnlyTest(LiveFogTest):
    MAP = EXPLORED


class SettlerWalkTest(unittest.TestCase):
    def test_growing_reveals_where_the_settler_stops_explored_as_it_walks(self) -> None:
        from engine.state import SettlerStep
        for overrides, walking_sees in ((GROWING, False), (EXPLORED, True)):
            with self.subTest(map=overrides["visibility"]["map"]):
                state, _ = new_state(overrides)
                st = state.settlers[state.players[0].settler_ids[0]]
                w = state.board.board.vertex_neighbors[st.vertex][0]
                st.step = SettlerStep(edge=state.board.board.vertex_edges[st.vertex][0], from_v=st.vertex, to_v=w, t0=0, t1=10)
                self.assertEqual(bool(sight.settler_sight(state, st)), walking_sees)
                st.step = None
                self.assertTrue(sight.settler_sight(state, st))


# ------------------------------------------------------------------ no leaks
class NoLeakTest(unittest.TestCase):
    """Over seeded bot games, nothing a player receives is about land it has not seen,
    and no token shows before a building stands next to its hex."""

    def check_board(self, test, state, seat: int, board: dict[str, Any]) -> None:  # type: ignore[no-untyped-def]
        seen = sight.seen_hexes(state, seat)
        numbers = sight.shown_numbers(state, seat)
        for h in board["hexes"]:
            test.assertIn(h["id"], seen)
            if h["token"] is not None:
                test.assertIn(h["id"], numbers)
                test.assertEqual(h["token"], state.board.token[h["id"]])
        for v in board["vertices"]:
            test.assertTrue(v["hexes"])
            test.assertTrue(set(v["hexes"]) <= seen)
        for e in board["edges"]:
            test.assertTrue(set(e["hexes"]) <= seen)
        for f in board["fishing"]:
            test.assertIn(f["hex"], seen)
            if f["token"] is not None:
                test.assertIn(f["hex"], numbers)

    def check_pieces(self, state, seat: int, d: dict[str, Any]) -> None:  # type: ignore[no-untyped-def]
        gb, seen = state.board, sight.seen_hexes(state, seat)
        live = sight.live_hexes(state, seat)
        if d.get("robber") is not None:
            self.assertIn(d["robber"], live)
        for b in d.get("buildings", []):
            if b["seat"] != seat:
                self.assertTrue(sight.vertex_seen(gb, seen, b["vertex"]))
        for r in d.get("roads", []):
            if r["seat"] != seat:
                self.assertTrue(sight.edge_seen(gb, seen, r["edge"]))
        for s in d.get("settlers", []):
            if s["seat"] != seat:
                self.assertTrue(sight.vertex_seen(gb, live, s["vertex"]))
                self.assertEqual(s["path"], [])

    def check_event(self, state, seat: int, d: dict[str, Any]) -> None:  # type: ignore[no-untyped-def]
        gb, seen = state.board, sight.seen_hexes(state, seat)
        live = sight.live_hexes(state, seat)
        k = d["k"]
        if k == "revealed":
            self.assertEqual(d["seat"], seat)
            self.check_board(self, state, seat, d["board"])
            self.check_pieces(state, seat, d["pieces"])
        elif k == "numbers_revealed":
            self.assertEqual(d["seat"], seat)
            for h in d["tokens"]:
                self.assertIn(int(h), seen)
                self.assertIn(int(h), sight.shown_numbers(state, seat))
        elif k in ("built", "construction_started") and d["seat"] != seat:
            if d["kind"] == "road":
                self.assertTrue(sight.edge_seen(gb, live, d["target"]))
            else:
                self.assertTrue(sight.vertex_seen(gb, live, d["target"]))
        elif k == "robber_moved":
            for key in ("from_hex", "to_hex"):
                self.assertTrue(d[key] is None or d[key] in live)
        elif k == "sight":
            self.assertEqual(d["seat"], seat)
            self.assertEqual(set(d["in_sight"]), set(sight.seat_sight(state, seat)))
        elif k == "dev_card_played" and d.get("hex") is not None and d["seat"] != seat:
            self.assertIn(d["hex"], seen)

    def run_game(self, seed: int, overrides: dict[str, Any], seats: int, rolls: int, preset: str = "classic") -> None:
        batches: list[list[Any]] = []
        settings = load_preset(preset, overrides, implemented_stage=3, players=seats)
        sim = Simulation(settings, make_seats(seats), seed,
                         [make_bot("greedy", i, seed * 1000 + i) for i in range(seats)],
                         on_events=batches.append)
        seen_before = {s: frozenset() for s in range(seats)}
        while not sim.state.finished and len(sim.state.dice_history) < rolls:
            batches.clear()
            sim.step()
            state = sim.state
            for seat in range(seats):
                seen = sight.seen_hexes(state, seat)
                self.assertTrue(seen_before[seat] <= seen)
                seen_before[seat] = seen
                for batch in batches:
                    for d in views.filter_events(batch, seat, state):
                        self.check_event(state, seat, d)
            for seat in range(seats):
                self.check_pieces(state, seat, views.project_state(state, seat))
        for seat in range(seats):
            self.check_board(self, sim.state, seat, views.board_for(sim.state, seat))
            self.assertLess(len(sight.seen_hexes(sim.state, seat)), len(sim.state.board.board.hexes))

    def test_seeded_games(self) -> None:
        for seed in (1, 2, 3):
            with self.subTest(seed=seed):
                self.run_game(seed, GROWING_HIDDEN, 3, 25)
        with self.subTest(live=True):
            self.run_game(5, {"visibility": {"map": "live_fog", "hidden_numbers": True},
                              "settlers": {"leave_after_setup": False, "gather": True}}, 3, 25)
        with self.subTest(huge=True):
            self.run_game(11, GROWING, 8, 15, preset="huge")


if __name__ == "__main__":
    unittest.main()
