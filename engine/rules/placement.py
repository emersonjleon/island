"""Placement legality (WP6): distance rule, connectivity, pieces, costs, buildable sets.

Everything here is a **pure query** on the state (no mutation), except the
``after_step`` hook that maintains ``state.buildable_cache``. Construction uses
these checks before starting a build and again when it finishes; bots (WP8) can
use :func:`legal_targets` / :func:`build_error` to pick legal moves.

Build modes (per player and kind, see :func:`build_mode`):

* ``"setup"`` -- the player has not finished their own setup and still has a free
  setup slot for this kind (``setup_remaining[kind]`` minus in-progress setup
  builds). Settlement: land, empty, distance rule. Road: land, empty, touches the
  player's newest finished setup settlement (``setup.road_touches_new_settlement``;
  otherwise any own building). With several islands, setup settlements go on the
  island the player starts on (:mod:`engine.rules.start_islands`), where the settlers land.
* ``"network"`` -- after the player's own setup (or during it when
  ``setup.network_build_during_setup``). Settlement: land, empty, distance rule,
  touches an own finished road (or, with ``navigation.settler_founds_coast``, has an own
  settler at rest on it, on the coast of an island other than the starting one). Road: land, empty, touches an own building, or an
  own road at an end vertex that holds no opponent building. City: replaces an own
  finished settlement. Megacity: replaces an own finished city.

Sea routes (``navigation.enabled``; with ages also ``ages.unlock.route``) are built in
network mode only, on open sea: an edge between two sea hexes, never along a beach
(Emerson, Dec 9, 2026). A route leaves the island from a coast corner holding an own
building or the end of an own road, and is connected like a road. Roads and routes make one network: either continues the other at a vertex
without an opponent building, a settlement may stand at the end of either, and an edge
holds a road or a route, never both.

Fishing boats (``navigation.enabled``; with ages ``ages.unlock.boat``) are built in network
mode out at sea: on a sea corner (touching no land) at an end of an own finished sea route,
where no boat stands or is heading. They sail from there (:mod:`engine.rules.boats`; Emerson,
Dec 14, 2026: boats out at sea, one stopped per corner).

In-progress constructions of *other* players never block a target (first to
finish wins); the same player cannot build the same kind on the same target twice.

Reject codes (``RuleError.code``; params always include ``kind`` and ``target``):
``build.not_land``, ``build.occupied``, ``build.distance_rule``,
``build.not_connected``, ``build.road_needs_settlement``, ``build.not_sea``, ``build.boat_needs_route``, ``build.no_navigation``, ``build.not_start_island``,
``build.not_own_settlement``, ``build.not_own_city``, ``build.setup_unfinished``, ``build.setup_limit``,
``build.already_building``, ``build.no_piece``, ``build.cannot_afford``
(``missing``: resource -> count).
"""
from __future__ import annotations

from typing import Any, Literal

from engine.board.topology import land_islands
from engine.errors import RuleError
from engine.events import Buildable, Event
from engine.game import after_step
from engine.rules import age_state, boats, dev_effects
from engine.rules.start_islands import home_island
from engine.settings.enums import BuildKind, Resource
from engine.state import GameState, PlayerState
from engine.views import register_buildable_provider

__all__ = [
    "Mode", "SETUP", "NETWORK", "BUILDABLE_ORDER",
    "cost_of", "free_roads", "free_routes", "build_cost", "missing_resources", "can_afford", "pending_setup", "build_mode", "mode_error",
    "road_connected", "settlement_error", "road_error", "route_error", "boat_error", "boat_corners", "founds_coast", "sea_edges", "city_error", "megacity_error", "placement_error",
    "build_error", "check_build", "legal_targets", "buildable", "buildable_view", "update_buildable",
]

Mode = Literal["setup", "network"]
SETUP: Mode = "setup"
NETWORK: Mode = "network"
BUILDABLE_ORDER = 200

