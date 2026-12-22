"""The story's texts, one JSON file per language with the same keys (a test checks it).

They are kept together, outside the gettext and client catalogues, because both the story
page and the game page (through its config) show them.
"""
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from django.utils.translation import get_language

DEFAULT = "en"
LANGUAGES = ("en", "es", "zh")


@lru_cache(maxsize=None)
def load(language: str) -> dict[str, Any]:
    return json.loads((Path(__file__).parent / f"{language}.json").read_text(encoding="utf-8"))


def current() -> dict[str, Any]:
    """The texts in the visitor's language (English when there is none for it)."""
    language = (get_language() or DEFAULT).split("-")[0]
    return load(language if language in LANGUAGES else DEFAULT)
