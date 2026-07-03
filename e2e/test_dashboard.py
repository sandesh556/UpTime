"""Browser E2E tests for the UpTime dashboard.

Each test is independent and order-safe: it navigates to the dashboard
fresh, uses URLs tagged with a per-run marker, and relies on the SPA's
5-second poll (via WebDriverWait) — never on page reloads — to observe
status changes.
"""

import re

from selenium.common.exceptions import StaleElementReferenceException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

CHECK_TIMEOUT = 20  # first check lands ~1s after POST; UI polls every 5s
POLL_TIMEOUT = 10  # one UI poll cycle, with headroom

IGNORED = (StaleElementReferenceException,)

# Column order in MonitorTable.vue.
COL_STATUS, COL_MONITOR, COL_UPTIME, COL_HTTP, COL_RESPONSE, COL_CHECKED, COL_ACTIONS = range(7)


def healthy_url(marker):
    return f"https://example.com/?e2e={marker}"


def open_dashboard(driver, ui_url):
    driver.get(ui_url)
    WebDriverWait(driver, 10).until(
        EC.text_to_be_present_in_element((By.CSS_SELECTOR, "h1.title"), "UpTime")
    )


def find_row(driver, url_fragment):
    """Return the monitor <tr> whose URL link contains url_fragment, or None.

    Always re-queries the DOM so callers survive Vue re-renders.
    """
    for row in driver.find_elements(By.CSS_SELECTOR, ".table tbody tr"):
        for link in row.find_elements(By.CSS_SELECTOR, "a.url"):
            if url_fragment in (link.get_attribute("href") or ""):
                return row
    return None


def row_cells(driver, url_fragment):
    row = find_row(driver, url_fragment)
    return row.find_elements(By.TAG_NAME, "td") if row else None


def badge_of(driver, url_fragment):
    row = find_row(driver, url_fragment)
    if row is None:
        return None
    badges = row.find_elements(By.CSS_SELECTOR, ".badge")
    return badges[0] if badges else None


def wait_for_badge_text(driver, url_fragment, expected, timeout=CHECK_TIMEOUT):
    def _check(d):
        badge = badge_of(d, url_fragment)
        return badge is not None and badge.text.strip() == expected

    WebDriverWait(driver, timeout, ignored_exceptions=IGNORED).until(
        _check,
        message=f"badge for '{url_fragment}' did not become {expected!r} within {timeout}s",
    )


def submit_monitor(driver, url, name=""):
    url_input = driver.find_element(By.CSS_SELECTOR, "input[aria-label='URL to monitor']")
    url_input.clear()
    url_input.send_keys(url)
    if name:
        name_input = driver.find_element(By.CSS_SELECTOR, "input[aria-label='Monitor name']")
        name_input.clear()
        name_input.send_keys(name)
    driver.find_element(By.CSS_SELECTOR, "form.add-form button.submit").click()


def test_dashboard_loads(driver, ui_url):
    open_dashboard(driver, ui_url)

    heading = driver.find_element(By.CSS_SELECTOR, "h1.title")
    assert heading.is_displayed()
    assert heading.text == "UpTime"

    form = driver.find_element(By.CSS_SELECTOR, "form.add-form")
    assert form.is_displayed()
    assert form.find_element(By.CSS_SELECTOR, "input[aria-label='URL to monitor']")
    assert form.find_element(By.CSS_SELECTOR, "button.submit")


def test_add_healthy_url_goes_up(driver, ui_url, api, marker):
    url = healthy_url(marker)
    # Order-safety: if another test (duplicate check) already registered this
    # URL via the API, remove it so the form submission genuinely creates it.
    api.delete_by_url_fragment(f"e2e={marker}")

    open_dashboard(driver, ui_url)
    submit_monitor(driver, url, name="e2e-healthy")

    WebDriverWait(driver, POLL_TIMEOUT, ignored_exceptions=IGNORED).until(
        lambda d: find_row(d, url) is not None,
        message="row for the new monitor never appeared",
    )
    wait_for_badge_text(driver, url, "UP")

    response_cell = row_cells(driver, url)[COL_RESPONSE].text.strip()
    assert re.fullmatch(r"\d+(\.\d+)? ms", response_cell), (
        f"unexpected response time cell: {response_cell!r}"
    )


def test_add_broken_url_goes_down(driver, ui_url, marker):
    url = f"https://e2e-{marker}-no-such-host.invalid"

    open_dashboard(driver, ui_url)
    submit_monitor(driver, url, name="e2e-broken")

    WebDriverWait(driver, POLL_TIMEOUT, ignored_exceptions=IGNORED).until(
        lambda d: find_row(d, url) is not None,
        message="row for the broken monitor never appeared",
    )
    wait_for_badge_text(driver, url, "DOWN")

    title = badge_of(driver, url).get_attribute("title")
    assert title and title.strip(), "DOWN badge should carry the error in its title attribute"


