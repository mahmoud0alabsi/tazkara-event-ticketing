from urllib.parse import urlencode

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from .models import EventStaff, EventStaffStatus
from .tokens import make_invite_token


# OSError covers connection failures and every smtplib error.
@shared_task(
    ignore_result=True,
    autoretry_for=(OSError,),
    retry_backoff=True,
    max_retries=5,
)
def send_staff_invite_email(staff_id):
    """Send the invitation link, unless the invitation is no longer open.

    Takes the id, not a token, so no token passes through Redis.
    """
    staff = (
        EventStaff.objects.select_related("event")
        .filter(
            pk=staff_id,
            status=EventStaffStatus.INVITED,
            expires_at__gt=timezone.now(),
        )
        .first()
    )
    if staff is None:
        return
    query = urlencode({"token": make_invite_token(staff)})
    send_mail(
        # The title stays out of the subject, where a line break would be refused.
        "You are invited to be door staff on Tazkara",
        f"You are invited to scan tickets for this event: {staff.event.title}\n\n"
        "To accept, open this link and sign in with this email address, "
        "registering first if you have no account:\n"
        f"{settings.FRONTEND_URL}/staff-invitation?{query}\n\n"
        f"The link works once, until {staff.expires_at:%Y-%m-%d %H:%M} UTC.\n"
        "If you did not expect this, ignore this email.\n",
        settings.DEFAULT_FROM_EMAIL,
        [staff.email],
    )
