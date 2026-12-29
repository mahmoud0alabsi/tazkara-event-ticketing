"""Safe test values, then the real settings.

Assigned outright so a developer's .env or shell cannot change test results.
"""

import os

os.environ["SECRET_KEY"] = "test-only-secret-key-not-used-anywhere-else-0123456789"
os.environ["DEBUG"] = "false"
os.environ["ALLOWED_HOSTS"] = "localhost,127.0.0.1"
os.environ["DATABASE_URL"] = "sqlite://:memory:"
os.environ["REDIS_URL"] = "redis://localhost:6379/0"
os.environ["CELERY_TASK_ALWAYS_EAGER"] = "true"

from config.settings import *  # noqa: E402,F403
