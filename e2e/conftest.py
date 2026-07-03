"""Shared fixtures for the UpTime browser E2E suite.

The browser runs inside the `uptime-selenium` container (Remote WebDriver),
so it loads the dashboard via the compose-network hostname (E2E_UI_URL,
default http://frontend). The pytest process itself runs on the host and
talks to the API directly (E2E_API_URL, default http://localhost:3000/api)
for setup/cleanup.
"""

import json
import os
import urllib.error
import urllib.request
import uuid

import pytest
from selenium import webdriver
from selenium.webdriver.chromium.options import ChromiumOptions

SELENIUM_URL = os.environ.get("SELENIUM_URL", "http://localhost:4444")
UI_URL = os.environ.get("E2E_UI_URL", "http://frontend")
API_URL = os.environ.get("E2E_API_URL", "http://localhost:3000/api").rstrip("/")

# Unique per test run; embedded in every URL the suite creates so that
# re-runs never collide and teardown can delete exactly what we made.
RUN_MARKER = uuid.uuid4().hex[:8]


class ApiClient:
    """Minimal stdlib client for the monitors API (host-side)."""

    def __init__(self, base):
        self.base = base

    def _request(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            f"{self.base}{path}",
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read()
                return resp.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                parsed = json.loads(raw) if raw else None
            except ValueError:
                parsed = None
            return exc.code, parsed

    def list_monitors(self):
        status, body = self._request("GET", "/monitors")
        assert status == 200, f"GET /monitors failed: {status}"
        return body

    def create_monitor(self, url, name=None):
        """Returns (status_code, body); 201 on create, 409 on duplicate."""
        return self._request("POST", "/monitors", {"url": url, "name": name})

    def delete_monitor(self, monitor_id):
        return self._request("DELETE", f"/monitors/{monitor_id}")

    def delete_by_url_fragment(self, fragment):
        for monitor in self.list_monitors():
            if fragment in monitor["url"]:
                self.delete_monitor(monitor["id"])


@pytest.fixture(scope="session")
def api():
    return ApiClient(API_URL)


@pytest.fixture(scope="session")
def ui_url():
    return UI_URL


@pytest.fixture(scope="session")
def marker():
    return RUN_MARKER


@pytest.fixture(scope="session")
def driver():
    options = ChromiumOptions()
    options.set_capability("browserName", "chrome")
    options.add_argument("--window-size=1400,1000")
    remote = webdriver.Remote(command_executor=SELENIUM_URL, options=options)
    remote.set_page_load_timeout(30)
    try:
        yield remote
    finally:
        remote.quit()


@pytest.fixture(scope="session", autouse=True)
def cleanup_run_monitors(api):
    """After the whole session, delete every monitor this run created."""
    yield
    api.delete_by_url_fragment(RUN_MARKER)
