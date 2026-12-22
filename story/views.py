from typing import Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from engine.rules.mission import MAX_STARS
from engine.story import available_missions, load_mission
from lobby.models import Game, GameStatus

from . import services, texts

MS_PER_MINUTE = 60_000


def _mission_row(mission_id: str, words: dict[str, Any], progress: dict, open_now: set[str]) -> dict[str, Any]:
    mission = load_mission(mission_id)
    limit = mission.settings.victory.time_limit_ms
    won = progress.get(mission_id)
    return {
        "id": mission_id, "number": mission.number, "title": words["title"], "learn": words["learn"],
        "open": mission_id in open_now, "won": won is not None,
        "stars": [won is not None and n < won.stars for n in range(MAX_STARS)],
        "minutes": None if limit is None else limit // MS_PER_MINUTE, "rival": bool(mission.bots),
    }


@login_required
def story_map(request: HttpRequest) -> HttpResponse:
    """The four chapters with their missions; the chapters still being written say so."""
    words = texts.current()
    progress = services.progress_of(request.user)
    open_now = services.unlocked(progress)
    chapters = []
    for number, chapter in enumerate(words["chapters"], start=1):
        rows = [_mission_row(m, words["missions"][m], progress, open_now)
                for m in available_missions() if load_mission(m).chapter == number]
        chapters.append({**chapter, "number": number, "missions": rows})
    following = next((m for c in chapters for m in c["missions"] if m["open"] and not m["won"]), None)
    return render(request, "story/map.html", {
        "chapters": chapters, "following": following, "started": bool(progress),
        "won": len(progress), "total": len(available_missions()),
        "stars": sum(p.stars for p in progress.values()), "max_stars": MAX_STARS * len(available_missions())})


@login_required
@require_POST
def start(request: HttpRequest, mission_id: str) -> HttpResponse:
    try:
        game = services.start_mission(request.user, mission_id)
    except services.StoryError as exc:
        if exc.code == "locked":
            messages.error(request, _("Win the earlier missions first to open this one."))
        return redirect("story:map")
    return redirect("story:opening", code=game.code)


@login_required
def opening(request: HttpRequest, code: str) -> HttpResponse:
    """Waits for the game host to start the mission, then goes to the game."""
    game = get_object_or_404(Game.objects.exclude(mission=""), code=code.upper(), host=request.user)
    if game.status == GameStatus.STARTING:
        words = texts.current()["missions"].get(game.mission, {})
        return render(request, "story/opening.html", {"title": words.get("title", "")})
    if game.status == GameStatus.ABORTED:
        messages.error(request, _("The mission could not start. Please try again."))
        return redirect("story:map")
    return redirect("gameplay:play", code=game.code)
