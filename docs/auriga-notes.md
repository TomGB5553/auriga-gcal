# How Auriga works (reverse-engineered notes)

Auriga is the ISAE-SUPAERO instance of a commercial school information system.
There is **no calendar/iCal export and no documented public API**, so this
project drives the same private endpoints the web app uses. These notes record
what was found (via the browser's DevTools -> Network tab) so a future session
doesn't have to rediscover it. Everything here was observed in Sept-Oct 2026 and
may drift; verify before relying on a detail.

## The app

- Single-page AngularJS app at `https://auriga.isae-supaero.fr/`, hash-routed.
- The timetable view is `/#/mainContent/menuEntry/227/planning`
  (`PLANNING_PAGE` in `auth.py`). `227` is the menu entry id for "planning" on
  this instance; if it ever 404s, open the timetable in a browser and copy the
  URL.
- Loading that view makes the app call the planning API (below). Capturing that
  call's `Authorization` header is how `fetch_timetable.py` gets a token.

## Login flow (SSO)

1. Visiting the app while logged out redirects to **Keycloak**
   (`isaesupaero-auth.np-auriga.nfrance.net`, realm `npisaesupaero`, client
   `np-front`). The page shows a local email/password form **and** a button
   **"SSO ISAE-SUPAERO"**. The local form is not used.
2. That button is an identity-provider broker link. It redirects to the school's
   **Shibboleth IdP** at `eliot.isae.fr/idp/profile/SAML2/POST/SSO?execution=...`
   (branded "Central Authentication Service (CAS)" but it is SAML/Shibboleth).
3. The IdP shows **Identifiant / Mot de passe / Se connecter**. The identifier is
   the school's short login, *not* an email.
4. On success the browser is redirected back to Auriga. A one-time attribute
   consent page may appear; `auth.py` clicks through it.
5. **No MFA** at the time of writing. If MFA is added, headless login cannot work
   and the user must fall back to `fetch_timetable.py --login` periodically.

`auth.py` automates steps 1-4 with Playwright. Selectors there are deliberately
broad (`input#username, input[name='j_username']`, etc.) because the IdP is a
standard Shibboleth form.

History worth knowing: before ~Sept 2026 Auriga used a plain local Keycloak
password. The school then switched to the SSO broker described above, which broke
the first version of the login code. Expect the login page to change again.

## The API

```
GET https://auriga.isae-supaero.fr/api/plannings/me
      ?days=1&days=2&days=3&days=4&days=5&days=6&days=7
      &startDate=YYYY-MM-DD&endDate=YYYY-MM-DD
Authorization: Bearer <JWT>
```

- One call returns one week (Monday..Sunday). `fetch_timetable.py` loops
  `WEEKS_AHEAD` (13) weeks starting from this week's Monday. Whether a longer
  range works in one call was never tested.
- The **bearer token is short-lived (~60 s)**. The SPA refreshes it silently from
  the Keycloak session. So the script grabs the `Authorization` header from the
  SPA's *own* first `/api/` request and immediately uses it (via Playwright's
  `context.request`) for all the weekly calls. It does not try to keep or refresh
  tokens itself.
- Cookies alone are not enough; the bearer header is required.

### Response shape

`{ "interventions": [ ... ], "unavailabilities": [ ... ] }`

`unavailabilities` is ignored. Each **intervention** is one scheduled block:

| Field | Notes |
|---|---|
| `id` | stable integer id; used for the deterministic Google event id `auriga<id>` |
| `startDateTime`, `endDateTime` | UTC, ISO-8601 with `Z` |
| `description` | free-text *session label* (e.g. `C1-2-3`, `PC1_1/2`), **not** the course name |
| `activityType` | `{code, caption{en,fr}}`; the class type (see below) |
| `interventionPedagogicalUnits[].pedagogicalUnit` | **the course**: `caption{en,fr}` and a `code`. Admin events (presentations, visits) have an empty list |
| `interventionPrograms[].program` | the degree programme; unused |
| `interventionResources[].resource` | rooms: `caption`, `isRoom`, `customAttributes.RoomIdentity` (building number). Coupled computer labs list many rooms |
| `interventionInstructors[].person` | teacher first/last name |
| `interventionPopulations[].population` | the cohort/group caption |
| `interventionStatus.code` | e.g. `PUBLIEE`. `CANCELLED_CODES` in `events.py` (`ANNULEE`, `SUPPRIMEE`) is an **unverified guess**; check real cancelled values if one ever appears |
| `isExam` | boolean |
| `field` | observed empty `{}`; not the course |
| `participations`, `timezone` | per-student attendance data / timezone info; unused |

Activity type codes seen so far:

| Code | Caption (fr) | Our category | Title tag |
|---|---|---|---|
| `CM`, `CM_ET` | Cours magistral (étoilé) | lecture | CM |
| `PC` | Petites classes | tutorial | PC |
| `BE` | Bureau d'études | project | BE |
| `EX` | Examens (hors BE notés) | exam | Examen |
| `PRE` | Présentation | presentation | (none) |

`events.py` also maps guessed codes (`TD`, `TP`, `PROJET`, `DS`, ...) that have
not appeared yet; unknown codes fall back to category `other` (default colour).

### Quirks seen in real data

- A computer-lab session lists many coupled rooms in one event; the location
  string is long. That is real data, not a bug.
- The same course can legitimately appear as a lecture followed by a tutorial in
  the same room with a 15-minute changeover. `anomalies.py` therefore alerts on
  that pattern (the owner wanted to know), but it is not necessarily an error.
- Auriga occasionally reschedules by changing existing blocks, and the set of
  blocks in a week can change from one day to the next; that is what the
  "Timetable updated" banner reports.

## If the app changes

1. Open the timetable in a normal browser with DevTools -> Network, filter on
   `plannings`. Compare the request URL/headers/response with the above.
2. If login breaks, run `fetch_timetable.py` and look at the newest
   `login-fail-*.png` in the project folder (written on failure), then adjust the
   selectors/steps in `auth.py::_do_keycloak_login`.
3. `fetch_timetable.py --login` opens a visible browser to log in by hand and save
   the session; it is the escape hatch while the automatic path is being fixed.

## Absences ("Mes absences")

- View: `/#/mainContent/menuEntry/250` (`config.ABSENCES_PAGE`).
- The SPA POSTs a large self-built query to
  `/api/menuEntries/250/searchResult?size=30&page=1&sort=id`. Rather than
  rebuild that body, `fetch_timetable.fetch_absences()` opens the page and
  captures the response, rewriting `size=30` to `size=500` on the way out.
- Response: `content.columns` (field definitions) + `content.lines` (positional
  rows). `internalMainEntityId` is the absence id; the `intervention` column
  expands to two cells (`startDateTime`, `endDateTime`); `pedagogicalUnit`,
  `absenceReason`, `attendanceStatus` are `{en, fr}` captions. Parsed by
  `absences.parse_search_result()` by field name, not position (observed Nov 2026).
