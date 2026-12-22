"""Story missions: objectives, their progress and the end of the mission (docs/STORY_PLAN.md).

``game.new_game(..., mission=Mission)`` puts the mission in ``state.ext["mission"]``
(:func:`start`); without it nothing here acts. The player is seat ``mission.seat``.

Objective kinds (``need`` is ``count``, 1 when left out):

* ``reach`` {at}: an own settler stands still on one of the corners ``at``;
* ``settle`` {at}: an own building on one of the corners ``at``;
* ``build`` {piece, count}: own ``road``s, ``settlement``s (cities and megacities count
  too), ``city``s (megacities too) or ``megacity``s on the board;
* ``collect`` {count, resource?}: cards received from the dice in the whole mission;
* ``hold`` {resources}: these cards in hand at the same time;
* ``settlers`` {count}: own settlers on the map;
* ``trade`` {count}: trades made with the bank;
* ``points`` {count}.

An objective stays done once met. With ``ordered`` only the first one not done yet counts.

``@after_step`` :func:`update` marks what was met and ends the game: all objectives done
wins (reason ``mission``). The usual ends also apply: with rivals, whoever reaches
``victory.target`` wins (a mission won by points sets both to the same number); when
the time limit runs out, or the player resigns, the mission is lost and nobody wins.
Emits ``MissionProgress`` whenever the view (:func:`state_view`) changes.

The mission starts paused by its player (when they may pause), so the opening scene can be
read in peace; ``resume`` starts it.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from engine.events import Event, MissionProgress
from engine.game import SIG_TRADED, after_step, connect
from engine.rules import movement, pause, stats, victory
from engine.settings.enums import BuildKind, Resource
from engine.state import GameState
from engine.views import register_state_extension

if TYPE_CHECKING:
    from engine.story import Mission

__all__ = ["EXT_KEY", "WON", "LOST", "KINDS", "start", "current", "need", "have", "update", "state_view"]

EXT_KEY = "mission"
ORDER = 880            # before victory announces the end of the game
WON, LOST = "won", "lost"
MAX_STARS = 3
_AT_LEAST = {
    BuildKind.SETTLEMENT: (BuildKind.SETTLEMENT, BuildKind.CITY, BuildKind.MEGACITY),
    BuildKind.CITY: (BuildKind.CITY, BuildKind.MEGACITY),
    BuildKind.MEGACITY: (BuildKind.MEGACITY,),
}


def start(state: GameState, mission: Mission, seat: int) -> None:
    """Called by ``new_game`` before its hooks run."""
    state.ext[EXT_KEY] = {
        "id": mission.id, "seat": seat, "ordered": mission.ordered,
        "objectives": [dict(o) for o in mission.objectives], "done": [False] * len(mission.objectives),
        "landing": list(mission.landing), "star_ms": list(mission.star_ms),
        "trades": 0, "result": None, "stars": 0, "view": None,
    }
    if state.settings.clock.host_pause and pause.host_seat(state) == seat:
        state.ext[pause.EXT_KEY] = {"paused": True, "by": seat, "at": 0, "limit_ms": None}


def current(state: GameState) -> dict[str, Any] | None:
    return state.ext.get(EXT_KEY)


# -------------------------------------------------------------- objectives
def _at_rest(state: GameState, seat: int, o: dict[str, Any], m: dict[str, Any]) -> int:
    return int(any(movement.settler_at_rest(state, sid) in o["at"] for sid in state.player(seat).settler_ids))


def _settled(state: GameState, seat: int, o: dict[str, Any], m: dict[str, Any]) -> int:
    return int(any((b := state.buildings.get(v)) is not None and b.seat == seat for v in o["at"]))


def _built(state: GameState, seat: int, o: dict[str, Any], m: dict[str, Any]) -> int:
    kind = BuildKind(o["piece"])
    if kind is BuildKind.ROAD:
        return sum(1 for s in state.roads.values() if s == seat)
    return sum(1 for b in state.buildings.values() if b.seat == seat and b.kind in _AT_LEAST[kind])


def _collected(state: GameState, seat: int, o: dict[str, Any], m: dict[str, Any]) -> int:
    got = stats.produced(state, seat)
    return got.get(o["resource"], 0) if "resource" in o else sum(got.values())


def _held(state: GameState, seat: int, o: dict[str, Any], m: dict[str, Any]) -> int:
    hand = state.player(seat).hand
    return sum(min(hand[Resource(r)], n) for r, n in o["resources"].items())


KINDS = {
    "reach": _at_rest,
    "settle": _settled,
    "build": _built,
    "collect": _collected,
    "hold": _held,
    "settlers": lambda state, seat, o, m: len(state.player(seat).settler_ids),
    "trade": lambda state, seat, o, m: m["trades"],
    "points": lambda state, seat, o, m: state.player(seat).points,
}


def need(o: dict[str, Any]) -> int:
    return sum(o["resources"].values()) if o["kind"] == "hold" else int(o.get("count", 1))


def have(state: GameState, o: dict[str, Any]) -> int:
    m = state.ext[EXT_KEY]
    return min(need(o), KINDS[o["kind"]](state, m["seat"], o, m))


@connect(SIG_TRADED)
def on_traded(state: GameState, now_ms: int, *, seat: int, **_: Any) -> list[Event]:
    m = current(state)
    if m is not None and seat == m["seat"]:
        m["trades"] += 1
    return []


# --------------------------------------------------------------- progress
def _mark(state: GameState, m: dict[str, Any]) -> None:
    for i, o in enumerate(m["objectives"]):
        if not m["done"][i]:
            m["done"][i] = have(state, o) >= need(o)
        if m["ordered"] and not m["done"][i]:
            return


def _settle_result(state: GameState, m: dict[str, Any], now_ms: int) -> None:
    """Win when everything is done; otherwise read how the game ended, if it did."""
    seat = m["seat"]
    if all(m["done"]):
        victory.finish(state, seat, now_ms, reason="mission")
    if state.phase != "finished":
        return
    won = all(m["done"]) or (state.winner == seat and victory.end_reason(state) == "target")
    m["result"] = WON if won else LOST
    if won:
        state.winner = seat
        took = state.finished_at if state.finished_at is not None else now_ms
        m["stars"] = MAX_STARS - sum(1 for limit in m["star_ms"] if took > limit)
    elif state.winner == seat:
        state.winner = None              # leading when the time ran out does not win a mission


def _view(state: GameState, m: dict[str, Any]) -> dict[str, Any]:
    out, open_seen = [], False
    for o, done in zip(m["objectives"], m["done"]):
        active = not done and not (m["ordered"] and open_seen) and m["result"] is None
        open_seen |= not done
        out.append({"id": o["id"], "kind": o["kind"], "need": need(o), "done": done, "active": active,
                    "have": need(o) if done else have(state, o) if active else 0, "at": list(o.get("at", ()))})
    return {"id": m["id"], "seat": m["seat"], "result": m["result"], "stars": m["stars"],
            "star_ms": list(m["star_ms"]), "objectives": out}


@after_step(order=ORDER)
def update(state: GameState, now_ms: int) -> list[Event]:
    m = current(state)
    if m is None or m["result"] is not None:
        return []
    _mark(state, m)
    _settle_result(state, m, now_ms)
    view = _view(state, m)
    if view == m["view"]:
        return []
    m["view"] = view
    return [MissionProgress(at=now_ms, mission=view)]


def state_view(state: GameState, viewer: int | None) -> dict[str, Any]:
    m = current(state)
    return {} if m is None else dict(m["view"] or _view(state, m))


register_state_extension(EXT_KEY, state_view)
