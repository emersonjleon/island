"""Premium mode (docs/AGES_DESIGN.md, "Modo premium").

Free hosts may create the free game types (``PREMIUM_FREE_PRESETS``) with at most
``PREMIUM_FREE_MAX_PLAYERS`` seats and no other changed rule. Custom games (any
other override), bigger tables and the other game types need a premium host. The
server checks it when a game is created (also from a code, with "Play now" and
"Play again") and when the host changes the settings in the room.

While ``PREMIUM_FOR_ALL`` is on, every user is premium, so nothing is refused.
"""
from typing import Any

from django.conf import settings


def needs_premium(preset: str, overrides: dict[str, Any]) -> bool:
    """Whether hosting a game of ``preset`` with ``overrides`` takes premium."""
    if preset not in settings.PREMIUM_FREE_PRESETS:
        return True
    rest = {k: v for k, v in overrides.items() if k != "players"}
    players = dict(overrides.get("players") or {})
    seats = players.pop("max", None)
    if rest or players:
        return True
    return seats is not None and seats > settings.PREMIUM_FREE_MAX_PLAYERS


def can_create(user, preset: str, overrides: dict[str, Any]) -> bool:
    """Whether ``user`` may host a game of ``preset`` with ``overrides``."""
    return bool(getattr(user, "is_premium", False)) or not needs_premium(preset, overrides)
