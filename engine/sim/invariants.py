"""State invariants checked after every simulation step (WP8).

:func:`violations` returns a list of short codes with details (empty when the
state is consistent); :func:`check` raises :class:`InvariantError` instead.
Conservation needs the per-resource total of the game, taken once with
:func:`resource_totals` right after ``new_game``.
"""
from __future__ import annotations

from engine.rules import age_state, devcards, dominion, largest_population, longest_road, sea_route, trade_board
from engine.settings.enums import BuildKind, Resource
from engine.state import GameState

__all__ = ["InvariantError", "resource_totals", "violations", "check"]


class InvariantError(AssertionError):
    """The state broke an invariant (an engine bug)."""


def resource_totals(state: GameState) -> dict[Resource, int]:
    """bank + hands + escrow, per resource."""
    tot = {r: state.bank[r] for r in Resource}
    for p in state.players:
        for r in Resource:
            tot[r] += p.hand[r]
    for c in state.constructions.values():
        for r in Resource:
            tot[r] += c.paid.get(r, 0)
    for research in state.ext.get("ages", {}).get("advancing", {}).values():   # age research escrow
        for key, n in research["paid"].items():
            tot[Resource(key)] += n
    return tot


def _conservation(state: GameState, totals: dict[Resource, int]) -> list[str]:
    out: list[str] = []
    now = resource_totals(state)
    for r in Resource:
        if now[r] != totals[r]:
            out.append(f"conservation.{r.value}: {now[r]} != {totals[r]}")
        if state.bank[r] < 0:
            out.append(f"bank.negative.{r.value}")
        for p in state.players:
            if p.hand[r] < 0:
                out.append(f"hand.negative.{p.seat}.{r.value}")
    return out


def _pieces(state: GameState) -> list[str]:
    out: list[str] = []
    cfg = state.settings.pieces
    limits = {BuildKind.ROAD: cfg.roads, BuildKind.SETTLEMENT: cfg.settlements, BuildKind.CITY: cfg.cities,
              BuildKind.MEGACITY: cfg.megacities,
              BuildKind.ROUTE: cfg.routes if state.settings.navigation.enabled else 0,
              BuildKind.BOAT: cfg.boats if state.settings.navigation.enabled else 0}
    for p in state.players:
        used = {k: 0 for k in BuildKind}
        used[BuildKind.ROAD] = sum(1 for s in state.roads.values() if s == p.seat)
        used[BuildKind.ROUTE] = sum(1 for s in state.routes.values() if s == p.seat)
        used[BuildKind.BOAT] = sum(1 for b in state.boats.values() if b.seat == p.seat)
        for b in state.buildings.values():
            if b.seat == p.seat:
                used[b.kind] += 1
        for c in state.constructions.values():
            if c.seat == p.seat:
                used[c.kind] += 1
        for k in BuildKind:
            left = p.pieces_left.get(k, 0)
            if left < 0 or left + used[k] != limits[k]:
                out.append(f"pieces.{p.seat}.{k.value}: left {left} + used {used[k]} != {limits[k]}")
    return out


def _board(state: GameState) -> list[str]:
    out: list[str] = []
    board = state.board.board
    for v in state.buildings:
        for n in board.vertex_neighbors[v]:
            if n in state.buildings:
                out.append(f"distance_rule: {v}-{n}")
    for e in state.roads.keys() & state.routes.keys():
        out.append(f"road_and_route: {e}")
    # every road or route belongs to a component of own roads and routes that touches an own building
    # (not with war: a cut road or a lost building can leave the rest of a road on its own)
    for seat in range(len(state.players) if state.settings.conflict.mode.value == "peace" else 0):
        own = {e for e, s in [*state.roads.items(), *state.routes.items()] if s == seat}
        anchored: set[int] = set()
        frontier = [v for v, b in state.buildings.items() if b.seat == seat]
        seen_v = set(frontier)
        while frontier:
            v = frontier.pop()
            for e in board.vertex_edges[v]:
                if e in own and e not in anchored:
                    anchored.add(e)
                    for w in board.edge_vertices[e]:
                        if w not in seen_v:
                            seen_v.add(w)
                            frontier.append(w)
        for e in sorted(own - anchored):
            out.append(f"road.unconnected.{seat}: {e}")
    if state.phase != "finished":
        # The award follows the roads on the board (it freezes when the game ends).
        lengths = {p.seat: longest_road.road_length(state, p.seat) for p in state.players}
        if any(lengths.values()) and lengths != longest_road.lengths(state):
            out.append(f"longest_road.lengths: cached {longest_road.lengths(state)} != {lengths}")
        sea = {p.seat: sea_route.sea_route_length(state, p.seat) for p in state.players}
        if sea_route.EXT_KEY in state.ext and sea != sea_route.lengths(state):
            out.append(f"longest_sea_route.lengths: cached {sea_route.lengths(state)} != {sea}")
    return out


