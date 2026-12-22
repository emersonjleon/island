"""Settings shared by every environment. Environment files import * from here."""
import os
from pathlib import Path

from django.utils.translation import gettext_lazy as _

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-only-insecure-key")
DEBUG = False
ALLOWED_HOSTS: list[str] = [h for h in env("DJANGO_ALLOWED_HOSTS").split(",") if h]

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "channels",
    "common",
    "accounts",
    "lobby",
    "gamehost",
    "gameplay",
    "chat",
    "story",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "accounts.middleware.UserLocaleMiddleware",
    "accounts.presence.LastSeenMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.template.context_processors.i18n",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "island"),
        "USER": env("POSTGRES_USER", "island"),
        "PASSWORD": env("POSTGRES_PASSWORD", "island"),
        "HOST": env("POSTGRES_HOST", "localhost"),
        "PORT": env("POSTGRES_PORT", "5432"),
    }
}

REDIS_URL = env("REDIS_URL", "redis://localhost:6379/0")
# channels_redis waits up to 5 s for a message (BZPOPMIN timeout); redis-py 8 also
# defaults to a 5 s socket timeout, so an idle consumer could die with
# "TimeoutError: Timeout reading from ..." and drop the WebSocket. Keep the socket
# timeout well above the blocking wait.
REDIS_SOCKET_TIMEOUT_S = int(env("REDIS_SOCKET_TIMEOUT_S", "30"))
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {"hosts": [{"address": REDIS_URL, "socket_timeout": REDIS_SOCKET_TIMEOUT_S}]},
    }
}

AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "home"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en"
LANGUAGES = [
    ("en", _("English")),
    ("es", _("Español")),
    ("zh-hans", _("简体中文")),
]
LOCALE_PATHS = [BASE_DIR / "locale"]
USE_I18N = True
TIME_ZONE = "UTC"
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

# Vite writes the client bundle and its manifest here (see frontend/vite.config.ts).
VITE_DEV_SERVER = env("VITE_DEV_SERVER")
VITE_MANIFEST_PATH = BASE_DIR / "static" / "dist" / ".vite" / "manifest.json"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

DEFAULT_FROM_EMAIL = env("DJANGO_DEFAULT_FROM_EMAIL", "no-reply@localhost")

# Usernames that see the developer panel (registered users and platform statistics).
# Comma-separated list in DEVELOPER_USERNAMES overrides the default.
DEVELOPER_USERNAMES: list[str] = [
    u.strip().lower() for u in env("DEVELOPER_USERNAMES", "emersonleon,emer2").split(",") if u.strip()
]
# Developer panel figures. A user counts as online when the site heard from them (a page
# or a socket message) in the last ONLINE_WINDOW_SECONDS; last_seen is written at most
# once every LAST_SEEN_EVERY_SECONDS per user. Finished games longer than
# DEV_LONGEST_GAME_MAX_MINUTES (left open by mistake) are left out of "longest game".
ONLINE_WINDOW_SECONDS = 300
LAST_SEEN_EVERY_SECONDS = 60
DEV_LONGEST_GAME_MAX_MINUTES = 4000

# Premium mode (docs/AGES_DESIGN.md, "Modo premium"). While PREMIUM_FOR_ALL is on,
# everyone is premium and nothing changes for anyone; turn it off (PREMIUM_FOR_ALL=0)
# to switch the mode on without touching code. Free hosts may create the free game
# types with at most PREMIUM_FREE_MAX_PLAYERS seats and no changed rules.
PREMIUM_FOR_ALL = env_bool("PREMIUM_FOR_ALL", True)
PREMIUM_FREE_PRESETS: tuple[str, ...] = ("classic", "blitz")
PREMIUM_FREE_MAX_PLAYERS = 4
# A free player joins a premium game only invited by its host: each premium host has
# up to PREMIUM_FIXED_GUESTS people who may join all their games, plus
# PREMIUM_MONTHLY_INVITES single invites per calendar month (spent when the guest takes
# the seat; given back if that game is cancelled before it starts).
PREMIUM_FIXED_GUESTS = 3
PREMIUM_MONTHLY_INVITES = 15
