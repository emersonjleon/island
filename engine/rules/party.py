"""Party mode (Emerson, Dec 14, 2026): cards on the hexes, for whoever takes them first.

On every roll that is not the robber roll (:func:`on_roll`, called by dice instead of
production when ``party.enabled``), each producing hex of the roll but the raider's gets a
pile of cards of its resource, taken from the bank:

* ``party.free_cards`` that anyone may take;
* loot ``extra``: the buildings also produce as usual, straight to their owners
  (production and the settlers' gathering run unchanged);
* loot ``shared``: the buildings add their production to the pile instead, except that a
  city or megacity pays ``party.city_direct`` of it straight to its owner. Each seat's part of
  the pile is its ``stake``.

A player takes cards with ``claim_cards`` {token}. Without settlers on the island the click
reaches the pile at once; with settlers staying (``settlers.leave_after_setup`` off) the
player's fastest free settler (one not building) walks to the nearest corner of the hex, and
any settler of that player reaching a corner of a hex with a pile reaches it (also when it
only walks past). A settler already resting on a corner reaches it at once.

The first reach opens a window of ``party.tie_window``; everyone reaching the pile
within it is in the draw. When the window closes the reaching players take cards in a random
order (``state.rng``), each at most: everything (loot ``extra``), or the free cards plus their
own stake (shared loot, on a hex where they have buildings), or ``party.others_take``. What is
left stays on the hex for more clicks. A pile goes back to the bank ``party.token_ms`` after
the roll (after its window closes if one is open then).

State, in ``state.ext["party"]``: ``{"piles": {id: {hex, res, left, stake, expires, until,
reaches}}}`` (``until``: end of the open window or None; ``reaches``: seats in it).

Events: ``PartyCards`` per pile, ``PartyTaken`` + ``Hand`` per take (and ``SIG_PRODUCED``
so the statistics count it), ``PartyGone`` when a pile goes back to the bank.

With ``party.accumulate``, cards a roll puts on a hex that still has a pile of the same
resource join it: a new ``PartyCards`` with the same token and the new totals, and its time
starts again. ``party.grab_cooldown_ms``: after taking cards a player waits this long before
``claim_cards`` is accepted again (``state.ext["party"]["last_take"]``: seat -> game ms).

Reject codes of ``claim_cards``: ``party.disabled``, ``party.no_cards`` {token},
``party.cooldown`` {wait_ms}, ``party.no_settler``, ``party.unreachable`` {token}.
"""
from __future__ import annotations

from typing import Any

from engine.board import walkgraph
from engine.commands import ClaimCards, MoveSettler
from engine.errors import RuleError
from engine.events import Event, Hand, PartyCards, PartyGone, PartyTaken, Produced
from engine.game import SIG_PRODUCED, SIG_SETTLER_ARRIVED, TIMER_PARTY, command_handler, connect, emit, timer_handler
from engine.rules import movement, production, settlers
from engine.scheduler import Timer
from engine.settings.enums import BuildKind, PartyLoot, Resource
from engine.state import GameState
from engine.views import register_state_extension

__all__ = ["EXT_KEY", "on_roll", "piles", "claim_cards", "state_view", "take_limit"]

EXT_KEY = "party"

Pile = dict[str, Any]


def piles(state: GameState) -> dict[str, Pile]:
    return state.ext.setdefault(EXT_KEY, {}).setdefault("piles", {})


# ------------------------------------------------------------------ the roll
def _shared_split(state: GameState, hex_id: int) -> tuple[dict[int, int], dict[int, int]]:
    """Shared loot: (seat -> cards paid straight, seat -> stake on the pile) for one hex."""
    direct: dict[int, int] = {}
    stake: dict[int, int] = {}
    keep = state.settings.party.city_direct
    for v in state.board.board.hex_vertices[hex_id]:
        b = state.buildings.get(v)
        if b is None or state.players[b.seat].resigned:
            continue
        n = production._amount(state, b.kind)
        d = 0 if b.kind is BuildKind.SETTLEMENT else min(keep, n)
        if d:
            direct[b.seat] = direct.get(b.seat, 0) + d
        if n - d:
            stake[b.seat] = stake.get(b.seat, 0) + n - d
    return direct, stake


def _pay_direct(state: GameState, roll: int, hexes: list[int], now_ms: int) -> tuple[list[Event], dict[int, dict[int, int]]]:
    """Shared loot: pay the cities' part (and fishing boats) and return each hex's stakes."""
    owed: production.Owed = {}
    stakes: dict[int, dict[int, int]] = {}
    for h in hexes:
        res = state.board.hex_resource(h)
        direct, stakes[h] = _shared_split(state, h)
        if res is None:
            continue
        for seat, n in direct.items():
            dest = owed.setdefault(res, {})
            dest[seat] = dest.get(seat, 0) + n
    robbed: set[Resource] = set()
    production._boat_fish(state, roll, owed, robbed)
    gains, skipped = production.pay_out(state, owed)
    gains = {seat: {r: g[r] for r in Resource if r in g} for seat, g in sorted(gains.items())}
    events: list[Event] = [Produced(at=now_ms, roll=roll, gains=gains,
                                               skipped={r: skipped[r] for r in Resource if r in skipped})]
    events += [Hand(at=now_ms, seat=seat, hand=dict(state.players[seat].hand)) for seat in gains]
    return events + emit(state, SIG_PRODUCED, now_ms, gains=gains), stakes


