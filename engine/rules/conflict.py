"""War: soldiers, combat, cutting roads and sea routes, plunder, sieges (docs/WAR_PLAN.md,
WP48 and WP49).

Played with ``conflict.mode`` = ``raid`` or ``war`` (``war`` adds sieges), only with settlers
that stay after setup. Soldiers are settlers with another trade (``Settler.soldier``): they
walk, sail, guard and shelter like settlers and count for the Largest Population, but never
build or gather. They count for the Largest Army with the knights played.

* ``train_soldier`` {settler, soldier}: a settler standing (or sheltered) in an own city or
  megacity becomes a soldier: it pays ``economy.costs.soldier`` and is ready after
  ``conflict.train_ms`` (``soldier_training``, then ``soldier_ready``). A soldier there
  becomes a settler again the same way, free. Walking off first cancels it (the price is
  given back). With ages on, it needs ``conflict.attack_age`` (the Golden Age). At most
  ``conflict.army_max`` soldiers per player.
* ``soldier_target`` {soldiers, kind, target}: the soldiers walk to a road or sea route
  (to one of its land ends) or beside a building to plunder or besiege (a corner next to
  it), and strike it there. ``none`` calls them off; a ``move_settler`` order does too.
  The defender is warned (``attack_warning``, with the time the first soldier arrives).
* ``build_wall`` {vertex} (War, from ``conflict.attack_age``): a Wall around an own
  building, for ``economy.costs.wall``: ``conflict.wall_life`` more life, and every blow
  on it does ``conflict.wall_armour`` less. The Wall falls when the building loses a level.
* Combat, every ``conflict.tick_ms`` while there are soldiers (timer ``conflict_tick``):
  each soldier on land (not aboard, not sheltered) strikes once, ``soldier_attack``:

  1. the nearest enemy settler or soldier within ``conflict.reach`` edges (soldiers
     first, then the weakest, then the lowest id). Two soldiers always fight each other;
     a settler is struck only when its player may be attacked (:func:`attackable`);
     soldiers sheltered in a building (``shelter_defence``) strike from there, together,
     and every megacity shoots arrows (``arrow_damage`` within ``arrow_reach``) at the
     nearest enemy soldier;
  2. with nobody to fight and standing still at its target: the road or sea route loses
     life (``road_life`` / ``route_life``; at 0 it goes back to its owner,
     :mod:`engine.rules.removal`), or the plunder clock runs. After ``plunder_ms`` with
     soldiers beside the building the attacker takes one random card per soldier there,
     at most ``plunder_max`` (``plundered``), and those soldiers' target ends. A siege
     takes the building's life (``settlement_life`` / ``city_life`` / ``megacity_life``,
     plus the Wall); at 0 it loses a level (a settlement is destroyed), comes back at full
     life and has a truce of ``truce_ms``. A siege never destroys one of the owner's last
     ``protected_buildings`` buildings.

  Blows land together. A unit at 0 life falls (``unit_fell``, ``settler_left``). The first
  blow on a piece is announced (``attack_started``). A piece nobody struck during a whole
  roll gets ``repair_per_roll`` life back. Every tick with changes sends ``combat``.
* Attacking (:func:`attackable`): another player still in the game, not spared by the
  robber rules (setup), in ``conflict.min_target_age`` or later and, with
  ``conflict.attack_up_only``, with at least the attacker's points; the attacker needs
  ``conflict.attack_age``. Ages count only with ``ages.enabled``.
* A soldier that stops on a corner of the raider's hex sends it to a random neighbouring
  hex that nobody guards (it stays when there is none): ``robber_moved``.

State, in ``state.ext["conflict"]``: ``hp`` (``"u<id>"`` / ``"road:<e>"`` / ``"route:<e>"`` /
``"bld:<v>"`` -> life, only while damaged), ``walls`` (vertices with a Wall), ``truce``
(vertex -> until), ``struck`` (pieces struck since the last roll), ``rolls``
(rolls seen), ``targets`` (soldier id -> {kind, target}), ``training`` (settler id -> {done,
soldier, paid, timer}), ``plunder`` (vertex -> since), ``tick`` (timer id).

Reject codes: ``conflict.peace``, ``conflict.too_early`` {age}, ``conflict.not_in_city``
{vertex}, ``conflict.busy`` {settler}, ``conflict.training`` {settler}, ``conflict.army_max``
{max}, ``conflict.cannot_afford`` {missing}, ``conflict.already`` {settler},
``conflict.not_soldier`` {settler}, ``conflict.no_target`` {kind, target},
``conflict.not_attackable`` {seat}, ``conflict.unreachable`` {kind, target},
``conflict.no_siege`` (Raid), ``conflict.protected`` {count}, ``conflict.truce`` {until},
``conflict.no_wall`` (Raid), ``conflict.not_your_building`` {vertex}, ``conflict.has_wall``
{vertex}, ``conflict.wall_cannot_afford`` {missing},
``movement.unknown_settler`` {settler}, ``movement.not_your_settler`` {settler}.
"""
from __future__ import annotations

