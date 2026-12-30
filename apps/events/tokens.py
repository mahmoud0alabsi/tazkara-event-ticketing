"""The token in a door staff invitation link: a signed, dated EventStaff id.

It is never stored. The row's status makes it work once, and revocable.
"""

from django.conf import settings
from django.core import signing

SALT = "apps.events.staff-invite"


def make_invite_token(staff):
    return signing.dumps(staff.pk, salt=SALT)


def read_invite_token(token):
    """The EventStaff id, or None if the token was altered or is too old."""
    try:
        return signing.loads(token, salt=SALT, max_age=settings.STAFF_INVITE_TIMEOUT)
    except signing.BadSignature:
        return None
