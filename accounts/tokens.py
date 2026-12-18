"""Access and refresh tokens.

Access: a JWT (HS256) that lives 30 minutes and is only kept in the app's memory.
Refresh: a random secret that lives 30 days. The app keeps it in SecureStore; we keep only its hash.
Every refresh replaces the old token. Using a replaced (revoked) token again means it may have been
stolen, so all of that user's tokens are revoked and they must sign in again.
"""
import hashlib
import secrets
import uuid
from datetime import timedelta

import jwt
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import RefreshToken, User

ACCESS_LIFETIME = timedelta(minutes=30)
REFRESH_LIFETIME = timedelta(days=30)
ALGORITHM = "HS256"


class TokenError(Exception):
    """Any problem with a token. The message is never shown in detail to the student."""


def _key():
    return settings.JWT_SIGNING_KEY


def hash_token(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def make_access_token(user, now=None):
    now = now or timezone.now()
    claims = {
        "sub": str(user.pk),
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int((now + ACCESS_LIFETIME).timestamp()),
        "type": "access",
    }
    return jwt.encode(claims, _key(), algorithm=ALGORITHM)


def read_access_token(token):
    """The User for a valid access token, or TokenError."""
    try:
        claims = jwt.decode(token, _key(), algorithms=[ALGORITHM], options={"require": ["sub", "exp", "iat", "jti"]})
    except jwt.PyJWTError as exc:
        raise TokenError("bad access token") from exc
    if claims.get("type") != "access":
        raise TokenError("not an access token")
    try:
        return User.objects.get(pk=int(claims["sub"]), is_active=True)
    except (ValueError, User.DoesNotExist) as exc:
        raise TokenError("no such user") from exc


def issue_refresh_token(user, device_id=""):
    """A new refresh token. Returns the raw value; only its hash is saved."""
    raw = secrets.token_urlsafe(32)
    RefreshToken.objects.create(
        user=user,
        token_hash=hash_token(raw),
        device_id=device_id or "",
        expires_at=timezone.now() + REFRESH_LIFETIME,
    )
    return raw


def issue_pair(user, device_id=""):
    return make_access_token(user), issue_refresh_token(user, device_id)


def revoke_all(user):
    RefreshToken.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=timezone.now())


def rotate(raw, device_id=""):
    """Swap a refresh token for a new pair. Raises TokenError for unknown, expired, revoked or reused."""
    if not isinstance(raw, str) or not raw:
        raise TokenError("missing")
    now = timezone.now()
    with transaction.atomic():
        try:
            row = RefreshToken.objects.select_for_update().select_related("user").get(token_hash=hash_token(raw))
        except RefreshToken.DoesNotExist as exc:
            raise TokenError("unknown") from exc
        if row.revoked_at is not None:
            revoke_all(row.user)  # reuse detected: someone else may hold this token
            reason = "reused"
        else:
            row.revoked_at = now
            row.save(update_fields=["revoked_at"])
            if row.expires_at > now and row.user.is_active:
                return row.user, issue_pair(row.user, device_id or row.device_id)
            reason = "expired"
    # Raising inside atomic() would roll back the revocation.
    raise TokenError(reason)


def revoke(raw, user):
    """Revoke one refresh token that belongs to this user (logout). Unknown tokens are ignored."""
    if isinstance(raw, str) and raw:
        RefreshToken.objects.filter(user=user, token_hash=hash_token(raw), revoked_at__isnull=True).update(
            revoked_at=timezone.now()
        )