def _dev_cards(state: GameState) -> list[str]:
    """Every card is in a deck, in a hand or played (one full deck per refill more).
    Advanced tiers: each tier's deck plus its drawn cards is whole, and the first tier's
    deck, hands and plays add up once the advanced draws are taken out."""
    view = state.ext.get(devcards.EXT_KEY, {})
    out: list[str] = []
    count = {k: n for k, n in devcards.deck_left(state).items()}
    for cards in view.get("hands", {}).values():
        for c in cards:
            count[c["kind"]] = count.get(c["kind"], 0) + 1
    for played in view.get("played", {}).values():
        for k, n in played.items():
            count[k] = count.get(k, 0) + n
    for tier in (2, 3):
        drawn = view.get("drawn", {}).get(str(tier), {})
        for k, n in drawn.items():
            count[k] = count.get(k, 0) - n
        left = devcards.deck_left(state, tier)
        decks = 1 + int(view.get("tier_refills", {}).get(str(tier), 0))
        whole = {k: left.get(k, 0) + drawn.get(k, 0) for k in {*left, *drawn}}
        want_t = {k.value: n * decks for k, n in devcards.tier_deck(state, tier).items()}
        if str(tier) in view.get("decks", {}) and {k: n for k, n in whole.items() if n} != {k: n for k, n in want_t.items() if n}:
            out.append(f"dev_cards.tier{tier}: {whole} != {want_t}")
    decks = 1 + int(view.get("refills", 0))
    want = {k.value: n * decks for k, n in devcards.tier_deck(state, 1).items()}
    if {k: n for k, n in count.items() if n} != {k: n for k, n in want.items() if n}:
        out.append(f"dev_cards.total: {count} != {want}")
    return out


def _trade_board(state: GameState) -> list[str]:
    """Open offers belong to players still in, are not over the cap, and expire on a timer."""
    out: list[str] = []
    cap = state.settings.trading.max_open_offers
    raw = state.ext.get(trade_board.EXT_KEY, {}).get("offers", {})
    for oid, o in raw.items():
        if state.player(o["seat"]).resigned:
            out.append(f"trade_board.resigned: offer {oid} of seat {o['seat']}")
        timer = state.timers.get(o.get("timer"))
        if (o.get("expires_at") is None) != (timer is None):
            out.append(f"trade_board.timer: offer {oid}")
    for p in state.players:
        if trade_board.open_count(state, p.seat) > cap:
            out.append(f"trade_board.cap: seat {p.seat}")
    return out


def _points(state: GameState) -> list[str]:
    out: list[str] = []
    bp = state.settings.victory.building_points
    for p in state.players:
        per = {BuildKind.SETTLEMENT: bp.settlement, BuildKind.CITY: bp.city, BuildKind.MEGACITY: bp.megacity}
        pts = sum(per[b.kind] for b in state.buildings.values() if b.seat == p.seat)
        if longest_road.holder(state) == p.seat:
            pts += state.settings.victory.longest_road.points
        if sea_route.holder(state) == p.seat:
            pts += state.settings.victory.longest_sea_route.points
        if devcards.army_holder(state) == p.seat:
            pts += state.settings.victory.largest_army.points
        pts += devcards.vp_points(state, p.seat)
        pts += sum(s.bonus.points for s in age_state.reached_steps(state, p.seat))
        if largest_population.holder(state) == p.seat:
            pts += state.settings.settlers.largest_population.points
        pts += state.settings.board.islands.dominion_points * sum(
            1 for s in dominion.holders(state).values() if s == p.seat)
        if pts != p.points:
            out.append(f"points.{p.seat}: cached {p.points} != {pts}")
    if state.phase == "finished":
        if state.winner is None and any(p.points >= state.settings.victory.target for p in state.players):
            out.append("finished.no_winner")
    elif any(p.points >= state.settings.victory.target for p in state.players):
        out.append("target_reached.not_finished")
    return out


def _timers(state: GameState) -> list[str]:
    out: list[str] = []
    pending = state.timers.pending()
    if pending and state.timers.next_due() != pending[0].due_ms:
        out.append("scheduler.heap_order")
    if state.phase != "finished":
        due = state.timers.next_due()
        if due is not None and due < state.now_ms:
            out.append(f"scheduler.overdue: {due} < {state.now_ms}")
    for s in state.settlers.values():
        if s.step is not None and state.timers.get(s.timer_id) is None and state.phase != "finished":
            out.append(f"settler.no_timer: {s.id}")
        if s.id not in state.player(s.seat).settler_ids:
            out.append(f"settler.not_listed: {s.id}")
    for p in state.players:
        for sid in p.settler_ids:
            if sid not in state.settlers:
                out.append(f"settler.missing: {sid}")
    stops: dict[int, int] = {}
    for b in state.boats.values():
        if b.step is not None and state.timers.get(b.timer_id) is None and state.phase != "finished":
            out.append(f"boat.no_timer: {b.id}")
        stop = b.path[-1] if b.path else (b.step.to_v if b.step is not None else b.vertex)
        if stop in stops:
            out.append(f"boat.two_on_corner: {stops[stop]} {b.id} at {stop}")
        stops[stop] = b.id
    for s in state.settlers.values():
        if s.boat is None:
            continue
        boat = state.boats.get(s.boat)
        if boat is None or boat.seat != s.seat or boat.vertex != s.vertex:
            out.append(f"settler.aboard: {s.id}")
    for c in state.constructions.values():
        if state.phase != "finished" and state.timers.get(c.timer_id) is None:
            out.append(f"construction.no_timer: {c.id}")
    return out


def violations(state: GameState, totals: dict[Resource, int]) -> list[str]:
    return [*_conservation(state, totals), *_pieces(state), *_board(state), *_points(state),
            *_dev_cards(state), *_trade_board(state), *_timers(state)]


def check(state: GameState, totals: dict[Resource, int]) -> None:
    v = violations(state, totals)
    if v:
        raise InvariantError("; ".join(v))
