"""Headless bots for simulations (WP8).

A bot looks at the full state (bots are trusted test players, not clients) and
returns raw intent dicts to try, in order. The runner applies them and ignores
rejects, so bots may be optimistic. Bots never touch ``state.rng``: each has its
own :class:`Rng`, so the game's randomness is the same with or without bots and
a game can be replayed from its command log alone.

* :class:`RandomBot` -- picks uniformly among legal moves.
* :class:`GreedyBot` -- prefers high-yield spots, cities over settlements over
  roads, saves for settlements, trades with the bank for what it lacks, offers
  1:1 swaps on the trade board and takes other players' offers that help it.
  When settlers stay after setup, it buys settlers it can afford (when it has
  nothing to build) and parks each idle one where it gathers most, near its own
  buildings. With ages on, it advances to the next age as soon as it can.
  With navigation on it sails (:mod:`engine.sim.naval`): sea routes to coasts it cannot
  reach by land, fishing boats that go where the fish are, and settlers ferried to other
  islands. With war on it defends, keeps an army and attacks (:mod:`engine.sim.war`).
"""
from __future__ import annotations

from typing import Any

from engine.rng import Rng
from engine.board import coords
from engine import sight
from engine.rules import (age_state, ages, construction, dev_effects, devcards, movement, placement, robber, settlers,
                          seven_mover, trade, trade_board)
from engine.settings.enums import BuildKind, DevCardKind, Resource
from engine.sim.naval import NavalMixin, walk_component
from engine.sim.war import WarMixin
from engine.state import GameState, Settler

__all__ = ["Bot", "RandomBot", "GreedyBot", "BOT_TYPES", "make_bot", "pips", "vertex_score"]

Intent = dict[str, Any]
SETTLEMENT, ROAD, CITY, MEGACITY = BuildKind.SETTLEMENT, BuildKind.ROAD, BuildKind.CITY, BuildKind.MEGACITY


def pips(token: int | None, state: GameState) -> int:
    """Number of dice combinations that roll ``token`` (integer, from the dice settings)."""
    if token is None:
        return 0
    n, sides = state.settings.clock.dice_count, state.settings.clock.dice_sides
    ways = {0: 1}
    for _ in range(n):
        nxt: dict[int, int] = {}
        for s, w in ways.items():
            for f in range(1, sides + 1):
                nxt[s + f] = nxt.get(s + f, 0) + w
        ways = nxt
    return ways.get(token, 0)


def vertex_score(state: GameState, v: int) -> int:
    gb = state.board
    return sum(pips(gb.token[h], state) for h in gb.board.vertex_hexes[v] if gb.hex_resource(h) is not None)


def _destination(s: Settler) -> int:
    if s.path:
        return s.path[-1]
    return s.step.to_v if s.step is not None else s.vertex


def _build(kind: BuildKind, target: int, settler: int | None = None) -> Intent:
    d: Intent = {"a": "build", "kind": kind.value}
    d["edge" if kind in (ROAD, BuildKind.ROUTE) else "vertex"] = target
    if settler is not None:
        d["settler"] = settler
    return d


