from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail

from .models import OrganizerProfile, OrganizerStatus


# OSError covers connection failures and every smtplib error.
@shared_task(
    ignore_result=True,
    autoretry_for=(OSError,),
    retry_backoff=True,
    max_retries=5,
)
def send_organizer_decision_email(application_id, status, rejection_reason):
    """Tell the applicant about a decision, at their account's address.

    The decision is passed in, as the application may have been resubmitted since.
    """
    application = (
        OrganizerProfile.objects.select_related("user")
        .filter(pk=application_id)
        .first()
    )
    if application is None:
        return
    if status == OrganizerStatus.APPROVED:
        subject = "Your Tazkara organizer application was approved"
        body = "Your application to be an organizer on Tazkara was approved.\n"
    else:
        subject = "Your Tazkara organizer application was rejected"
        body = (
            "Your application to be an organizer on Tazkara was rejected.\n\n"
            f"Reason: {rejection_reason}\n\n"
            "You can correct your application and submit it again.\n"
        )
    send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [application.user.email])
