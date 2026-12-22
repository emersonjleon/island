"""Export the protocol contract shared by Python and TypeScript (WP8).

Writes, under ``protocol/``:

* ``codes.json`` -- every code the client must translate: rule error codes
  (``errors``), event kinds (``events``), construction cancel reasons and
  production skip reasons (``reasons``). Collected by scanning the engine source
  (``RuleError("...")`` / ``_err("...")`` calls) plus the event registry.
* ``schema/{commands,events,settings}.schema.json`` -- JSON Schemas (TS types
  are generated from these).
* ``fixtures/*.json`` -- golden server messages from a short deterministic bot
  game on the fixed test board (``board``, ``state`` per viewer, ``events`` per
  viewer with one example of every event kind that viewer can receive, ``reject``).

Usage: ``python3 scripts/export_protocol.py`` (write) or ``--check`` (exit 1 if
the files on disk differ; CI runs this through the engine tests).
"""
from __future__ import annotations

import ast
import json
import pathlib
import sys
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine import game, views  # noqa: E402
from engine.commands import command_json_schema  # noqa: E402
from engine.errors import RuleError  # noqa: E402
from engine.events import EVENT_TYPES, event_json_schema  # noqa: E402
from engine.rules import production  # noqa: E402
from engine.settings import export_json_schema  # noqa: E402
from engine.sim.bots import make_bot  # noqa: E402
from engine.sim.runner import Simulation  # noqa: E402
from engine.tests.fixtures import make_seats, make_settings, standard_board  # noqa: E402

PROTOCOL = ROOT / "protocol"
ERROR_CALLS = {"RuleError", "_err"}
CANCEL_CALLS = {"cancel_construction": 2, "cancel_builder_constructions": 2}
FIXTURE_SEED = 3
FIXTURE_SEATS = 3
RESIGN_SEAT = 1           # this seat resigns once the dice have rolled RESIGN_AT_ROLL times
RESIGN_AT_ROLL = 50
FOG_SETTINGS = {"visibility": {"map": "live_fog", "hidden_numbers": True},
                "settlers": {"leave_after_setup": False, "gather": True, "block_robber": True}}   # a second, short game
FOG_ROLLS = 10
MAIN_SETTINGS = {"robber": {"stay_pct": 0}}   # keeps the main fixture game (and its robberies) as it was
AGES_SETTINGS = {"ages": {"enabled": True, "age2": {"requires": {"cities": 0}, "time_ms": 1000},
                          "age3": {"requires": {"cities": 0}}},
                 "settlers": {"leave_after_setup": False}}   # a third, short game for the age events
                                                             # (Largest Population needs settlers)
ISLANDS_SETTINGS = {"board": {"land_hexes": 35, "islands": {"layout": "mother"}},
                    "navigation": {"enabled": True}}   # a fourth game, for island dominion


# ------------------------------------------------------------------- codes
def _call_name(node: ast.Call) -> str | None:
    f = node.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return None


def _str_arg(node: ast.Call, i: int) -> str | None:
    if len(node.args) > i and isinstance(node.args[i], ast.Constant) and isinstance(node.args[i].value, str):
        return node.args[i].value
    return None


def scan_codes() -> tuple[set[str], set[str]]:
    """(error codes, cancel reasons) found in the engine source (tests excluded)."""
    errors: set[str] = set()
    reasons: set[str] = set()
    engine = ROOT / "engine"
    for path in sorted(engine.rglob("*.py")):
        if "tests" in path.relative_to(engine).parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node)
            if name in ERROR_CALLS and (code := _str_arg(node, 0)) is not None:
                errors.add(code)
            if name in CANCEL_CALLS and (r := _str_arg(node, CANCEL_CALLS[name])) is not None:
                reasons.add(r)
    return errors, reasons


def codes() -> dict[str, Any]:
    errors, cancel = scan_codes()
    skips = {getattr(production, n) for n in dir(production) if n.startswith("SKIP_")}
    return {
        "errors": sorted(errors),
        "events": sorted(EVENT_TYPES),
        "reasons": {"construction_cancelled": sorted(cancel), "produced_skipped": sorted(skips)},
    }