_KEYS = {BuildKind.ROAD: "roads", BuildKind.SETTLEMENT: "settlements", BuildKind.CITY: "cities",
         BuildKind.MEGACITY: "megacities", BuildKind.ROUTE: "routes", BuildKind.BOAT: "boats"}
_NAVAL = (BuildKind.ROUTE, BuildKind.BOAT)


def _err(code: str, kind: BuildKind, target: int | None, **extra: object) -> RuleError:
    return RuleError(code, {"kind": kind.value, "target": target, **extra})


# ------------------------------------------------------------------ economy
def cost_of(state: GameState, kind: BuildKind) -> dict[Resource, int]:
    """Full resource map of the cost of ``kind`` (``settings.economy.costs``)."""
    cost = getattr(state.settings.economy.costs, kind.value)
    return {r: int(cost.get(r, 0)) for r in Resource}


def free_roads(state: GameState, seat: int) -> int:
    """Roads ``seat`` may still build at no cost (road building card; kept by
    rules.devcards in ``ext``, read here without importing it)."""
    return int(state.ext.get("devcards", {}).get("free_roads", {}).get(str(seat), 0))


def free_routes(state: GameState, seat: int) -> int:
    """Sea routes ``seat`` may still build at no cost: the other segments of routes it paid
    for (``navigation.segments_per_purchase``), kept by construction in ``ext["navigation"]``."""
    return int(state.ext.get("navigation", {}).get("free_routes", {}).get(str(seat), 0))


def build_cost(state: GameState, seat: int, kind: BuildKind) -> dict[Resource, int]:
    """What ``seat`` pays to start building ``kind`` now: a free road or route costs nothing, and
    an architect takes its cards off a city or megacity (never below 0)."""
    if kind is BuildKind.ROAD and free_roads(state, seat) > 0:
        return {r: 0 for r in Resource}
    if kind is BuildKind.ROUTE and free_routes(state, seat) > 0:
        return {r: 0 for r in Resource}
    cost = cost_of(state, kind)
    if kind in (BuildKind.CITY, BuildKind.MEGACITY):
        for r, n in dev_effects.architect_discount(state, seat).items():
            cost[r] = max(0, cost[r] - n)
    return cost


def missing_resources(hand: dict[Resource, int], cost: dict[Resource, int]) -> dict[str, int]:
    """Resource value -> how many are lacking (empty when affordable)."""
    return {r.value: cost[r] - hand.get(r, 0) for r in Resource if cost.get(r, 0) > hand.get(r, 0)}


def can_afford(player: PlayerState, cost: dict[Resource, int]) -> bool:
    return not missing_resources(player.hand, cost)


# --------------------------------------------------------------------- mode
def pending_setup(state: GameState, seat: int, kind: BuildKind) -> int:
    """In-progress setup constructions of ``seat`` of ``kind``."""
    return sum(1 for c in state.constructions.values() if c.seat == seat and c.kind is kind and c.setup)


def mode_error(state: GameState, seat: int, kind: BuildKind) -> tuple[Mode | None, RuleError | None]:
    """``(mode, None)`` if ``seat`` may build ``kind`` now, else ``(None, error)``.
    A construction locked behind a later age (``ages.unlock``) gives ``age.locked``."""
    p = state.player(seat)
    if kind in _NAVAL and not state.settings.navigation.enabled:
        return None, _err("build.no_navigation", kind, None)
    locked = age_state.locked_error(state, seat, kind)
    if locked is not None:
        return None, locked
    if p.setup_done:
        return NETWORK, None
    during = state.settings.setup.network_build_during_setup
    remaining = p.setup_remaining.get(kind, 0) if kind in (BuildKind.SETTLEMENT, BuildKind.ROAD) else 0
    if remaining > 0:
        if remaining - pending_setup(state, seat, kind) > 0:
            return SETUP, None
        if not during:
            return None, _err("build.setup_limit", kind, None, remaining=remaining)
    if during:
        return NETWORK, None
    return None, _err("build.setup_unfinished", kind, None)


