from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class OrganizerStatus(models.TextChoices):
    PENDING = "pending", _("Pending")
    APPROVED = "approved", _("Approved")
    REJECTED = "rejected", _("Rejected")


class OrganizerProfile(models.Model):
    """A user's application to be an organizer, and the latest decision on it.

    Change the status through the services, so it is recorded and emailed.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="organizer_profile",
        verbose_name=_("user"),
    )
    organization_name = models.CharField(_("organization name"), max_length=200)
    contact_email = models.EmailField(_("contact email"), max_length=254)
    contact_phone = models.CharField(_("contact phone"), max_length=32)
    status = models.CharField(
        _("status"),
        max_length=8,
        choices=OrganizerStatus.choices,
        default=OrganizerStatus.PENDING,
    )
    submitted_at = models.DateTimeField(_("submitted at"), default=timezone.now)
    decided_at = models.DateTimeField(_("decided at"), null=True, blank=True)
    # Protected, so that the record of who decided cannot disappear.
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("decided by"),
    )
    rejection_reason = models.TextField(_("rejection reason"), blank=True)

    class Meta:
        verbose_name = _("organizer application")
        verbose_name_plural = _("organizer applications")
        ordering = ["submitted_at", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    status=OrganizerStatus.PENDING, decided_at__isnull=True
                )
                | (
                    ~models.Q(status=OrganizerStatus.PENDING)
                    & models.Q(decided_at__isnull=False)
                ),
                name="organizers_decided_at_matches_status",
            ),
        ]

    def __str__(self):
        return self.organization_name
