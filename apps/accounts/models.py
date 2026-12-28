from django.contrib.auth.models import AbstractUser
from django.utils.translation import gettext_lazy as _

from apps.accounts.fields import LowercaseEmailField
from apps.accounts.managers import UserManager


class User(AbstractUser):
    """A user who logs in with an email address instead of a username."""

    username = None
    email = LowercaseEmailField(_("email address"), unique=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = UserManager()
