import json

import pytest

pytestmark = pytest.mark.django_db
TOO_MANY = {"error": "Too many requests. Please wait a minute and try again."}


@pytest.fixture
def limits(settings):
    settings.RATE_LIMIT_PER_MINUTE = 5
    settings.RATE_LIMIT_WRITES_PER_MINUTE = 2


def test_too_many_requests(client, limits):
    codes = [client.get("/api/phrases").status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]
    r = client.get("/api/health")
    assert r.json() == TOO_MANY and 1 <= int(r["Retry-After"]) <= 60


def test_writes_have_a_lower_limit(client, limits):
    body = json.dumps({"name": "x", "date": "2026-12-15", "startTime": "09:00", "endTime": "10:00", "demand": "LOW"})
    codes = [client.post("/api/activities", data=body, content_type="application/json").status_code for _ in range(3)]
    assert codes == [201, 201, 429]
    assert client.get("/api/activities").status_code == 200  # reading still works


def test_limit_is_per_ip(client, limits):
    for _ in range(5):
        client.get("/api/phrases", HTTP_X_FORWARDED_FOR="1.1.1.1")
    assert client.get("/api/phrases", HTTP_X_FORWARDED_FOR="1.1.1.1").status_code == 429
    assert client.get("/api/phrases", HTTP_X_FORWARDED_FOR="2.2.2.2, 10.0.0.1").status_code == 200


def test_preflight_and_docs_are_not_counted(client, limits):
    for _ in range(10):
        client.options("/api/activities", HTTP_ORIGIN="http://localhost:8081", HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET")
    assert client.get("/api/phrases").status_code == 200
