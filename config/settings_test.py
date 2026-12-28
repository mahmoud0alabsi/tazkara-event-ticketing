"""Test settings: safe environment values, then the real settings.

The values are assigned, not defaulted, so tests never pick up a developer's
.env file or shell variables.
"""

import os

os.environ.update(
    READ_DOT_ENV="false",
    SECRET_KEY="test-only-secret-key-not-for-real-use-0123456789abcdef",
    DEBUG="false",
    ALLOWED_HOSTS="localhost",
    SECURE_COOKIES="true",
    DATABASE_URL="sqlite://:memory:",
)

from config.settings import *  # noqa: E402, F403
