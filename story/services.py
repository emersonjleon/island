"""Story mode: which missions are open to a player, starting one and keeping its result."""
from typing import Any

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from engine.codec import CODEC_VERSION
from engine.settings import CURRENT_SCHEMA_VERSION
from engine.state import GameState
from engine.story import BASE_PRESET, PLAYER_SEAT, available_missions, load_mission
from lobby.models import COLOUR_VALUES, Game, GamePlayer, GameStatus
from lobby.services import gamehost_channel

from .models import StoryProgress

RIVAL_NAMES = ("Voss",)
MISSIONS_PER_CHAPTER = 7


class StoryError(Exception):
    """A mission that does not exist (``unknown``) or is not open yet (``locked``)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def progress_of(user) -> dict[str, StoryProgress]:
    return {p.mission: p for p in user.story_progress.all()}


def unlocked(won: set[str] | dict[str, Any]) -> set[str]:
    """The missions won and the first one that is not: they are played in order."""
    out: set[str] = set()
    for mission_id in available_missions():
        out.add(mission_id)
        if mission_id not in won:
            break
    return out


def next_mission(mission_id: str) -> str | None:
    ids = available_missions()
    after = ids.index(mission_id) + 1
    return ids[after] if after < len(ids) else None


def _tell_host(message: dict[str, Any]) -> None:
    """Send a message to the game host once the transaction is saved."""
    transaction.on_commit(lambda: async_to_sync(get_channel_layer().send)(gamehost_channel(), message))


def _give_up(game: Game) -> None:
    """Leave a mission for another one. It could be paused for ever otherwise."""
    _tell_host({"type": "game.intent", "game_id": game.pk, "seat": PLAYER_SEAT, "cid": None,
                "payload": {"a": "resign"}, "reply_channel": None})


@transaction.atomic
def start_mission(user, mission_id: str) -> Game:
    """Start a mission for ``user``, or give back its game if it is under way.

    A player has one mission under way at a time: any other is given up."""
    if mission_id not in available_missions():
        raise StoryError("unknown")
    get_user_model().objects.select_for_update().get(pk=user.pk)        # one game per double click
    if mission_id not in unlocked(progress_of(user)):
        raise StoryError("locked")
    current = None
    for game in Game.objects.filter(host=user, status__in=[GameStatus.STARTING, GameStatus.RUNNING]).exclude(mission=""):
        if game.mission == mission_id:
            current = game
        else:
            _give_up(game)
    if current is not None:
        return current
    mission = load_mission(mission_id)
    game = Game.objects.create(
        host=user, mission=mission_id, preset=BASE_PRESET, overrides=mission.overrides, seed=mission.seed,
        settings=mission.settings.model_dump(mode="json"), settings_schema_version=CURRENT_SCHEMA_VERSION,
        engine_version=str(CODEC_VERSION), status=GameStatus.STARTING, started_at=timezone.now())
    GamePlayer.objects.create(game=game, user=user, seat=PLAYER_SEAT, colour=COLOUR_VALUES[0], ready=True)
    for i, level in enumerate(mission.bots):
        GamePlayer.objects.create(game=game, user=None, bot_level=level, bot_name=RIVAL_NAMES[i],
                                  seat=PLAYER_SEAT + 1 + i, colour=COLOUR_VALUES[1 + i], ready=True)
    _tell_host({"type": "game.start", "game_id": game.pk})
    return game


def record_result(game: Game, state: GameState) -> None:
    """Keep the best result of a mission that was won (called when its game ends)."""
    result = state.ext.get("mission") or {}
    if result.get("result") != "won":
        return
    took = state.finished_at if state.finished_at is not None else state.now_ms
    row, created = StoryProgress.objects.get_or_create(
        user=game.host, mission=game.mission, defaults={"stars": result["stars"], "best_ms": took})
    if not created and took < row.best_ms:
        row.stars, row.best_ms = max(row.stars, result["stars"]), took
        row.save(update_fields=["stars", "best_ms"])
