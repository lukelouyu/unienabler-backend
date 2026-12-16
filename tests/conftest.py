import pytest
from django.test import Client

PHONE_A = "test-phone-aaaa-1111"
PHONE_B = "test-phone-bbbb-2222"


@pytest.fixture(autouse=True)
def no_rate_limit(settings):
    """Tests send many requests quickly, so rate limits are off unless a test switches them on."""
    from django.core.cache import cache
    cache.clear()
    settings.RATE_LIMIT_PER_MINUTE = 0


@pytest.fixture
def client():
    """A test client that sends X-Device-Id like the app does."""
    return Client(headers={"X-Device-Id": PHONE_A})


@pytest.fixture
def other_phone():
    return Client(headers={"X-Device-Id": PHONE_B})


@pytest.fixture
def no_id():
    return Client()
