"""Django settings. Values that differ per environment come from env variables."""

from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()

# Real environment variables win over .env.
if env.bool("READ_DOT_ENV", default=True) and (BASE_DIR / ".env").is_file():
    env.read_env(BASE_DIR / ".env")

# Read raw: env.str() treats a leading "$" as a reference to another variable,
# and a generated key may start with one.
SECRET_KEY = env.ENVIRON.get("SECRET_KEY", "")
if not SECRET_KEY.strip():
    raise ImproperlyConfigured("Set the SECRET_KEY environment variable.")

DEBUG = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = [
    host.strip() for host in env.list("ALLOWED_HOSTS", default=[]) if host.strip()
]

# Only turn these off for local development over plain HTTP. A blank value counts as
# unset, and a typo stops startup: env.bool() would read either one as false.
secure_cookies = env.ENVIRON.get("SECURE_COOKIES", "").strip().lower() or "true"
BOOLEAN_WORDS = {
    **dict.fromkeys(("true", "1", "yes", "on"), True),
    **dict.fromkeys(("false", "0", "no", "off"), False),
}
if secure_cookies not in BOOLEAN_WORDS:
    raise ImproperlyConfigured("SECURE_COOKIES must be true or false.")
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = BOOLEAN_WORDS[secure_cookies]

DATABASES = {"default": env.db("DATABASE_URL")}
# A blank URL or one without a scheme parses to an empty dict, and the app would
# start with Django's dummy database.
if "ENGINE" not in DATABASES["default"]:
    raise ImproperlyConfigured("DATABASE_URL is blank or not a valid database URL.")

if DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3":
    name = DATABASES["default"]["NAME"]
    # With two slashes, the first part of the path is read as a host and ignored:
    # sqlite://data/db.sqlite3 would use another file, and sqlite://db.sqlite3 an
    # in-memory database that loses all data on restart.
    accidental_memory = (
        name == ":memory:" and env.ENVIRON["DATABASE_URL"] != "sqlite://:memory:"
    )
    if DATABASES["default"].get("HOST") or accidental_memory:
        raise ImproperlyConfigured(
            "DATABASE_URL: a SQLite file path needs three slashes, "
            "as in sqlite:///db.sqlite3."
        )
    # Anchor relative paths to the project, not to the current directory.
    if name != ":memory:" and not name.startswith("file:"):
        DATABASES["default"]["NAME"] = str(BASE_DIR / name)
    # Take the write lock when a transaction starts, so concurrent writers wait
    # for the busy timeout instead of failing with "database is locked".
    DATABASES["default"].setdefault("OPTIONS", {}).setdefault(
        "transaction_mode", "IMMEDIATE"
    )

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "apps.core",
    "apps.accounts",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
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
            ],
        },
    },
]

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{name}"}
    for name in (
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    )
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
    "TEST_REQUEST_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}
