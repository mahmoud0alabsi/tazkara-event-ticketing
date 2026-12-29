from urllib.parse import urlencode

from celery import shared_task
from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from .models import User


@shared_task(ignore_result=True)
def send_password_reset_email(email):
    """Send a reset link if an active account with a password uses this address.

    Takes the address, not a user or a token, so no token passes through Redis.
    """
    user = User.objects.filter(email=email, is_active=True).first()
    if user is None or not user.has_usable_password():
        return
    query = urlencode(
        {
            "uid": urlsafe_base64_encode(force_bytes(user.pk)),
            "token": default_token_generator.make_token(user),
        }
    )
    minutes = settings.PASSWORD_RESET_TIMEOUT // 60
    send_mail(
        "Reset your Tazkara password",
        "Someone asked to reset the password of your Tazkara account.\n\n"
        f"To choose a new password, open this link within {minutes} minutes:\n"
        f"{settings.FRONTEND_URL}/reset-password?{query}\n\n"
        "If it wasn't you, ignore this email.\n",
        settings.DEFAULT_FROM_EMAIL,
        [user.email],
    )
