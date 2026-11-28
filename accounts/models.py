from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.translation import gettext_lazy as _


def default_language() -> str:
    return settings.LANGUAGE_CODE


class Gender(models.TextChoices):
    """How texts that change with grammatical gender address the player ("Bienvenido" / "Bienvenida")."""

    NEUTRAL = "", _("Neutral (no gender)")
    MASCULINE = "m", _("Masculine")
    FEMININE = "f", _("Feminine")


class User(AbstractUser):
    display_name = models.CharField(_("display name"), max_length=40, blank=True)
    preferred_language = models.CharField(
        _("language"), max_length=10, choices=settings.LANGUAGES, default=default_language
    )
    gender = models.CharField(
        _("form of address"), max_length=1, choices=Gender.choices, default=Gender.NEUTRAL, db_default=Gender.NEUTRAL, blank=True,
        help_text=_("For texts that change with gender in some languages, such as Spanish "
                    "«Bienvenido» or «Bienvenida»."),
    )
    # Action name -> list of key combos, e.g. {"build_road": ["KeyR"]}. Empty = client defaults.
    keybindings = models.JSONField(_("key bindings"), default=dict, blank=True)
    # Client preferences such as {"renderer": "2d", "palette": "default"}.
    ui_prefs = models.JSONField(_("interface preferences"), default=dict, blank=True)

    @property
    def public_name(self) -> str:
        return self.display_name or self.username

    @property
    def is_developer(self) -> bool:
        """May open the developer panel (see settings.DEVELOPER_USERNAMES)."""
        return self.is_active and self.username.lower() in settings.DEVELOPER_USERNAMES