from typing import Any

from engine.board import walkgraph
from engine.commands import BuildWall, SoldierTarget, TrainSoldier
from engine.errors import RuleError
from engine.events import (
    AttackStarted, AttackWarning, Combat, Event, Hand, Plundered, RobberMoved, SettlerLeft, SoldierOrders,
    SoldierReady, SoldierTraining, UnitFell, WallBuilt,
)
from engine.game import (
    SIG_REMOVED, SIG_SETTLER_ARRIVED, SIG_SETTLER_DEPARTING, TIMER_CONFLICT, TIMER_TRAIN, after_step, command_handler, connect,
    timer_handler,
)
from engine.rules import age_state, construction, devcards, movement, removal, robber
from engine.rules.placement import missing_resources
from engine.scheduler import Timer
from engine.settings.enums import BuildKind, ConflictMode, Resource
from engine.state import GameState, Settler
from engine.views import register_state_extension

__all__ = [
    "EXT_KEY", "active", "at_war", "attackable", "can_attack", "soldiers_of", "life", "train_soldier",
    "soldier_target", "build_wall", "has_wall", "in_truce", "protected", "tick", "state_view",
]

EXT_KEY = "conflict"
TICK_ORDER = 830          # after the guard (820), before victory (900)
PIECE_KINDS = ("road", "route")
BUILDING_KINDS = ("plunder", "siege")


# --------------------------------------------------------------------- state
def active(state: GameState) -> bool:
    return state.settings.conflict.mode is not ConflictMode.PEACE


def at_war(state: GameState) -> bool:
    """Sieges and Walls are on (``conflict.mode`` war)."""
    return state.settings.conflict.mode is ConflictMode.WAR


def _ext(state: GameState) -> dict[str, Any]:
    ext = state.ext.setdefault(EXT_KEY, {})
    for key in ("hp", "targets", "training", "plunder", "truce"):
        ext.setdefault(key, {})
    ext.setdefault("struck", [])
    ext.setdefault("walls", [])
    ext.setdefault("rolls", len(state.dice_history))
    ext.setdefault("tick", None)
    return ext


def soldiers_of(state: GameState, seat: int) -> list[Settler]:
    return [s for _, s in sorted(state.settlers.items()) if s.seat == seat and s.soldier]


def has_wall(state: GameState, vertex: int) -> bool:
    return vertex in state.ext.get(EXT_KEY, {}).get("walls", [])


def _full(state: GameState, key: str) -> int:
    cfg = state.settings.conflict
    if key.startswith("bld:"):
        v = int(key[4:])
        b = state.buildings.get(v)
        base = {BuildKind.SETTLEMENT: cfg.settlement_life, BuildKind.CITY: cfg.city_life,
                BuildKind.MEGACITY: cfg.megacity_life}.get(b.kind, 0) if b is not None else 0
        return base + (cfg.wall_life if has_wall(state, v) else 0)
    if key.startswith("u"):
        s = state.settlers.get(int(key[1:]))
        return cfg.soldier_life if s is not None and s.soldier else cfg.settler_life
    return cfg.road_life if key.startswith("road:") else cfg.route_life


def life(state: GameState, key: str) -> int:
    """Life now of ``"u<settler>"``, ``"road:<edge>"``, ``"route:<edge>"`` or ``"bld:<vertex>"``."""
    return int(state.ext.get(EXT_KEY, {}).get("hp", {}).get(key, _full(state, key)))


def _age_ok(state: GameState, seat: int, age: int) -> bool:
    return not state.settings.ages.enabled or age_state.has_age(state, seat, age)


def can_attack(state: GameState, seat: int) -> bool:
    """Whether ``seat`` may make soldiers and attack now."""
    p = state.player(seat)
    return active(state) and not p.resigned and _age_ok(state, seat, state.settings.conflict.attack_age)


