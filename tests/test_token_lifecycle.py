"""Track A: access token expiry and tampering; refresh rotation and reuse detection."""
from datetime import timedelta

import jwt
import pytest
from django.conf import settings
from django.utils import timezone

from accounts import tokens
from accounts.models import RefreshToken, User

from .conftest import bearer, sign_up

pytestmark = pytest.mark.django_db
JSON = "application/json"
PHONE = "test-phone-aaaa-1111"


def _refresh(client, raw):
    return client.post("/api/auth/refresh", {"refreshToken": raw}, content_type=JSON)


def test_access_token_has_the_claims(client):
    body = sign_up(client)
    claims = jwt.decode(body["accessToken"], settings.JWT_SIGNING_KEY, algorithms=["HS256"])
    assert {"sub", "jti", "iat", "exp", "type"} <= claims.keys()
    assert claims["type"] == "access"
    assert claims["exp"] - claims["iat"] == 30 * 60


def test_expired_access_token_is_401(client):
    sign_up(client)
    user = User.objects.get()
    old = tokens.make_access_token(user, now=timezone.now() - timedelta(minutes=31))
    assert bearer(PHONE, old).get("/api/auth/me").status_code == 401


def test_tampered_access_token_is_401(client):
    body = sign_up(client)
    head, payload, sig = body["accessToken"].split(".")
    forged = f"{head}.{payload}.{'A' * len(sig)}"
    assert bearer(PHONE, forged).get("/api/auth/me").status_code == 401


def test_token_signed_with_another_key_is_401(client):
    sign_up(client)
    claims = {"sub": str(User.objects.get().pk), "jti": "x", "iat": 0, "exp": 9999999999, "type": "access"}
    assert bearer(PHONE, jwt.encode(claims, "another-key", algorithm="HS256")).get("/api/auth/me").status_code == 401


def test_refresh_token_cannot_be_used_as_access(client):
    body = sign_up(client)
    assert bearer(PHONE, body["refreshToken"]).get("/api/auth/me").status_code == 401


def test_refresh_rotates(client):
    body = sign_up(client)
    r = _refresh(client, body["refreshToken"])
    assert r.status_code == 200
    new = r.json()
    assert new["refreshToken"] != body["refreshToken"]
    assert _refresh(client, new["refreshToken"]).status_code == 200


def test_reusing_a_rotated_token_revokes_everything(client):
    body = sign_up(client)
    new = _refresh(client, body["refreshToken"]).json()
    assert _refresh(client, body["refreshToken"]).status_code == 401  # reuse
    assert _refresh(client, new["refreshToken"]).status_code == 401  # the good one is gone too
    assert not RefreshToken.objects.filter(revoked_at__isnull=True).exists()


def test_expired_refresh_token_is_401(client):
    body = sign_up(client)
    RefreshToken.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert _refresh(client, body["refreshToken"]).status_code == 401


@pytest.mark.parametrize("raw", ["", "made-up-token", None])
def test_unknown_refresh_token_is_401(client, raw):
    assert _refresh(client, raw).status_code == 401
