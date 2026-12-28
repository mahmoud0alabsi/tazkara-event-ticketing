import pytest
from django.contrib.auth import authenticate
from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.core.management import call_command
from django.db import IntegrityError
from django.db.models import F, Value
from django.db.models.functions import Replace

from apps.accounts.models import User

pytestmark = pytest.mark.django_db

PASSWORD = "a-long-test-password"


def test_create_user_hashes_the_password():
    user = User.objects.create_user("sam@x.com", PASSWORD)

    assert user.password != PASSWORD
    assert user.check_password(PASSWORD)
    assert not user.is_staff
    assert not user.is_superuser


@pytest.mark.parametrize("email", ["", "   ", None])
def test_email_is_required(email):
    with pytest.raises(ValueError):
        User.objects.create_user(email, PASSWORD)


def test_emails_are_stored_in_lowercase():
    created = User.objects.create_user("Sam@X.com", PASSWORD)
    saved = User(email="Alex@X.com")
    saved.save()

    assert created.email == "sam@x.com"
    assert saved.email == "alex@x.com"
    assert sorted(User.objects.values_list("email", flat=True)) == [
        "alex@x.com",
        "sam@x.com",
    ]


def test_create_user_strips_the_email():
    user = User.objects.create_user("  Sam@X.com ", PASSWORD)

    assert user.email == "sam@x.com"


def test_updates_and_lookups_are_lowercased():
    user = User.objects.create_user("sam@x.com", PASSWORD)
    User.objects.filter(pk=user.pk).update(email="New@X.com")

    assert User.objects.values_list("email", flat=True).get() == "new@x.com"
    assert User.objects.get(email="NEW@x.com") == user


def test_saving_an_expression_evaluates_it():
    user = User.objects.create_user("sam@old.com", PASSWORD)

    user.email = Replace(F("email"), Value("old.com"), Value("new.com"))
    user.save()

    user.refresh_from_db()
    assert user.email == "sam@new.com"


@pytest.mark.parametrize("flag", ["is_staff", "is_superuser"])
def test_superuser_flags_cannot_be_false(flag):
    with pytest.raises(ValueError, match=flag):
        User.objects.create_superuser("admin@x.com", PASSWORD, **{flag: False})


def test_email_is_unique_regardless_of_case():
    User.objects.create_user("sam@x.com", PASSWORD)

    with pytest.raises(ValidationError) as error:
        User(email="SAM@x.com", password="unused").full_clean()
    assert "email" in error.value.message_dict
    with pytest.raises(IntegrityError):
        User.objects.create_user("SAM@x.com", PASSWORD)


def test_there_is_no_username():
    with pytest.raises(FieldDoesNotExist):
        User._meta.get_field("username")


def test_login_ignores_email_case():
    user = User.objects.create_user("sam@x.com", PASSWORD)

    assert authenticate(email="SaM@X.CoM", password=PASSWORD) == user


def test_createsuperuser(monkeypatch):
    monkeypatch.setenv("DJANGO_SUPERUSER_PASSWORD", PASSWORD)

    call_command("createsuperuser", interactive=False, email="Admin@X.com", verbosity=0)

    user = authenticate(email="admin@x.com", password=PASSWORD)
    assert user is not None
    assert user.is_staff
    assert user.is_superuser


def test_no_missing_migrations():
    # Exits non-zero if a model change has no migration.
    call_command("makemigrations", check=True, dry_run=True, verbosity=0)
