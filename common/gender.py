"""Texts that change with the player's grammatical gender ("Bienvenido" / "Bienvenida").

A player picks a form of address in their profile (accounts.models.Gender): neutral (the
default), masculine or feminine. Each gendered text has three catalogue entries with the same
msgid: one without context (the neutral wording) and one each with the msgctxt "masculine"
and "feminine". English and Chinese use the same words for all three.

Templates use ``{% gendered "msgid" user %}`` (common/templatetags/gender.py); Python code
calls :func:`gendered`. Every msgid must be listed in GENDERED_TEXTS so ``makemessages``
extracts all three forms (it cannot see inside the template tag).
"""
from __future__ import annotations

from django.utils.functional import Promise
from django.utils.translation import gettext_lazy, pgettext_lazy

MASCULINE = "m"
FEMININE = "f"

# msgid -> (neutral, masculine, feminine).
GENDERED_TEXTS: dict[str, tuple[Promise, Promise, Promise]] = {
    "I'm ready": (
        gettext_lazy("I'm ready"),
        pgettext_lazy("masculine", "I'm ready"),
        pgettext_lazy("feminine", "I'm ready"),
    ),
    "Ready": (
        gettext_lazy("Ready"),
        pgettext_lazy("masculine", "Ready"),
        pgettext_lazy("feminine", "Ready"),
    ),
    "Not ready": (
        gettext_lazy("Not ready"),
        pgettext_lazy("masculine", "Not ready"),
        pgettext_lazy("feminine", "Not ready"),
    ),
    "You are watching as a spectator.": (
        gettext_lazy("You are watching as a spectator."),
        pgettext_lazy("masculine", "You are watching as a spectator."),
        pgettext_lazy("feminine", "You are watching as a spectator."),
    ),
    "Welcome back, %(name)s!": (
        gettext_lazy("Welcome back, %(name)s!"),
        pgettext_lazy("masculine", "Welcome back, %(name)s!"),
        pgettext_lazy("feminine", "Welcome back, %(name)s!"),
    ),
    "Welcome to the island, %(name)s!": (
        gettext_lazy("Welcome to the island, %(name)s!"),
        pgettext_lazy("masculine", "Welcome to the island, %(name)s!"),
        pgettext_lazy("feminine", "Welcome to the island, %(name)s!"),
    ),
}


def gender_of(who: object) -> str:
    """The gender code of a user (or a code passed as is); "" for anonymous users and bots."""
    value = who if isinstance(who, str) else getattr(who, "gender", "")
    return value if value in (MASCULINE, FEMININE) else ""


def gendered(msgid: str, who: object = "") -> str:
    """The translation of ``msgid`` in the form of address of ``who`` (a user or a gender code)."""
    neutral, masculine, feminine = GENDERED_TEXTS[msgid]
    gender = gender_of(who)
    if gender:
        text = str(masculine if gender == MASCULINE else feminine)
        if text != msgid:
            return text
    return str(neutral)
