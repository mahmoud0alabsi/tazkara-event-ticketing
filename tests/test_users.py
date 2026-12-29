import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import aauthenticate, authenticate
from django.core.management import call_command
from django.db import IntegrityError

from apps.accounts.models import User

PASSWORD = "a-Long-test-passphrase-42"


@pytest.mark.django_db
def test_create_user_hashes_password_and_lowercases_email():
    user = User.objects.create_user("  Ann@Example.COM ", PASSWORD)

    user.refresh_from_db()
    assert user.email == "ann@example.com"
    assert user.password != PASSWORD
    assert user.check_password(PASSWORD)
    assert not user.is_staff
    assert not user.is_superuser


@pytest.mark.django_db
@pytest.mark.parametrize("email", ["ann@x.com", "ANN@X.COM"])
def test_login_ignores_email_case(email):
    user = User.objects.create_user("Ann@X.com", PASSWORD)

    assert authenticate(email=email, password=PASSWORD) == user


@pytest.mark.django_db(transaction=True)
def test_async_login_ignores_email_case():
    user = User.objects.create_user("Ann@X.com", PASSWORD)

    result = async_to_sync(aauthenticate)(email="ANN@X.COM", password=PASSWORD)

    assert result == user


@pytest.mark.parametrize("email", ["", "   ", None])
def test_create_user_requires_email(email):
    with pytest.raises(ValueError):
        User.objects.create_user(email, PASSWORD)


@pytest.mark.django_db
def test_save_lowercases_email():
    user = User.objects.create(email="Bob@X.com")

    assert user.email == "bob@x.com"


@pytest.mark.django_db
@pytest.mark.parametrize("method", ["get_or_create", "update_or_create"])
def test_repeated_call_with_mixed_case_email_finds_the_same_user(method):
    call = getattr(User.objects, method)

    first, first_created = call(email="Ann@X.com")
    second, second_created = call(email="Ann@X.com")

    assert first_created
    assert not second_created
    assert second == first
    assert second.email == "ann@x.com"


@pytest.mark.django_db
def test_duplicate_email_in_another_case_is_rejected():
    User.objects.create_user("ann@x.com", PASSWORD)

    with pytest.raises(IntegrityError):
        User.objects.create_user("ANN@x.com", PASSWORD)


@pytest.mark.django_db
def test_bulk_create_cannot_add_a_case_duplicate():
    User.objects.create_user("ann@x.com", PASSWORD)

    with pytest.raises(IntegrityError):
        User.objects.bulk_create([User(email="ANN@X.COM")])


@pytest.mark.django_db
def test_createsuperuser_command():
    call_command("createsuperuser", interactive=False, email="Boss@X.com", verbosity=0)

    user = User.objects.get()
    assert user.email == "boss@x.com"
    assert user.is_staff
    assert user.is_superuser


@pytest.mark.django_db
def test_no_missing_migrations():
    call_command("makemigrations", check=True, dry_run=True, verbosity=0)
