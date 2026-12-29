"""Applying to be an organizer, and an admin's decision."""

from pathlib import Path

import pytest
import yaml
from django.urls import reverse
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import User
from apps.organizers import services
from apps.organizers.models import OrganizerProfile, OrganizerStatus
from apps.organizers.tasks import send_organizer_decision_email

pytestmark = pytest.mark.django_db

DETAILS = {
    "organization_name": "Cairo Nights",
    "contact_email": "hello@nights.example",
    "contact_phone": "+20 100 000 0000",
}
NEW_DETAILS = {
    "organization_name": "Alex Days",
    "contact_email": "team@days.example",
    "contact_phone": "+20 111 111 1111",
}
DECISIONS = ["approve", "reject"]


@pytest.fixture
def user():
    return User.objects.create_user("ann@x.com")


@pytest.fixture
def staff():
    return User.objects.create_user("boss@x.com", is_staff=True)


@pytest.fixture
def application(user):
    return services.apply(user, **DETAILS)


def auth(user):
    return {"authorization": f"Bearer {AccessToken.for_user(user)}"}


def apply_as(client, user, data=DETAILS):
    return client.post(
        reverse("organizer-application"),
        data,
        content_type="application/json",
        headers=auth(user),
    )


def own(client, user):
    return client.get(reverse("organizer-application"), headers=auth(user))


def decide(client, user, pk, decision, reason="Not enough detail"):
    data = {"rejection_reason": reason} if decision == "reject" else {}
    return client.post(
        reverse(f"admin-organizer-application-{decision}", args=[pk]),
        data,
        content_type="application/json",
        headers=auth(user) if user else {},
    )


def admin_list(client, user, **params):
    return client.get(
        reverse("admin-organizer-application-list"),
        params,
        headers=auth(user) if user else {},
    )


def reload(user):
    return User.objects.get(pk=user.pk)


def test_applying_creates_a_pending_application(client, user, staff):
    sent = {
        **DETAILS,
        "status": "approved",
        "user": staff.pk,
        "decided_by": staff.pk,
        "decided_at": "2020-01-01T00:00:00Z",
        "rejection_reason": "no",
    }

    response = apply_as(client, user, sent)

    assert response.status_code == 201
    application = OrganizerProfile.objects.get()
    assert application.user == user
    assert application.status == OrganizerStatus.PENDING
    assert application.decided_at is None
    assert application.decided_by is None
    assert application.rejection_reason == ""
    body = response.json()
    assert body["status"] == "pending"
    assert "decided_by" not in body
    assert {name: body[name] for name in DETAILS} == DETAILS


@pytest.mark.parametrize("field", DETAILS)
@pytest.mark.parametrize("value", [None, "", "   "], ids=["missing", "empty", "blank"])
def test_applying_needs_every_detail(client, user, field, value):
    data = {**DETAILS, field: value}
    if value is None:
        del data[field]

    response = apply_as(client, user, data)

    assert response.status_code == 400
    assert list(response.json()["fields"]) == [field]
    assert not OrganizerProfile.objects.exists()


@pytest.mark.parametrize("decision", [None, "approve"], ids=["pending", "approved"])
def test_cannot_apply_again(client, user, staff, application, decision):
    if decision:
        services.approve(application.pk, staff)
    before = OrganizerProfile.objects.values().get()

    response = apply_as(client, user, NEW_DETAILS)

    assert response.status_code == 409
    assert response.json()["code"] == "conflict"
    assert OrganizerProfile.objects.values().get() == before


def test_a_rejected_application_can_be_resubmitted(client, user, staff, application):
    services.reject(application.pk, staff, "Too vague")

    response = apply_as(client, user, NEW_DETAILS)

    assert response.status_code == 201
    again = OrganizerProfile.objects.get()
    assert again.pk == application.pk
    assert again.status == OrganizerStatus.PENDING
    assert again.organization_name == "Alex Days"
    assert again.contact_email == "team@days.example"
    assert again.contact_phone == "+20 111 111 1111"
    assert again.submitted_at > application.submitted_at
    assert again.decided_at is None
    assert again.decided_by is None
    assert again.rejection_reason == ""


def test_a_user_sees_only_their_own_application(client, user, staff, application):
    other = User.objects.create_user("bob@x.com")

    assert own(client, user).json()["id"] == application.pk
    assert own(client, other).status_code == 404


def test_applicant_endpoint_needs_a_token(client):
    assert client.get(reverse("organizer-application")).status_code == 401


@pytest.mark.parametrize(
    ("decision", "status", "organizer"),
    [
        (None, "pending", False),
        ("approve", "approved", True),
        ("reject", "rejected", False),
    ],
)
def test_only_approved_users_are_organizers(
    client, user, staff, application, decision, status, organizer
):
    if decision:
        assert decide(client, staff, application.pk, decision).status_code == 200

    assert reload(user).is_organizer is organizer
    assert reload(user).organizer_status == status
    me = client.get(reverse("auth-me"), headers=auth(user))
    assert me.json()["organizer_status"] == status


