"""Managing organizer applications in the Django admin."""

import pytest
from django.contrib.admin import helpers
from django.contrib.auth.models import Permission
from django.contrib.messages import get_messages
from django.urls import reverse

from apps.accounts.models import User
from apps.organizers import services
from apps.organizers.models import OrganizerProfile, OrganizerStatus

pytestmark = pytest.mark.django_db

DETAILS = {
    "organization_name": "Cairo Nights",
    "contact_email": "hello@nights.example",
    "contact_phone": "+20 100 000 0000",
}
ACTIONS = ["approve_applications", "reject_applications"]
CHANGELIST = "admin:organizers_organizerprofile_changelist"


def staff_member(email, *codenames):
    user = User.objects.create_user(email, is_staff=True)
    user.user_permissions.set(
        Permission.objects.filter(
            content_type__app_label="organizers", codename__in=codenames
        )
    )
    return user


@pytest.fixture
def superuser():
    return User.objects.create_superuser("boss@x.com")


@pytest.fixture
def admin(client, superuser):
    client.force_login(superuser)
    return client


def make(email):
    return services.apply(User.objects.create_user(email), **DETAILS)


def run(client, action, applications, **data):
    return client.post(
        reverse(CHANGELIST),
        {
            "action": action,
            helpers.ACTION_CHECKBOX_NAME: [a.pk for a in applications],
            **data,
        },
    )


def change_url(application):
    return reverse("admin:organizers_organizerprofile_change", args=[application.pk])


def statuses():
    return list(OrganizerProfile.objects.values_list("status", flat=True))


