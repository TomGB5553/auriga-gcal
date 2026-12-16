# auriga-gcal

Mirrors an ISAE-SUPAERO student timetable from **Auriga** (the school's
scheduling system, which has no calendar export or public API) into a dedicated
**Google Calendar**, automatically, from a Mac. Classes are titled with the
course name, coloured by class type, and kept up to date; you get a macOS
notification whenever something changes, breaks, or looks odd.

> **Picking this up in a new session?** Read [`CLAUDE.md`](CLAUDE.md) (design,
> decisions, gotchas, ops cheat-sheet) and
> [`docs/auriga-notes.md`](docs/auriga-notes.md) (how Auriga's login and API work).

## What you get

- A calendar called **"Auriga – Cours"** with the next ~13 weeks (90 days).
- Titles like `Applied Mathematics · CM` / `· PC` / `· BE` / `· Examen`; admin
  sessions with no course (presentations, visits) keep their own label.
- Colours by type: lecture = blue, tutorial = green, project (BE) = orange,
  exam = red, presentation = grey.
- Room, teachers, group and the Auriga session label in each event's description.
- ~2 real refreshes a day, scheduled around the fact that the laptop is not
  always on (see [How it runs](#how-it-runs)).

## How it works

```
launchd (5 checkpoints/day)
   └─ run_sync.sh
        ├─ staleness.py      skip instantly if a sync succeeded < 10 h ago
        ├─ fetch_timetable.py
        │     └─ auth.py     headless Chromium: reuse saved session, else log in
        │                    (Keycloak -> "SSO ISAE-SUPAERO" -> ISAE Shibboleth form)
        │                    then GET /api/plannings/me for each of 13 weeks
        │                    ──> raw_timetable.json
        └─ sync_to_gcal.py
              ├─ events.py     parse JSON -> Event(title, colour, room, ...)
              ├─ diff against the live calendar; write only what changed
              ├─ notify.py     macOS banner (summary / OK / failure)
              └─ anomalies.py  "same class split into two types" alert
```

| File | Role |
|---|---|
| `config.py` | every tunable setting and file path |
| `auth.py` | headless login to Auriga through its SSO; offline/error handling |
| `fetch_timetable.py` | gets the raw week-by-week JSON; `--login` = manual login fallback |
| `events.py` | JSON -> calendar events (title, colour, room, description) |
| `sync_to_gcal.py` | Google Calendar upsert/prune, change notices, success marker |
| `anomalies.py` | detects one class shown as two back-to-back blocks of different types |
| `staleness.py` | "has a sync succeeded recently?" gate + timestamp |
| `notify.py` | macOS Notification Center banners |
| `setup_login.py` | stores the school SSO login in the macOS Keychain |
| `run_sync.sh` | what launchd runs: gate -> fetch -> sync, logs to `sync.log` |
| `com.tom.auriga-gcal.plist` | the launchd job (5 daily checkpoints) |

## How it runs

launchd fires `run_sync.sh` at **08:00, 12:00, 16:00, 20:00 and 23:30**. Each
checkpoint first asks `staleness.py` whether a sync has succeeded within
`REFRESH_STALE_AFTER_HOURS` (10). If yes it exits immediately (no browser, no
banner). If not, it does a real fetch + sync. That settles into about two real
refreshes a day without needing to know when the Mac is awake, and a failed or
missed run is retried at the *next* checkpoint a few hours later, not 12 h later.

## Notifications

| Banner | Meaning |
|---|---|
| **Timetable updated** | a real refresh changed something; lists each change with its date for the next 14 days (`+` added, `~` changed, `-` removed) |
| **Auriga → Calendar OK** | a real refresh ran and nothing changed |
| **⚠️ Weird timetable: same class split into 2 types** | one course appears as two consecutive blocks of different types in a shared room (once per pair) |
| **Auriga → Calendar: fetch failed / sync failed** | something needs attention; the reason is in the banner, details in `sync.log` |
| *(nothing)* | checkpoint skipped because things are fresh, or the Mac was offline |

Banners are only shown for scheduled runs; commands you run yourself in a
terminal stay silent (`notify.py` checks for a TTY).

## Setup from scratch

Prerequisites: macOS, Python 3.12, a Google account, an ISAE-SUPAERO account
whose login works on the school SSO page.

```bash
# 1. Put the project OUTSIDE ~/Documents and ~/Desktop (macOS blocks launchd
#    from reading those). e.g. ~/auriga-gcal
git clone https://github.com/TomGB5553/auriga-gcal.git ~/auriga-gcal
cd ~/auriga-gcal

# 2. Environment
python3 -m venv .venv
./.venv/bin/pip install --only-binary=:all: cryptography   # avoids a Rust build on some Macs
./.venv/bin/pip install -r requirements.txt
./.venv/bin/playwright install chromium

# 3. Store the school SSO login in the Keychain (service "auriga-gcal")
./.venv/bin/python setup_login.py
```

**4. Google Cloud (one time).** In the Google Cloud console create a project,
enable the **Google Calendar API**, configure the OAuth consent screen
(External), and create an **OAuth client ID of type "Desktop app"**. Download its
JSON to `credentials.json` in the project folder.

**Publish the OAuth app (status "In production").** While it is in *Testing*,
Google revokes the refresh token every 7 days and the sync breaks weekly.
Publishing needs a homepage and privacy-policy URL: use this repo's URL and
`PRIVACY.md`. You will see an "unverified app" warning once when signing in;
that is expected for a personal app.

```bash
# 5. First runs (interactive)
./.venv/bin/python fetch_timetable.py     # logs in headlessly, writes raw_timetable.json
./.venv/bin/python sync_to_gcal.py        # opens a browser for the one-time Google sign-in

# 6. Schedule it. The plist hard-codes /Users/tom/Projects/automations/auriga-gcal -- edit the paths
#    (and ideally the Label) for your user first.
cp com.tom.auriga-gcal.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.tom.auriga-gcal.plist
```

If automatic login ever fails, log in by hand once:
`./.venv/bin/python fetch_timetable.py --login`.

## Everyday commands

```bash
./.venv/bin/python fetch_timetable.py          # refresh raw_timetable.json
./.venv/bin/python sync_to_gcal.py             # push it to Google Calendar
./.venv/bin/python events.py                   # print what would be on the calendar
./.venv/bin/python anomalies.py                # list "split class" oddities
./.venv/bin/python staleness.py                # exit 0 = a refresh is due, 1 = fresh
rm last_success.txt                            # force the next checkpoint to do a real run
launchctl kickstart -k gui/$(id -u)/com.tom.auriga-gcal   # run the job now
tail -f sync.log                               # watch what the scheduled job did
```

Reload the job after editing the plist:

```bash
launchctl bootout gui/$(id -u)/com.tom.auriga-gcal
cp com.tom.auriga-gcal.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.tom.auriga-gcal.plist
```

## Configuration (`config.py`)

| Setting | Default | Effect |
|---|---|---|
| `WEEKS_AHEAD` | 13 | how many weeks (~90 days) to sync |
| `REFRESH_STALE_AFTER_HOURS` | 10 | a checkpoint only does real work if the last success is older than this |
| `NOTICE_WINDOW_DAYS` | 14 | how far ahead change banners list individual classes |
| `ODD_BLOCK_MAX_GAP_MIN` | 15 | max gap for the "split class" alert; `0` = only exact touch/overlap |
| `COURSE_LANG` | `"en"` | course names in `en` or `fr` |
| `COLOR_BY_CATEGORY` | see file | Google colour id (1-11) per class type |
| `CALENDAR_NAME`, `TIMEZONE` | "Auriga – Cours", Europe/Paris | target calendar and display zone |

The checkpoint times live in `com.tom.auriga-gcal.plist`.

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| "fetch failed … login fields / layout changed" | the school changed its login page. Look at the newest `login-fail-*.png` in the project folder, update the selectors in `auth.py`; meanwhile `fetch_timetable.py --login` works by hand |
| "Login did not complete … wrong password" | school password changed: re-run `setup_login.py` |
| "Could not capture an API token" | Auriga was slow or changed; retried automatically, otherwise see `login-fail-no-api-token.png` |
| "Google sign-in needed but not running interactively" | the Google token was revoked (or the OAuth app is back in *Testing*): run `sync_to_gcal.py` by hand once |
| `Operation not permitted` in `launchd.log` | the project is under `~/Documents` or `~/Desktop`; move it |
| no banners at all | check System Settings -> Notifications; banners come from `osascript` |
| nothing happens for a day | `tail sync.log`: "up to date, skipping" is normal; a Mac that was asleep all day simply runs at the next checkpoint it is awake for |

## Security and privacy

- **Nothing secret is in git.** The SSO login lives in the macOS Keychain.
  `storage_state.json` (Auriga session), `credentials.json` / `token.json`
  (Google), `calendar_id.txt`, `raw_timetable.json` (your timetable, with your
  name) and all logs are git-ignored local files. See `.gitignore`.
- The script talks only to Auriga, the school SSO and Google's APIs. See
  [`PRIVACY.md`](PRIVACY.md).
- Treat `credentials.json`, `token.json` and `storage_state.json` as secrets; the
  repo is public.

## Limitations

- It scrapes a private web app, so a change to Auriga or the school SSO can break
  it. The failure banners and the saved screenshots exist to make that quick to
  diagnose.
- The Mac must be on and online at some point during the day; it cannot sync
  while asleep.
- If the school ever adds MFA to the SSO, unattended login stops working.
