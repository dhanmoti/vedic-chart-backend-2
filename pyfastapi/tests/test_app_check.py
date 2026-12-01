import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from firebase_admin import exceptions as firebase_exceptions
from starlette.requests import Request

import dependencies
from limiter import client_ip
from routers import horoscope as horoscope_router

CACHED_PAYLOAD = {"status": "ok", "data": {}}
TOKEN_HEADER = {"X-Firebase-AppCheck": "token"}


def _deadline(days: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


@pytest.fixture(autouse=True)
def _enforced_by_default(monkeypatch):
    monkeypatch.delenv("BYPASS_APP_CHECK", raising=False)
    monkeypatch.delenv("APP_CHECK_MONITOR_UNTIL", raising=False)


def _post_horoscope(payload, headers=None):
    from main import app

    # The response model is irrelevant here, so only the status of the auth step is observed.
    with patch.object(
        horoscope_router.CACHE_SERVICE, "get", return_value=CACHED_PAYLOAD
    ), TestClient(app, raise_server_exceptions=False) as client:
        return client.post("/horoscope", json=payload, headers=headers or {})


@pytest.mark.parametrize(
    "headers, error",
    [
        (None, None),
        (TOKEN_HEADER, firebase_exceptions.InvalidArgumentError("bad token")),
        (TOKEN_HEADER, ValueError("bad token")),
    ],
)
def test_monitor_mode_allows_failed_app_check(monkeypatch, valid_payload, headers, error):
    monkeypatch.setenv("APP_CHECK_MONITOR_UNTIL", _deadline(1))
    with patch.object(dependencies.app_check, "verify_token", side_effect=error):
        response = _post_horoscope(valid_payload, headers)
    assert response.status_code != 401


def test_monitor_mode_still_returns_claims_for_valid_token(monkeypatch):
    monkeypatch.setenv("APP_CHECK_MONITOR_UNTIL", _deadline(1))
    with patch.object(dependencies.app_check, "verify_token", return_value={"sub": "app"}):
        claims = asyncio.run(dependencies.verify_app_check(token="token"))
    assert claims == {"sub": "app"}


@pytest.mark.parametrize(
    "value",
    [_deadline(-1), "not-a-date", "", "2999-01-01T00:00:00", "2999-01-01"],
)
def test_app_check_enforced_without_active_deadline(monkeypatch, valid_payload, value):
    monkeypatch.setenv("APP_CHECK_MONITOR_UNTIL", value)
    assert _post_horoscope(valid_payload).status_code == 401
    with patch.object(
        dependencies.app_check, "verify_token", side_effect=ValueError("bad token")
    ):
        assert _post_horoscope(valid_payload, TOKEN_HEADER).status_code == 401


def test_deadline_accepts_zulu_suffix(monkeypatch, valid_payload):
    monkeypatch.setenv("APP_CHECK_MONITOR_UNTIL", "2999-01-01T00:00:00Z")
    assert _post_horoscope(valid_payload).status_code != 401


def _request(headers):
    return Request(
        {
            "type": "http",
            "headers": [(k.encode(), v.encode()) for k, v in headers.items()],
            "client": ("169.254.1.1", 1234),
        }
    )


@pytest.mark.parametrize(
    "headers, expected",
    [
        ({"x-forwarded-for": "203.0.113.7"}, "203.0.113.7"),
        ({"x-forwarded-for": "1.1.1.1, 203.0.113.7"}, "203.0.113.7"),
        ({}, "169.254.1.1"),
    ],
)
def test_rate_limit_key_uses_address_appended_by_proxy(headers, expected):
    assert client_ip(_request(headers)) == expected