def attackable(state: GameState, attacker: int, defender: int) -> bool:
    """Whether ``attacker`` may strike ``defender``'s settlers and pieces now."""
    if attacker == defender or not can_attack(state, attacker):
        return False
    d = state.player(defender)
    if d.resigned or robber.is_spared(state, defender):
        return False
    if not _age_ok(state, defender, state.settings.conflict.min_target_age):
        return False
    return not state.settings.conflict.attack_up_only or d.points >= state.player(attacker).points


def _hostile(state: GameState, a: int, b: int) -> bool:
    """Soldiers of ``a`` and ``b`` fight when either may attack the other."""
    return attackable(state, a, b) or attackable(state, b, a)


def protected(state: GameState, vertex: int) -> bool:
    """Whether a siege may not take the building on ``vertex`` down a level now: it would
    destroy one of its owner's last ``conflict.protected_buildings`` buildings."""
    b = state.buildings.get(vertex)
    if b is None:
        return True
    p = state.player(b.seat)
    lower = removal.SMALLER[b.kind]
    while lower is not None and p.pieces_left.get(lower, 0) <= 0:
        lower = removal.SMALLER[lower]
    if lower is not None:
        return False
    owned = sum(1 for o in state.buildings.values() if o.seat == b.seat)
    return owned <= state.settings.conflict.protected_buildings


def in_truce(state: GameState, vertex: int, now_ms: int) -> int | None:
    """When the truce on ``vertex`` ends (None: no truce now)."""
    until = state.ext.get(EXT_KEY, {}).get("truce", {}).get(str(vertex))
    return until if until is not None and until > now_ms else None


# ------------------------------------------------------------------ training
def _own(state: GameState, seat: int, sid: int) -> Settler:
    s = state.settlers.get(sid)
    if s is None:
        raise RuleError("movement.unknown_settler", {"settler": sid})
    if s.seat != seat:
        raise RuleError("movement.not_your_settler", {"settler": sid})
    return s


def _check_training(state: GameState, seat: int, s: Settler, to_soldier: bool) -> dict[Resource, int]:
    """Raise unless ``s`` may start training now; return what it costs."""
    cfg = state.settings.conflict
    if not active(state):
        raise RuleError("conflict.peace", {})
    if not can_attack(state, seat):
        raise RuleError("conflict.too_early", {"age": cfg.attack_age})
    if str(s.id) in _ext(state)["training"]:
        raise RuleError("conflict.training", {"settler": s.id})
    if s.boat is not None or s.step is not None or s.path or any(
            c.builder == s.id for c in state.constructions.values()):
        raise RuleError("conflict.busy", {"settler": s.id})
    b = state.buildings.get(s.vertex)
    if b is None or b.seat != seat or b.kind not in (BuildKind.CITY, BuildKind.MEGACITY):
        raise RuleError("conflict.not_in_city", {"vertex": s.vertex})
    if not to_soldier:
        if not s.soldier:
            raise RuleError("conflict.not_soldier", {"settler": s.id})
        return {}
    if s.soldier:
        raise RuleError("conflict.already", {"settler": s.id})
    if len(soldiers_of(state, seat)) + _training_count(state, seat) >= cfg.army_max:
        raise RuleError("conflict.army_max", {"max": cfg.army_max})
    cost = {r: n for r, n in state.settings.economy.costs.soldier.items() if n}
    missing = missing_resources(state.player(seat).hand, cost)
    if missing:
        raise RuleError("conflict.cannot_afford", {"missing": missing})
    return cost


def _training_count(state: GameState, seat: int) -> int:
    return sum(1 for sid, t in _ext(state)["training"].items()
               if t["soldier"] and state.settlers.get(int(sid)) is not None and state.settlers[int(sid)].seat == seat)


@command_handler("train_soldier")
def train_soldier(state: GameState, seat: int, cmd: TrainSoldier, now_ms: int) -> list[Event]:
    s = _own(state, seat, cmd.settler)
    cost = _check_training(state, seat, s, cmd.soldier)
    p = state.player(seat)
    for r, n in cost.items():
        p.hand[r] -= n
        state.bank[r] += n
    events: list[Event] = [Hand(at=now_ms, seat=seat, hand=dict(p.hand))] if cost else []
    done = now_ms + state.settings.conflict.train_ms
    events.append(SoldierTraining(at=now_ms, settler=s.id, seat=seat, soldier=cmd.soldier, done_ms=done))
    entry = {"done": done, "soldier": cmd.soldier, "paid": {r.value: n for r, n in cost.items()}, "timer": None}
    _ext(state)["training"][str(s.id)] = entry
    if done <= now_ms:
        return events + _finish_training(state, s, now_ms)
    entry["timer"] = state.timers.schedule(done, TIMER_TRAIN, {"settler": s.id})
    return events