class Bot:
    """Base bot: setup walking/building is shared; subclasses choose targets."""

    def __init__(self, seat: int, seed: int) -> None:
        self.seat = seat
        self.rng = Rng(seed)
        self.goal: int | None = None

    # --------------------------------------------------------------- choices
    def pick_vertex(self, state: GameState, options: list[int]) -> int:
        return self.rng.choice(options)

    def pick_road(self, state: GameState, options: list[int]) -> int:
        return self.rng.choice(options)

    def network(self, state: GameState) -> list[Intent]:
        raise NotImplementedError

    def _trade_for(self, state: GameState, kind: BuildKind, max_missing: int = 99) -> Intent | None:
        """A bank trade that brings ``kind`` one card closer, paid from surplus."""
        return self._trade_toward(state, placement.cost_of(state, kind), max_missing)

    def _trade_toward(self, state: GameState, cost: dict[Resource, int], max_missing: int = 99) -> Intent | None:
        """A bank trade that brings ``cost`` one card closer, paid from surplus."""
        p = state.player(self.seat)
        missing = [r for r in Resource if cost[r] > p.hand[r]]
        if not missing or sum(cost[r] - p.hand[r] for r in missing) > max_missing:
            return None
        for g in sorted(Resource, key=lambda r: (-(p.hand[r] - cost[r]), r.value)):
            ratio = trade.best_ratio(state, self.seat, g)[0]
            if g not in missing and p.hand[g] - cost[g] >= ratio:
                want = max(missing, key=lambda r: (cost[r] - p.hand[r], -list(Resource).index(r)))
                if state.bank[want] > 0:
                    return {"a": "bank_trade", "give": {g.value: ratio}, "get": {want.value: 1}}
        return None

    def place_robber(self, state: GameState) -> Intent:
        """Where it puts the robber after a 7 it was chosen for: the hex beside the most
        players it could rob (then the most pips), robbing the one holding the most cards."""
        options = seven_mover.legal_hexes(state)
        own = {v for v, b in state.buildings.items() if b.seat == self.seat}

        def score(h: int) -> tuple[int, int, int]:
            mine = any(v in own for v in state.board.board.hex_vertices[h])
            return (-int(mine), len(seven_mover.victims(state, self.seat, h)), pips(state.board.token[h], state))

        h = max(options, key=score) if options else state.robber_hex or 0
        intent: Intent = {"a": "move_robber", "hex": h}
        near = seven_mover.victims(state, self.seat, h) if options else []
        if near:
            intent["victim"] = max(near, key=lambda s: state.player(s).hand_count)
        return intent

    # ----------------------------------------------------------------- setup
    def decide(self, state: GameState) -> list[Intent]:
        if state.phase == "finished":
            return []
        choice = seven_mover.pending(state)
        if choice is not None and choice["seat"] == self.seat:
            return [self.place_robber(state)]
        p = state.player(self.seat)
        if p.setup_done:
            return self.network(state)
        if any(c.seat == self.seat for c in state.constructions.values()):
            return []                        # keep the builder standing still
        if not p.settler_ids:
            return []
        s = state.settlers[p.settler_ids[0]]
        here = movement.settler_at_rest(state, s.id)
        roads_done = state.settings.setup.roads - p.setup_remaining.get(ROAD, 0)
        roads = placement.legal_targets(state, self.seat, ROAD) if (
            roads_done < p.setup_settlements_built or p.setup_remaining.get(SETTLEMENT, 0) == 0) else []
        if roads:
            at = [e for e in roads if here in state.board.board.edge_vertices[e]]
            if at:
                return [_build(ROAD, self.pick_road(state, at), s.id)]
            e = self.pick_road(state, roads)
            ends = [v for v in state.board.board.edge_vertices[e] if movement.can_stop(state, self.seat, v)]
            if not ends:
                return []
            return [{"a": "move_settler", "settler": s.id, "to_vertex": ends[0]}]
        if roads_done < p.setup_settlements_built and not roads:
            t = self._trade_for(state, ROAD)
            return [] if t is None else [t]
        spots = placement.legal_targets(state, self.seat, SETTLEMENT)
        if not spots:
            t = self._trade_for(state, SETTLEMENT)
            return [] if t is None else [t]
        if self.goal not in spots:
            self.goal = self.pick_vertex(state, spots)
        if here == self.goal:
            return [_build(SETTLEMENT, self.goal, s.id)]
        if _destination(s) != self.goal:
            return [{"a": "move_settler", "settler": s.id, "to_vertex": self.goal, "mode": "replace"}]
        return []


class RandomBot(Bot):
    """Uniformly random legal setup spots and network builds; occasional random trades."""

    def network(self, state: GameState) -> list[Intent]:
        options = [(k, t) for k in (ROAD, SETTLEMENT, CITY, MEGACITY) for t in placement.legal_targets(state, self.seat, k)]
        out: list[Intent] = []
        if options:
            k, t = self.rng.choice(options)
            out.append(_build(k, t))
        p = state.player(self.seat)
        give = [r for r in Resource if p.hand[r] >= trade.best_ratio(state, self.seat, r)[0]]
        if give and self.rng.randbelow(4) == 0:
            g = self.rng.choice(give)
            want = self.rng.choice([r for r in Resource if r is not g])
            ratio = trade.best_ratio(state, self.seat, g)[0]
            out.append({"a": "bank_trade", "give": {g.value: ratio}, "get": {want.value: 1}})
        return out


