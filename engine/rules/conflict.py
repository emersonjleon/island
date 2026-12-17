"""War: soldiers, combat, cutting roads and sea routes, plunder (docs/WAR_PLAN.md, WP48).

Played with ``conflict.mode`` = ``raid`` (``war`` adds sieges, WP49), only with settlers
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
  (to one of its land ends) or beside a building to plunder (a corner next to it), and
  strike it there. ``none`` calls them off; a ``move_settler`` order does too.
* Combat, every ``conflict.tick_ms`` while there are soldiers (timer ``conflict_tick``):
  each soldier on land (not aboard, not sheltered) strikes once, ``soldier_attack``:

  1. the nearest enemy settler or soldier within ``conflict.reach`` edges (soldiers
     first, then the weakest, then the lowest id). Two soldiers always fight each other;
     a settler is struck only when its player may be attacked (:func:`attackable`);
  2. with nobody to fight and standing still at its target: the road or sea route loses
     life (``road_life`` / ``route_life``; at 0 it goes back to its owner,
     :mod:`engine.rules.removal`), or the plunder clock runs. After ``plunder_ms`` with
     soldiers beside the building the attacker takes one random card per soldier there,
     at most ``plunder_max`` (``plundered``), and those soldiers' target ends.

  Blows land together. A unit at 0 life falls (``unit_fell``, ``settler_left``). The first
  blow on a piece is announced (``attack_started``). A piece nobody struck during a whole
  roll gets ``repair_per_roll`` life back. Every tick with changes sends ``combat``.
* Attacking (:func:`attackable`): another player still in the game, not spared by the
  robber rules (setup), in ``conflict.min_target_age`` or later and, with
  ``conflict.attack_up_only``, with at least the attacker's points; the attacker needs
  ``conflict.attack_age``. Ages count only with ``ages.enabled``.
* A soldier that stops on a corner of the raider's hex sends it to a random neighbouring
  hex that nobody guards (it stays when there is none): ``robber_moved``.

State, in ``state.ext["conflict"]``: ``hp`` (``"u<id>"`` / ``"road:<e>"`` / ``"route:<e>"``
-> life, only while damaged), ``struck`` (pieces struck since the last roll), ``rolls``
(rolls seen), ``targets`` (soldier id -> {kind, target}), ``training`` (settler id -> {done,
soldier, paid, timer}), ``plunder`` (vertex -> since), ``tick`` (timer id).

Reject codes: ``conflict.peace``, ``conflict.too_early`` {age}, ``conflict.not_in_city``
{vertex}, ``conflict.busy`` {settler}, ``conflict.training`` {settler}, ``conflict.army_max``
{max}, ``conflict.cannot_afford`` {missing}, ``conflict.already`` {settler},
``conflict.not_soldier`` {settler}, ``conflict.no_target`` {kind, target},
``conflict.not_attackable`` {seat}, ``conflict.unreachable`` {kind, target},
``movement.unknown_settler`` {settler}, ``movement.not_your_settler`` {settler}.
"""
from __future__ import annotations

from typing import Any

from engine.board import walkgraph
from engine.commands import SoldierTarget, TrainSoldier
from engine.errors import RuleError
from engine.events import (
    AttackStarted, Combat, Event, Hand, Plundered, RobberMoved, SettlerLeft, SoldierOrders, SoldierReady,
    SoldierTraining, UnitFell,
)
from engine.game import (
    SIG_SETTLER_ARRIVED, SIG_SETTLER_DEPARTING, TIMER_CONFLICT, TIMER_TRAIN, after_step, command_handler, connect,
    timer_handler,
)
from engine.rules import age_state, construction, devcards, movement, removal, robber
from engine.rules.placement import missing_resources
from engine.scheduler import Timer
from engine.settings.enums import BuildKind, ConflictMode, Resource
from engine.state import GameState, Settler
from engine.views import register_state_extension

__all__ = [
    "EXT_KEY", "active", "attackable", "can_attack", "soldiers_of", "life", "train_soldier", "soldier_target",
    "tick", "state_view",
]

EXT_KEY = "conflict"
TICK_ORDER = 830          # after the guard (820), before victory (900)
PIECE_KINDS = ("road", "route")


# --------------------------------------------------------------------- state
def active(state: GameState) -> bool:
    return state.settings.conflict.mode is not ConflictMode.PEACE


