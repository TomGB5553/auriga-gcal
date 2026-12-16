"""Shared settings for the Auriga -> Google Calendar sync."""
from pathlib import Path

HERE = Path(__file__).resolve().parent

# --- Auriga ---
AURIGA_BASE = "https://auriga.isae-supaero.fr"
PLANNING_API = AURIGA_BASE + "/api/plannings/me"
# A page that requires you to be logged in; used to detect a dead session
# and as the landing page for the manual login.
LOGIN_LANDING = AURIGA_BASE + "/"

# How many weeks ahead to sync (this week + the next N-1). 13 weeks ~= 90 days.
WEEKS_AHEAD = 13

# --- files (all git-ignored) ---
STORAGE_STATE = HERE / "storage_state.json"   # saved browser session for Auriga
RAW_DUMP = HERE / "raw_timetable.json"        # last raw API response, for debugging
LAST_SUCCESS_FILE = HERE / "last_success.txt"  # timestamp of the last full sync

# launchd fires this job at several checkpoints through the day (see
# com.tom.auriga-gcal.plist); each checkpoint skips straight away if a sync
# already succeeded more recently than this, so it settles into ~2 real
# refreshes/day without needing to know your class schedule.
REFRESH_STALE_AFTER_HOURS = 10
# Offline/unresponsive runs are silent, until the calendar is this old.
WARN_STALE_AFTER_HOURS = 24

# How far ahead to list individual changes in the "Timetable updated" notification.
NOTICE_WINDOW_DAYS = 14

# "Weird timetable" alert: two blocks of the SAME course, in a shared room, of
# DIFFERENT class types (e.g. CM then PC), starting no more than this many
# minutes after the previous one ends (overlaps count too). 15 = the school's
# normal changeover; set 0 to only flag blocks that touch/overlap exactly.
ODD_BLOCK_MAX_GAP_MIN = 15
ANOMALY_SEEN_FILE = HERE / "anomalies_seen.json"  # pairs already alerted (git-ignored)

# "Mes absences" table, checked on every real refresh (see absences.py).
ABSENCES_PAGE = AURIGA_BASE + "/#/mainContent/menuEntry/250"
ABSENCES_DUMP = HERE / "raw_absences.json"         # this run's absences (git-ignored)
ABSENCES_SEEN_FILE = HERE / "absences_seen.json"  # ids already reported (git-ignored)

# "Mes notes intermédiaires" table, checked on every real refresh (see grades.py).
GRADES_PAGE = AURIGA_BASE + "/#/mainContent/menuEntry/1018"
GRADES_DUMP = HERE / "raw_grades.json"            # this run's grades (git-ignored)
GRADES_SEEN_FILE = HERE / "grades_seen.json"      # id -> mark already reported (git-ignored)

# --- Google ---
GOOGLE_CREDENTIALS = HERE / "credentials.json"  # OAuth client, downloaded from Google
GOOGLE_TOKEN = HERE / "token.json"              # saved after first sign-in
CALENDAR_ID_FILE = HERE / "calendar_id.txt"     # id of the dedicated calendar
CALENDAR_NAME = "Auriga – Cours"
TIMEZONE = "Europe/Paris"

# Language for the course name in the event title: "en" or "fr"
# (falls back to the other one when a course has only one).
COURSE_LANG = "en"

# Google Calendar colour per class category. Colour ids are 1-11:
#   1 Lavender  2 Sage  3 Grape  4 Flamingo  5 Banana  6 Tangerine
#   7 Peacock   8 Graphite  9 Blueberry  10 Basil  11 Tomato
COLOR_BY_CATEGORY = {
    "lecture": "9",       # Blueberry
    "tutorial": "10",     # Basil
    "project": "6",       # Tangerine
    "exam": "11",         # Tomato
    "lab": "7",           # Peacock
    "presentation": "8",  # Graphite
    # "other" -> calendar default colour
}