def build_mode(state: GameState, seat: int, kind: BuildKind) -> Mode:
    """The mode a new ``kind`` build of ``seat`` would have. Raises ``RuleError``."""
    mode, err = mode_error(state, seat, kind)
    if err is not None:
        raise err
    assert mode is not None
    return mode


# ---------------------------------------------------------------- placement
def _land_vertex(state: GameState, v: int) -> bool:
    b = state.board.board
    return 0 <= v < len(b.vertices) and b.land_vertex(v)


def _land_edge(state: GameState, e: int) -> bool:
    b = state.board.board
    return 0 <= e < len(b.edges) and b.land_edge(e)


def sea_edges(state: GameState) -> list[int]:
    """Open-sea edges (no land hex on either side), ascending."""
    b = state.board.board
    return [e for e in range(len(b.edges)) if _sea_edge(state, e)]


def _sea_edge(state: GameState, e: int) -> bool:
    b = state.board.board
    return 0 <= e < len(b.edges) and not any(b.is_land(h) for h in b.edge_hexes[e])


def _on_start_island(state: GameState, seat: int, v: int) -> bool:
    """Whether ``v`` touches the island ``seat`` starts on (always true with a single
    island, see :mod:`engine.rules.start_islands`)."""
    island = home_island(state, seat)
    if island is None:
        return True
    b = state.board.board
    home = land_islands(b)[island]
    return any(h in home for h in b.vertex_hexes[v])


def _own_building_at(state: GameState, seat: int, v: int) -> bool:
    b = state.buildings.get(v)
    return b is not None and b.seat == seat


def _own_line(state: GameState, seat: int, e: int) -> bool:
    """An own finished road or sea route on ``e``."""
    return state.roads.get(e) == seat or state.routes.get(e) == seat


def _taken(state: GameState, e: int) -> bool:
    return e in state.roads or e in state.routes


def road_connected(state: GameState, seat: int, edge: int) -> bool:
    """Edge touches an own building, or an own road or route at an end vertex not
    holding an opponent's building (a road cannot continue *through* an opponent)."""
    board = state.board.board
    for x in board.edge_vertices[edge]:
        b = state.buildings.get(x)
        if b is not None:
            if b.seat == seat:
                return True
            continue
        if any(e != edge and _own_line(state, seat, e) for e in board.vertex_edges[x]):
            return True
    return False


def settlement_error(state: GameState, seat: int, vertex: int, mode: Mode) -> RuleError | None:
    k = BuildKind.SETTLEMENT
    if not _land_vertex(state, vertex):
        return _err("build.not_land", k, vertex)
    if vertex in state.buildings:
        return _err("build.occupied", k, vertex)
    board = state.board.board
    if any(n in state.buildings for n in board.vertex_neighbors[vertex]):
        return _err("build.distance_rule", k, vertex)
    if mode == SETUP and not _on_start_island(state, seat, vertex):
        return _err("build.not_start_island", k, vertex)
    if mode == NETWORK and not any(_own_line(state, seat, e) for e in board.vertex_edges[vertex]) \
            and not founds_coast(state, seat, vertex):
        return _err("build.not_connected", k, vertex)
    return None


def founds_coast(state: GameState, seat: int, vertex: int) -> bool:
    """``navigation.settler_founds_coast``: an own settler at rest on a coast corner of an
    island other than the one the player starts on may build a settlement there without a road (Emerson,
    Dec 14, 2026: optional; settlers carried by boat). The settler must stay until it is done."""
    if not (state.settings.navigation.enabled and state.settings.navigation.settler_founds_coast):
        return False
    b = state.board.board
    if vertex not in b.coastal_vertices:
        return False
    home = land_islands(b)[home_island(state, seat) or 0]
    if any(h in home for h in b.vertex_hexes[vertex]):
        return False
    return any(s.seat == seat and s.vertex == vertex and s.boat is None and s.step is None and not s.path
               for s in state.settlers.values())


