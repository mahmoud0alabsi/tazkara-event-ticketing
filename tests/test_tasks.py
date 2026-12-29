from apps.core.tasks import ping
from config import celery_app


def test_ping_returns_pong():
    assert celery_app.conf.task_always_eager
    assert ping.delay().get() == "pong"


def test_ping_is_registered_with_the_project_app():
    celery_app.loader.import_default_modules()

    assert ping.name in celery_app.tasks