def test_a_user_who_never_applied(client, user):
    assert not user.is_organizer
    assert user.organizer_status is None
    me = client.get(reverse("auth-me"), headers=auth(user))
    assert me.json()["organizer_status"] is None


@pytest.mark.parametrize(
    ("decision", "status", "reason"),
    [("approve", "approved", ""), ("reject", "rejected", "Not enough detail")],
)
def test_a_decision_is_recorded_and_emailed(
    client,
    user,
    staff,
    application,
    decision,
    status,
    reason,
    mailoutbox,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(execute=True):
        response = decide(client, staff, application.pk, decision)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == status
    assert body["decided_by"] == staff.pk
    assert body["user"]["email"] == user.email
    application.refresh_from_db()
    assert application.status == status
    assert application.decided_by == staff
    assert application.decided_at > application.submitted_at
    assert application.rejection_reason == reason
    [message] = mailoutbox
    assert message.to == [user.email]
    assert status in message.subject
    assert reason in message.body


@pytest.mark.parametrize("data", [{}, {"rejection_reason": "  "}])
def test_rejecting_needs_a_reason(client, staff, application, data):
    response = client.post(
        reverse("admin-organizer-application-reject", args=[application.pk]),
        data,
        content_type="application/json",
        headers=auth(staff),
    )

    assert response.status_code == 400
    assert list(response.json()["fields"]) == ["rejection_reason"]
    application.refresh_from_db()
    assert application.status == OrganizerStatus.PENDING


@pytest.mark.parametrize("first", DECISIONS)
@pytest.mark.parametrize("second", DECISIONS)
def test_cannot_decide_twice(
    client,
    staff,
    application,
    first,
    second,
    mailoutbox,
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks(execute=True):
        decide(client, staff, application.pk, first)
    before = OrganizerProfile.objects.values().get()

    with django_capture_on_commit_callbacks(execute=True):
        response = decide(client, staff, application.pk, second, "Another reason")

    assert response.status_code == 409
    assert OrganizerProfile.objects.values().get() == before
    assert len(mailoutbox) == 1


@pytest.mark.parametrize(("is_admin", "status"), [(False, 403), (None, 401)])
def test_only_an_admin_can_list_or_decide(client, user, application, is_admin, status):
    caller = user if is_admin is False else None

    assert admin_list(client, caller).status_code == status
    for decision in DECISIONS:
        response = decide(client, caller, application.pk, decision)
        assert response.status_code == status
    application.refresh_from_db()
    assert application.status == OrganizerStatus.PENDING


@pytest.mark.parametrize("decision", DECISIONS)
@pytest.mark.parametrize("pk", [999, 10**30])
def test_unknown_application(client, staff, decision, pk):
    assert decide(client, staff, pk, decision).status_code == 404


def test_admin_list_is_paginated_filtered_and_oldest_first(client, staff):
    applications = [
        services.apply(User.objects.create_user(f"u{n}@x.com"), **DETAILS)
        for n in range(21)
    ]
    services.approve(applications[1].pk, staff)
    ids = [application.pk for application in applications]

    first = admin_list(client, staff).json()
    second = admin_list(client, staff, page=2).json()

    assert first["count"] == 21
    assert [item["id"] for item in first["results"]] == ids[:20]
    assert [item["id"] for item in second["results"]] == ids[20:]
    approved = admin_list(client, staff, status="approved").json()
    assert [item["id"] for item in approved["results"]] == [ids[1]]
    assert admin_list(client, staff, status="pending").json()["count"] == 20


def test_admin_list_refuses_an_unknown_status(client, staff):
    response = admin_list(client, staff, status="maybe")

    assert response.status_code == 400
    assert list(response.json()["fields"]) == ["status"]


def test_a_queue_that_is_down_does_not_undo_a_decision(
    client,
    staff,
    application,
    monkeypatch,
    django_capture_on_commit_callbacks,
):
    def fail(*args):
        raise ConnectionError("Redis is down")

    monkeypatch.setattr(send_organizer_decision_email, "delay", fail)

    with django_capture_on_commit_callbacks(execute=True):
        response = decide(client, staff, application.pk, "approve")

    assert response.status_code == 200
    application.refresh_from_db()
    assert application.status == OrganizerStatus.APPROVED


def test_email_states_the_decision_it_was_queued_for(application, mailoutbox):
    send_organizer_decision_email(application.pk, "rejected", "Old reason")

    assert "Old reason" in mailoutbox[0].body


def test_schema_lists_the_operations_and_their_errors():
    path = Path(__file__).resolve().parent.parent / "openapi.yaml"
    paths = yaml.safe_load(path.read_text("utf-8"))["paths"]
    admin = "/api/v1/admin/organizer-applications/"
    expected = {
        ("/api/v1/organizer-application/", "get"): {"200", "404"},
        ("/api/v1/organizer-application/", "post"): {"201", "409"},
        (admin, "get"): {"200", "403"},
        (admin + "{id}/approve/", "post"): {"200", "403", "404", "409"},
        (admin + "{id}/reject/", "post"): {"200", "403", "404", "409"},
    }

    for (route, method), statuses in expected.items():
        assert set(paths[route][method]["responses"]) == statuses | {"default"}
