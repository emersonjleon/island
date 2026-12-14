"""Dice clock (WP7): the dice source and the roll timer.

* ``@timer_handler(TIMER_DICE_ROLL)`` (:func:`on_dice_roll`): roll
  ``settings.clock.dice_count`` dice of ``dice_sides`` with ``state.rng``; set
  ``last_roll``, append the sum to ``dice_history``; schedule the next roll at
  ``timer.due_ms + roll_interval_ms`` (plus ``pause_after_seven_ms`` when the sum
  is ``clock.robber_roll``), so the schedule never drifts; store
  ``roll_timer_id`` / ``next_roll_at``; emit ``DiceRolled``; then run the robber
  (sum == ``robber_roll`` and ``robber.enabled``) or production (any other sum).
  On a robber roll nothing is produced, even with the robber disabled.

Party mode (``party.enabled``): :func:`engine.rules.party.on_roll` replaces production.

Event order of one roll: ``DiceRolled`` then either the production events
(``Produced``, ``Hand``..., then the settlers' ``SettlersGathered``, ``Hand``...) or the robber events (``RobberStole``/``Hand`` per
target, ``RobberMoved``).

Dice deck (``clock.dice_mode = deck``, WP25): instead of rolling, the roll is the
next card of a deck holding every combination of faces once (36 cards with two
six-sided dice), so over a deck each sum comes up exactly as often as the odds say.
The deck is shuffled with ``state.rng`` and shuffled again, full, when
``clock.deck_reshuffle_at`` cards are left. It lives in ``state.ext["dice_deck"]``
(``{"left": [card, ...]}``, a card being its faces as one number in base ``dice_sides``)
and is public only as the number of cards left (:func:`state_view`).

The first roll is scheduled by setup (WP6) when the first settlement is completed.
"""
from __future__ import annotations

from typing import Any

from engine.events import DiceRolled, Event
from engine.game import TIMER_DICE_ROLL, timer_handler
from engine.scheduler import Timer
from engine.settings.enums import DiceMode
from engine.state import GameState
from engine.views import register_state_extension

__all__ = ["on_dice_roll", "roll_dice", "schedule_next_roll", "state_view", "DECK_KEY"]

DECK_KEY = "dice_deck"


def roll_dice(state: GameState) -> list[int]:
    """Faces of one roll: from the game RNG (two dice by default) or the next card of the dice deck."""
    clock = state.settings.clock
    if clock.dice_mode is DiceMode.DECK:
        return _draw(state)
    return state.rng.dice(clock.dice_count, clock.dice_sides)


def _new_deck(state: GameState) -> list[int]:
    clock = state.settings.clock
    cards = list(range(clock.dice_sides ** clock.dice_count))
    state.rng.shuffle(cards)
    return cards


def _draw(state: GameState) -> list[int]:
    clock = state.settings.clock
    deck = state.ext.setdefault(DECK_KEY, {})
    left: list[int] = deck.get("left") or []
    if len(left) <= clock.deck_reshuffle_at:
        left = _new_deck(state)
    card = left.pop()
    deck["left"] = left
    faces = []
    for _ in range(clock.dice_count):
        card, face = divmod(card, clock.dice_sides)
        faces.append(face + 1)
    return faces


def state_view(state: GameState, viewer: int | None) -> dict[str, Any]:
    """Public: cards left in the dice deck (empty when the game rolls dice)."""
    if state.settings.clock.dice_mode is not DiceMode.DECK:
        return {}
    left = state.ext.get(DECK_KEY, {}).get("left")
    return {"left": len(left) if left else state.settings.clock.dice_sides ** state.settings.clock.dice_count}


register_state_extension(DECK_KEY, state_view)


def schedule_next_roll(state: GameState, due_ms: int) -> int:
    """Schedule the next ``dice_roll`` at ``due_ms`` and record it in the state."""
    state.roll_timer_id = state.timers.schedule(due_ms, TIMER_DICE_ROLL, {})
    state.next_roll_at = due_ms
    return state.roll_timer_id


@timer_handler(TIMER_DICE_ROLL)
def on_dice_roll(state: GameState, timer: Timer, now_ms: int) -> list[Event]:
    """Roll, schedule the next roll, then produce or run the robber."""
    if state.phase == "finished":
        return []
    if state.roll_timer_id is not None and state.roll_timer_id != timer.id:
        return []  # a stale roll timer (should have been cancelled): ignore it
    clock = state.settings.clock
    dice = roll_dice(state)
    total = sum(dice)
    state.last_roll = list(dice)
    state.dice_history.append(total)
    is_robber_roll = total == clock.robber_roll
    next_due = timer.due_ms + clock.roll_interval_ms + (clock.pause_after_seven_ms if is_robber_roll else 0)
    schedule_next_roll(state, next_due)
    deck = state_view(state, None).get("left")
    events: list[Event] = [DiceRolled(at=now_ms, dice=list(dice), sum=total, next_roll_at=next_due, deck_left=deck)]
    if is_robber_roll:
        if state.settings.robber.enabled:
            from engine.rules import robber
            events += robber.on_seven(state, now_ms)
    elif state.settings.party.enabled:
        from engine.rules import party
        events += party.on_roll(state, total, now_ms)
    else:
        from engine.rules import production, settlers
        events += production.produce(state, total, now_ms)
        events += settlers.gather(state, total, now_ms)
    return events
