from django import template
from django.utils.translation import gettext as _

from lobby.models import GameStatus

from ..devmode import game_minutes

register = template.Library()


@register.filter
def duration(minutes: int | None) -> str:
    """"45 min", "2 h 05 min"; empty for None."""
    if minutes is None:
        return ""
    hours, mins = divmod(minutes, 60)
    if not hours:
        return _("%(m)d min") % {"m": mins}
    return _("%(h)d h %(m)02d min") % {"h": hours, "m": mins}


@register.filter
def game_duration(game) -> str:
    """How long a game lasted (or has run so far); empty if it never started."""
    if game.finished_at is None and game.status != GameStatus.RUNNING:
        return ""
    return duration(game_minutes(game))
