from django.db import models


class LowercaseEmailField(models.EmailField):
    """An email field that is lowercased on validation, save and lookup.

    Django calls to_python() from both clean() and get_prep_value(), which
    covers validation and query values.

    A database expression assigned to the field is saved as is, so its result
    is not lowercased. Wrap it in Lower() if it can produce capitals.
    """

    def to_python(self, value):
        value = super().to_python(value)
        return value if value is None else value.lower()

    def pre_save(self, model_instance, add):
        # Also update the instance, so it matches what is stored.
        value = super().pre_save(model_instance, add)
        if hasattr(value, "resolve_expression"):
            return value
        value = self.to_python(value)
        setattr(model_instance, self.attname, value)
        return value
