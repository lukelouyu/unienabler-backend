"""Who is asking: an account (Authorization: Bearer <access token>) or a guest phone."""
from ninja.errors import HttpError
from ninja.security import HttpBearer

from .tokens import TokenError, read_access_token


class AccessTokenBearer(HttpBearer):
    """Ninja auth for endpoints that need an account. Sets request.user."""

    def authenticate(self, request, token):
        try:
            user = read_access_token(token)
        except TokenError:
            return None  # Ninja answers 401
        request.user = user
        return user


def optional_user(request):
    """The signed-in user, or None for a guest.

    No Authorization header means guest. A header with a bad or expired token is a 401, so the app
    knows to refresh instead of silently showing the guest's tasks.
    """
    header = request.headers.get("Authorization", "")
    if not header:
        return None
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HttpError(401, "Please sign in again.")
    try:
        return read_access_token(token.strip())
    except TokenError:
        raise HttpError(401, "Please sign in again.")