def road_error(state: GameState, seat: int, edge: int, mode: Mode, recheck: bool = False) -> RuleError | None:
    """``recheck`` (at completion): a setup road only needs to touch any own building,
    since the player's newest setup settlement may have changed meanwhile."""
    k = BuildKind.ROAD
    if not _land_edge(state, edge):
        return _err("build.not_land", k, edge)
    if _taken(state, edge):
        return _err("build.occupied", k, edge)
    ends = state.board.board.edge_vertices[edge]
    if mode == SETUP:
        last = state.player(seat).last_setup_settlement
        if state.settings.setup.road_touches_new_settlement and not recheck:
            ok = last is not None and last in ends and _own_building_at(state, seat, last)
        else:
            ok = any(_own_building_at(state, seat, x) for x in ends)
        return None if ok else _err("build.road_needs_settlement", k, edge)
    if not road_connected(state, seat, edge):
        return _err("build.not_connected", k, edge)
    return None


def route_error(state: GameState, seat: int, edge: int) -> RuleError | None:
    k = BuildKind.ROUTE
    if not _sea_edge(state, edge):
        return _err("build.not_sea", k, edge)
    if _taken(state, edge):
        return _err("build.occupied", k, edge)
    if not road_connected(state, seat, edge):
        return _err("build.not_connected", k, edge)
    return None


def boat_error(state: GameState, seat: int, vertex: int) -> RuleError | None:
    k = BuildKind.BOAT
    b = state.board.board
    if not boats.sea_corner(b, vertex):
        return _err("build.not_sea", k, vertex)
    if not any(state.routes.get(e) == seat for e in b.vertex_edges[vertex]):
        return _err("build.boat_needs_route", k, vertex)
    if vertex in boats.taken_corners(state):
        return _err("build.occupied", k, vertex)
    return None


def boat_corners(state: GameState, seat: int) -> list[int]:
    """Sea corners at an end of one of ``seat``'s sea routes, ascending."""
    b = state.board.board
    return sorted({v for e, s in state.routes.items() if s == seat for v in b.edge_vertices[e]
                   if boats.sea_corner(b, v)})


def city_error(state: GameState, seat: int, vertex: int) -> RuleError | None:
    k = BuildKind.CITY
    if not _land_vertex(state, vertex):
        return _err("build.not_land", k, vertex)
    b = state.buildings.get(vertex)
    if b is None or b.seat != seat or b.kind is not BuildKind.SETTLEMENT:
        return _err("build.not_own_settlement", k, vertex)
    return None


def megacity_error(state: GameState, seat: int, vertex: int) -> RuleError | None:
    k = BuildKind.MEGACITY
    if not _land_vertex(state, vertex):
        return _err("build.not_land", k, vertex)
    b = state.buildings.get(vertex)
    if b is None or b.seat != seat or b.kind is not BuildKind.CITY:
        return _err("build.not_own_city", k, vertex)
    return None


def placement_error(state: GameState, seat: int, kind: BuildKind, target: int, mode: Mode,
                    recheck: bool = False) -> RuleError | None:
    """Board-position rules only (no mode, piece, cost, duplicate or builder checks)."""
    if kind is BuildKind.SETTLEMENT:
        return settlement_error(state, seat, target, mode)
    if kind is BuildKind.ROAD:
        return road_error(state, seat, target, mode, recheck)
    if kind is BuildKind.ROUTE:
        return route_error(state, seat, target)
    if kind is BuildKind.BOAT:
        return boat_error(state, seat, target)
    if kind is BuildKind.MEGACITY:
        return megacity_error(state, seat, target)
    return city_error(state, seat, target)


# ------------------------------------------------------------- full checks
def _resource_error(state: GameState, seat: int, kind: BuildKind, target: int | None) -> RuleError | None:
    p = state.player(seat)
    if p.pieces_left.get(kind, 0) <= 0:
        return _err("build.no_piece", kind, target)
    missing = missing_resources(p.hand, build_cost(state, seat, kind))
    if missing:
        return _err("build.cannot_afford", kind, target, missing=missing)
    return None


