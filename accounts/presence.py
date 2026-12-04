"""Who is on the site now, for the developer panel.

``User.last_seen`` is stamped when a signed-in user loads a page (``LastSeenMiddleware``)
and while any of their sockets talks to the server (``LastSeenSocketMiddleware``: game,
lobby and social sockets all ping every few seconds). The write is one conditional UPDATE,
done at most once every ``LAST_SEEN_EVERY_SECONDS`` per user, so busy players cost little.
"""
from datetime import datetime, timedelta

from channels.db import database_sync_to_async
from django.conf import settings
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.utils import timezone

from .models import User


def _every() -> timedelta:
    return timedelta(seconds=settings.LAST_SEEN_EVERY_SECONDS)


def touch(user_id: int, now: datetime | None = None) -> None:
    """Stamp last_seen, unless it was stamped less than LAST_SEEN_EVERY_SECONDS ago."""
    now = now or timezone.now()
    (User.objects.filter(pk=user_id).filter(Q(last_seen__isnull=True) | Q(last_seen__lt=now - _every()))
     .update(last_seen=now))


def online_users(now: datetime | None = None):
    """Users heard from in the last ONLINE_WINDOW_SECONDS."""
    now = now or timezone.now()
    return User.objects.filter(last_seen__gte=now - timedelta(seconds=settings.ONLINE_WINDOW_SECONDS))


class LastSeenMiddleware:
    """HTTP: stamp signed-in users. Goes after AuthenticationMiddleware."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            now = timezone.now()
            if user.last_seen is None or user.last_seen < now - _every():
                touch(user.pk, now)
                user.last_seen = now
        return self.get_response(request)


class LastSeenSocketMiddleware:
    """WebSockets: stamp the user on connect and on messages, at most once a minute per socket.

    Sits inside channels' AuthMiddlewareStack, so ``scope["user"]`` is already resolved.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        user = scope.get("user")
        user_id = user.pk if user is not None and user.is_authenticated else None
        if user_id is None:
            return await self.app(scope, receive, send)
        last: list[datetime | None] = [None]

        async def receive_and_stamp():
            message = await receive()
            if message.get("type") in ("websocket.connect", "websocket.receive"):
                now = timezone.now()
                if last[0] is None or last[0] < now - _every():
                    last[0] = now
                    await database_sync_to_async(touch)(user_id, now)
            return message

        return await self.app(scope, receive_and_stamp, send)
