from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Lower
from django.utils.translation import gettext_lazy as _

from .fields import LowercaseEmailField
from .managers import UserManager


class User(AbstractUser):
    """A user who logs in with an email address, stored in lowercase."""

    username = None
    first_name = None
    last_name = None
    # Long enough for any former first and last name joined by a space.
    full_name = models.CharField(_("full name"), max_length=301, blank=True)
    email = LowercaseEmailField(
        _("email address"),
        unique=True,
        error_messages={"unique": _("A user with that email already exists.")},
    )

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = UserManager()

    class Meta(AbstractUser.Meta):
        constraints = [
            models.UniqueConstraint(
                Lower("email"),
                name="accounts_user_email_ci_unique",
                violation_error_message=_("A user with that email already exists."),
            ),
        ]

    @property
    def organizer_status(self):
        """Status of the organizer application, or None if the user never applied."""
        application = getattr(self, "organizer_profile", None)
        return application.status if application else None

    @property
    def is_organizer(self):
        # Imported late: that app builds on this one.
        from apps.organizers.models import OrganizerStatus

        return self.organizer_status == OrganizerStatus.APPROVED

    def get_full_name(self):
        return self.full_name

    def get_short_name(self):
        return self.full_name

    def save(self, *args, **kwargs):
        self.email = type(self).objects.normalize_email(self.email)
        super().save(*args, **kwargs)
