"""Track A: register, login, refresh, logout and me."""
import pytest

from accounts.models import RefreshToken, User

from .conftest import PASSWORD, bearer, sign_up

pytestmark = pytest.mark.django_db
JSON = "application/json"


def test_register_signs_in_at_once(client):
    body = sign_up(client)
    assert body["account"]["email"] == "student@example.com"
    assert body["accessToken"] and body["refreshToken"]


def test_register_stores_a_hashed_password_and_token(client):
    body = sign_up(client)
    user = User.objects.get(email="student@example.com")
    assert user.password != PASSWORD and user.check_password(PASSWORD)
    assert not RefreshToken.objects.filter(token_hash=body["refreshToken"]).exists()


def test_register_twice_is_409_account_exists(client):
    sign_up(client)
    r = client.post("/api/auth/register", {"email": "Student@Example.com", "password": PASSWORD}, content_type=JSON)
    assert r.status_code == 409
    assert r.json()["code"] == "account-exists"


@pytest.mark.parametrize("password", ["short", "x" * 129])
def test_register_password_length(client, password):
    r = client.post("/api/auth/register", {"email": "a@example.com", "password": password}, content_type=JSON)
    assert r.status_code == 400 and "error" in r.json()


def test_register_bad_email(client):
    r = client.post("/api/auth/register", {"email": "not-an-email", "password": PASSWORD}, content_type=JSON)
    assert r.status_code == 400


def test_login_works(client):
    sign_up(client)
    r = client.post("/api/auth/login", {"email": "student@example.com", "password": PASSWORD}, content_type=JSON)
    assert r.status_code == 200
    assert r.json()["accessToken"]


def test_login_gives_the_same_401_for_unknown_email_and_wrong_password(client):
    sign_up(client)
    wrong = client.post("/api/auth/login", {"email": "student@example.com", "password": "wrong-password"}, content_type=JSON)
    unknown = client.post("/api/auth/login", {"email": "nobody@example.com", "password": PASSWORD}, content_type=JSON)
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_me_needs_a_token(client):
    assert client.get("/api/auth/me").status_code == 401
    r = client.get("/api/auth/me", headers={"Authorization": "Bearer nonsense"})
    assert r.status_code == 401 and "error" in r.json()


def test_me_gives_the_account(client):
    body = sign_up(client)
    r = bearer("test-phone-aaaa-1111", body["accessToken"]).get("/api/auth/me")
    assert r.status_code == 200
    assert r.json() == {"id": body["account"]["id"], "email": "student@example.com"}


def test_logout_revokes_the_refresh_token(client):
    body = sign_up(client)
    signed_in = bearer("test-phone-aaaa-1111", body["accessToken"])
    r = signed_in.post("/api/auth/logout", {"refreshToken": body["refreshToken"]}, content_type=JSON)
    assert r.status_code == 200 and r.json() == {"revoked": True}
    again = client.post("/api/auth/refresh", {"refreshToken": body["refreshToken"]}, content_type=JSON)
    assert again.status_code == 401
