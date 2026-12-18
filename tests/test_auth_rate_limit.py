"""Track A: sign-in limits and the 15-minute lock after 5 wrong passwords."""
import pytest

from .conftest import PASSWORD, sign_up

pytestmark = pytest.mark.django_db
JSON = "application/json"


def _login(client, password):
    return client.post("/api/auth/login", {"email": "student@example.com", "password": password}, content_type=JSON)


def test_login_limit_per_minute(client, settings):
    sign_up(client)
    settings.AUTH_RATE_LIMITS = {"login": 10, "refresh": 0, "register": 0}
    codes = [_login(client, PASSWORD).status_code for _ in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429


def test_register_limit_per_minute(client, settings):
    settings.AUTH_RATE_LIMITS = {"login": 0, "refresh": 0, "register": 5}
    codes = [
        client.post("/api/auth/register", {"email": f"s{n}@example.com", "password": PASSWORD}, content_type=JSON).status_code
        for n in range(6)
    ]
    assert codes[:5] == [201] * 5 and codes[5] == 429


def test_refresh_limit_per_minute(client, settings):
    settings.AUTH_RATE_LIMITS = {"login": 0, "refresh": 10, "register": 0}
    codes = [client.post("/api/auth/refresh", {"refreshToken": "x"}, content_type=JSON).status_code for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429


def test_five_wrong_passwords_lock_the_email(client):
    sign_up(client)
    for _ in range(5):
        assert _login(client, "wrong-password").status_code == 401
    locked = _login(client, PASSWORD)  # even the right password waits
    assert locked.status_code == 429 and "error" in locked.json()
