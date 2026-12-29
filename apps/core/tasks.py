from celery import shared_task


@shared_task
def ping():
    """Proves that a worker picks up tasks and returns results."""
    return "pong"