def test_duplicate_url_shows_inline_error(driver, ui_url, api, marker):
    url = healthy_url(marker)
    # Ensure the URL is registered (201 if this test runs alone, 409 if the
    # healthy-URL test created it already) so the form submit is a duplicate.
    status, _ = api.create_monitor(url, name="e2e-healthy")
    assert status in (201, 409), f"unexpected setup status {status}"
    count_before = len(api.list_monitors())

    open_dashboard(driver, ui_url)
    submit_monitor(driver, url)

    error = WebDriverWait(driver, POLL_TIMEOUT).until(
        EC.visibility_of_element_located((By.CSS_SELECTOR, "form.add-form .form-error")),
        message="inline duplicate-URL error never appeared",
    )
    assert "already registered" in error.text
    assert len(api.list_monitors()) == count_before, "duplicate submit must not add a monitor"


def test_schemeless_input_auto_prefixes(driver, ui_url, marker):
    typed = f"example.org/?e2e={marker}"  # no scheme on purpose

    open_dashboard(driver, ui_url)
    submit_monitor(driver, typed, name="e2e-schemeless")

    WebDriverWait(driver, POLL_TIMEOUT, ignored_exceptions=IGNORED).until(
        lambda d: find_row(d, f"example.org/?e2e={marker}") is not None,
        message="row for the schemeless monitor never appeared",
    )
    row = find_row(driver, f"example.org/?e2e={marker}")
    href = row.find_element(By.CSS_SELECTOR, "a.url").get_attribute("href")
    assert href.startswith("https://example.org"), f"expected https:// prefix, got {href!r}"


def test_uptime_chip_and_tick_bar_render(driver, ui_url, api, marker):
    """Round-3 polish: once a monitor has checks, its row shows a 24h-uptime
    percentage chip and at least one green tick in the history bar."""
    url = healthy_url(marker)
    status, _ = api.create_monitor(url, name="e2e-healthy")
    assert status in (201, 409), f"unexpected setup status {status}"

    open_dashboard(driver, ui_url)
    wait_for_badge_text(driver, url, "UP")

    def _uptime_rendered(d):
        cells = row_cells(d, url)
        if not cells:
            return False
        chip = cells[COL_UPTIME].find_elements(By.CSS_SELECTOR, ".uptime-chip")
        return bool(chip) and re.fullmatch(r"\d+(\.\d+)?%", chip[0].text.strip())

    WebDriverWait(driver, POLL_TIMEOUT, ignored_exceptions=IGNORED).until(
        _uptime_rendered, message="uptime chip never showed a percentage"
    )
    ok_ticks = row_cells(driver, url)[COL_UPTIME].find_elements(By.CSS_SELECTOR, ".tick.ok")
    assert ok_ticks, "expected at least one green tick for an UP monitor"


def test_sse_live_indicator_and_summary_chips(driver, ui_url, api, marker):
    """Round-3 SSE: the header indicator reports 'live' (EventSource connected
    through nginx), and the summary chips reflect at least one UP monitor."""
    url = healthy_url(marker)
    status, _ = api.create_monitor(url, name="e2e-healthy")
    assert status in (201, 409), f"unexpected setup status {status}"

    open_dashboard(driver, ui_url)

    WebDriverWait(driver, POLL_TIMEOUT, ignored_exceptions=IGNORED).until(
        lambda d: "live"
        in d.find_element(By.CSS_SELECTOR, ".live-indicator").text.strip().lower(),
        message="live indicator never reported 'live' — SSE stream not connected",
    )

    def _up_chip(d):
        chips = d.find_elements(By.CSS_SELECTOR, ".summary .chip.up")
        return chips and re.fullmatch(r"\d+ up", chips[0].text.strip())

    WebDriverWait(driver, POLL_TIMEOUT, ignored_exceptions=IGNORED).until(
        _up_chip, message="summary chip with an UP count never appeared"
    )


def test_delete_removes_row(driver, ui_url, api, marker):
    url = f"https://example.com/?e2e={marker}&case=delete"
    status, _ = api.create_monitor(url, name="e2e-delete-me")
    assert status in (201, 409), f"unexpected setup status {status}"

    open_dashboard(driver, ui_url)
    WebDriverWait(driver, POLL_TIMEOUT, ignored_exceptions=IGNORED).until(
        lambda d: find_row(d, url) is not None,
        message="row to delete never appeared",
    )

    find_row(driver, url).find_element(By.CSS_SELECTOR, "button.delete").click()
    WebDriverWait(driver, 5).until(EC.alert_is_present())
    driver.switch_to.alert.accept()

    WebDriverWait(driver, POLL_TIMEOUT, ignored_exceptions=IGNORED).until(
        lambda d: find_row(d, url) is None,
        message="deleted row is still present",
    )
