"""Premium mode (docs/AGES_DESIGN.md, "Modo premium").

Free hosts may create the free game types (``PREMIUM_FREE_PRESETS``) with at most
``PREMIUM_FREE_MAX_PLAYERS`` seats and no other changed rule. Custom games (any
other override), bigger tables and the other game types need a premium host. The
server checks it when a game is created (also from a code, with "Play now" and
"Play again") and when the host changes the settings in the room.

A free player joins a premium game only as the host's fixed guest or with a single
invite for that game (``PremiumGuest``, ``GuestInvite``; see ``check_join``).

While ``PREMIUM_FOR_ALL`` is on, every user is premium, so nothing is refused.
"""
from typing import Any

from django.conf import settings
from django.utils import timezone

from .models import Game, GameStatus, GuestInvite, PremiumGuest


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


def is_premium_game(game: Game) -> bool:
    return needs_premium(game.preset, game.overrides)


def invites_spent(host, now=None) -> int:
    """Single invites ``host`` spent this calendar month (cancelled games give them back)."""
    now = timezone.localtime(now)
    return (GuestInvite.objects.filter(host=host, used_at__year=now.year, used_at__month=now.month)
            .exclude(game__status=GameStatus.ABORTED).count())


def invites_left(host, now=None) -> int:
    return max(0, settings.PREMIUM_MONTHLY_INVITES - invites_spent(host, now))


def is_fixed_guest(host, user) -> bool:
    return PremiumGuest.objects.filter(host=host, guest=user).exists()


def check_join(game: Game, user) -> str | None:
    """Why ``user`` may not take a seat in ``game`` (an error code), or None.

    Spends the user's single invite for this game when that is what lets them in.
    """
    if getattr(user, "is_premium", False) or not is_premium_game(game) or user.pk == game.host_id:
        return None
    if is_fixed_guest(game.host, user):
        return None
    invite = GuestInvite.objects.filter(game=game, guest=user).first()
    if invite is None:
        return "lobby.premium_invite_required"
    if invite.used_at is None:
        if invites_left(game.host) <= 0:
            return "lobby.premium_no_invites_left"
        invite.used_at = timezone.now()
        invite.save(update_fields=["used_at"])
    return None