# ---------------------------------------------------------------- fixtures
def fixtures() -> dict[str, Any]:
    batches: list[list[Any]] = []
    sim = Simulation(make_settings(MAIN_SETTINGS), make_seats(FIXTURE_SEATS), FIXTURE_SEED,
                     [make_bot("greedy", i, FIXTURE_SEED * 1000 + i) for i in range(FIXTURE_SEATS)],
                     board=standard_board(), on_events=batches.append)
    mid: dict[str, Any] | None = None
    while not sim.state.finished and sim.state.now_ms < 4 * 3600 * 1000:
        sim.step()
        st = sim.state
        if not st.finished and not st.players[RESIGN_SEAT].resigned and len(st.dice_history) >= RESIGN_AT_ROLL:
            batches.append(game.apply(st, RESIGN_SEAT, {"a": "resign"}, st.now_ms))
        if mid is None and sim.state.dice_history and len(sim.state.dice_history) >= 5:
            mid = {str(v): views.project_state(sim.state, v) for v in (0, None)}
    assert mid is not None
    fog_batches: list[list[Any]] = []
    fog = Simulation(make_settings(FOG_SETTINGS, implemented_stage=3), make_seats(FIXTURE_SEATS), FIXTURE_SEED,
                     [make_bot("greedy", i, FIXTURE_SEED * 1000 + i) for i in range(FIXTURE_SEATS)],
                     board=standard_board(), on_events=fog_batches.append)
    while not fog.state.finished and len(fog.state.dice_history) < FOG_ROLLS:
        fog.step()
    ages_batches = (_ages_batches() + _islands_batches() + _seven_mover_batches() + _pause_batches()
                    + _boat_batches() + _party_batches() + _war_batches()
                    + _raid_batches() + _siege_batches() + _mission_batches())
    out: dict[str, Any] = {
        "board.json": {"t": "board", **sim.state.board.to_dict()},
        "state_seat0.json": {"t": "state", "seq": 1, "now": mid["0"]["now"], "state": mid["0"]},
        "state_spectator.json": {"t": "state", "seq": 1, "now": mid["None"]["now"], "state": mid["None"]},
        "board_seat0_fog.json": {"t": "board", **views.board_for(fog.state, 0)},
        "reject.json": {"t": "reject", "cid": "a19",
                        **RuleError("build.distance_rule", {"kind": "settlement", "target": 41}).to_dict()},
    }
    for viewer, name in ((0, "seat0"), (1, "seat1"), (None, "spectator")):
        first: dict[str, dict[str, Any]] = {}
        runs = ([(b, sim.state) for b in batches] + [(b, fog.state) for b in fog_batches]
                + [(b, st) for b, st in ages_batches])
        for batch, state in runs:
            for d in views.filter_events(batch, viewer, state):
                key = d["k"] if d["k"] != "robber_stole" else f"robber_stole.{'own' if d['seat'] == viewer else 'other'}"
                first.setdefault(key, d)
        evs = [first[k] for k in sorted(first)]
        out[f"events_{name}.json"] = {"t": "events", "seq": 2, "now": sim.state.now_ms, "events": evs}
    return out


def _ages_batches() -> list[tuple[list[Any], Any]]:
    """Seat 0 reaches age II, then starts and cancels age III (cards given for it)."""
    batches: list[list[Any]] = []
    sim = Simulation(make_settings(AGES_SETTINGS, implemented_stage=3), make_seats(FIXTURE_SEATS), FIXTURE_SEED,
                     [make_bot("greedy", i, FIXTURE_SEED * 1000 + i) for i in range(FIXTURE_SEATS)],
                     board=standard_board(), on_events=batches.append)
    st = sim.state
    while not st.finished and len(st.dice_history) < 2:
        sim.step()

    def give_and_advance() -> None:
        for r, n in ages_cost(st).items():
            st.bank[r] -= n
            st.players[0].hand[r] += n
        batches.append(game.apply(st, 0, {"a": "advance_age"}, st.now_ms))

    def ages_cost(state: Any) -> dict[Any, int]:
        from engine.rules import age_state
        return dict(age_state.step(state, age_state.age_of(state, 0) + 1).cost)

    give_and_advance()
    while not st.finished and age_state_of(st) < 2:
        sim.step()
    give_and_advance()
    batches.append(game.apply(st, 0, {"a": "cancel_age"}, st.now_ms))
    return [(b, st) for b in batches]


