"""Safe test values, then the real settings.

Assigned outright so a developer's .env or shell cannot change test results.
The one exception is opting in to real services with TEST_DATABASE_URL and
TEST_REDIS_URL, as CI does. Unset or blank means SQLite and no Redis.
"""

import os

os.environ["SECRET_KEY"] = "test-only-secret-key-not-used-anywhere-else-0123456789"
os.environ["DEBUG"] = "false"
os.environ["ALLOWED_HOSTS"] = "localhost,127.0.0.1"
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or "sqlite://:memory:"
os.environ["REDIS_URL"] = os.environ.get("TEST_REDIS_URL") or "redis://localhost:6379/0"
os.environ["CELERY_TASK_ALWAYS_EAGER"] = "true"
os.environ["CORS_ALLOWED_ORIGINS"] = ""
os.environ["CURRENCY"] = "usd"

os.environ["DEFAULT_FROM_EMAIL"] = "noreply@tazkara.test"
os.environ["FRONTEND_URL"] = "http://front.example"
os.environ["NUM_PROXIES"] = "0"

from config.settings import *  # noqa: E402,F403

# Rate limits are counted in memory, so tests need no Redis.
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