def _finish_training(state: GameState, s: Settler, now_ms: int) -> list[Event]:
    entry = _ext(state)["training"].pop(str(s.id))
    s.soldier = bool(entry["soldier"])
    _ext(state)["hp"].pop(f"u{s.id}", None)
    _ext(state)["targets"].pop(str(s.id), None)
    events: list[Event] = [SoldierReady(at=now_ms, settler=s.id, seat=s.seat, soldier=s.soldier)]
    events += devcards.update_army(state, now_ms)
    return events + _ensure_tick(state, now_ms)


@timer_handler(TIMER_TRAIN)
def training_done(state: GameState, timer: Timer, now_ms: int) -> list[Event]:
    sid = timer.payload.get("settler")
    entry = _ext(state)["training"].get(str(sid))
    s = state.settlers.get(sid)  # type: ignore[arg-type]
    if entry is None or s is None or entry["timer"] != timer.id:
        return []
    return _finish_training(state, s, now_ms)


def _cancel_training(state: GameState, sid: int, now_ms: int) -> list[Event]:
    entry = _ext(state)["training"].pop(str(sid), None)
    s = state.settlers.get(sid)
    if entry is None:
        return []
    state.timers.cancel(entry["timer"])
    if s is None:
        return []
    events: list[Event] = []
    paid = {Resource(r): n for r, n in entry["paid"].items()}
    if paid:
        p = state.player(s.seat)
        for r, n in paid.items():
            back = min(n, state.bank[r])
            state.bank[r] -= back
            p.hand[r] += back
        events.append(Hand(at=now_ms, seat=s.seat, hand=dict(p.hand)))
    events.append(SoldierReady(at=now_ms, settler=sid, seat=s.seat, soldier=s.soldier, cancelled=True))
    return events


@connect(SIG_SETTLER_DEPARTING)
def on_departing(state: GameState, now_ms: int, *, settler: int, **_: Any) -> list[Event]:
    if EXT_KEY not in state.ext:
        return []
    return _cancel_training(state, settler, now_ms)


# ------------------------------------------------------------------- targets
def _target_owner(state: GameState, kind: str, target: int) -> int | None:
    if kind == "road":
        return state.roads.get(target)
    if kind == "route":
        return state.routes.get(target)
    if kind not in BUILDING_KINDS:
        return None
    b = state.buildings.get(target)
    return None if b is None else b.seat


def _spots(state: GameState, seat: int, kind: str, target: int) -> list[int]:
    """Land corners a soldier of ``seat`` strikes ``target`` from."""
    board = state.board.board
    if kind in PIECE_KINDS:
        ends = board.edge_vertices[target]
    else:
        ends = board.vertex_neighbors[target]
    return sorted(v for v in ends if board.land_vertex(v) and movement.can_stop(state, seat, v))


def _go(state: GameState, s: Settler, spots: list[int], now_ms: int) -> tuple[list[Event], int] | None:
    """Walk ``s`` to the nearest of ``spots``: the events and the walking time (None when it
    cannot reach any)."""
    from engine.commands import MoveSettler
    here = movement.settler_at_rest(state, s.id)
    if here in spots or (s.sheltered and s.vertex in spots):
        return [], 0
    start = s.step.to_v if s.step is not None else s.vertex
    best: tuple[int, int] | None = None
    for v in spots:
        path = walkgraph.shortest_path(state, s.seat, start, v)
        if path is None:
            continue
        cost = walkgraph.path_cost(state, s.seat, start, path)
        if best is None or (cost, v) < best:
            best = (cost, v)
    if best is None:
        return None
    return movement.move_settler(state, s.seat, MoveSettler(settler=s.id, to_vertex=best[1]), now_ms), best[0]