def _islands_batches() -> list[tuple[list[Any], Any]]:
    """A mother-island game: a settlement of seat 0 appears on an islet (put there by hand,
    so the fixture stays short) and takes its dominion."""
    from engine.board.topology import land_islands
    from engine.rules import dominion
    from engine.settings.enums import BuildKind
    from engine.state import Building
    sim = Simulation(make_settings(ISLANDS_SETTINGS, implemented_stage=3), make_seats(FIXTURE_SEATS), FIXTURE_SEED,
                     [make_bot("greedy", i, FIXTURE_SEED * 1000 + i) for i in range(FIXTURE_SEATS)])
    st = sim.state
    while not st.finished and len(st.dice_history) < 2:
        sim.step()
    b = st.board.board
    islet = set(land_islands(b)[1])
    v = next(v for v in b.land_vertices if any(h in islet for h in b.vertex_hexes[v])
             and not any(x in st.buildings for x in (v, *b.vertex_neighbors[v])))
    st.buildings[v] = Building(0, BuildKind.SETTLEMENT)
    st.players[0].pieces_left[BuildKind.SETTLEMENT] -= 1
    st.players[0].points += st.settings.victory.building_points.settlement
    return [(dominion.update_dominion(st, st.now_ms), st)]


def _seven_mover_batches() -> list[tuple[list[Any], Any]]:
    """A game where a player places the robber on a 7 (bots), until one has placed it."""
    batches: list[list[Any]] = []
    settings = make_settings({"robber": {"move_on_seven": "player", "stay_pct": 0}})
    sim = Simulation(settings, make_seats(FIXTURE_SEATS), FIXTURE_SEED,
                     [make_bot("greedy", i, FIXTURE_SEED * 1000 + i) for i in range(FIXTURE_SEATS)],
                     board=standard_board(), on_events=batches.append)
    while not sim.state.finished and not any(e.k == "robber_placed" for b in batches for e in b):
        sim.step()
    return [(b, sim.state) for b in batches]


def _boat_batches() -> list[tuple[list[Any], Any]]:
    """A mother-island game: seat 0 launches a fishing boat, takes its settler aboard, sails
    to an islet and lands it there (setup skipped by hand)."""
    from engine.board.topology import land_islands
    from engine.rules import boats
    from engine.settings.enums import BuildKind
    from engine.state import Building
    st, _ = game.new_game(make_settings(ISLANDS_SETTINGS, implemented_stage=3), make_seats(FIXTURE_SEATS), FIXTURE_SEED)
    b = st.board.board
    p = st.players[0]
    p.setup_done = True
    p.setup_remaining = {k: 0 for k in p.setup_remaining}
    isl = land_islands(b)

    def dock(island: frozenset[int]) -> tuple[int, int]:
        return next((v, n) for v in b.coastal_vertices if any(h in island for h in b.vertex_hexes[v])
                    for n in b.vertex_neighbors[v] if boats.sea_corner(b, n))

    shore, sea = dock(isl[0])
    land_at, there = dock(isl[1])
    st.buildings[shore] = Building(0, BuildKind.SETTLEMENT)
    st.routes[next(e for e in b.vertex_edges[shore] if sea in b.edge_vertices[e])] = 0
    for r, n in st.settings.economy.costs.boat.items():
        st.bank[r] -= n
        p.hand[r] += n
    settler = st.settlers[p.settler_ids[0]]
    settler.vertex = shore
    out = [game.apply(st, 0, {"a": "build", "kind": "boat", "vertex": sea}, st.now_ms)]
    out.append(game.advance(st, st.now_ms + st.settings.build.time_ms.boat))
    boat = next(iter(st.boats))
    out.append(game.apply(st, 0, {"a": "board_boat", "settler": settler.id, "boat": boat}, st.now_ms))
    out.append(game.apply(st, 0, {"a": "move_boat", "boat": boat, "to_vertex": there}, st.now_ms))
    out.append(game.advance(st, st.now_ms + 60000))
    out.append(game.apply(st, 0, {"a": "leave_boat", "settler": settler.id, "vertex": land_at}, st.now_ms))
    # the sea route laid by hand above counts towards the Longest Sea Route
    from engine.rules import sea_route
    route = next(e for e, seat in st.routes.items() if seat == 0)
    out.append(sea_route.on_built(st, st.now_ms, seat=0, kind=BuildKind.ROUTE, target=route, setup=False, construction=0))
    return [(batch, st) for batch in out]


def _pause_batches() -> list[tuple[list[Any], Any]]:
    """The creator (seat 0) pauses a game in its setup and resumes it."""
    seats = make_seats(FIXTURE_SEATS)
    seats[0].host = True
    st, _ = game.new_game(make_settings(), seats, FIXTURE_SEED, board=standard_board())
    return [(game.apply(st, 0, {"a": "pause"}, 0), st), (game.apply(st, 0, {"a": "resume"}, 0), st)]