def _own_duplicate(state: GameState, seat: int, kind: BuildKind, target: int) -> bool:
    return any(c.seat == seat and c.kind is kind and c.target == target for c in state.constructions.values())


def build_error(state: GameState, seat: int, kind: BuildKind, target: int) -> RuleError | None:
    """Every rule for starting a build except the builder settler. Check order:
    mode, placement, duplicate, piece, cost."""
    mode, err = mode_error(state, seat, kind)
    if err is not None:
        return _err(err.code, kind, target, **{k: v for k, v in err.params.items() if k not in ("kind", "target")})
    assert mode is not None
    err = placement_error(state, seat, kind, target, mode)
    if err is not None:
        return err
    if _own_duplicate(state, seat, kind, target):
        return _err("build.already_building", kind, target)
    return _resource_error(state, seat, kind, target)


def check_build(state: GameState, seat: int, kind: BuildKind, target: int) -> Mode:
    """Raise the first :func:`build_error`; return the build mode when legal."""
    err = build_error(state, seat, kind, target)
    if err is not None:
        raise err
    return build_mode(state, seat, kind)


def legal_targets(state: GameState, seat: int, kind: BuildKind) -> list[int]:
    """Sorted ids where ``seat`` may start a ``kind`` build now (ignoring the
    builder settler). Same result as filtering every id with :func:`build_error`."""
    if state.phase == "finished":
        return []
    mode, err = mode_error(state, seat, kind)
    if err is not None or _resource_error(state, seat, kind, None) is not None:
        return []
    assert mode is not None
    board = state.board.board
    if kind is BuildKind.ROAD:
        candidates: list[int] = list(board.land_edges)
    elif kind is BuildKind.ROUTE:
        candidates = sea_edges(state)
    elif kind is BuildKind.BOAT:
        candidates = boat_corners(state, seat)
    elif kind is BuildKind.SETTLEMENT:
        candidates = list(board.land_vertices)
    else:
        candidates = sorted(v for v, b in state.buildings.items() if b.seat == seat)
    return [t for t in candidates
            if placement_error(state, seat, kind, t, mode) is None and not _own_duplicate(state, seat, kind, t)]


def buildable(state: GameState, seat: int) -> dict[str, Any]:
    """``{"roads", "settlements", "cities", "megacities"}`` (and ``"routes"``, ``"boats"`` plus the
    ``"free_routes"`` count with ``navigation.enabled``): what ``seat`` can legally start
    and afford now. During setup the builder position is ignored (the client guides the
    settler)."""
    navigation = state.settings.navigation.enabled
    out: dict[str, Any] = {key: legal_targets(state, seat, kind) for kind, key in _KEYS.items()
                           if navigation or kind not in _NAVAL}
    if navigation:
        out["free_routes"] = free_routes(state, seat)
    return out


def buildable_view(state: GameState, seat: int) -> dict[str, Any]:
    """Provider for ``views.project_state``: the set last sent to ``seat`` (kept
    current by :func:`update_buildable` after every step), computed if absent."""
    cached = state.buildable_cache.get(seat)
    if cached is not None:
        return {k: list(v) if isinstance(v, list) else v for k, v in cached.items()}
    return buildable(state, seat)


register_buildable_provider(buildable_view)


@after_step(order=BUILDABLE_ORDER)
def update_buildable(state: GameState, now_ms: int) -> list[Event]:
    """Emit a private ``Buildable`` per seat whose set changed since the last one sent."""
    events: list[Event] = []
    for p in state.players:
        cur = buildable(state, p.seat)
        if state.buildable_cache.get(p.seat) != cur:
            state.buildable_cache[p.seat] = cur
            events.append(Buildable(at=now_ms, seat=p.seat, **cur))
    return events
