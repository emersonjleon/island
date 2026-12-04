import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
django_asgi_app = get_asgi_application()

from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import AllowedHostsOriginValidator  # noqa: E402

from accounts.presence import LastSeenSocketMiddleware  # noqa: E402
from chat.routing import websocket_urlpatterns as chat_ws  # noqa: E402
from gameplay.routing import websocket_urlpatterns as gameplay_ws  # noqa: E402
from lobby.routing import websocket_urlpatterns as lobby_ws  # noqa: E402

application = ProtocolTypeRouter(
    {
        "http": django_asgi_app,
        "websocket": AllowedHostsOriginValidator(
            AuthMiddlewareStack(LastSeenSocketMiddleware(URLRouter([*lobby_ws, *gameplay_ws, *chat_ws])))
        ),
    }
)