def _mission_batches() -> list[tuple[list[Any], Any]]:
    """Story mode: the opening of the first mission."""
    from engine.story import load_mission
    m = load_mission("c1m1")
    seat = make_seats(1)[0]
    seat.host = True
    st, events = game.new_game(m.settings, [seat], m.seed, mission=m)
    return [(events, st)]


def _party_batches() -> list[tuple[list[Any], Any]]:
    """Party mode: a roll puts cards on the hexes; seat 0 takes one pile, another goes back."""
    from engine.rules import party
    st, _ = game.new_game(make_settings({"party": {"enabled": True}}, implemented_stage=3),
                          make_seats(FIXTURE_SEATS), FIXTURE_SEED, board=standard_board())
    for sid in list(st.settlers):
        del st.settlers[sid]
    for p in st.players:
        p.settler_ids = []
    st.phase = "running"
    roll = party.on_roll(st, 6, 0)
    first = min(int(k) for k in party.piles(st))
    claim = game.apply(st, 0, {"a": "claim_cards", "token": first}, 0)
    rest = game.advance(st, st.settings.party.token_ms)
    return [(roll, st), (claim + rest, st)]


def _war_batches() -> list[tuple[list[Any], Any]]:
    """War ground work (WP47): seat 0 shelters a settler in its city, the city loses a level
    (the settler comes out) and a road of seat 0 is taken off the board (put there by hand)."""
    from engine.rules import removal
    from engine.settings.enums import BuildKind
    from engine.state import Building
    st, _ = game.new_game(make_settings({"settlers": {"leave_after_setup": False}}, implemented_stage=3),
                          make_seats(FIXTURE_SEATS), FIXTURE_SEED, board=standard_board())
    b = st.board.board
    v = b.land_vertices[0]
    st.buildings[v] = Building(0, BuildKind.CITY)
    st.players[0].pieces_left[BuildKind.CITY] -= 1
    edge = b.vertex_edges[v][0]
    st.roads[edge] = 0
    st.players[0].pieces_left[BuildKind.ROAD] -= 1
    st.players[0].points += st.settings.victory.building_points.city
    settler = st.settlers[st.players[0].settler_ids[0]]
    settler.vertex = v
    out = [game.apply(st, 0, {"a": "shelter_settler", "settler": settler.id}, 0)]
    out.append(removal.downgrade_building(st, v, "siege", 0))
    out.append(removal.remove_road(st, edge, "raid", 0))
    return [(batch, st) for batch in out]