class GreedyBot(WarMixin, NavalMixin, Bot):
    """Best-yield spots; city > settlement > road; trades for the missing resource."""

    #: With ages on, advance as soon as possible (False: ignore the ages, for balance runs).
    uses_ages = True

    def pick_vertex(self, state: GameState, options: list[int]) -> int:
        board = state.board.board
        contested = set()
        for c in state.constructions.values():
            if c.seat != self.seat and c.kind is SETTLEMENT:
                contested |= {c.target, *board.vertex_neighbors[c.target]}
        free = [v for v in options if v not in contested] or options
        best = max(vertex_score(state, v) for v in free)
        return self.rng.choice([v for v in free if vertex_score(state, v) == best])

    def _spot_score(self, state: GameState, v: int) -> int:
        if placement.settlement_error(state, self.seat, v, placement.NETWORK) is None:
            return vertex_score(state, v) * 2
        if v in state.buildings:
            return 0
        board = state.board.board
        if any(n in state.buildings for n in board.vertex_neighbors[v]) or not board.land_vertex(v):
            return 0
        return vertex_score(state, v)

    def pick_road(self, state: GameState, options: list[int]) -> int:
        board = state.board.board

        def score(e: int) -> int:
            return max(self._spot_score(state, v) for v in board.edge_vertices[e])
        best = max(score(e) for e in options)
        return self.rng.choice([e for e in options if score(e) == best])

    # ------------------------------------------------------------ dev cards
    def dev_card_plays(self, state: GameState) -> list[Intent]:
        """Play the first playable card that does something useful now."""
        for c in devcards.hand(state, self.seat):
            if devcards.playable(state, self.seat, c, state.now_ms):
                intent = self._play(state, DevCardKind(c["kind"]))
                if intent is not None:
                    return [intent]
        return []

    def _play(self, state: GameState, kind: DevCardKind) -> Intent | None:
        play: Intent = {"a": "play_dev_card", "card": kind.value}
        if kind in devcards.KNIGHT_KINDS:
            return self._knight(state, play, devcards.knight_reach(state, kind))
        if kind in (DevCardKind.ROAD_BUILDING, DevCardKind.CAUSEWAY):
            return play if placement.legal_targets(state, self.seat, ROAD) else None
        if kind in (DevCardKind.YEAR_OF_PLENTY, DevCardKind.BOUNTIFUL_HARVEST):
            play["resources"] = self._wanted(state, kind)
            return play
        if kind in devcards.EFFECT_ROLLS:
            return self._effect(state, kind, play)
        if kind is DevCardKind.TRIBUTE:
            me = state.player(self.seat)
            ahead = [q for q in state.players if q.seat != self.seat and not q.resigned and q.points > me.points
                     and q.hand_count > 0 and not robber.is_spared(state, q.seat)]
            return play if ahead else None
        if kind is DevCardKind.MONOPOLY:
            totals = {r: sum(q.hand[r] for q in state.players if q.seat != self.seat) for r in Resource}
            best = max(totals, key=lambda r: (totals[r], -list(Resource).index(r)))
            if totals[best] == 0:
                return None
            play["resource"] = best.value
            return play
        return play                                              # victory point

    def _wanted(self, state: GameState, kind: DevCardKind) -> list[str]:
        """Resources to take with a year of plenty or bountiful harvest: what the next builds lack."""
        p = state.player(self.seat)
        cfg = state.settings.dev_cards
        n = cfg.harvest_cards if kind is DevCardKind.BOUNTIFUL_HARVEST else cfg.year_of_plenty_cards
        fish_left = cfg.harvest_max_fish if kind is DevCardKind.BOUNTIFUL_HARVEST else n
        want: list[str] = []
        for k in (CITY, SETTLEMENT, ROAD):
            cost = placement.cost_of(state, k)
            for r in Resource:
                for _ in range(max(0, cost[r] - p.hand[r])):
                    if r is Resource.FISH:
                        if fish_left <= 0:
                            continue
                        fish_left -= 1
                    want.append(r.value)
        return (want + [Resource.GRAIN.value] * n)[:n]

    def _effect(self, state: GameState, kind: DevCardKind, play: Intent) -> Intent | None:
        """Fishing fleet, merchant, great market or architect, when it pays off now."""
        if dev_effects.active(state, self.seat, kind):
            return None
        if kind is DevCardKind.FISHING_FLEET:
            fishing = state.board.fishing
            on_sea = any(b.seat == self.seat and any(h in fishing for h in state.board.board.vertex_hexes[v])
                         for v, b in state.buildings.items())
            return play if on_sea else None
        if kind is DevCardKind.ARCHITECT:
            target = MEGACITY if age_state.has_age(state, self.seat, 3) and placement.legal_targets(
                state, self.seat, MEGACITY) else CITY
            cost = placement.cost_of(state, target)
            n = state.settings.dev_cards.architect_discount
            pool = [r.value for r in sorted(Resource, key=lambda r: -cost[r]) if r is not Resource.FISH
                    for _ in range(cost[r])]
            play["resources"] = (pool + [Resource.ORE.value] * n)[:n]
            return play
        p = state.player(self.seat)                                # merchant / great market
        return play if any(p.hand[r] >= 2 for r in Resource) else None

    def _knight(self, state: GameState, play: Intent, limit: int | None = None) -> Intent | None:
        start = state.robber_hex
        if start is None or not state.settings.robber.enabled:
            return None
        board = state.board.board
        limit = state.settings.robber.knight_max_distance if limit is None else limit
        guarded = settlers.blocked_hexes(state)
        best: tuple[int, int] | None = None
        for h in range(len(board.hexes)):
            if not board.is_land(h) or h in guarded:
                continue
            if h == start or coords.hex_distance(board.hexes[start], board.hexes[h]) > limit:
                continue
            seats = [b.seat for v in board.hex_vertices[h] if (b := state.buildings.get(v)) is not None]
            if self.seat in seats:
                continue
            seats = [s for s in seats if not robber.is_spared(state, s)]
            if not seats:
                continue
            score = len(seats) * 10 + pips(state.board.token[h], state)
            if best is None or score > best[0]:
                best = (score, h)
        if best is None:
            return None
        h = best[1]
        owners = {b.seat for v in board.hex_vertices[h] if (b := state.buildings.get(v)) is not None}
        near = {s for s in owners if not robber.is_spared(state, s)}
        play["hex"] = h
        play["victim"] = max(sorted(near), key=lambda s: state.player(s).hand_count)
        return play

    #: Highest development tier the bot buys (advanced developments, with ages).
    max_dev_tier = 3

    def _buy_card(self, state: GameState) -> Intent | None:
        """The highest tier it may buy and afford, keeping the fish of its next age."""
        p = state.player(self.seat)
        reserve = 0
        if self.uses_ages and age_state.enabled(state) and age_state.age_of(state, self.seat) < age_state.LAST_AGE:
            reserve = age_state.step(state, age_state.age_of(state, self.seat) + 1).cost.get(Resource.FISH, 0)
        top = age_state.age_of(state, self.seat) if devcards.tiers_enabled(state) else 1
        for tier in range(min(top, self.max_dev_tier), 0, -1):
            if devcards.buy_error(state, self.seat, tier) is not None:
                continue
            cost = devcards.tier_cost(state, tier)
            if tier > 1 and p.hand[Resource.FISH] - cost[Resource.FISH] < reserve:
                continue
            return {"a": "buy_dev_card"} if tier == 1 else {"a": "buy_dev_card", "tier": tier}
        return None

    # ----------------------------------------------------------- trade board
    def _goal(self, state: GameState) -> dict[Resource, int]:
        """Cost of what the bot saves for: a city when it has a settlement, else a settlement."""
        p = state.player(self.seat)
        has_settlement = any(b.seat == self.seat and b.kind is SETTLEMENT for b in state.buildings.values())
        kind = CITY if has_settlement and p.pieces_left.get(CITY, 0) > 0 else SETTLEMENT
        return placement.cost_of(state, kind)

    def board_trades(self, state: GameState) -> list[Intent]:
        """Take a helpful offer, or keep one 1:1 offer of a spare card for a missing one."""
        if not state.settings.trading.player_trades:
            return []
        p = state.player(self.seat)
        cost = self._goal(state)
        need = {r for r in Resource if p.hand[r] < cost[r]}
        spare = {r: p.hand[r] - cost[r] for r in Resource if p.hand[r] > cost[r]}
        mine = None
        for oid, o in trade_board.offers(state).items():
            if o["seat"] == self.seat:
                mine = (oid, o)
                continue
            if not trade_board.may_accept(o, self.seat):
                continue
            helps = any(r in need for r in o["give"])
            affordable = all(spare.get(r, 0) >= n for r, n in o["get"].items())
            if helps and affordable and not trade_board.missing(state, o["seat"], o["give"]):
                return [{"a": "accept_offer", "offer": oid}]
        if mine is not None:
            oid, o = mine
            (give, _), = o["give"].items()
            (get, _), = o["get"].items()
            if get not in need or spare.get(give, 0) < 1:
                return [{"a": "cancel_offer", "offer": oid}]
            return []
        if len(need) == 1 and spare:
            want = next(iter(need))
            give = max(sorted(spare, key=lambda r: r.value), key=lambda r: spare[r])
            offer: Intent = {"a": "post_offer", "give": {give.value: 1}, "get": {want.value: 1}}
            to = self._offer_to(state)
            if to:
                offer["to"] = to
            return [offer]
        return []

    #: Keep board offers away from the leader (only where ``trading.private_offers`` is on).
    private_offers = False

    def _offer_to(self, state: GameState) -> list[int] | None:
        """The players a private offer goes to: everyone still playing but the leader (None:
        an open offer, when private offers are off or nobody would be left)."""
        if not (self.private_offers and state.settings.trading.private_offers):
            return None
        others = [p for p in state.players if p.seat != self.seat and not p.resigned]
        if len(others) < 2:
            return None
        top = max(p.points for p in others)
        if top <= state.player(self.seat).points:
            return None
        return [p.seat for p in others if p.points < top] or None

    def network(self, state: GameState) -> list[Intent]:
        plays = self.dev_card_plays(state)
        war, war_used = self.war_moves(state)
        plays = war + plays
        swaps = self.board_trades(state)
        if swaps and swaps[0]["a"] == "accept_offer":
            return plays + swaps
        age = self._age_step(state)
        if age is not None and age["a"] == "advance_age":
            return plays + [age]
        builds = self.network_builds(state)
        if age is not None and (not builds or builds[0]["a"] == "bank_trade"):
            builds = [age]
        if not builds or builds[0]["a"] == "bank_trade":
            buy = self._buy_settler(state) or self._buy_card(state)
            if buy is not None:
                builds = [buy]
        train, trainee = self.army_step(state, war_used)
        war_used |= trainee
        if train is not None and (not builds or builds[0]["a"] in ("bank_trade", "buy_settler", "buy_dev_card")):
            builds = [train]                 # an army before more settlers or cards
        elif train is not None and train["a"] == "move_settler":
            builds.append(train)
        builds, builders = self._assign_builders(state, builds, war_used)
        moves, pinned = self.naval_moves(state)
        return plays + swaps + moves + builds + self.settler_moves(state, builders | pinned | war_used)

    def _age_step(self, state: GameState) -> Intent | None:
        """Advance to the next age when possible, else a bank trade toward its cost."""
        if not self.uses_ages:
            return None
        err = ages.advance_error(state, self.seat)
        if err is None:
            return {"a": "advance_age"}
        if err.code != "age.cannot_afford":
            return None
        nxt = age_state.step(state, age_state.age_of(state, self.seat) + 1)
        return self._trade_toward(state, {r: nxt.cost.get(r, 0) for r in Resource}, 2)

    def _assign_builders(self, state: GameState, intents: list[Intent],
                         avoid: set[int] | frozenset[int] = frozenset()) -> tuple[list[Intent], set[int]]:
        """When every build needs a settler on the site (``settlers.builder_required =
        always``): build with a settler already there, or walk the nearest free one there
        first. Returns the intents and the settlers given a job."""
        if not construction.builder_required(state, False):
            return intents, set()
        busy = {c.builder for c in state.constructions.values() if c.builder is not None}
        free = [sid for sid in sorted(state.player(self.seat).settler_ids)
                if sid not in busy and sid not in avoid and not state.settlers[sid].soldier]   # soldiers never build
        out: list[Intent] = []
        used: set[int] = set()
        for it in intents:
            if it["a"] != "build" or it["kind"] in (BuildKind.ROUTE.value, BuildKind.BOAT.value) or "settler" in it:
                out.append(it)
                continue
            kind = BuildKind(it["kind"])
            spots = construction.builder_spots(state, kind, it["edge"] if kind is ROAD else it["vertex"])
            idle = [sid for sid in free if sid not in used]
            at = [sid for sid in idle if movement.settler_at_rest(state, sid) in spots]
            if at:
                out.append({**it, "settler": at[0]})
                used.add(at[0])
                continue
            on_way = [sid for sid in idle if _destination(state.settlers[sid]) in spots]
            if on_way:
                used.add(on_way[0])
                continue
            spots = tuple(v for v in spots if movement.can_stop(state, self.seat, v)) or spots
            comp = walk_component(state.board.board)
            walkers = [sid for sid in idle if state.settlers[sid].boat is None
                       and comp[state.settlers[sid].vertex] == comp[spots[0]]]
            if walkers:
                sid = min(walkers, key=lambda i: self._walk_guess(state, state.settlers[i].vertex, spots[0]))
                used.add(sid)
                out.append({"a": "move_settler", "settler": sid, "to_vertex": spots[0], "mode": "replace"})
            elif idle and self.sailing(state):
                # the site is on another island: a boat takes a settler over
                sid = min(idle, key=lambda i: self._walk_guess(state, state.settlers[i].vertex, spots[0]))
                used.add(sid)
                self.carry_to(state, sid, spots[0])
        return out, used

    @staticmethod
    def _walk_guess(state: GameState, a: int, b: int) -> int:
        board = state.board.board
        ha, hb = board.vertex_hexes[a][0], board.vertex_hexes[b][0]
        return coords.hex_distance(board.hexes[ha], board.hexes[hb])

    def _sea_build(self, state: GameState, possible: bool) -> Intent | None:
        """With navigation: a free route segment first; a route (or a trade towards one) when
        no settlement spot is in reach by land; a fishing boat when it can pay for one."""
        if not self.sailing(state):
            return None
        if placement.free_routes(state, self.seat) > 0:
            step = self.route_step(state)
            if step is not None and step["a"] == "build":
                return step
        if not possible and not self._land_ahead(state):
            step = self.route_step(state)
            if step is not None:
                return step
        if any(s == self.seat for s in state.routes.values()):
            return self.boat_step(state)
        return None

    def _land_ahead(self, state: GameState) -> bool:
        """A road the bot could build (cost aside) ends at a free settlement spot."""
        board = state.board.board
        if state.player(self.seat).pieces_left.get(ROAD, 0) <= 0:
            return False
        return any(self._spot_score(state, v) > 0 for e in board.land_edges
                   if placement.road_error(state, self.seat, e, placement.NETWORK) is None
                   for v in board.edge_vertices[e])

    # -------------------------------------------------------------- settlers
    def _buy_settler(self, state: GameState) -> Intent | None:
        if state.settings.settlers.gather and settlers.can_buy(state, self.seat):
            return {"a": "buy_settler"}
        return None

    def _gather_score(self, state: GameState, v: int) -> int:
        gb = state.board
        return sum(1 for h in gb.board.vertex_hexes[v]
                   if gb.hex_resource(h) is not None and h != state.robber_hex)

    def settler_moves(self, state: GameState, skip: set[int] | frozenset[int] = frozenset()) -> list[Intent]:
        """Send each idle settler (but those in ``skip``) to the best gathering corner
        near the bot's buildings (one settler per corner)."""
        ss = state.settings.settlers
        if ss.leave_after_setup or not ss.gather:
            return []
        gb = state.board
        own = [v for v, b in state.buildings.items() if b.seat == self.seat]
        if not own:
            return []
        near = sight.hexes_around(gb, {h for v in own for h in gb.board.vertex_hexes[v]}, 1)
        land = set(gb.board.land_vertices)
        spots = sorted(v for v in sight.seen_vertices(gb, near) if v in land and movement.can_stop(state, self.seat, v))
        mine = sorted(sid for sid in state.player(self.seat).settler_ids if not state.settlers[sid].soldier)
        taken = {_destination(state.settlers[sid]) for sid in mine}
        comp = walk_component(gb.board)
        out: list[Intent] = []
        for sid in mine:
            here = settlers.settler_at_work(state, sid)
            if here is None or sid in skip:
                continue
            # only where it can walk (another island needs a boat)
            free = [v for v in spots if (v not in taken or v == here) and comp[v] == comp[here]]
            if not free:
                continue
            best = max(free, key=lambda v: (self._gather_score(state, v), v == here, -v))
            if self._gather_score(state, best) > self._gather_score(state, here):
                taken.discard(here)
                taken.add(best)
                out.append({"a": "move_settler", "settler": sid, "to_vertex": best})
        return out

    def network_builds(self, state: GameState) -> list[Intent]:
        megas = placement.legal_targets(state, self.seat, MEGACITY)
        if megas:
            return [_build(MEGACITY, self.pick_vertex(state, megas))]
        cities = placement.legal_targets(state, self.seat, CITY)
        if cities:
            return [_build(CITY, self.pick_vertex(state, cities))]
        spots = placement.legal_targets(state, self.seat, SETTLEMENT)
        if self.found is not None:
            spots = [v for v in spots if v != self.found[1]] or spots
        if spots:
            return [_build(SETTLEMENT, self.pick_vertex(state, spots))]
        p = state.player(self.seat)
        board = state.board.board
        possible = p.pieces_left.get(SETTLEMENT, 0) > 0 and any(
            placement.settlement_error(state, self.seat, v, placement.NETWORK) is None for v in board.land_vertices)
        sea = self._sea_build(state, possible)
        if sea is not None:
            return [sea]
        has_settlement = any(b.seat == self.seat and b.kind is SETTLEMENT for b in state.buildings.values())
        primary = SETTLEMENT if possible else ROAD
        roads = placement.legal_targets(state, self.seat, ROAD)
        building_road = any(c.seat == self.seat and c.kind is ROAD for c in state.constructions.values())
        if roads and not building_road and (primary is ROAD or p.hand_count > state.settings.robber.card_limit):
            return [_build(ROAD, self.pick_road(state, roads))]
        if has_settlement and p.pieces_left.get(CITY, 0) > 0:
            t = self._trade_for(state, CITY, max_missing=2)
            if t is not None:
                return [t]
        if primary is ROAD and not (p.pieces_left.get(ROAD, 0) > 0 and any(
                placement.road_error(state, self.seat, e, placement.NETWORK) is None for e in board.land_edges)):
            # no room to grow: upgrade instead
            has_city = any(b.seat == self.seat and b.kind is CITY for b in state.buildings.values())
            if has_settlement and p.pieces_left.get(CITY, 0) > 0:
                primary = CITY
            elif has_city and p.pieces_left.get(MEGACITY, 0) > 0:
                primary = MEGACITY
            else:
                return []
        t = self._trade_for(state, primary)
        return [] if t is None else [t]


BOT_TYPES: dict[str, type[Bot]] = {"random": RandomBot, "greedy": GreedyBot}


def make_bot(kind: str, seat: int, seed: int) -> Bot:
    return BOT_TYPES[kind](seat, seed)