def _ext(state: GameState) -> dict[str, Any]:
    ext = state.ext.setdefault(EXT_KEY, {})
    for key in ("hp", "targets", "training", "plunder"):
        ext.setdefault(key, {})
    ext.setdefault("struck", [])
    ext.setdefault("rolls", len(state.dice_history))
    ext.setdefault("tick", None)
    return ext


def soldiers_of(state: GameState, seat: int) -> list[Settler]:
    return [s for _, s in sorted(state.settlers.items()) if s.seat == seat and s.soldier]


def _full(state: GameState, key: str) -> int:
    cfg = state.settings.conflict
    if key.startswith("u"):
        s = state.settlers.get(int(key[1:]))
        return cfg.soldier_life if s is not None and s.soldier else cfg.settler_life
    return cfg.road_life if key.startswith("road:") else cfg.route_life


def life(state: GameState, key: str) -> int:
    """Life now of ``"u<settler>"``, ``"road:<edge>"`` or ``"route:<edge>"``."""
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


def _go(state: GameState, s: Settler, spots: list[int], now_ms: int) -> list[Event] | None:
    """Walk ``s`` to the nearest of ``spots`` (None when it cannot reach any)."""
    from engine.commands import MoveSettler
    here = movement.settler_at_rest(state, s.id)
    if here in spots or (s.sheltered and s.vertex in spots):
        return []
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
    return movement.move_settler(state, s.seat, MoveSettler(settler=s.id, to_vertex=best[1]), now_ms)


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
    spots = _spots(state, seat, cmd.kind, target)
    walking = [s for s in soldiers if s.boat is None]
    events: list[Event] = []
    moved = False
    for s in walking:
        went = _go(state, s, spots, now_ms)
        if went is None:
            continue
        moved = True
        events += went
        targets[str(s.id)] = {"kind": cmd.kind, "target": target}
    if not moved:
        raise RuleError("conflict.unreachable", {"kind": cmd.kind, "target": target})
    ids = [s.id for s in walking if str(s.id) in targets]
    events.append(SoldierOrders(at=now_ms, seat=seat, soldiers=ids, kind=cmd.kind, target=target))
    return events + _ensure_tick(state, now_ms)


# ---------------------------------------------------------------------- tick
def _ensure_tick(state: GameState, now_ms: int) -> list[Event]:
    ext = _ext(state)
    if ext["tick"] is not None or state.phase != "running" or not any(s.soldier for s in state.settlers.values()):
        return []
    ext["tick"] = state.timers.schedule(now_ms + state.settings.conflict.tick_ms, TIMER_CONFLICT, {})
    return []


@after_step(order=TICK_ORDER)
def keep_ticking(state: GameState, now_ms: int) -> list[Event]:
    if not active(state) or EXT_KEY not in state.ext:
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
            if not (attackable(state, s.seat, u.seat) or attackable(state, u.seat, s.seat)):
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
    if owner is None or not attackable(state, s.seat, owner):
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
        else:
            key = f"{t['kind']}:{t['target']}"
            dmg, _ = piece_hits.get(key, (0, s.seat))
            piece_hits[key] = (dmg + cfg.soldier_attack, s.seat)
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
        kind, target = key.split(":")
        owner = _target_owner(state, kind, int(target))
        if owner is None:
            continue
        if key not in ext["hp"]:
            events.append(AttackStarted(at=now_ms, by=by, seat=owner, kind=kind, target=int(target)))
        hp = life(state, key) - dmg
        if key not in ext["struck"]:
            ext["struck"].append(key)
        combat_pieces[key] = max(0, hp)
        ext["hp"][key] = max(0, hp)
    if combat_units or combat_pieces:
        events.append(Combat(at=now_ms, units=combat_units, pieces=combat_pieces))
    for uid in fallen:
        events += _fall(state, uid, last_by[uid], now_ms)
    for key in sorted(k for k, hp in combat_pieces.items() if hp <= 0):
        kind, target = key.split(":")
        ext["hp"].pop(key, None)
        if key in ext["struck"]:
            ext["struck"].remove(key)
        if _target_owner(state, kind, int(target)) is not None:
            fn = removal.remove_road if kind == "road" else removal.remove_route
            events += fn(state, int(target), "raid", now_ms)
    events += _plunder(state, plunderers, now_ms)
    if any(s.soldier for s in state.settlers.values()) and state.phase == "running":
        ext["tick"] = state.timers.schedule(now_ms + cfg.tick_ms, TIMER_CONFLICT, {})
    return events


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
            "plunder": dict(ext.get("plunder", {}))}


register_state_extension(EXT_KEY, state_view)
