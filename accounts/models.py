from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone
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
    # Premium until this day, included (empty: not premium). Given by hand in the admin for now.
    premium_until = models.DateField(_("premium until"), null=True, blank=True)
    # Last page or socket message from this user (see accounts.presence); empty: not since this field.
    last_seen = models.DateTimeField(_("last seen"), null=True, blank=True, editable=False)

    @property
    def public_name(self) -> str:
        return self.display_name or self.username

    @property
    def is_premium(self) -> bool:
        """May host premium games (see settings.PREMIUM_FOR_ALL and lobby.premium)."""
        if settings.PREMIUM_FOR_ALL:
            return True
        return self.premium_until is not None and self.premium_until >= timezone.localdate()

    @property
    def is_developer(self) -> bool:
        """May open the developer panel (see settings.DEVELOPER_USERNAMES)."""
        return self.is_active and self.username.lower() in settings.DEVELOPER_USERNAMES