def _raid_batches() -> list[tuple[list[Any], Any]]:
    """Raid (WP48): seat 0 trains a soldier in its city, sends it to cut seat 1's road,
    plunders seat 1's settlement and strikes down seat 1's settler (put there by hand)."""
    from engine.settings.enums import BuildKind, Resource
    from engine.state import Building, Settler
    st, _ = game.new_game(make_settings({"settlers": {"leave_after_setup": False}, "conflict": {"mode": "raid"}},
                                        implemented_stage=3), make_seats(FIXTURE_SEATS), FIXTURE_SEED,
                          board=standard_board())
    st.phase = "running"
    for p in st.players:
        p.setup_done = True
    b = st.board.board
    v = b.land_vertices[0]
    n = next(w for w in b.vertex_neighbors[v] if b.land_vertex(w))
    far = next(w for w in b.vertex_neighbors[n] if w != v and b.land_vertex(w))
    st.buildings[v] = Building(0, BuildKind.CITY)
    st.players[0].pieces_left[BuildKind.CITY] -= 1
    st.buildings[far] = Building(1, BuildKind.SETTLEMENT)
    st.players[1].pieces_left[BuildKind.SETTLEMENT] -= 1
    st.players[1].hand[Resource.ORE] += 3
    edge = next(e for e, w in zip(b.vertex_edges[v], b.vertex_neighbors[v]) if w == n)
    st.roads[edge] = 1
    st.players[1].pieces_left[BuildKind.ROAD] -= 1
    sid = st.next_id("settler")
    st.settlers[sid] = Settler(id=sid, seat=0, vertex=v)
    st.players[0].settler_ids.append(sid)
    for r, k in st.settings.economy.costs.soldier.items():
        st.bank[r] -= k
        st.players[0].hand[r] += k
    cfg = st.settings.conflict
    out = [game.apply(st, 0, {"a": "train_soldier", "settler": sid}, 0)]
    out.append(game.advance(st, cfg.train_ms))
    out.append(game.apply(st, 0, {"a": "soldier_target", "soldiers": [sid], "kind": "road", "target": edge},
                          st.now_ms))
    out.append(game.advance(st, st.now_ms + cfg.tick_ms * (cfg.road_life // cfg.soldier_attack)))
    out.append(game.apply(st, 0, {"a": "soldier_target", "soldiers": [sid], "kind": "plunder", "target": far},
                          st.now_ms))
    out.append(game.advance(st, st.now_ms + cfg.plunder_ms + 10 * cfg.tick_ms))
    victim = st.next_id("settler")
    st.settlers[victim] = Settler(id=victim, seat=1, vertex=st.settlers[sid].vertex)
    st.players[1].settler_ids.append(victim)
    out.append(game.advance(st, st.now_ms + cfg.tick_ms * (cfg.settler_life // cfg.soldier_attack)))
    return [(batch, st) for batch in out]


def _siege_batches() -> list[tuple[list[Any], Any]]:
    """War (WP49): seat 1 walls its city, seat 0's soldier (put there by hand) besieges it
    until it falls to a settlement and loses the Wall."""
    from engine.settings.enums import BuildKind, Resource
    from engine.state import Building, Settler
    st, _ = game.new_game(make_settings({"settlers": {"leave_after_setup": False}, "conflict": {"mode": "war"}},
                                        implemented_stage=3), make_seats(FIXTURE_SEATS), FIXTURE_SEED,
                          board=standard_board())
    st.phase = "running"
    for p in st.players:
        p.setup_done = True
    b = st.board.board
    v = b.land_vertices[0]
    n = next(w for w in b.vertex_neighbors[v] if b.land_vertex(w))
    st.buildings[n] = Building(1, BuildKind.CITY)
    st.players[1].pieces_left[BuildKind.CITY] -= 1
    for w in [w for w in b.land_vertices if w not in b.vertex_neighbors[n] and w not in (n, v)][-2:]:
        st.buildings[w] = Building(1, BuildKind.SETTLEMENT)
        st.players[1].pieces_left[BuildKind.SETTLEMENT] -= 1
    for r, k in st.settings.economy.costs.wall.items():
        st.bank[r] -= k
        st.players[1].hand[r] += k
    sid = st.next_id("settler")
    st.settlers[sid] = Settler(id=sid, seat=0, vertex=v, soldier=True)
    st.players[0].settler_ids.append(sid)
    for r in Resource:
        st.bank[r] += st.players[1].hand[r] - (st.settings.economy.costs.wall.get(r, 0))
        st.players[1].hand[r] = st.settings.economy.costs.wall.get(r, 0)
    cfg = st.settings.conflict
    out = [game.apply(st, 1, {"a": "build_wall", "vertex": n}, 0)]
    out.append(game.apply(st, 0, {"a": "soldier_target", "soldiers": [sid], "kind": "siege", "target": n}, 0))
    blow = cfg.soldier_attack - cfg.wall_armour
    out.append(game.advance(st, cfg.tick_ms * (2 + (cfg.city_life + cfg.wall_life) // blow)))
    return [(batch, st) for batch in out]


def age_state_of(state: Any) -> int:
    from engine.rules import age_state
    return age_state.age_of(state, 0)


# ------------------------------------------------------------------ output
def build() -> dict[str, str]:
    """Relative path under ``protocol/`` -> file text."""
    def dumps(obj: Any) -> str:
        return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    files = {
        "codes.json": dumps(codes()),
        "schema/commands.schema.json": dumps(command_json_schema()),
        "schema/events.schema.json": dumps(event_json_schema()),
        "schema/settings.schema.json": dumps(export_json_schema()),
    }
    for name, obj in fixtures().items():
        files[f"fixtures/{name}"] = dumps(obj)
    return files


def stale(files: dict[str, str]) -> list[str]:
    return sorted(rel for rel, text in files.items()
                  if not (PROTOCOL / rel).exists() or (PROTOCOL / rel).read_text(encoding="utf-8") != text)


def main(argv: list[str]) -> int:
    files = build()
    if "--check" in argv:
        bad = stale(files)
        for rel in bad:
            print(f"stale: protocol/{rel}")
        return 1 if bad else 0
    for rel, text in files.items():
        path = PROTOCOL / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    print(f"wrote {len(files)} files to protocol/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