@command_handler("soldier_target")
def soldier_target(state: GameState, seat: int, cmd: SoldierTarget, now_ms: int) -> list[Event]:
    if not active(state):
        raise RuleError("conflict.peace", {})
    soldiers = [_own(state, seat, sid) for sid in dict.fromkeys(cmd.soldiers)]
    for s in soldiers:
        if not s.soldier:
            raise RuleError("conflict.not_soldier", {"settler": s.id})
    targets = _ext(state)["targets"]
    if cmd.kind == "none":
        for s in soldiers:
            targets.pop(str(s.id), None)
        return [SoldierOrders(at=now_ms, seat=seat, soldiers=[s.id for s in soldiers], kind="none")]
    target = int(cmd.target)  # type: ignore[arg-type]
    owner = _target_owner(state, cmd.kind, target)
    if owner is None:
        raise RuleError("conflict.no_target", {"kind": cmd.kind, "target": target})
    if not attackable(state, seat, owner):
        raise RuleError("conflict.not_attackable", {"seat": owner})
    if cmd.kind == "siege":
        _check_siege(state, target, now_ms)
    spots = _spots(state, seat, cmd.kind, target)
    walking = [s for s in soldiers if s.boat is None]
    events: list[Event] = []
    first: int | None = None
    for s in walking:
        went = _go(state, s, spots, now_ms)
        if went is None:
            continue
        events += went[0]
        first = went[1] if first is None else min(first, went[1])
        targets[str(s.id)] = {"kind": cmd.kind, "target": target}
    if first is None:
        raise RuleError("conflict.unreachable", {"kind": cmd.kind, "target": target})
    ids = [s.id for s in walking if str(s.id) in targets]
    events.append(SoldierOrders(at=now_ms, seat=seat, soldiers=ids, kind=cmd.kind, target=target))
    events.append(AttackWarning(at=now_ms, by=seat, seat=owner, kind=cmd.kind, target=target,
                                arrive_ms=now_ms + first))
    return events + _ensure_tick(state, now_ms)


def _check_siege(state: GameState, vertex: int, now_ms: int) -> None:
    if not at_war(state):
        raise RuleError("conflict.no_siege", {})
    until = in_truce(state, vertex, now_ms)
    if until is not None:
        raise RuleError("conflict.truce", {"until": until})
    if protected(state, vertex):
        raise RuleError("conflict.protected", {"count": state.settings.conflict.protected_buildings})


# ---------------------------------------------------------------------- wall
@command_handler("build_wall")
def build_wall(state: GameState, seat: int, cmd: BuildWall, now_ms: int) -> list[Event]:
    if not at_war(state):
        raise RuleError("conflict.no_wall", {})
    if not can_attack(state, seat):
        raise RuleError("conflict.too_early", {"age": state.settings.conflict.attack_age})
    b = state.buildings.get(cmd.vertex)
    if b is None or b.seat != seat:
        raise RuleError("conflict.not_your_building", {"vertex": cmd.vertex})
    if has_wall(state, cmd.vertex):
        raise RuleError("conflict.has_wall", {"vertex": cmd.vertex})
    cost = {r: n for r, n in state.settings.economy.costs.wall.items() if n}
    p = state.player(seat)
    missing = missing_resources(p.hand, cost)
    if missing:
        raise RuleError("conflict.wall_cannot_afford", {"missing": missing})
    for r, n in cost.items():
        p.hand[r] -= n
        state.bank[r] += n
    ext = _ext(state)
    key = f"bld:{cmd.vertex}"
    if key in ext["hp"]:
        ext["hp"][key] += state.settings.conflict.wall_life
    ext["walls"].append(cmd.vertex)
    events: list[Event] = [Hand(at=now_ms, seat=seat, hand=dict(p.hand))] if cost else []
    return events + [WallBuilt(at=now_ms, seat=seat, vertex=cmd.vertex)]


@connect(SIG_REMOVED)
def on_removed(state: GameState, now_ms: int, *, seat: int, kind: BuildKind, target: int,
               now_kind: BuildKind | None, **_: Any) -> list[Event]:
    """A building that lost a level loses its Wall and its damage."""
    if EXT_KEY not in state.ext or kind in (BuildKind.ROAD, BuildKind.ROUTE):
        return []
    ext = _ext(state)
    ext["hp"].pop(f"bld:{target}", None)
    ext["plunder"].pop(str(target), None)
    if now_kind is None:
        ext["truce"].pop(str(target), None)
    if target not in ext["walls"]:
        return []
    ext["walls"].remove(target)
    return [WallBuilt(at=now_ms, seat=seat, vertex=target, built=False)]


# ---------------------------------------------------------------------- tick
def _ensure_tick(state: GameState, now_ms: int) -> list[Event]:
    ext = _ext(state)
    if ext["tick"] is not None or state.phase != "running" or not any(s.soldier for s in state.settlers.values()):
        return []
    ext["tick"] = state.timers.schedule(now_ms + state.settings.conflict.tick_ms, TIMER_CONFLICT, {})
    return []