def _spawn(state: GameState, hex_id: int, stake: dict[int, int], now_ms: int) -> list[Event]:
    ps = state.settings.party
    res = state.board.hex_resource(hex_id)
    if res is None:
        return []
    avail = state.bank[res]
    free = min(ps.free_cards, avail)
    avail -= free
    kept: dict[int, int] = {}
    for seat in sorted(stake):
        n = min(stake[seat], avail)
        if n > 0:
            kept[seat] = n
            avail -= n
    total = free + sum(kept.values())
    if total <= 0:
        return []
    state.bank[res] -= total
    expires = now_ms + ps.token_ms
    joined = _pile_on(state, hex_id, res) if ps.accumulate else None
    if joined is not None:
        pid_s, pile = joined
        pile["left"] += total
        for seat, n in kept.items():
            pile["stake"][str(seat)] = pile["stake"].get(str(seat), 0) + n
        pile["expires"] = expires
        pid = int(pid_s)
    else:
        pid = state.next_id("party")
        pile = {"hex": hex_id, "res": res.value, "left": total, "stake": {str(s): n for s, n in kept.items()},
                "expires": expires, "until": None, "reaches": []}
        piles(state)[str(pid)] = pile
    state.timers.schedule(expires, TIMER_PARTY, {"pile": pid})
    stake = {int(k): v for k, v in sorted(pile["stake"].items(), key=lambda kv: int(kv[0]))}
    return [PartyCards(at=now_ms, token=pid, hex=hex_id, resource=res, cards=pile["left"], stake=stake,
                       expires_at=expires)]


def _pile_on(state: GameState, hex_id: int, res: Resource) -> tuple[str, Pile] | None:
    for pid, pile in piles(state).items():
        if pile["hex"] == hex_id and pile["res"] == res.value:
            return pid, pile
    return None


def on_roll(state: GameState, roll: int, now_ms: int) -> list[Event]:
    """Production of a party roll (see the module docstring)."""
    hexes = [h for h in state.board.producing_hexes(roll)
             if h != state.robber_hex and state.board.hex_resource(h) is not None]
    events: list[Event] = []
    if state.settings.party.loot is PartyLoot.SHARED:
        paid, stakes = _pay_direct(state, roll, hexes, now_ms)
        events += paid
    else:
        events += production.produce(state, roll, now_ms)
        stakes = {}
    events += settlers.gather(state, roll, now_ms)
    for h in sorted(hexes):
        events += _spawn(state, h, stakes.get(h, {}), now_ms)
    return events


# ------------------------------------------------------------------ taking
def take_limit(state: GameState, pile: Pile, seat: int) -> int:
    """The most ``seat`` takes from ``pile`` in one reach."""
    ps = state.settings.party
    if ps.loot is not PartyLoot.SHARED:
        return int(pile["left"])
    stake = int(pile["stake"].get(str(seat), 0))
    return ps.free_cards + stake if stake else ps.others_take


def _close(state: GameState, pid: str, now_ms: int) -> list[Event]:
    """The pile leaves the hex: what is left goes back to the bank."""
    pile = piles(state).pop(pid)
    left = int(pile["left"])
    state.bank[Resource(pile["res"])] += left
    return [PartyGone(at=now_ms, token=int(pid), cards=left)]


def _resolve(state: GameState, pid: str, now_ms: int) -> list[Event]:
    pile = piles(state)[pid]
    res = Resource(pile["res"])
    order: list[int] = list(pile["reaches"])
    state.rng.shuffle(order)
    pile["until"], pile["reaches"] = None, []
    events: list[Event] = []
    for seat in order:
        if pile["left"] <= 0 or state.players[seat].resigned:
            continue
        n = min(int(pile["left"]), take_limit(state, pile, seat))
        pile["left"] -= n
        p = state.players[seat]
        p.hand[res] += n
        state.ext[EXT_KEY].setdefault("last_take", {})[str(seat)] = now_ms
        events += [PartyTaken(at=now_ms, token=int(pid), seat=seat, resource=res, cards=n, left=pile["left"]),
                   Hand(at=now_ms, seat=seat, hand=dict(p.hand))]
        events += emit(state, SIG_PRODUCED, now_ms, gains={seat: {res: n}})
    if pile["left"] <= 0:
        piles(state).pop(pid)
    elif now_ms >= pile["expires"]:
        events += _close(state, pid, now_ms)
    return events


