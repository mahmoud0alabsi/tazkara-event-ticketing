from django.contrib import admin, messages
from django.contrib.admin import helpers
from django.template.response import TemplateResponse
from django.utils.translation import gettext_lazy as _

from apps.core.exceptions import Conflict

from . import services
from .forms import RejectionReasonForm
from .models import OrganizerProfile

# Set by the services only, so that every decision is recorded and emailed.
DECISION_FIELDS = (
    "status",
    "submitted_at",
    "decided_at",
    "decided_by",
    "rejection_reason",
)


@admin.register(OrganizerProfile)
class OrganizerProfileAdmin(admin.ModelAdmin):
    list_display = (
        "organization_name",
        "user",
        "status",
        "submitted_at",
        "decided_at",
        "decided_by",
    )
    list_filter = ("status",)
    list_select_related = ("user", "decided_by")
    search_fields = ("organization_name", "contact_email", "user__email")
    autocomplete_fields = ("user",)
    actions = ("approve_applications", "reject_applications")

    def get_readonly_fields(self, request, obj=None):
        return DECISION_FIELDS if obj is None else ("user", *DECISION_FIELDS)

    def save_model(self, request, obj, form, change):
        if change:
            # An edit form left open must not undo a decision made meanwhile.
            obj.save(update_fields=form.changed_data)
        else:
            obj.save()

    @admin.action(description=_("Approve selected applications"))
    def approve_applications(self, request, queryset):
        # The ticked rows, as a list filter may hide ones decided meanwhile. With
        # "select all" across pages, only the queryset has them all.
        if request.POST.get("select_across") == "1":
            selected = list(queryset.values_list("pk", flat=True))
        else:
            selected = request.POST.getlist(helpers.ACTION_CHECKBOX_NAME)
        approved = 0
        for pk in selected:
            try:
                services.approve(pk, request.user)
            except (Conflict, OrganizerProfile.DoesNotExist):
                continue
            approved += 1
        self._report(request, "Approved", approved, len(selected) - approved)

    @admin.action(description=_("Reject selected applications"))
    def reject_applications(self, request, queryset):
        """Ask for a reason first, then reject them all with it."""
        if request.POST.get("post"):
            form = RejectionReasonForm(request.POST)
            if form.is_valid():
                # Not the queryset: a list filter may hide rows decided meanwhile.
                selected = request.POST.getlist(helpers.ACTION_CHECKBOX_NAME)
                rejected = 0
                for pk in selected:
                    try:
                        services.reject(pk, request.user, **form.cleaned_data)
                    except (Conflict, OrganizerProfile.DoesNotExist):
                        continue
                    rejected += 1
                self._report(request, "Rejected", rejected, len(selected) - rejected)
                return None
        else:
            form = RejectionReasonForm()

        context = {
            **self.admin_site.each_context(request),
            "title": _("Reject applications"),
            "opts": self.model._meta,
            "applications": queryset,
            "form": form,
            "action_checkbox_name": helpers.ACTION_CHECKBOX_NAME,
        }
        return TemplateResponse(
            request,
            "admin/organizers/organizerprofile/reject_selected.html",
            context,
        )

    def _report(self, request, verb, decided, skipped):
        message = f"{verb} {decided} application(s)."
        if skipped:
            message += f" Skipped {skipped} already decided or deleted."
        self.message_user(
            request, message, messages.WARNING if skipped else messages.SUCCESS
        )