def messages_of(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


def test_list_search_and_filter(admin):
    make("ann@x.com")

    response = admin.get(reverse(CHANGELIST), {"q": "ann@", "status": "pending"})

    assert response.status_code == 200
    assert len(response.context["cl"].result_list) == 1
    assert "Approve selected applications" in response.content.decode()
    assert "Reject selected applications" in response.content.decode()


def test_approve_action(
    admin, superuser, mailoutbox, django_capture_on_commit_callbacks
):
    selected = [make("ann@x.com"), make("bob@x.com")]
    untouched = make("cat@x.com")

    with django_capture_on_commit_callbacks(execute=True):
        response = run(admin, "approve_applications", selected)

    assert response.status_code == 302
    for application in selected:
        application.refresh_from_db()
        assert application.status == OrganizerStatus.APPROVED
        assert application.decided_by == superuser
        assert application.decided_at is not None
    untouched.refresh_from_db()
    assert untouched.status == OrganizerStatus.PENDING
    assert sorted(m.to[0] for m in mailoutbox) == ["ann@x.com", "bob@x.com"]


def test_reject_action_asks_for_a_reason_first(admin, mailoutbox):
    application = make("ann@x.com")

    response = run(admin, "reject_applications", [application])

    assert response.status_code == 200
    page = response.content.decode()
    assert "Cairo Nights" in page
    assert 'name="rejection_reason"' in page
    assert 'name="post" value="yes"' in page
    assert "Reject applications" in page
    assert statuses() == ["pending"]
    assert not mailoutbox


def test_reject_action(
    admin, superuser, mailoutbox, django_capture_on_commit_callbacks
):
    selected = [make("ann@x.com"), make("bob@x.com")]

    with django_capture_on_commit_callbacks(execute=True):
        response = run(
            admin,
            "reject_applications",
            selected,
            post="yes",
            rejection_reason="Too vague",
        )

    assert response.status_code == 302
    for application in selected:
        application.refresh_from_db()
        assert application.status == OrganizerStatus.REJECTED
        assert application.decided_by == superuser
        assert application.decided_at is not None
        assert application.rejection_reason == "Too vague"
    assert len(mailoutbox) == 2
    assert all("Too vague" in message.body for message in mailoutbox)


@pytest.mark.parametrize("reason", ["", "   "])
def test_reject_action_refuses_a_blank_reason(
    admin, reason, mailoutbox, django_capture_on_commit_callbacks
):
    application = make("ann@x.com")

    with django_capture_on_commit_callbacks(execute=True):
        response = run(
            admin,
            "reject_applications",
            [application],
            post="yes",
            rejection_reason=reason,
        )

    assert response.status_code == 200
    assert response.context["form"].errors["rejection_reason"]
    assert statuses() == ["pending"]
    assert not mailoutbox


@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("list_filter", ["", "?status__exact=pending"])
def test_actions_skip_decided_applications(
    admin,
    superuser,
    action,
    list_filter,
    mailoutbox,
    django_capture_on_commit_callbacks,
):
    decided = make("ann@x.com")
    services.reject(decided.pk, superuser, "First reason")
    before = OrganizerProfile.objects.values().get(pk=decided.pk)
    pending = make("bob@x.com")
    data = {
        "action": action,
        helpers.ACTION_CHECKBOX_NAME: [decided.pk, pending.pk],
        "post": "yes",
        "rejection_reason": "Second reason",
    }

    with django_capture_on_commit_callbacks(execute=True):
        response = admin.post(reverse(CHANGELIST) + list_filter, data)

    assert response.status_code == 302
    assert OrganizerProfile.objects.values().get(pk=decided.pk) == before
    assert [m.to for m in mailoutbox] == [["bob@x.com"]]
    assert "Skipped 1" in messages_of(response)[0]


@pytest.mark.parametrize("action", ACTIONS)
def test_any_staff_user_who_can_view_may_decide(client, action):
    client.force_login(staff_member("viewer@x.com", "view_organizerprofile"))
    application = make("ann@x.com")

    response = run(client, action, [application], post="yes", rejection_reason="No")

    assert response.status_code == 302
    assert statuses() != ["pending"]


@pytest.mark.parametrize("action", ACTIONS)
def test_a_non_staff_user_cannot_run_actions(client, action):
    client.force_login(User.objects.create_user("eve@x.com"))
    application = make("ann@x.com")

    response = run(client, action, [application], post="yes", rejection_reason="No")

    assert response.url.startswith(reverse("admin:login"))
    assert statuses() == ["pending"]


def test_staff_with_permission_add_a_pending_application(client):
    staff = staff_member("adder@x.com", "add_organizerprofile")
    client.force_login(staff)
    user = User.objects.create_user("ann@x.com")
    url = reverse("admin:organizers_organizerprofile_add")
    assert client.get(url).status_code == 200

    response = client.post(
        url,
        {
            **DETAILS,
            "user": user.pk,
            "status": "approved",
            "decided_by": staff.pk,
            "rejection_reason": "x",
        },
    )

    assert response.status_code == 302
    application = OrganizerProfile.objects.get()
    assert application.user == user
    assert application.status == OrganizerStatus.PENDING
    assert application.decided_by is None
    assert application.rejection_reason == ""


def test_adding_a_second_application_shows_a_form_error(admin):
    application = make("ann@x.com")

    response = admin.post(
        reverse("admin:organizers_organizerprofile_add"),
        {**DETAILS, "user": application.user_id},
    )

    assert response.status_code == 200
    assert response.context["adminform"].form.errors["user"]
    assert OrganizerProfile.objects.count() == 1


def test_editing_changes_only_the_details(admin, superuser):
    application = make("ann@x.com")
    services.approve(application.pk, superuser)
    before = OrganizerProfile.objects.get()
    assert admin.get(change_url(application)).status_code == 200

    response = admin.post(
        change_url(application),
        {
            "organization_name": "Alex Days",
            "contact_email": "team@days.example",
            "contact_phone": "123",
            "user": superuser.pk,
            "status": "rejected",
            "decided_by": "",
            "rejection_reason": "x",
        },
    )

    assert response.status_code == 302
    after = OrganizerProfile.objects.get()
    assert after.organization_name == "Alex Days"
    assert after.contact_email == "team@days.example"
    assert after.contact_phone == "123"
    for field in (
        "user_id",
        "status",
        "submitted_at",
        "decided_at",
        "decided_by_id",
        "rejection_reason",
    ):
        assert getattr(after, field) == getattr(before, field)


def test_saving_an_edit_keeps_a_decision_made_meanwhile(admin, superuser, monkeypatch):
    application = make("ann@x.com")
    original = OrganizerProfile.full_clean

    def decide_then_validate(instance, *args, **kwargs):
        # Runs after the form has loaded the pending row, and before it saves.
        services.approve(instance.pk, superuser)
        return original(instance, *args, **kwargs)

    monkeypatch.setattr(OrganizerProfile, "full_clean", decide_then_validate)

    response = admin.post(
        change_url(application), {**DETAILS, "organization_name": "Alex Days"}
    )

    assert response.status_code == 302
    application.refresh_from_db()
    assert application.organization_name == "Alex Days"
    assert application.status == OrganizerStatus.APPROVED
    assert application.decided_by == superuser


def test_delete_an_application(admin):
    application = make("ann@x.com")
    url = reverse("admin:organizers_organizerprofile_delete", args=[application.pk])

    assert admin.post(url, {"post": "yes"}).status_code == 302

    assert not OrganizerProfile.objects.exists()


def test_delete_a_user_who_has_an_application(admin):
    application = make("ann@x.com")
    url = reverse("admin:accounts_user_delete", args=[application.user_id])

    assert admin.post(url, {"post": "yes"}).status_code == 302

    assert not OrganizerProfile.objects.exists()
    assert not User.objects.filter(email="ann@x.com").exists()


def test_approve_action_across_all_pages(admin):
    applications = [make("ann@x.com"), make("bob@x.com")]

    response = run(admin, "approve_applications", applications[:1], select_across="1")

    assert response.status_code == 302
    assert statuses() == ["approved", "approved"]