def _reach(state: GameState, pid: str, seat: int, now_ms: int) -> list[Event]:
    pile = piles(state)[pid]
    if seat in pile["reaches"]:
        return []
    pile["reaches"].append(seat)
    if pile["until"] is not None:
        return []
    window = state.settings.party.tie_window
    if window <= 0:
        return _resolve(state, pid, now_ms)
    pile["until"] = now_ms + window
    state.timers.schedule(now_ms + window, TIMER_PARTY, {"pile": int(pid), "resolve": True})
    return []


@timer_handler(TIMER_PARTY)
def on_party_timer(state: GameState, timer: Timer, now_ms: int) -> list[Event]:
    pid = str(timer.payload.get("pile"))
    pile = piles(state).get(pid)
    if pile is None:
        return []
    if timer.payload.get("resolve"):
        return _resolve(state, pid, now_ms)
    if pile["until"] is not None or now_ms < pile["expires"]:
        return []                       # a draw is open (it closes the pile), or more cards came
    return _close(state, pid, now_ms)


# ----------------------------------------------------------------- settlers
def _walking(state: GameState) -> bool:
    return not state.settings.settlers.leave_after_setup


def _free_settlers(state: GameState, seat: int) -> list[int]:
    busy = {c.builder for c in state.constructions.values()}
    return [sid for sid in sorted(state.player(seat).settler_ids)
            if sid in state.settlers and sid not in busy and not state.settlers[sid].soldier]


def _corners(state: GameState, hex_id: int) -> list[int]:
    board = state.board.board
    return [v for v in board.hex_vertices[hex_id] if walkgraph.is_walkable_vertex(board, v)]


def _fastest(state: GameState, seat: int, hex_id: int) -> tuple[int, int, list[int]] | None:
    """(settler, corner, path) of the free settler that reaches a corner of ``hex_id`` first."""
    best: tuple[int, int, int, list[int]] | None = None
    for sid in _free_settlers(state, seat):
        s = state.settlers[sid]
        start, lead = s.vertex, 0
        if s.step is not None:
            start, lead = s.step.to_v, max(0, s.step.t1 - state.now_ms)
        for v in _corners(state, hex_id):
            if not movement.can_stop(state, seat, v):
                continue
            path = walkgraph.shortest_path(state, seat, start, v)
            if path is None:
                continue
            cost = lead + walkgraph.path_cost(state, seat, start, path)
            if best is None or cost < best[0]:
                best = (cost, sid, v, path)
    return None if best is None else (best[1], best[2], best[3])


@connect(SIG_SETTLER_ARRIVED)
def on_settler_arrived(state: GameState, now_ms: int, *, settler: int, vertex: int, **_: Any) -> list[Event]:
    if not state.settings.party.enabled:
        return []
    s = state.settlers.get(settler)
    if s is None:
        return []
    events: list[Event] = []
    for pid, pile in sorted(piles(state).items(), key=lambda kv: int(kv[0])):
        if pid in piles(state) and vertex in state.board.board.hex_vertices[pile["hex"]]:
            events += _reach(state, pid, s.seat, now_ms)
    return events


# ------------------------------------------------------------------ command
@command_handler("claim_cards")
def claim_cards(state: GameState, seat: int, cmd: ClaimCards, now_ms: int) -> list[Event]:
    if not state.settings.party.enabled:
        raise RuleError("party.disabled")
    pid = str(cmd.token)
    pile = piles(state).get(pid)
    if pile is None:
        raise RuleError("party.no_cards", {"token": cmd.token})
    cooldown = state.settings.party.grab_cooldown_ms
    last = state.ext[EXT_KEY].get("last_take", {}).get(str(seat))
    if cooldown and last is not None and now_ms < last + cooldown:
        raise RuleError("party.cooldown", {"wait_ms": last + cooldown - now_ms})
    if not _walking(state) or not state.player(seat).settler_ids:
        return _reach(state, pid, seat, now_ms)
    corners = set(_corners(state, pile["hex"]))
    free = _free_settlers(state, seat)
    if any(movement.settler_at_rest(state, sid) in corners for sid in free):
        return _reach(state, pid, seat, now_ms)
    if not free:
        raise RuleError("party.no_settler")
    found = _fastest(state, seat, pile["hex"])
    if found is None:
        raise RuleError("party.unreachable", {"token": cmd.token})
    sid, corner, _path = found
    return movement.move_settler(state, seat, MoveSettler(settler=sid, to_vertex=corner), now_ms)


# --------------------------------------------------------------------- view
def state_view(state: GameState, viewer: int | None) -> dict[str, Any]:
    """Public: the piles on the hexes, ``{id: {hex, resource, cards, stake, expires_at}}``."""
    if not state.settings.party.enabled:
        return {}
    return {"piles": {pid: {"hex": p["hex"], "resource": p["res"], "cards": p["left"], "stake": dict(p["stake"]),
                            "expires_at": p["expires"]} for pid, p in piles(state).items()}}


register_state_extension(EXT_KEY, state_view)
