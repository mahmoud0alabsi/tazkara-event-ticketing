"""Checks that the services the app depends on are reachable."""

import logging

from django.conf import settings
from django.db import Error, connection
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

logger = logging.getLogger(__name__)

REDIS_TIMEOUT_SECONDS = 2


def check_database():
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Error:
        logger.warning("Database health check failed.", exc_info=True)
        return False
    return True


def check_redis():
    try:
        with Redis.from_url(
            settings.REDIS_URL,
            socket_connect_timeout=REDIS_TIMEOUT_SECONDS,
            socket_timeout=REDIS_TIMEOUT_SECONDS,
            # Fail on the first error; the default retries would delay the answer.
            retry=Retry(NoBackoff(), 0),
        ) as client:
            client.ping()
    except RedisError:
        logger.warning("Redis health check failed.", exc_info=True)
        return False
    return True