@after_step(order=TICK_ORDER)
def keep_ticking(state: GameState, now_ms: int) -> list[Event]:
    if not active(state) or not any(s.soldier for s in state.settlers.values()):
        return []
    return _ensure_tick(state, now_ms)


def _on_land(s: Settler) -> bool:
    return s.boat is None and not s.sheltered


def _within(state: GameState, start: int, reach: int) -> dict[int, int]:
    """Land vertex -> edges away, up to ``reach`` from ``start``."""
    board = state.board.board
    dist = {start: 0}
    ring = [start]
    for d in range(1, reach + 1):
        nxt = []
        for v in ring:
            for n in board.vertex_neighbors[v]:
                if n not in dist and board.land_vertex(n):
                    dist[n] = d
                    nxt.append(n)
        ring = nxt
    return dist


def _foe(state: GameState, s: Settler, units: list[Settler]) -> Settler | None:
    near = _within(state, s.vertex, state.settings.conflict.reach)
    best: tuple[int, int, int, int] | None = None
    pick: Settler | None = None
    for u in units:
        if u.seat == s.seat or u.vertex not in near:
            continue
        if u.soldier:
            if not _hostile(state, s.seat, u.seat):
                continue
        elif not attackable(state, s.seat, u.seat):
            continue
        key = (near[u.vertex], 0 if u.soldier else 1, life(state, f"u{u.id}"), u.id)
        if best is None or key < best:
            best, pick = key, u
    return pick


def _at_target(state: GameState, s: Settler) -> dict[str, Any] | None:
    """The soldier's target when it stands still at one of its spots (and it is still there)."""
    t = _ext(state)["targets"].get(str(s.id))
    if t is None:
        return None
    owner = _target_owner(state, t["kind"], t["target"])
    if owner is None or not attackable(state, s.seat, owner) or (t["kind"] == "siege" and (
            not at_war(state) or protected(state, t["target"]) or in_truce(state, t["target"], state.now_ms))):
        _ext(state)["targets"].pop(str(s.id), None)
        return None
    here = movement.settler_at_rest(state, s.id)
    return t if here is not None and here in _spots(state, s.seat, t["kind"], t["target"]) else None


@timer_handler(TIMER_CONFLICT)
def tick(state: GameState, timer: Timer, now_ms: int) -> list[Event]:
    ext = _ext(state)
    if ext["tick"] != timer.id:
        return []
    ext["tick"] = None
    if not active(state) or state.phase != "running":
        return []
    events = _repair(state)
    cfg = state.settings.conflict
    units = [s for _, s in sorted(state.settlers.items()) if _on_land(s)]
    unit_hits: dict[int, int] = {}
    last_by: dict[int, int] = {}
    piece_hits: dict[str, tuple[int, int]] = {}       # key -> (damage, attacker)
    plunderers: dict[int, list[Settler]] = {}
    arrows: dict[int, int] = {}
    for v, uid, dmg, seat in _defences(state, units):
        unit_hits[uid] = unit_hits.get(uid, 0) + dmg
        last_by[uid] = seat
        arrows.setdefault(uid, v)
    for s in units:
        if not s.soldier or str(s.id) in ext["training"]:
            continue
        foe = _foe(state, s, units)
        if foe is not None:
            unit_hits[foe.id] = unit_hits.get(foe.id, 0) + cfg.soldier_attack
            last_by[foe.id] = s.seat
            continue
        t = _at_target(state, s)
        if t is None:
            continue
        if t["kind"] == "plunder":
            plunderers.setdefault(t["target"], []).append(s)
            continue
        if t["kind"] == "siege":
            key = f"bld:{t['target']}"
            blow = max(0, cfg.soldier_attack - (cfg.wall_armour if has_wall(state, t["target"]) else 0))
        else:
            key = f"{t['kind']}:{t['target']}"
            blow = cfg.soldier_attack
        dmg, _ = piece_hits.get(key, (0, s.seat))
        piece_hits[key] = (dmg + blow, s.seat)
    combat_units: dict[int, int] = {}
    combat_pieces: dict[str, int] = {}
    fallen: list[int] = []
    for uid, dmg in sorted(unit_hits.items()):
        hp = life(state, f"u{uid}") - dmg
        combat_units[uid] = max(0, hp)
        if hp <= 0:
            fallen.append(uid)
        elif dmg:
            ext["hp"][f"u{uid}"] = hp
    for key, (dmg, by) in sorted(piece_hits.items()):
        kind, target = _split(key)
        owner = _target_owner(state, kind, target)
        if owner is None:
            continue
        if key not in ext["hp"]:
            events.append(AttackStarted(at=now_ms, by=by, seat=owner, kind=kind, target=target))
        hp = life(state, key) - dmg
        if key not in ext["struck"]:
            ext["struck"].append(key)
        combat_pieces[key] = max(0, hp)
        ext["hp"][key] = max(0, hp)
    if combat_units or combat_pieces:
        events.append(Combat(at=now_ms, units=combat_units, pieces=combat_pieces,
                             arrows={u: v for u, v in arrows.items() if u in combat_units}))
    for uid in fallen:
        events += _fall(state, uid, last_by[uid], now_ms)
    for key in sorted(k for k, hp in combat_pieces.items() if hp <= 0):
        kind, target = _split(key)
        ext["hp"].pop(key, None)
        if key in ext["struck"]:
            ext["struck"].remove(key)
        if _target_owner(state, kind, target) is None:
            continue
        if kind == "siege":
            events += _siege_falls(state, target, now_ms)
        else:
            fn = removal.remove_road if kind == "road" else removal.remove_route
            events += fn(state, target, "raid", now_ms)
    events += _plunder(state, plunderers, now_ms)
    if any(s.soldier for s in state.settlers.values()) and state.phase == "running":
        ext["tick"] = state.timers.schedule(now_ms + cfg.tick_ms, TIMER_CONFLICT, {})
    return events


