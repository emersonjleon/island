"""Database side of the game host (synchronous ORM; the runner calls it through threads)."""
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from engine import codec
from engine import game as engine
from engine.ai.driver import BotDriver
from engine.ai.levels import DEFAULT_LEVEL, LEVELS, make_level_bot
from engine.settings import GameSettings
from engine.sim.runner import CommandRecord, resume
from engine.state import SeatInfo
from engine.story import load_mission
from lobby.models import Game, GamePlayer, GameStatus
from story.services import record_result

from . import conf
from .core import GameCore
from .models import GameCommand, GameSnapshot


def seats_for(game: Game) -> list[SeatInfo]:
    players = game.players.select_related("user").exclude(seat=None).order_by("seat")
    return [SeatInfo(seat=p.seat, user_id=p.user_id, name=p.display_name, colour=p.colour,
                     host=p.user_id is not None and p.user_id == game.host_id) for p in players]


def bots_for(game: Game, start_ms: int) -> BotDriver:
    """The computer players of a started game. Each bot's seed comes from the game seed and its seat."""
    rows = game.players.filter(user=None).exclude(seat=None).order_by("seat")
    bots = [
        make_level_bot(p.bot_level if p.bot_level in LEVELS else DEFAULT_LEVEL, p.seat, (game.seed or 0) + p.seat)
        for p in rows
    ]
    return BotDriver(bots, start_ms)


def host_limits() -> dict[str, int | None]:
    """The game host's housekeeping limits (see ``GameCore``)."""
    return {"idle_resign_ms": conf.get("IDLE_RESIGN_MS"), "max_game_ms": conf.get("MAX_GAME_MS")}


def create_core(game: Game) -> GameCore:
    """Build the initial state of a STARTING game, store the start snapshot and set RUNNING."""
    settings = GameSettings.model_validate(game.settings)
    mission = load_mission(game.mission) if game.mission else None
    state, _events = engine.new_game(settings, seats_for(game), game.seed, mission=mission)
    core = GameCore(game.pk, state, bots=bots_for(game, state.now_ms), **host_limits())
    with transaction.atomic():
        save_snapshot(core, GameSnapshot.Kind.START)
        Game.objects.filter(pk=game.pk).update(status=GameStatus.RUNNING, started_at=timezone.now())
    return core


def restore_core(game: Game) -> GameCore:
    """Latest snapshot plus the commands logged after it (deterministic replay)."""
    snap = GameSnapshot.objects.filter(game=game).order_by("-cmd_seq", "-id").first()
    if snap is None:
        raise LookupError(f"game {game.code} has no snapshot")
    rows = list(GameCommand.objects.filter(game=game, cmd_seq__gt=snap.cmd_seq).order_by("cmd_seq"))
    state = resume(snap.state, [CommandRecord(r.game_ms, r.seat, r.payload) for r in rows])
    cmd_seq = rows[-1].cmd_seq if rows else snap.cmd_seq
    return GameCore(game.pk, state, cmd_seq=cmd_seq, seqs=dict(snap.seqs), bots=bots_for(game, state.now_ms),
                    **host_limits())


def load_finished_core(game_id: int) -> GameCore | None:
    """The final position of a FINISHED game (from its end snapshot), or None for any other game."""
    game = Game.objects.filter(pk=game_id, status=GameStatus.FINISHED).first()
    return restore_core(game) if game is not None else None


def flush_commands(core: GameCore) -> int:
    pending = core.take_pending()
    GameCommand.objects.bulk_create(
        GameCommand(game_id=core.game_id, cmd_seq=n, game_ms=rec.at, seat=rec.seat, payload=rec.payload)
        for n, rec in pending
    )
    return len(pending)


@transaction.atomic
def save_snapshot(core: GameCore, kind: str) -> GameSnapshot:
    flush_commands(core)
    snap = GameSnapshot.objects.create(
        game_id=core.game_id, kind=kind, cmd_seq=core.cmd_seq, game_ms=core.state.now_ms,
        state=codec.dump(core.state), state_hash=codec.state_hash(core.state), seqs=dict(core.seqs),
    )
    core.rolls_since_snapshot = 0
    keep = conf.get("SNAPSHOTS_KEPT")
    old = GameSnapshot.objects.filter(game_id=core.game_id).order_by("-cmd_seq", "-id").values_list("id", flat=True)[keep:]
    GameSnapshot.objects.filter(id__in=list(old)).delete()
    return snap


@transaction.atomic
def finish_game(core: GameCore) -> None:
    """Write results to the seats, the final snapshot, and status FINISHED."""
    save_snapshot(core, GameSnapshot.Kind.END)
    state = core.state
    for p in state.players:
        GamePlayer.objects.filter(game_id=core.game_id, seat=p.seat).update(
            final_points=p.points, is_winner=(p.seat == state.winner)
        )
    game = Game.objects.select_related("host").get(pk=core.game_id)
    if game.mission:
        record_result(game, state)
    Game.objects.filter(pk=core.game_id).update(status=GameStatus.FINISHED, finished_at=timezone.now())


def abort_game(game_id: int) -> None:
    Game.objects.filter(pk=game_id, status=GameStatus.STARTING).update(status=GameStatus.ABORTED)


def abort_stale_starts() -> list[str]:
    """Cancel games left STARTING too long (the host was down); returns their lobby groups.

    Their players have long left the waiting page, so starting them now would only make a game
    nobody plays. ``started_at`` is the moment Start was pressed (``created_at`` for games
    started before that was recorded)."""
    limit = conf.get("START_TIMEOUT_S")
    if limit is None:
        return []
    cutoff = timezone.now() - timedelta(seconds=limit)
    stale = Game.objects.filter(status=GameStatus.STARTING).filter(
        Q(started_at__lt=cutoff) | Q(started_at=None, created_at__lt=cutoff))
    groups = []
    for game in stale:
        if Game.objects.filter(pk=game.pk, status=GameStatus.STARTING).update(status=GameStatus.ABORTED):
            groups.append(game.group_name)
    return groups


def games_to_take() -> tuple[list[int], list[int]]:
    """(STARTING game ids, RUNNING game ids) the host should own."""
    starting = list(Game.objects.filter(status=GameStatus.STARTING).values_list("id", flat=True))
    running = list(Game.objects.filter(status=GameStatus.RUNNING).values_list("id", flat=True))
    return starting, running


def get_game(game_id: int) -> Game | None:
    return Game.objects.filter(pk=game_id).first()
