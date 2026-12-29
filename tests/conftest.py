import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def clear_cache():
    """Rate limit counters must not carry over from one test to another."""
    cache.clear()