def _split(key: str) -> tuple[str, int]:
    """``"road:<e>"`` -> ("road", e); ``"bld:<v>"`` -> ("siege", v)."""
    kind, target = key.split(":")
    return ("siege" if kind == "bld" else kind), int(target)


def _siege_falls(state: GameState, vertex: int, now_ms: int) -> list[Event]:
    """The besieged building on ``vertex`` loses a level; what is left has a truce."""
    events = removal.downgrade_building(state, vertex, "siege", now_ms)
    ext = _ext(state)
    if vertex in state.buildings and state.settings.conflict.truce_ms:
        ext["truce"][str(vertex)] = now_ms + state.settings.conflict.truce_ms
    for sid, t in list(ext["targets"].items()):
        if t["kind"] == "siege" and t["target"] == vertex:
            del ext["targets"][sid]
    return events


def _defences(state: GameState, units: list[Settler]) -> list[tuple[int, int, int, int]]:
    """Blows from buildings this tick: (vertex, enemy soldier, damage, owner). A megacity
    shoots arrows; soldiers sheltered inside (``shelter_defence``) strike together."""
    cfg = state.settings.conflict
    inside: dict[int, int] = {}
    if cfg.shelter_defence:
        for s in state.settlers.values():
            if s.sheltered and s.soldier and str(s.id) not in _ext(state)["training"]:
                inside[s.vertex] = inside.get(s.vertex, 0) + 1
    out: list[tuple[int, int, int, int]] = []
    for v, b in sorted(state.buildings.items()):
        arrow = cfg.arrow_damage if b.kind is BuildKind.MEGACITY else 0
        guards = inside.get(v, 0) * cfg.soldier_attack
        shots = [(arrow, cfg.arrow_reach), (guards, cfg.reach)]
        for dmg, reach in shots:
            if not dmg:
                continue
            target = _nearest_soldier(state, v, b.seat, reach, units)
            if target is not None:
                out.append((v, target.id, dmg, b.seat))
    return out


def _nearest_soldier(state: GameState, v: int, seat: int, reach: int, units: list[Settler]) -> Settler | None:
    near = _within(state, v, reach)
    best: tuple[int, int, int] | None = None
    pick: Settler | None = None
    for u in units:
        if not u.soldier or u.seat == seat or u.vertex not in near or not _hostile(state, u.seat, seat):
            continue
        key = (near[u.vertex], life(state, f"u{u.id}"), u.id)
        if best is None or key < best:
            best, pick = key, u
    return pick


