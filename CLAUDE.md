# CLAUDE.md — handoff notes for AI sessions working in this repo

Read this first. User-facing docs are in `README.md`; how Auriga's login and API
work is in `docs/auriga-notes.md`. This file is the *why*: design decisions,
traps already hit, and how to work with the owner. **The repo is public — never
write logins, emails, tokens, IDs or the owner's real name into any file here.**

## What this project is

A personal automation. It logs in to Auriga (ISAE-SUPAERO's timetable web app,
which has no export/API) with a headless browser, pulls ~13 weeks of classes,
and mirrors them into a dedicated Google Calendar ("Auriga – Cours"). It runs
unattended on the owner's Mac via launchd and reports through macOS banners.

## Status (last verified 2026-11-03)

**Working end to end and scheduled.** Real refreshes run ~2×/day; the last
verified run succeeded. Recent work: SSO-login rewrite (school moved Auriga
behind Shibboleth), course-name titles + colours, diff-based sync, offline
tolerance, staleness checkpoints, "OK"/"updated" banners, "split class"
anomaly alert, history scrub of author emails. Nothing is half-done.

## Where things live

- **Live project: `~/Projects/automations/auriga-gcal/`** (git repo, `main`, remote `origin` on GitHub).
  Start sessions *in this folder*.
- A stale early copy may exist at `~/Documents/Apps/auriga-gcal/`. **Ignore it**
  (it predates the move; launchd cannot read `~/Documents`). Any harness notice
  that a file "changed on disk" under that path refers to the stale copy. It
  still holds old secret files and is safe for the owner to delete.
- Secrets/state, all git-ignored, all local: `storage_state.json` (Auriga
  session), `credentials.json` + `token.json` (Google), `calendar_id.txt`,
  `raw_timetable.json`, `last_success.txt`, `anomalies_seen.json`, `*.log`,
  `login-fail-*.png`. The school SSO login is in the **macOS Keychain**, service
  `auriga-gcal`, accounts `username` and `password` (written by `setup_login.py`).
- The launchd job is `com.tom.auriga-gcal`; the plist is copied to
  `~/Library/LaunchAgents/` and hard-codes `/Users/tom/Projects/automations/auriga-gcal`.

## Working here: commands

Always use the venv: `./.venv/bin/python …` (Python 3.12, Playwright 1.62).

```bash
./.venv/bin/python events.py        # parse raw_timetable.json, print what would be on the calendar
./.venv/bin/python anomalies.py     # list "split class" pairs
./.venv/bin/python staleness.py     # exit 0 = refresh due, 1 = fresh (prints age to stderr)
./.venv/bin/python fetch_timetable.py && ./.venv/bin/python sync_to_gcal.py   # a real refresh
rm -f last_success.txt              # make the next checkpoint do real work
launchctl kickstart -k gui/$(id -u)/com.tom.auriga-gcal    # run the scheduled job now
launchctl print gui/$(id -u)/com.tom.auriga-gcal | grep -E 'state =|last exit code'
tail -n 60 sync.log                 # what scheduled runs did
```

After any code change: `./.venv/bin/python -m py_compile *.py`, then a real
fetch + sync **twice** — the second run must report `CHANGES added=0 changed=0
removed=0` (that's the idempotency check; if it isn't zero something is churning).

### Agent-specific traps

- Your Bash runs **without a TTY**, so `notify()` sends *real* banners and marks
  anomalies as already-alerted. To test silently, stub the notifier and use a
  throwaway state file:

  ```python
  import pathlib, tempfile, config
  config.ANOMALY_SEEN_FILE = pathlib.Path(tempfile.mkdtemp()) / "seen.json"
  import sync_to_gcal as s
  sent = []
  s.notify = lambda title, msg, **k: sent.append((title, msg)) or True   # True = "banner shown"
  s.check_oddities()      # run the code under test, then inspect `sent`
  ```
- Scripts take 10-60 s. Run them in the background and wait for completion; don't
  chain `sleep`. Python output is block-buffered when redirected; `run_sync.sh`
  sets `PYTHONUNBUFFERED=1` for that reason.
- zsh aborts `rm -f foo-*.png` ("no matches found") when nothing matches, which
  kills `&&` chains. Name files explicitly or use `find`.
- A `git push --force…` is classified as destructive and will be blocked. Ask the
  owner to run it in their own terminal (give the exact command).
- Don't print secrets: mask tokens when inspecting `~/.git-credentials`,
  `storage_state.json`, the Keychain, or request headers.

## Design decisions (and why)

- **Playwright, not `requests`.** Login is a multi-hop SSO and the API needs a
  bearer token the SPA obtains itself. `auth.py` logs in like a user; `fetch_timetable.py`
  steals the `Authorization` header from the SPA's own first `/api/` call and
  uses it at once (token lifetime ≈ 60 s) for all weekly requests.
- **Diff-based sync, deterministic ids.** Event id = `auriga<intervention id>`
  (Google ids must match `[a-v0-9]{5,1024}`), tagged with private extended
  property `auriga=1`. A run compares each event with the live calendar and writes
  only differences, so quiet runs make zero writes and banners only fire for real
  changes. (An earlier "wipe and recreate" design was dropped.)
