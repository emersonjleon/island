import secrets

from django.conf import settings
from django.db import models
from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from .presets import CUSTOM, preset_label

# No 0/O, 1/I/L: codes are read aloud and typed by players.
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
CODE_LENGTH = 5

# Player colours offered in the lobby, in seat-picking order. The engine only stores the name.
COLOURS = [
    ("red", _("Red")),
    ("blue", _("Blue")),
    ("white", _("White")),
    ("orange", _("Orange")),
    ("green", _("Green")),
    ("brown", _("Brown")),
    ("purple", _("Purple")),
    ("teal", _("Teal")),
    ("pink", _("Pink")),
    ("yellow", _("Yellow")),
    ("black", _("Black")),
    ("navy", _("Navy")),
]
COLOUR_VALUES = [c for c, _label in COLOURS]

# Computer players. The level names are the keys of engine.ai.levels.LEVELS.
BOT_LEVELS = [
    ("easy", _("Easy")),
    ("medium", _("Medium")),
    ("hard", _("Hard")),
    ("extra_hard", _("Extra hard")),
]
# Names given to bots in seat-adding order (the same in every language).
BOT_NAMES = ["Ada", "Bruno", "Clara", "Diego", "Elena", "Felix", "Gala", "Hugo", "Iris", "Jonas", "Kira", "Lucas"]


def new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


class GameStatus(models.TextChoices):
    LOBBY = "LOBBY", _("Waiting for players")
    STARTING = "STARTING", _("Starting")
    RUNNING = "RUNNING", _("Running")
    FINISHED = "FINISHED", _("Finished")
    ABORTED = "ABORTED", _("Cancelled")


class Game(models.Model):
    code = models.CharField(max_length=CODE_LENGTH, unique=True, editable=False)
    host = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="hosted_games")
    status = models.CharField(max_length=10, choices=GameStatus.choices, default=GameStatus.LOBBY, db_index=True)
    preset = models.CharField(max_length=32, default="classic")
    # What the host chose on top of the preset (differences only).
    overrides = models.JSONField(default=dict, blank=True)
    # The full validated settings, written at start; empty while in the lobby.
    settings = models.JSONField(default=dict, blank=True)
    settings_schema_version = models.PositiveIntegerField(null=True, blank=True)
    seed = models.BigIntegerField(null=True, blank=True)
    engine_version = models.CharField(max_length=20, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    # A story mission being played (an id of engine.story), empty for ordinary games.
    mission = models.CharField(max_length=8, blank=True, default="", db_default="")
    # The game started from this one with "Play again" (same settings, players invited back).
    rematch = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.code

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = self._unused_code()
        super().save(*args, **kwargs)

    @staticmethod
    def _unused_code() -> str:
        while True:
            code = new_code()
            if not Game.objects.filter(code=code).exists():
                return code

    @property
    def is_customized(self) -> bool:
        """True when the host changed rules on top of the game type (the table size does not count)."""
        players = {k: v for k, v in (self.overrides.get("players") or {}).items() if k != "max"}
        return bool(players) or any(k != "players" for k in self.overrides)

    @property
    def preset_label(self):
        label = preset_label(self.preset)
        if self.is_customized and self.preset != CUSTOM:
            return format_lazy(_("{type} (custom)"), type=label)
        return label

    @property
    def group_name(self) -> str:
        return f"lobby.{self.code}"

    @property
    def is_open(self) -> bool:
        return self.status == GameStatus.LOBBY


class GamePlayer(models.Model):
    game = models.ForeignKey(Game, on_delete=models.CASCADE, related_name="players")
    # Null for a computer player (bot_level is then set).
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="game_seats", null=True, blank=True
    )
    bot_level = models.CharField(max_length=10, choices=BOT_LEVELS, blank=True)
    bot_name = models.CharField(max_length=32, blank=True)
    # Assigned at start (0..n-1, following settings.players.seat_order); null in the lobby.
    seat = models.PositiveSmallIntegerField(null=True, blank=True)
    colour = models.CharField(max_length=16, choices=COLOURS)
    ready = models.BooleanField(default=False)
    joined_at = models.DateTimeField(auto_now_add=True)
    final_points = models.PositiveSmallIntegerField(null=True, blank=True)
    is_winner = models.BooleanField(default=False)

    class Meta:
        ordering = ["joined_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["game", "user"], name="lobby_one_seat_per_user"),
            models.UniqueConstraint(fields=["game", "colour"], name="lobby_unique_colour"),
            models.UniqueConstraint(
                fields=["game", "seat"], condition=models.Q(seat__isnull=False), name="lobby_unique_seat"
            ),
            models.CheckConstraint(
                condition=models.Q(user__isnull=False, bot_level="")
                | (models.Q(user__isnull=True) & ~models.Q(bot_level="")),
                name="lobby_person_or_bot",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.game.code}:{self.display_name}"

    @property
    def is_bot(self) -> bool:
        return self.user_id is None

    @property
    def display_name(self) -> str:
        """The name shown in the lobby and in the game."""
        return f"{self.bot_name} (bot)" if self.is_bot else self.user.public_name


SAVED_NAME_LENGTH = 40


class SavedSettings(models.Model):
    """A player's own named game settings: a game type and the changes on top."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_settings")
    name = models.CharField(max_length=SAVED_NAME_LENGTH)
    preset = models.CharField(max_length=32, default="classic")
    overrides = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "id"]
        constraints = [models.UniqueConstraint(fields=["owner", "name"], name="lobby_saved_settings_unique_name")]

    def __str__(self) -> str:
        return f"{self.owner_id}:{self.name}"

    @property
    def preset_label(self):
        return preset_label(self.preset)


class PremiumGuest(models.Model):
    """Premium mode: someone a premium host lets into all their premium games (``PREMIUM_FIXED_GUESTS``)."""

    host = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="premium_guests")
    guest = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="premium_hosts")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [models.UniqueConstraint(fields=["host", "guest"], name="lobby_premium_guest_unique")]

    def __str__(self) -> str:
        return f"{self.host_id}->{self.guest_id}"


class GuestInvite(models.Model):
    """Premium mode: a single invite into one premium game (``PREMIUM_MONTHLY_INVITES`` a month).

    ``used_at`` is set when the guest takes the seat; that spends the invite in that month,
    unless the game is cancelled (aborted) before it starts.
    """

    host = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="guest_invites_sent")
    guest = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="guest_invites")
    game = models.ForeignKey(Game, on_delete=models.CASCADE, related_name="guest_invites")
    created_at = models.DateTimeField(auto_now_add=True)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [models.UniqueConstraint(fields=["game", "guest"], name="lobby_guest_invite_unique")]

    def __str__(self) -> str:
        return f"{self.game_id}:{self.guest_id}"
