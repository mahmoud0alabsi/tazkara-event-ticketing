from django import forms
from django.utils.translation import gettext_lazy as _


class RejectionReasonForm(forms.Form):
    rejection_reason = forms.CharField(
        label=_("Rejection reason"), widget=forms.Textarea
    )
