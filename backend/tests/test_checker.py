"""Pure-logic tests: check classification and input validation.

No database or network required; the HTTP client is replaced with fakes.
"""

import asyncio

import pytest
from pydantic import ValidationError

from app import checker
from app.schemas import MonitorCreate

# --- classify(): the up/down boundary ---------------------------------------


@pytest.mark.parametrize(
    "status_code,expected",
    [
        (199, False),  # just below the OK range
        (200, True),  # lower bound
        (302, True),  # redirects count as up (client follows them anyway)
        (399, True),  # upper bound (inclusive)
        (400, False),  # first client error
        (503, False),  # server error
    ],
)
def test_classify_boundaries(status_code, expected):
    assert checker.classify(status_code) is expected


# --- perform_check(): success and failure paths ------------------------------


class _FakeResponse:
    def __init__(self, status_code):
        self.status_code = status_code


class _FakeClient:
    """Stands in for httpx.AsyncClient; returns a canned response or raises."""

    def __init__(self, status_code=None, exc=None):
        self._status_code = status_code
        self._exc = exc

    async def get(self, url):
        if self._exc is not None:
            raise self._exc
        return _FakeResponse(self._status_code)


def test_perform_check_success(monkeypatch):
    monkeypatch.setattr(checker, "_client", _FakeClient(status_code=200))
    result = asyncio.run(checker.perform_check("https://example.com"))
    assert result["ok"] is True
    assert result["status_code"] == 200
    assert result["error"] is None
    assert isinstance(result["response_time_ms"], float)
    assert result["response_time_ms"] >= 0


def test_perform_check_bad_status(monkeypatch):
    monkeypatch.setattr(checker, "_client", _FakeClient(status_code=503))
    result = asyncio.run(checker.perform_check("https://example.com"))
    assert result["ok"] is False
    assert result["status_code"] == 503
    assert result["error"] is None


def test_perform_check_exception(monkeypatch):
    monkeypatch.setattr(checker, "_client", _FakeClient(exc=ConnectionError("connection refused")))
    result = asyncio.run(checker.perform_check("https://unreachable.invalid"))
    assert result["ok"] is False
    assert result["status_code"] is None
    assert result["response_time_ms"] is None
    assert result["error"] == "ConnectionError: connection refused"


def test_perform_check_error_is_truncated(monkeypatch):
    monkeypatch.setattr(checker, "_client", _FakeClient(exc=RuntimeError("x" * 1000)))
    result = asyncio.run(checker.perform_check("https://example.com"))
    assert result["ok"] is False
    assert len(result["error"]) <= 300
    assert result["error"].startswith("RuntimeError: x")


# --- MonitorCreate: URL validation -------------------------------------------


def test_monitor_create_accepts_http_and_https():
    assert MonitorCreate(url="https://example.com").url == "https://example.com"
    assert MonitorCreate(url="http://example.com").url == "http://example.com"


@pytest.mark.parametrize(
    "url",
    [
        "HTTP://example.com",
        "HTTPS://example.com",
        "HttpS://example.com",
        "hTTp://example.com",
    ],
)
def test_monitor_create_accepts_uppercase_schemes(url):
    # Regression: the validator once matched only lowercase "http(s)://" and
    # rejected these with a 422. RFC 3986 says schemes are case-insensitive,
    # so uppercase/mixed-case schemes must be accepted (and kept verbatim).
    assert MonitorCreate(url=url).url == url


def test_monitor_create_strips_whitespace():
    assert MonitorCreate(url="  https://example.com  ").url == "https://example.com"


def test_monitor_create_rejects_schemeless_url():
    # The frontend auto-prefixes "https://", but the API itself must refuse
    # schemeless URLs (FastAPI surfaces this as a 422).
    with pytest.raises(ValidationError):
        MonitorCreate(url="example.com")


def test_monitor_create_rejects_other_schemes():
    with pytest.raises(ValidationError):
        MonitorCreate(url="ftp://example.com")


def test_monitor_create_interval_bounds():
    assert MonitorCreate(url="https://a.com", interval_seconds=10).interval_seconds == 10
    assert MonitorCreate(url="https://a.com", interval_seconds=3600).interval_seconds == 3600
    with pytest.raises(ValidationError):
        MonitorCreate(url="https://a.com", interval_seconds=9)
    with pytest.raises(ValidationError):
        MonitorCreate(url="https://a.com", interval_seconds=3601)


def test_monitor_create_interval_defaults_to_none():
    # None means "apply the server-side default" in the route handler.
    assert MonitorCreate(url="https://a.com").interval_seconds is None
