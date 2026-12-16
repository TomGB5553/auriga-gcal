"""Pull the raw timetable JSON out of Auriga.

    python fetch_timetable.py --login
        Opens a real browser window so you can log in through the Keycloak SSO
        by hand, once. The session is saved to storage_state.json. Use this if
        the automatic login ever breaks.

    python fetch_timetable.py
        Headless. Reuses the saved session (logging in again automatically from
        the Keychain credentials if it expired), grabs a fresh API token, calls
        the planning API for the next few weeks, and writes raw_timetable.json.

Turning that JSON into calendar events is sync_to_gcal.py's job.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys

from playwright.sync_api import sync_playwright

import absences
import config
import staleness
import grades
from auth import (PLANNING_PAGE, OfflineError, _do_keycloak_login, _dump, _is_offline,
                  _looks_like_login, authenticated_page)
from notify import notify


def monday_of(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=d.weekday())


def week_ranges(weeks_ahead: int) -> list[tuple[dt.date, dt.date]]:
    start = monday_of(dt.date.today())
    return [
        (start + dt.timedelta(weeks=i), start + dt.timedelta(weeks=i, days=6))
        for i in range(weeks_ahead)
    ]


def api_url(start: dt.date, end: dt.date) -> str:
    days = "&".join(f"days={n}" for n in range(1, 8))
    return f"{config.PLANNING_API}?{days}&startDate={start}&endDate={end}"


def do_login() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        page.goto(PLANNING_PAGE)
        print("\nLog in through the SSO. When your timetable is visible, come back here.\n")
        input("Press Enter when you are logged in... ")
        context.storage_state(path=str(config.STORAGE_STATE))
        browser.close()
    print(f"Session saved to {config.STORAGE_STATE.name}")


def _grab_api_token(page) -> str:
    """Reload the planning view and capture the Authorization header the SPA
    sends on its own /api/ call. Retries a couple of reloads in case the app
    is just slow to fire its own request (not an auth problem)."""
    token: dict[str, str] = {}

    def on_request(req):
        if "/api/" in req.url and not token:
            auth = req.headers.get("authorization")
            if auth and auth.lower().startswith("bearer "):
                token["v"] = auth

    page.on("request", on_request)
    for attempt in range(3):
        # Going to the URL we're already on is a no-op for a hash route (no
        # API call fires), so reload in that case.
        if page.url == PLANNING_PAGE:
            page.reload(wait_until="domcontentloaded")
        else:
            page.goto(PLANNING_PAGE, wait_until="domcontentloaded")
        for _ in range(30):
            page.wait_for_timeout(500)
            if token:
                break
        if token:
            break
        if "#/login" in page.url or _looks_like_login(page):
            # The saved session died after open_authenticated checked it (the
            # SPA can take a while to bounce to Keycloak). Log in now; the
            # next attempt reloads the planning view with a fresh session.
            print("  session expired late -- logging in")
            _do_keycloak_login(page)
            page.wait_for_timeout(2500)
            page.context.storage_state(path=str(config.STORAGE_STATE))
    page.remove_listener("request", on_request)
    if not token:
        _dump(page, "no-api-token")
        sys.exit("Could not capture an API token from the planning page.")
    return token["v"]


def _fetch_table(page, url: str, dump, label: str, parse) -> None:
    """Open an Auriga list page and keep the table the SPA loads for it. The
    SPA builds the (large) search request itself; we only bump its page size
    so nothing hides on a page 2. Never fails the run: on any problem the old
    dump is removed, and the banner says this table wasn't checked."""
    dump.unlink(missing_ok=True)

    def bigger_page(route):
        route.continue_(url=route.request.url.replace("size=30", "size=500"))

    pattern = "**/api/menuEntries/*/searchResult?*"
    try:
        page.route(pattern, bigger_page)
        with page.expect_response(
            lambda r: "/searchResult?" in r.url and r.request.method == "POST", timeout=30_000
        ) as resp_info:
            page.goto(url, wait_until="domcontentloaded")
        resp = resp_info.value
        if not resp.ok:
            raise RuntimeError(f"HTTP {resp.status}")
        rows = parse(resp.json())
        dump.write_text(json.dumps(rows, indent=2, ensure_ascii=False))
        print(f"  {label}: {len(rows)}")
    except Exception as e:  # noqa: BLE001
        if _is_offline(e):
            raise
        print(f"  {label}: could not read ({type(e).__name__}: {e})")
    finally:
        page.unroute(pattern)


def fetch_absences(page) -> None:
    _fetch_table(page, config.ABSENCES_PAGE, config.ABSENCES_DUMP, "absences",
                 absences.parse_search_result)


def fetch_grades(page) -> None:
    _fetch_table(page, config.GRADES_PAGE, config.GRADES_DUMP, "grades",
                 grades.parse_search_result)


def fetch() -> None:
    combined = []
    try:
        with authenticated_page(headless=True) as page:
            token = _grab_api_token(page)
            req = page.context.request
            for start, end in week_ranges(config.WEEKS_AHEAD):
                resp = req.get(api_url(start, end), headers={"Authorization": token})
                if not resp.ok:
                    sys.exit(f"API error {resp.status} for {start}..{end}: {resp.text()[:300]}")
                data = resp.json()
                n = len(data) if isinstance(data, list) else "?"
                print(f"  {start} .. {end}: {n} items")
                combined.append({"startDate": str(start), "endDate": str(end), "data": data})
            fetch_absences(page)
            fetch_grades(page)
    except (SystemExit, OfflineError):
        raise
    except Exception as e:
        if _is_offline(e):
            raise OfflineError(str(e)) from e
        raise

    config.RAW_DUMP.write_text(json.dumps(combined, indent=2, ensure_ascii=False))
    print(f"\nWrote {config.RAW_DUMP.name} ({len(combined)} weeks).")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--login", action="store_true", help="log in by hand in a real browser")
    args = ap.parse_args()
    if args.login:
        do_login()
    else:
        try:
            fetch()
        except OfflineError as e:
            # no connectivity -- not actionable, next scheduled run will catch up
            print(f"offline, skipping this run: {e}")
            age = staleness.age_hours()
            if age is None or age > config.WARN_STALE_AFTER_HOURS:
                # Quiet is right for a blip, not for days without a sync.
                when = "never" if age is None else f"{age:.0f} h ago"
                notify("Auriga → Calendar: can't reach Auriga",
                       f"Last successful sync {when}. Will keep retrying.")
            sys.exit(0)
        except SystemExit as e:
            if e.code not in (0, None):
                notify("Auriga → Calendar: fetch failed", str(e.code))
            raise
        except BaseException as e:
            notify("Auriga → Calendar: fetch failed", f"{type(e).__name__}: {e}")
            raise
