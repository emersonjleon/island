"""Production (WP7): resources for a roll, bank shortage rule, fishing grounds.

:func:`produce` is called by dice for every roll that is not the robber roll:

* every hex of ``state.board.producing_hexes(roll)`` (land hexes and fishing
  grounds) except ``state.robber_hex`` pays each adjacent finished building
  ``settings.economy.production_per.settlement`` / ``.city`` cards of its resource;
* classic shortage rule, per resource: if the bank cannot pay everyone owed that
  resource, nobody gets it, unless only one player is owed it, who then gets what
  is left;
* one ``Produced`` event (``gains``: seat -> non-zero resources received;
  ``skipped``: resource -> reason, see ``SKIP_*``), then one private ``Hand`` per
  seat that received something, in seat order. ``Produced`` is emitted even when
  nothing is produced;
* buildings of players who resigned produce nothing;
* a fishing boat at rest (``state.boats``) gets ``navigation.boat_fish`` fish from each
  producing hex around its corner (land or fishing ground), robber's hex excepted;
* ``SIG_PRODUCED`` (``gains``) tells listeners (stats) what was paid out.
"""
from __future__ import annotations

from engine.events import Event, Hand, Produced
from engine.game import SIG_PRODUCED, emit
from engine.rules import age_state, dev_effects
from engine.settings.enums import BuildKind, Resource
from engine.state import GameState

__all__ = ["SKIP_BANK_PARTIAL", "SKIP_BANK_SHORTAGE", "SKIP_ROBBER", "owed_by_resource", "pay_out", "produce"]

SKIP_ROBBER = "robber"
"""The robber's hex would have paid this resource to someone (and nothing overrode it)."""
SKIP_BANK_SHORTAGE = "bank_shortage"
"""The bank could not pay everyone owed this resource, so nobody got it."""
SKIP_BANK_PARTIAL = "bank_partial"
"""Only one player was owed this resource and got less than owed (what the bank had left)."""

Owed = dict[Resource, dict[int, int]]


def _amount(state: GameState, kind: BuildKind) -> int:
    per = state.settings.economy.production_per
    if kind is BuildKind.SETTLEMENT:
        return per.settlement
    if kind is BuildKind.CITY:
        return per.city
    if kind is BuildKind.MEGACITY:
        return per.megacity
    return 0


def _hex_owed(state: GameState, hex_id: int) -> dict[int, int]:
    """seat -> cards one hex pays its adjacent buildings (zero amounts dropped)."""
    out: dict[int, int] = {}
    for v in state.board.board.hex_vertices[hex_id]:
        b = state.buildings.get(v)
        if b is None or state.players[b.seat].resigned:
            continue
        n = _amount(state, b.kind)
        if n > 0:
            out[b.seat] = out.get(b.seat, 0) + n
    return out


def _with_age_bonus(state: GameState, hex_id: int, per_seat: dict[int, int]) -> dict[int, int]:
    """Ages: each building on a producing hex adds ``age_state.production_bonus``, and on
    a fishing ground also ``age_state.fish_bonus`` and a fishing fleet's fish
    (``dev_effects.fleet_fish``)."""
    out = dict(per_seat)
    fishing = hex_id in state.board.fishing
    for v in state.board.board.hex_vertices[hex_id]:
        b = state.buildings.get(v)
        if b is not None and b.seat in out:
            out[b.seat] += age_state.production_bonus(state, b.seat, b.kind)
            if fishing:
                out[b.seat] += age_state.fish_bonus(state, b.seat) + dev_effects.fleet_fish(state, b.seat)
    return out


def owed_by_resource(state: GameState, roll: int) -> tuple[Owed, set[Resource]]:
    """``(owed, robbed)``: resource -> seat -> cards owed for ``roll``, and the resources
    the robber's hex blocked for at least one building."""
    board = state.board
    owed: Owed = {}
    robbed: set[Resource] = set()
    for h in board.producing_hexes(roll):
        res = board.hex_resource(h)
        if res is None:
            continue
        per_seat = _hex_owed(state, h)
        if not per_seat:
            continue
        if h == state.robber_hex:
            robbed.add(res)
            continue
        if age_state.enabled(state):
            per_seat = _with_age_bonus(state, h, per_seat)
        dest = owed.setdefault(res, {})
        for seat, n in per_seat.items():
            dest[seat] = dest.get(seat, 0) + n
    _boat_fish(state, roll, owed, robbed)
    return owed, robbed


def _boat_fish(state: GameState, roll: int, owed: Owed, robbed: set[Resource]) -> None:
    """Fishing boats at rest: ``navigation.boat_fish`` fish per producing hex around each
    boat's corner (out at sea those are fishing grounds). A sailing boat does not fish."""
    n = state.settings.navigation.boat_fish
    if not state.boats or n <= 0:
        return
    b = state.board.board
    hexes = set(state.board.producing_hexes(roll))
    for _, boat in sorted(state.boats.items()):
        if state.players[boat.seat].resigned or boat.step is not None or boat.path:
            continue
        for h in b.vertex_hexes[boat.vertex]:
            if h not in hexes:
                continue
            if h == state.robber_hex:
                robbed.add(Resource.FISH)
                continue
            dest = owed.setdefault(Resource.FISH, {})
            dest[boat.seat] = dest.get(boat.seat, 0) + n


def pay_out(state: GameState, owed: Owed) -> tuple[dict[int, dict[Resource, int]], dict[Resource, str]]:
    """Apply the classic shortage rule and move cards from the bank to the hands.
    Returns ``(gains, skipped)`` (gains only with non-zero entries)."""
    gains: dict[int, dict[Resource, int]] = {}
    skipped: dict[Resource, str] = {}
    for res in Resource:
        per_seat = owed.get(res)
        if not per_seat:
            continue
        total = sum(per_seat.values())
        available = state.bank[res]
        if total <= available:
            paid = dict(per_seat)
        elif len(per_seat) == 1 and available > 0:
            (seat, _), = per_seat.items()
            paid = {seat: available}
            skipped[res] = SKIP_BANK_PARTIAL
        else:
            skipped[res] = SKIP_BANK_SHORTAGE
            continue
        for seat, n in paid.items():
            state.bank[res] -= n
            state.players[seat].hand[res] += n
            gains.setdefault(seat, {})[res] = n
    return gains, skipped


def produce(state: GameState, roll: int, now_ms: int) -> list[Event]:
    """Pay out ``roll``; returns ``[Produced, Hand...]``."""
    owed, robbed = owed_by_resource(state, roll)
    gains, skipped = pay_out(state, owed)
    for res in robbed:
        skipped.setdefault(res, SKIP_ROBBER)
    gains_sorted = {seat: {r: g[r] for r in Resource if r in g} for seat, g in sorted(gains.items())}
    skipped_sorted = {r: skipped[r] for r in Resource if r in skipped}
    events: list[Event] = [Produced(at=now_ms, roll=roll, gains=gains_sorted, skipped=skipped_sorted)]
    for seat in gains_sorted:
        events.append(Hand(at=now_ms, seat=seat, hand=dict(state.players[seat].hand)))
    return events + emit(state, SIG_PRODUCED, now_ms, gains=gains_sorted)
