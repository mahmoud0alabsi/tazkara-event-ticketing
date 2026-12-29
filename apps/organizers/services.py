"""The rules of organizer applications, shared by the API and the Django admin."""

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import Conflict

from .models import OrganizerProfile, OrganizerStatus
from .tasks import send_organizer_decision_email


@transaction.atomic
def apply(user, *, organization_name, contact_email, contact_phone):
    """Create the user's application, or resubmit a rejected one."""
    # There may be no application to lock yet, so lock its owner.
    get_user_model().objects.select_for_update().get(pk=user.pk)
    application = OrganizerProfile.objects.select_for_update().filter(user=user).first()
    if application is None:
        application = OrganizerProfile(user=user)
    elif application.status != OrganizerStatus.REJECTED:
        raise Conflict(f"Your application is already {application.status}.")

    application.organization_name = organization_name
    application.contact_email = contact_email
    application.contact_phone = contact_phone
    application.status = OrganizerStatus.PENDING
    application.submitted_at = timezone.now()
    application.decided_at = None
    application.decided_by = None
    application.rejection_reason = ""
    application.save()
    return application


def approve(application_id, decided_by):
    """Approve a pending application."""
    return _decide(application_id, decided_by, OrganizerStatus.APPROVED)


def reject(application_id, decided_by, rejection_reason):
    """Reject a pending application."""
    return _decide(
        application_id, decided_by, OrganizerStatus.REJECTED, rejection_reason
    )


@transaction.atomic
def _decide(application_id, decided_by, status, rejection_reason=""):
    """Raises OrganizerProfile.DoesNotExist, or Conflict if already decided."""
    application = OrganizerProfile.objects.select_for_update().get(pk=application_id)
    if application.status != OrganizerStatus.PENDING:
        raise Conflict(f"This application is already {application.status}.")

    application.status = status
    application.decided_at = timezone.now()
    application.decided_by = decided_by
    application.rejection_reason = rejection_reason
    application.save(
        update_fields=["status", "decided_at", "decided_by", "rejection_reason"]
    )

    # A named function: Django's logging of a robust callback needs its __qualname__.
    def queue_email():
        send_organizer_decision_email.delay(
            application.pk, str(status), rejection_reason
        )

    # Robust: a queue that is down must not turn a saved decision into an error.
    transaction.on_commit(queue_email, robust=True)
    return application
