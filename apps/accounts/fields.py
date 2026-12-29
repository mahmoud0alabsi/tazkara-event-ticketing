from django.db import models

from .managers import UserManager


class LowercaseEmailField(models.EmailField):
    """An email field that normalises values in lookups as well as writes."""

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if value is None:
            return None
        return UserManager.normalize_email(value)