- **Staleness checkpoints instead of fixed run times.** The owner's Mac is on
  unpredictably (mostly during class). launchd fires 5 cheap checkpoints a day
  (08:00, 12:00, 16:00, 20:00, 23:30); each exits at once unless the last success
  is older than `REFRESH_STALE_AFTER_HOURS` (10). A failed run leaves the marker
  stale, so the next checkpoint retries. The success marker is written only after a
  fully successful sync.
- **Banner policy.** Every *real* attempt ends in one banner (updated / OK /
  failure) so silence never means "dead". Skipped checkpoints and transient
  offline conditions are silent. A Chromium that won't launch after 3 tries is
  deliberately **loud** (could be disk-full/corrupt install) whereas a network
  drop is deliberately **quiet**.
- **Titles.** `<course> · <CM|PC|BE|Examen>`; the Auriga `description` is only a
  session label ("C1-2-3"), so the course comes from `interventionPedagogicalUnits`.
  Events with no course (presentations, visits) keep their description. Colour is
  by category (`config.COLOR_BY_CATEGORY`).
- **Only future disappearances count as removals.** Past classes simply fall out
  of the fetch window; they are not cancellations. The live-calendar query starts
  8 days back so earlier-today classes are matched, not re-inserted.
- **Comparison is by instant, not string.** Google normalises times to the
  calendar's zone, so `_differs` parses and compares datetimes.
- **Anomaly rule** (`anomalies.py`): same course + shared room + different class
  type + start within 15 min of the previous end (or overlapping). The owner
  asked for this after seeing a class show as a CM block then a PC block. Note one
  course legitimately does CM→PC in one room, so those alert too (once per pair).

## Gotchas learned the hard way

- **macOS TCC:** launchd agents cannot read `~/Documents` or `~/Desktop`
  ("Operation not permitted"). Keep the project in `~/Projects/automations/auriga-gcal` (moved there from `~/auriga-gcal` in Dec 2026).
- **venv isn't relocatable.** Moving the folder means recreating `.venv`. With the
  owner's x86_64 Python 3.12, `pip install --only-binary=:all: cryptography`
  (before the rest of `requirements.txt`) avoids a failing Rust build.
- **Google OAuth in "Testing" status revokes refresh tokens after 7 days.** The
  app must be *In production* (needs homepage + privacy URLs: the GitHub repo and
  `PRIVACY.md`). `sync_to_gcal.py` recovers from `RefreshError` only when run
  interactively; under launchd it exits with an instruction.
- **Google Calendar write bursts hit rate limits.** 0.25 s between writes plus
  `_run()` exponential backoff on `rateLimitExceeded`.
- **"Offline" has several faces:** `net::ERR_*` exceptions, and a *blank*
  `chrome-error://` page reached without an exception (also mid-login). Both map
  to `OfflineError` → retried, then exit 0 silently. The same blank page once
  surfaced as a misleading "login layout changed" failure.
- **Slow wake-ups:** launchd runs missed calendar slots when the Mac wakes, when
  the system is busy; Chromium launch once timed out at 180 s. Hence launch /
  navigation / token-capture retries.
- **`login-fail-*.png`** screenshots (from `_dump()` in `auth.py`) are the fastest
  way to see why a headless login failed.
- **`CANCELLED_CODES` in `events.py` is a guess** (`ANNULEE`, `SUPPRIMEE`); no
  cancelled class has been observed yet, so the real status value is unconfirmed.
- Minor known wart: a 409 on insert falls back to update but is still counted as
  "added"; `open_authenticated` doesn't close the browser if login raises (the
  process exits right after, so it's harmless).

## Git / GitHub

- Commit messages: **no `Co-Authored-By: Claude` (or other attribution) lines** —
  the owner's explicit preference. Early commits predate this and still carry
  them; rewriting them has not been requested.
- The repo-local `user.email` is the GitHub noreply address; keep it. History was
  rewritten in Oct 2026 to replace the author emails, so **any old clone has
  diverged history: re-clone rather than pull/merge.**
- Pushing needs a **classic** personal access token with `repo` scope. A 403
  "Permission … denied to <user>" means *authenticated but not allowed*; git then
  **stores that rejected token and silently reuses it**, so retries never prompt.
  Fix: erase it from **both** helpers (`git credential-store erase` for the plain
  file `~/.git-credentials`, and `git credential-osxkeychain erase` — which removes
  only one match, so repeat) and push from a real terminal so the prompt appears.
  Fine-grained tokens default to *no* repo access, a common cause.
- Git credentials live in the macOS Keychain (global `credential.helper
  osxkeychain`, switched 2026-11-03); `~/.git-credentials` no longer holds a
  GitHub token. Pushing works with a classic `repo`-scope token.

## Working with the owner

- Not an ops/devops specialist: explain what you're doing, give exact copy-paste
  commands (one per code block), and go step by step. Ask before anything
  outward-facing or irreversible (force-push, publishing, deleting, changing
  global config). Don't commit/push unprompted.
- They care about privacy and about not being spammed by alerts, but also want
  proof the job is alive.

## Open ideas / loose ends (none required)

- Delete the stale `~/Documents/Apps/auriga-gcal/` copy (contains old secrets).
- Optionally rewrite history once
  more to drop the author display name and the four Claude co-author lines.
- A tiny `status.py` (last success, next checkpoint, last banner).
- Verify the cancelled-class status code when one appears; extend
  `CATEGORY_BY_CODE` if new activity types show up (unknown → category `other`).
- If MFA is ever added to the school SSO, unattended login is impossible; the
  fallback is `fetch_timetable.py --login` every so often.
