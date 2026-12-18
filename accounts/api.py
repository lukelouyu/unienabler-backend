"""Sign-in endpoints, all under /api/auth. Errors use the usual { "error": "..." } shape.

POST register  {email,password}       -> 201 {account, accessToken, refreshToken}
POST login     {email,password}       -> 200 {account, accessToken, refreshToken}
POST refresh   {refreshToken}         -> 200 {account, accessToken, refreshToken}
POST logout    Bearer + {refreshToken} -> 200 {revoked: true}
GET  me        Bearer                  -> 200 {id, email}

Signing in (register or login) also moves this phone's guest tasks into the account.
"""
import json
import re

from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import RequestDataTooBig, ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from ninja import Router

from core.models import Activity, NusmodsImport, Series

from . import ratelimits, tokens
from .auth import AccessTokenBearer
from .models import User

router = Router(tags=["auth"])

MIN_PASSWORD, MAX_PASSWORD = 8, 128
_DEVICE_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")
WRONG_SIGN_IN = "That email and password don't match. Check them and try again."
TOO_MANY = "Too many tries. Please wait a minute and try again."
LOCKED = "Too many wrong passwords. Please wait 15 minutes and try again."
# Checked when the email is unknown, so a wrong email takes as long as a wrong password.
_DUMMY_HASH = make_password("not-a-real-password-just-for-timing")


def _error(status, message, code=None):
    body = {"error": message}
    if code:
        body["code"] = code
    return JsonResponse(body, status=status)


def _body(request):
    try:
        value = json.loads(request.body or b"{}")
    except (ValueError, RequestDataTooBig):
        return None
    return value if isinstance(value, dict) else None


def _device(request):
    value = request.headers.get("X-Device-Id", "")
    return value if _DEVICE_ID.match(value) else ""


def _account(user):
    return {"id": str(user.pk), "email": user.email}


def _signed_in(user, pair, status, claimed=0):
    access, refresh = pair
    return JsonResponse(
        {"account": _account(user), "accessToken": access, "refreshToken": refresh, "claimedTasks": claimed},
        status=status,
    )


def claim_guest_tasks(user, device_id):
    """Moves this phone's guest tasks into the account. Gives how many moved."""
    if not device_id:
        return 0
    Series.objects.filter(device_id=device_id, owner__isnull=True).update(owner=user)
    NusmodsImport.objects.filter(device_id=device_id, owner__isnull=True).update(owner=user)
    guest = Activity.objects.filter(device_id=device_id, owner__isnull=True)
    visible = guest.filter(cancelled=False).count()  # skipped series sessions move too, but aren't counted
    guest.update(owner=user)
    return visible


def _credentials(data):
    """(email, password, error message)."""
    email = data.get("email")
    password = data.get("password")
    if not isinstance(email, str) or not isinstance(password, str):
        return None, None, "Enter your email and password."
    return email.strip().lower(), password, None


@router.post("/register", summary="Make an account and sign in. Moves this phone's guest tasks into it")
def register(request):
    if ratelimits.over_limit(request, "register"):
        return _error(429, TOO_MANY)
    data = _body(request)
    if data is None:
        return _error(400, "Expected a JSON object")
    email, password, problem = _credentials(data)
    if problem:
        return _error(400, problem)
    try:
        validate_email(email)
    except ValidationError:
        return _error(400, "Enter an email address like name@example.com.")
    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        return _error(400, f"Password must be {MIN_PASSWORD} to {MAX_PASSWORD} characters.")
    device = _device(request)
    try:
        with transaction.atomic():
            user = User.objects.create_user(email=email, password=password)
            claimed = claim_guest_tasks(user, device)
            pair = tokens.issue_pair(user, device)
    except IntegrityError:
        return _error(409, "There is already an account for this email. Sign in instead.", code="account-exists")
    return _signed_in(user, pair, 201, claimed)


@router.post("/login", summary="Sign in. Moves this phone's guest tasks into the account")
def login(request):
    if ratelimits.over_limit(request, "login"):
        return _error(429, TOO_MANY)
    data = _body(request)
    if data is None:
        return _error(400, "Expected a JSON object")
    email, password, problem = _credentials(data)
    if problem:
        return _error(400, problem)
    if ratelimits.is_locked(request, email):
        return _error(429, LOCKED)
    user = User.objects.filter(email=email, is_active=True).first()
    if user is None:
        check_password(password, _DUMMY_HASH)
        ok = False
    else:
        ok = user.check_password(password)
    if not ok:
        ratelimits.record_failure(request, email)
        return _error(401, WRONG_SIGN_IN)  # same answer for unknown email and wrong password
    ratelimits.clear_failures(request, email)
    device = _device(request)
    with transaction.atomic():
        claimed = claim_guest_tasks(user, device)
        pair = tokens.issue_pair(user, device)
    return _signed_in(user, pair, 200, claimed)


@router.post("/refresh", summary="Swap a refresh token for a new pair (the old one stops working)")
def refresh(request):
    if ratelimits.over_limit(request, "refresh"):
        return _error(429, TOO_MANY)
    data = _body(request)
    if data is None:
        return _error(400, "Expected a JSON object")
    try:
        user, pair = tokens.rotate(data.get("refreshToken"), _device(request))
    except tokens.TokenError:
        return _error(401, "Please sign in again.")
    return _signed_in(user, pair, 200)


@router.post("/logout", auth=AccessTokenBearer(), summary="Sign out: the refresh token stops working")
def logout(request):
    data = _body(request) or {}
    tokens.revoke(data.get("refreshToken"), request.auth)
    return JsonResponse({"revoked": True})


@router.get("/me", auth=AccessTokenBearer(), summary="The signed-in account")
def me(request):
    return JsonResponse(_account(request.auth))