def _repair(state: GameState) -> list[Event]:
    """Pieces nobody struck during the rolls since the last tick get life back."""
    ext = _ext(state)
    rolls = len(state.dice_history)
    if rolls <= ext["rolls"]:
        return []
    new_rolls = rolls - ext["rolls"]
    ext["rolls"] = rolls
    struck = set(ext["struck"])
    ext["struck"] = []
    healed: dict[str, int] = {}
    per = state.settings.conflict.repair_per_roll
    for key in sorted(k for k in ext["hp"] if not k.startswith("u") and k not in struck):
        hp = min(_full(state, key), ext["hp"][key] + per * new_rolls)
        healed[key] = hp
        if hp >= _full(state, key):
            del ext["hp"][key]
        else:
            ext["hp"][key] = hp
    return [Combat(at=state.now_ms, pieces=healed)] if healed else []


def _fall(state: GameState, sid: int, by: int, now_ms: int) -> list[Event]:
    s = state.settlers.get(sid)
    if s is None:
        return []
    ext = _ext(state)
    events: list[Event] = [UnitFell(at=now_ms, settler=sid, seat=s.seat, by=by, soldier=s.soldier)]
    events += _cancel_training(state, sid, now_ms)
    events += construction.cancel_builder_constructions(state, sid, "builder_left", now_ms)
    state.timers.cancel(s.timer_id)
    del state.settlers[sid]
    p = state.player(s.seat)
    if sid in p.settler_ids:
        p.settler_ids.remove(sid)
    ext["hp"].pop(f"u{sid}", None)
    ext["targets"].pop(str(sid), None)
    events.append(SettlerLeft(at=now_ms, settler=sid, seat=s.seat))
    if s.soldier:
        events += devcards.update_army(state, now_ms)
    return events


def _plunder(state: GameState, present: dict[int, list[Settler]], now_ms: int) -> list[Event]:
    ext = _ext(state)
    cfg = state.settings.conflict
    events: list[Event] = []
    for v in sorted(int(k) for k in ext["plunder"]):
        if v not in present:
            del ext["plunder"][str(v)]
    for v, soldiers in sorted(present.items()):
        b = state.buildings.get(v)
        if b is None:
            continue
        since = ext["plunder"].setdefault(str(v), now_ms)
        if since == now_ms:
            events.append(AttackStarted(at=now_ms, by=soldiers[0].seat, seat=b.seat, kind="plunder", target=v))
        if now_ms - since + cfg.tick_ms <= cfg.plunder_ms:
            continue
        by = soldiers[0].seat
        mine = [s for s in soldiers if s.seat == by]
        lost = robber.steal_random(state, b.seat, min(len(mine), cfg.plunder_max))
        thief = state.player(by)
        for r, n in lost.items():
            thief.hand[r] += n
        del ext["plunder"][str(v)]
        for s in mine:
            ext["targets"].pop(str(s.id), None)
        events.append(Plundered(at=now_ms, seat=b.seat, by=by, vertex=v, lost=lost))
        events.append(Hand(at=now_ms, seat=b.seat, hand=dict(state.player(b.seat).hand)))
        events.append(Hand(at=now_ms, seat=by, hand=dict(thief.hand)))
    return events


# ---------------------------------------------------------- moving, robber
@connect(SIG_SETTLER_ARRIVED)
def on_arrived(state: GameState, now_ms: int, *, settler: int, vertex: int, **_: Any) -> list[Event]:
    """A soldier that stops on a corner of the raider's hex chases it away."""
    s = state.settlers.get(settler)
    if s is None or not s.soldier or s.path or state.robber_hex is None:
        return []
    if state.robber_hex not in state.board.board.vertex_hexes[vertex]:
        return []
    start = state.robber_hex
    options = robber.legal_neighbours(state, start)
    if not options:
        return []
    state.robber_hex = state.rng.choice(options)
    return [RobberMoved(at=now_ms, from_hex=start, to_hex=state.robber_hex)]


# ---------------------------------------------------------------------- view
def state_view(state: GameState, viewer: int | None) -> dict[str, Any]:
    """Public: life of damaged units and pieces, soldiers' targets, training under way, plunders."""
    if not active(state):
        return {}
    ext = state.ext.get(EXT_KEY, {})
    return {"hp": dict(ext.get("hp", {})), "targets": {k: dict(v) for k, v in ext.get("targets", {}).items()},
            "training": {k: {"done": v["done"], "soldier": v["soldier"]} for k, v in ext.get("training", {}).items()},
            "plunder": dict(ext.get("plunder", {})), "walls": list(ext.get("walls", [])),
            "truce": {k: v for k, v in ext.get("truce", {}).items() if v > state.now_ms}}


register_state_extension(EXT_KEY, state_view)
