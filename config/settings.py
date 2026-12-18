"""Django settings for the UniEnabler API.

On your computer: SQLite file `db.sqlite3`, DEBUG on.
On Render: Neon Postgres from DATABASE_URL, DEBUG off. Render sets the RENDER variable.
"""
import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
ON_RENDER = "RENDER" in os.environ

DEBUG = os.environ.get("DJANGO_DEBUG", "0" if ON_RENDER else "1") == "1"

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or ("dev-only-not-secret" if DEBUG else "")
if not SECRET_KEY:
    raise ImproperlyConfigured("Set DJANGO_SECRET_KEY when DEBUG is off.")

ALLOWED_HOSTS = ["localhost", "127.0.0.1", "10.0.2.2"]  # 10.0.2.2 = this computer, seen from the Android emulator
if os.environ.get("RENDER_EXTERNAL_HOSTNAME"):
    ALLOWED_HOSTS.append(os.environ["RENDER_EXTERNAL_HOSTNAME"])
ALLOWED_HOSTS += [h for h in os.environ.get("EXTRA_ALLOWED_HOSTS", "").split(",") if h]

# The admin site is on for your computer only, unless you switch it on online on purpose.
ADMIN_ENABLED = os.environ.get("ADMIN_ENABLED", "1" if DEBUG else "0") == "1"

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "accounts",
    "core",
]

# Accounts sign in with email (accounts.User). Set before the first accounts migration.
AUTH_USER_MODEL = "accounts.User"

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "core.middleware.RateLimitMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.middleware.NoStoreMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

# Database. Online it MUST be Postgres: Render wipes its own disk on every deploy,
# so a SQLite file there would lose every task.
if ON_RENDER and not os.environ.get("DATABASE_URL"):
    raise ImproperlyConfigured("Set DATABASE_URL to the Neon Postgres link.")
DATABASES = {
    "default": dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=600,
        conn_health_checks=True,
    )
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "en-sg"
TIME_ZONE = "Asia/Singapore"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"

# The API: no trailing slashes (/api/activities, like the Node API), and bodies up to 32 KB.
APPEND_SLASH = False
DATA_UPLOAD_MAX_MEMORY_SIZE = 32768

# Rate limits per IP address, per minute (core.middleware.RateLimitMiddleware). 0 switches a limit off.
RATE_LIMIT_PER_MINUTE = int(os.environ.get("RATE_LIMIT_PER_MINUTE", "120"))
RATE_LIMIT_WRITES_PER_MINUTE = int(os.environ.get("RATE_LIMIT_WRITES_PER_MINUTE", "30"))

# Sign-in limits per IP, per minute (accounts.ratelimits). 0 switches a limit off.
AUTH_RATE_LIMITS = {
    "login": int(os.environ.get("AUTH_RATE_LIMIT_LOGIN", "10")),
    "refresh": int(os.environ.get("AUTH_RATE_LIMIT_REFRESH", "10")),
    "register": int(os.environ.get("AUTH_RATE_LIMIT_REGISTER", "5")),
}

# Signs access tokens. Falls back to DJANGO_SECRET_KEY; set JWT_SIGNING_KEY online to keep them apart.
JWT_SIGNING_KEY = os.environ.get("JWT_SIGNING_KEY") or SECRET_KEY

# The phone app sends no cookies, so any origin may call the API.
CORS_ALLOW_ALL_ORIGINS = True
from corsheaders.defaults import default_headers  # noqa: E402
CORS_ALLOW_HEADERS = (*default_headers, "x-device-id", "idempotency-key")

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 3600  # short on purpose while it's a prototype

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
