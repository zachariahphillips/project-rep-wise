# RepWise — Build Plan

A mobile-first workout app that **builds you a training plan from your goals**, then becomes the logbook you use on the gym floor — and adjusts the plan as you get stronger.

**Current status (Phase 5D3, 2026-12-23):** Skeleton plus email/password auth: signup with a lb/kg preference, login with remember-me and safe `?next=` redirects, POST-only logout, and a signed-in `/today` placeholder. Phase 1B added the exercise model, a 64-exercise library with coverage guarantees, and the `/exercises` browse/search/detail screens with a bottom tab bar. Phase 1C1 added workouts: start / resume / finish / discard from Today, with the finish rules enforced server-side. Phase 1C2 made the workout screen usable: pick exercises, then log, edit, and delete sets inline. Phase 1C3 added History: past workouts in local time, with after-the-fact edits and deletes. Phase 1D added equipment ("what I have") and main-muscle filter chips to the exercise list and picker. Phase 1E1 added custom exercises you can create, including straight from the workout picker, 1E2 lets you edit them, and 1E3 deletes unused ones or archives ones with history. Phase 1 is complete. Phase 2A made the repo deploy-ready: the PythonAnywhere WSGI template, the preflight and smoke-test scripts, and the README runbook. Phase 2B made it installable: a web manifest, generated app icons, and iOS home-screen tags. Going live (2C, 2D) is parked in favor of features. Phase 3A shows "Last time" on each exercise card in a workout and recent sessions on the exercise page. Phase 3B pre-fills new rows with last time's numbers, greyed out until you touch the row. Phase 3C detects PRs (heaviest, estimated 1RM, reps) when you finish, with a "New PR!" flash and badges in History and on the exercise page. Phase 3 is complete. Phase 4A saves a finished workout as a named template, listed on a Templates screen, 4B starts a workout from one with targets and suggested weights, and 4C builds and edits templates by hand. Phase 4 is complete. Phase 5A adds the goals questionnaire: six one-per-screen questions saved as a training profile, with an editable summary and a health disclaimer. 5B turns a profile into a plan skeleton (split, days, and movement-pattern slots with sets, reps, rest, and progression) in pure Python. Phase R1 laid the "Iron & Electric" design foundation: color tokens for light and dark, self-hosted Archivo and Inter, a component layer with macros, a dev-only `/styleguide`, and a lint that stops new raw palette classes. Phase R2 moved the app shell, Today, the workout screen, set rows, and the exercise picker onto it, with a springy check-off on each set. Phase R3 moved every other screen onto it, put movement-pattern colors on exercise and template rows, and swapped the indigo icons and theme color for the volt weight plate. Phase R4 added the energy moments: a "Session complete" screen with counted-up stats and a lime "New PR!" burst, a rotating line and this week's plates on Today, and a copy pass. The redesign is complete. Phase 5C fills the skeleton's slots with exercises you have the gear for and that spare your limitations, falling back to the closest pattern or dropping a slot with a reason, the same plan every time for the same answers. Phase 5D1 saves plans: programs with their days and slots, the answers, seed, and reasons they came from, one active plan per user, and the rotation's next day and week number. Phase 5D2 added the plan screen: "Build my plan" from your goals, then `/plan` with the week, each day's exercises and targets, the next-up day highlighted, and a line for any slot that was skipped. Phase 5D3 lets you rebuild after changing your answers (behind a confirm; old workouts stay) and gives Today three plan states: answer the questions, build your plan, or your next-up day. 1701 pytest tests green. Next is 5E1 (start a plan workout), then 5E2 (the plan workout screen).

---

## Vision

Answer six questions (goal, experience, days per week, time per session, equipment, limitations) and get a sensible multi-week program. Each day, open the app, tap "Start workout," and log sets with the numbers already pre-filled from last time. The app celebrates PRs, tells you when to add weight, notices when you've stalled, and reshuffles when you miss a day.

It should feel like a coach that knows the rules — not a chatbot.

## The zero-token rule (non-negotiable)

**Every core feature runs on deterministic Python. The app must be fully functional with `OPENAI_API_KEY` unset.**

- Plan generation, progression, PR detection, stall detection, rescheduling, stats, and charts are all rules + math. No LLM calls.
- AI features (Phase 10, optional) must be: user-triggered (never automatic on page load), rare (≈ once per plan or once per month), capped per user per day, and cached in the DB so the same answer is never paid for twice.
- Tests never hit a real AI API. If a phase adds an AI call, it also adds a `/cost` line item and a daily cap — the PantryPal Phase 3C pattern.

Using AI to *build* the app is fine. The app itself spending tokens on routine work is not.

## Locked decisions

| Decision | Choice | Why |
|---|---|---|
| **Name** | RepWise (working name) | Easy to change before Phase 0 pushes to GitHub |
| **Folder + repo** | `project-rep-wise` | Matches the `project-*` convention |
| **Backend** | Python + Flask, app-factory pattern | Same stack as PantryPal and Pawsitive Coach |
| **Database** | SQLite (WAL mode) | Zero infra; same hardening patterns as PantryPal |
| **Auth** | Flask-Login + Werkzeug pbkdf2 | Copy PantryPal's Phase 1A almost verbatim |
| **UI** | Jinja + htmx + compiled Tailwind CLI | Same as PantryPal's end state (skip the CDN phase) |
| **Charts** | Decide at Phase 5 (server-rendered SVG vs. one small vendored JS lib) | Avoid a dependency until it's needed |
| **Hosting** | PythonAnywhere free tier | Same no-cost path PantryPal settled on |
| **Port** | 5002 | 5000 = Pawsitive Coach, 5001 = PantryPal |
| **Units** | lb default, per-user kg toggle | Store each set's weight **with its unit**; convert only for display |
| **Multi-user** | Solo accounts (no households) | Training data is personal; sharing can come later |

---

## Phased build — each phase ends at a useful state

Every phase follows the PantryPal workflow: plan → implement → `tests/test_phase_XX.py` → full `pytest -q` → mobile-viewport visual check for UI phases → commit `Phase XX: <description>`.

### Phase 0 — Setup (1 sitting) — DONE 2026-11-18

- `git init`, `.gitignore`, `.env.example`, `requirements.txt` (pinned, with comments)
- `AGENTS.md` (adapted from PantryPal's: personal-project boundary, git identity pin, workflow, zero-token rule)
- Hello-world Flask app factory on `localhost:5002`, `/healthz` returning the phase
- `tests/conftest.py` with the CSRF-aware `Client` wrapper copied from PantryPal
- Tailwind CLI build (`npm run build:css`) from day one
- GitHub Actions running `pytest -q` on push

**End state:** project exists, runs, tests run in CI, on GitHub.

### Phase 1 — Foundation: log a workout

#### 1A — Auth (1 sitting) — DONE 2026-11-19
- Signup / login / logout, `User` model, CSRF, safe `?next=` handling (port PantryPal's `_is_safe_next_url` and the production `SECRET_KEY` guard)

Shipped:
- `User` model (`models.py`) with pbkdf2 password hashing, `unit_pref` (`lb`/`kg`, chosen at signup as two big toggle buttons), and a `first_name` helper
- `SignupForm` / `LoginForm` (`forms.py`); name and email are whitespace-stripped *before* validation, because phone autocomplete adds trailing spaces and the `Email()` validator rejected them (caught by `test_email_is_normalized`)
- Emails are lowercased; unknown email and wrong password share one error message so the form doesn't reveal which emails have accounts
- Remember-me defaults on (phone-first); logout is POST-only
- `/` shows the landing page when signed out and redirects to `/today` when signed in; `/today` is a placeholder until Phase 1C
- Shared `_macros.html` (`text_field`, `primary_button`), flash messages, and a header with Sign out in `base.html`; dark mode throughout
- `tests/test_phase_1a.py` — 29 cases; `conftest.py` gains `sign_up` / `log_in` / `log_out` helpers and a `two_clients` fixture
- Visual check at 390×844: signup → kg selected → lands on Today with welcome flash

#### 1B — Exercise library (split into three 1-sitting chunks)

Split so the tag vocabulary is settled on a small data set before 60 exercises depend on it. Filters and custom exercises moved after 1C (as 1D and 1E) so real workout logging arrives sooner.

##### 1B1 — Exercise model + tag vocabulary (1 sitting, no UI) — DONE 2026-11-20
- `Exercise` model (see "Data model"), with `is_custom` / `owner_user_id` columns present from the start even though 1E is what uses them
- Controlled vocabularies as module constants: movement patterns, muscles, equipment, stresses (see "Exercise library")
- `seed_exercises.py`: idempotent upsert keyed on `slug`, safe to re-run against a live DB
- ~15 core lifts (squat, bench, deadlift, row, overhead press, pull-up, lunge, RDL, etc.)
- Tests: every seeded tag is in its vocabulary, slugs are unique, re-running the seed changes nothing

Shipped:
- `exercise_vocab.py`: movement patterns, muscles, equipment, stresses, the four equipment profiles, `fits_equipment()`, and `validate_exercise()`. No Flask/DB imports (pinned by an AST-based test) so the 5B generator and 1E form can share it
- `Exercise` model with JSON list columns for muscles/equipment/stresses; `increment_lb` / `increment_kg` replace the single `default_increment` (both NULL = progress by reps, e.g. push-ups and pull-ups)
- `seed_exercises.py` with 15 core lifts covering all seven main movement patterns; runs on every `create_app()` so deploys pick up library edits automatically. Updates rows in place (ids stable for logged sets), never deletes, never touches custom exercises, and refuses to boot on invalid seed data
- Validation caught one real bug during testing: `difficulty: True` passed because Python's `bool` is an `int`
- `tests/test_phase_1b1.py` — 44 cases

##### 1B2 — Fill out the library (1 sitting, data only) — DONE 2026-11-23
- Grow to ~60 exercises so every movement pattern has options for each equipment profile (full gym, home gym, dumbbells only, bodyweight only)
- Coverage test: every movement pattern × equipment profile has at least one exercise. This is the guarantee Phase 5's generator relies on

Shipped:
- Library data moved to `exercise_library.py` (one compact `_ex(...)` row per exercise); `seed_exercises.py` is now logic only. The original 15 lifts are unchanged, so no existing rows are rewritten
- 64 exercises across all 11 movement patterns, including isolation moves tagged `is_compound=False` so the generator can prefer compounds for main slots
- Two explicit coverage gaps, listed in `KNOWN_GAPS` in the test: **vertical pull for dumbbells-only and bodyweight**. There's nothing overhead to pull from, so the 5B generator must fall back to a horizontal pull there. The test fails if a gap gets filled without the list being updated
- Also guaranteed: ≥2 compound options per main pattern in a full gym (for 5C swaps), every vocabulary value is used by at least one exercise, and in a full gym each core pattern has an option avoiding each stress (except squats and knees, where the generator substitutes a hinge)
- `tests/test_phase_1b2.py` — 81 cases

##### 1B3 — Browse + search (1 sitting) — DONE 2026-11-24
- `/exercises` grouped by movement pattern, search by name, simple detail view (muscles, equipment, stresses)
- Bottom tab bar (Today / Exercises), same safe-area pattern as PantryPal
- The search becomes the exercise picker 1C reuses

Shipped:
- `/exercises`: groups in vocabulary order (main lifts first), alphabetical within each group; each row shows equipment (or "Bodyweight") and main muscles
- Search matches every word against name **and** tags, so "dumbbell chest" narrows and "lower back" matches the `lower-back` tag. Live via htmx (200 ms debounce, URL kept in sync with `hx-replace-url`), and still works as a plain GET form without JavaScript. Results render from `_exercise_list.html`, the swap target 1C's picker will reuse
- htmx history restores get the full page (they send `HX-Request` too), so Back after a search doesn't render a bare fragment
- `/exercises/<slug>`: main vs secondary muscles, equipment, a "go easy if you have issues with" stress section, and progression in the user's unit ("Add 2.5 kg…", or "add reps" for bodyweight moves)
- Visibility helper `_visible_exercises_query()`: global exercises plus your own custom ones; another user's custom exercise is hidden from the list and search, and 404s on its detail page
- `exercise_vocab.label()` and `DIFFICULTY_LABELS` for display text
- Fixed bottom tab bar (Today / Exercises) with `aria-current` and iPhone safe-area padding
- `tests/test_phase_1b3.py` — 30 cases. Visual check at 390×844: list, live "dumbbell chest" search, and squat detail

#### 1C — Freeform workout logging (split into three 1-sitting chunks)

Behavior decisions (2026-11-24):
- **Finish keeps every set with a weight and reps**, checked or not; rows missing either are dropped. Exception (1C1): rep-progressed exercises (no plate increment, e.g. push-ups, pull-ups) only need reps. Exercises left with no sets are dropped too
- **Open workouts are never auto-finished.** Today shows "Resume workout" with finish / discard options, however long it's been
- **Finishing with no kept sets is a discard**, so history never fills with empty workouts
- **Exercises stay in the order added**; reordering is a later nicety
- Only one in-progress workout per user at a time

##### 1C1 — Workout lifecycle (1 sitting) — DONE 2026-11-25
- `Workout` and `WorkoutSet` models (see "Data model"); sets store weight **with its unit** and a client-generated `client_id` for Phase 9's idempotent offline sync
- Start (`POST`), discard, and finish routes; starting while one is open resumes it instead of creating a second
- Today: "Start empty workout" when idle, "Resume workout" card (started time, exercise/set counts) when one is open
- The finish rules above, enforced server-side and tested

Shipped:
- `Workout`, `WorkoutExercise`, `WorkoutSet` models. `WorkoutExercise` is new versus the first-cut data model: it holds an exercise's place in the workout before any sets exist, which the "order added" rule needs
- A partial unique index (`user_id WHERE finished_at IS NULL`) backstops "one open workout per user"; a racing second Start falls back to resuming
- `POST /workouts/start`, `GET /workouts/<id>` (read-only active screen until 1C2), `POST /workouts/<id>/finish`, `POST /workouts/<id>/discard` (with a confirm). Someone else's workout, or a finished one, is a 404
- Finish logic lives in `WorkoutSet.is_logged` and `Workout.prune_unlogged()`; `program_day_id` / `template_id` are deferred to the phases that add those tables
- Today tab stays highlighted on the workout screen; `relative_time` Jinja filter ("just now", "3 days ago")
- `tests/test_phase_1c1.py` — 30 cases. Visual check at 390×844: idle Today, resume card, active screen, finish flash

##### 1C2 — Logging sets (1 sitting) — DONE 2026-11-30
- Active workout screen: add exercises with the 1B3 picker (`_exercise_list.html`), then add / edit / delete sets via htmx
- Big thumb-friendly inputs with numeric keypads (`inputmode="decimal"` for weight, `numeric` for reps); weight defaults to the user's unit
- Remove an exercise from the workout (and its sets)

Shipped:
- Picker at `/workouts/<id>/add`: the same list and live search, with rows as "add" buttons when `pick_action` is set. Adding an exercise appends it with one blank set in the user's unit and scrolls to its card
- "+ Add set" copies the previous set's weight and reps (not its done state), since the next set is usually the same
- Set rows save on change. Success is a **204 with no swap**, so a reply landing mid-typing can't overwrite the next field; only a rejected value re-renders the row, keeping what was typed plus the message. The next good save from that row returns a clean row to clear it
- Weight accepts `62,5`, 0–2000; reps are whole numbers 0–999; blank is allowed for either (finish drops it)
- Every workout request is queued through `#workout-exercises` (`hx-sync`), so tapping "+ Add set" right after editing can't copy a stale value
- Gotcha found in the browser check: htmx silently skips a request when the form fails browser validation, so `pattern="[0-9]*"` on reps made "abc" vanish with no save and no message. Rows are `novalidate`; the server is the only judge
- A hidden first submit button makes Enter save rather than hit the row's delete button
- Remove exercise uses `hx-confirm`; nested set / exercise ids are checked against the workout in the URL, so mixing your workout id with someone else's set id is a 404
- `tests/test_phase_1c2.py` — 62 cases. Visual check at 390×844: picker search, typed weight/reps saving across fields, done-tick tint, prefilled second set, error and recovery, finish flash

##### 1C3 — History (1 sitting) — DONE 2026-11-30
- `/history`: finished workouts, newest first, with date, duration, and exercise / set counts
- `/history/<id>`: every exercise and set; edit or delete a set after the fact
- Delete a whole past workout (with confirm)
- Strict per-user isolation: other users' workouts 404

Shipped:
- History tab (Today · History · Exercises). The list pages 20 at a time and shows each workout's exercise names
- Dates and times render in the device's timezone: the server emits a UTC fallback inside `<time datetime="…Z" data-local="date|time">`, and a small script in `base.html` rewrites it (also on `htmx:load`)
- The detail page reuses the 1C2 cards and rows. `workout.is_open` picks the routes (`/workouts/…` vs `/history/…`) and hides "+ Add set", "Remove", and "+ Add exercise" for finished workouts
- **A past set must stay logged**: blanking its reps, or the weight on a plate-loaded exercise, is refused ("Enter reps, or delete the set."). History edits leave `logged_at` alone
- Deleting a past set asks first. An exercise's last set removes the exercise; the workout's last set deletes the workout (`HX-Redirect` to `/history`), so history never holds an empty workout
- Set saving is one `_save_set()` helper shared by both screens
- `tests/test_phase_1c3.py` — 52 cases. Visual check at 390×844: list, detail with local time (7:02 AM from 15:02 UTC), edit saved, blank-weight refusal. The browser check skipped the delete flows (covered by tests)

#### 1D — Exercise filters (1 sitting) — DONE 2026-12-01
- Tap-to-filter chips for equipment and muscle group on `/exercises` and in the picker

Shipped:
- One shared `_exercise_filters.html`: search box plus two horizontally scrolling chip rows, all in one GET form, so search and chips combine and the URL (`?q=&eq=dumbbells&muscle=chest`) is shareable and survives reload. Works without JS via a noscript "Apply filters" button
- **Equipment chips mean "what I have"**: an exercise shows only if you have all of its equipment, and bodyweight exercises always fit. Same rule as the planner's `fits_equipment()`, so the list matches what plans will offer
- Muscle chips match main muscles only. Within a group, chips widen (Biceps + Triceps); across groups, they narrow (Dumbbells + Chest = 3 exercises)
- The results header shows the match count and a "Clear filters" link; empty states say which filters to loosen. Unknown chip values are ignored
- Layout gotcha: a `<fieldset>` defaults to `min-width: min-content`, so the chip rows widened the page until `min-w-0`; then the `sr-only` (absolutely positioned) checkboxes still escaped the scroll row's clipping until each chip label got `relative`
- `tests/test_phase_1d.py` — 27 cases. Visual check at 390×844: page stays 390 wide, tapping Dumbbells then Chest updated the URL, count, and list

#### 1E — Custom exercises (split into three sittings)
Custom exercises (`is_custom`, `owner_user_id`) are visible only to their owner and must pick tags from the same vocabularies, so the planner can use them later.

##### 1E1 — Create (1 sitting) — DONE 2026-12-02
- "New exercise" form: name, movement pattern, main / secondary muscles, equipment, compound or isolation, difficulty, and "progress by weight" vs "progress by reps" (sets the increments)
- Server-side validation with `validate_exercise()`; reject a name that duplicates one of your own exercises
- Collision-free slugs for custom exercises (slugs are unique across global and custom)
- Custom exercises show up in the list, the picker, and the filters, marked "Custom"
- "Can't find it? Create one" from the picker's empty search adds the new exercise straight to the workout

Shipped:
- `/exercises/new` (`CustomExerciseForm`): every choice comes from `exercise_vocab`, plus optional "Puts strain on" joints so the planner can respect limitations. "How it gets harder" picks the increments: small jumps (5 lb · 2.5 kg), big jumps (10 lb · 5 kg), or reps (no weight needed when logging). The saved row is re-checked with `validate_exercise()`
- A muscle ticked as both main and secondary counts as main. Duplicate names are rejected (case-insensitive) against **your own exercises and the library**, so the picker never shows two "Push-Up"s; other users' names don't count
- Slugs are `u<user id>-<name>`, with `-2`, `-3` on collisions and ASCII folding ("Übung" → `ubung`). A test keeps library slugs out of the `u<digits>-` space, so a future library addition can't collide with a custom slug and break the startup seed
- Entry points: "+ New" on Exercises, "Can't find it? Create your own" under every list, and `Create "<search>"` on an empty search. All of them carry the search text and chips into the form. From the picker, the new exercise goes straight into the workout with a blank first set. A stale or foreign `workout_id` is ignored, so the form is never lost
- "Custom" badge on list rows and the detail page
- `tests/test_phase_1e1.py` — 54 cases. Visual check at 390×844: picker search → `Create "Landmine Press"` → form (390 wide, chips wrap) → added to the workout; badge in the filtered list

##### 1E2 — Edit (1 sitting) — DONE 2026-12-02
- Edit form for your own exercises only; global ones stay read-only
- Edits change the exercise everywhere, including past workouts (the name shows in History)
- Switching an exercise with logged sets from "by reps" to "by weight" would make past weightless sets invalid: block that switch, or warn and allow it (decide at 1E2)

Shipped:
- `/exercises/<slug>/edit`, linked as "Edit" on the detail page of your own exercises. Library and other users' exercises are a 404. Create and edit share `exercise_form.html` and `CustomExerciseForm` (`load()` fills it from the saved row)
- **The slug never changes**, even on rename, so links and history keep working. The duplicate-name check skips the exercise itself
- **Decided: block the switch.** "Add reps" → "add weight" is refused once the exercise has a set with reps but no weight, including sets in an open workout (Finish would otherwise silently drop them). Other edits still save. The message suggests creating a new exercise for the weighted version. Weight → reps is always allowed (the weight becomes added load)
- `tests/test_phase_1e2.py` — 28 cases. Visual check at 390×844: Edit link on the detail page, form prefilled with every saved choice

##### 1E3 — Delete or archive (1 sitting) — DONE 2026-12-03
- With no logged sets, it's a hard delete
- With logged sets, archive instead: add `archived_at` (an explicit, idempotent `ALTER TABLE`), hide it from the list, picker, and future plans, and keep it in History. Offer an un-archive option
- Removing it from an open workout follows the normal finish rules

Shipped:
- First schema change on a shipped table: `ADDED_COLUMNS` in `app.py` plus `_add_missing_columns()` runs after `db.create_all()` on every boot and only alters what's missing. Tested on a rebuilt pre-1E3 schema and on the real 1E1 visual-check database
- One button on your own exercise's page. With no logged sets it reads "Delete exercise" and deletes outright, taking any blank rows in an open workout with it. With logged sets, including ones in an unfinished workout, it reads "Archive exercise" and says why before you tap. Both ask to confirm; the name inside the inline `confirm()` is `tojson | forceescape`d (tested with a hostile name)
- Archived: hidden from the list, search, filters, and the picker (adding by id is a 404). Still shown in History and in an open workout, which can still finish. Its page shows an "Archived" notice with Restore; there's no path from archived to deleted. Its name stays taken ("Restore it instead")
- "Archived exercises (N)" link at the bottom of Exercises, shown only when there are any, leading to `/exercises/archived`
- **Phase 5 planner must use `_visible_exercises_query()` (archived excluded) or filter `archived_at IS NULL`**
- `tests/test_phase_1e3.py` — 29 cases. Visual check at 390×844: migration on the old database, a set logged in the open workout, then the detail page switched to "Archive exercise" with its explanation

**End state:** a working (if plain) lift log you can use on your phone.

### Phase 2 — Deploy (split into four sittings)

Ship early so real gym use drives the rest of the roadmap. Already done in 1A: `/healthz` with a DB check, production cookie flags, the production `SECRET_KEY` guard, `ProxyFix`, and the `SQLITE_JOURNAL_MODE=DELETE` switch for PythonAnywhere's filesystem.

##### 2A — Deploy-ready repo (1 sitting, code only) — DONE 2026-12-04
- `pythonanywhere_wsgi.py.example` and a pinned `requirements.txt` check
- Port PantryPal's `scripts/pythonanywhere_preflight.py`: run on the server before Reload; checks env vars, a real secret key, the DB path is absolute and writable, journal mode, compiled CSS present
- Port `scripts/prod_smoke.py`: hits a live URL for `/healthz`, signup, a logged set, and the HTTPS cookie flags
- README deploy runbook adapted from PantryPal (one-time setup, Web tab, redeploys)

Shipped:
- `pythonanywhere_wsgi.py.example` loads the server `.env` *before* setting its defaults (production, `data/repwise.sqlite3`, `DELETE`). `load_dotenv` never overrides a variable that's already set, so the other order would silently ignore `.env`; a test fails if the order flips
- `requirements.txt`: every package now has a floor and a below-next-major cap (test-enforced), so a server `pip install` can't pull a major version CI never ran
- `scripts/pythonanywhere_preflight.py` errors on: missing `.env`, `FLASK_ENV`≠production, debug on, a placeholder or under-32-character secret, a non-`sqlite:////` URL, a database folder that is missing or unwritable, journal mode other than `DELETE`, missing `data/` or `backups/` (`--create-dirs` makes them), missing or empty compiled CSS, and app packages that don't import (wrong virtualenv). A database outside `data/` is only a warning. The README's sample `.env` is test-checked to pass it
- `scripts/prod_smoke.py <username|URL>` covers `/healthz` (the phase must match the local checkout, which catches a stale deploy), signup, start a workout, add Goblet Squat, an htmx set save (204), finish, History, a custom exercise, sign-out, then a remember-me sign-in. Over HTTPS it checks that `session` and `remember_token` are Secure, HttpOnly, and SameSite=Lax. It uses random users so it's safe to rerun live. pytest runs it end to end against a real threaded server, so a route or markup change breaks the test, not the deploy. It also passed against local gunicorn
- README "Deploy to PythonAnywhere": a short every-deploy list, one-time setup, preflight, the Web tab (including Force HTTPS), the smoke test (live and local gunicorn), and redeploys. Backups are marked as 2D
- `data/` and `backups/` gitignored
- `tests/test_phase_2a.py`: 47 cases

##### 2B — Installable app (1 sitting, code only) — DONE 2026-12-05
- `site.webmanifest` (standalone, theme color, start URL `/today`), 192 / 512 / maskable icons, `apple-touch-icon`, iOS status-bar meta tags
- Check it in the browser at phone size; offline support is still Phase 8

Shipped:
- `/site.webmanifest` is a route, not a static file, so it's served as `application/manifest+json` and icon URLs come from `url_for`. Fields: standalone, portrait, `id` and `start_url` `/today` (signed out, that goes to login and back), scope `/`, theme indigo-600, background stone-50 (`THEME_COLOR` and `MANIFEST_BACKGROUND_COLOR` in `app.py`)
- Icons (R3 replaced the dumbbell and indigo with the volt weight plate): a white dumbbell on indigo, drawn by `scripts/make_icons.py` in pure Python (no Pillow) from one set of shapes into 192 and 512 rounded "any" icons, a full-bleed maskable 512 with the mark inside the 40% safe circle, a full-bleed 180 `apple-touch-icon` (iOS paints transparency black), a 32 favicon, and `favicon.svg`. Tests check the committed files match the generator pixel for pixel
- `base.html` head: manifest, SVG and PNG favicons, `apple-touch-icon`, `mobile-web-app-capable`, `application-name`, and status-bar style `default`. `black-translucent` would slide the header under the iOS status bar, since the header has no top safe-area padding. `/favicon.ico` 301s to the 32 icon
- Chrome DevTools: `Page.getAppManifest` reports no errors and `Page.getInstallabilityErrors` reports none. The real Add to Home Screen on iOS happens in 2C
- `tests/conftest.py`: `Client` only scrapes CSRF tokens from HTML responses, so tests can fetch images
- `tests/test_phase_2b.py`: 29 cases

**Parked 2026-12-05:** 2C and 2D wait until you want the app on your phone; feature work comes first. 2A and 2B left the repo ready to deploy, so they're still the next deploy steps whenever you pick that back up. Run `scripts/prod_smoke.py` against local gunicorn now and then so the deploy path doesn't rot.

##### 2C — Go live (1 sitting, together) — PARKED
- You: create the PythonAnywhere account and do the Web-tab clicks. Me: walk through the runbook step by step and debug whatever breaks
- Run the preflight on the server, Reload, then the smoke test against the live URL
- Install on your phone from Safari's "Add to Home Screen" and log a real set

##### 2D — Backups (1 sitting) — PARKED
- Port `scripts/backup_sqlite.py` (online SQLite backup API, so it's safe while the app runs) and schedule it daily on PythonAnywhere
- Prove a backup restores: restore into a scratch DB and boot the app on it
- Backup reminder ported from PantryPal if the scheduled task can't cover it

**End state:** RepWise on a public URL, installed on your phone.

### Phase 3 — "Last time" and PRs (split into three sittings)

##### 3A — "Last time" (1 sitting) — DONE 2026-12-05
- Each exercise in the active workout shows last session's sets ("Last: 175 × 8, 8, 7")
- The exercise page lists your recent sessions

Shipped:
- Each card in an open workout shows a line under the name, e.g. "Last time, Thu, Dec 3: 50 lb × 10, 10 · 55 lb × 7". The date links to that workout in History; with no history it says "First time logging this." Hidden on History's own cards
- "Last time" means your most recent *finished* workout with the exercise, in History's order (`started_at`, then id). It includes all its sets of that exercise, even across two cards. The open workout, other users, and deleted workouts never count
- `_format_sets()`: consecutive sets at the same weight and unit share one load; any change starts a new group after " · ". Weights show in the unit they were logged in. Rep-progressed moves show `BW` or `+25 lb`
- The card calls `last_session(exercise)` as a Jinja global, cached per request in `g`, so the line comes back on every htmx swap (add or delete a set, remove an exercise) without each route passing it
- Exercise page: a "Your recent sessions" section with the newest 5 (`RECENT_SESSIONS_SHOWN`), each linking to History, with an empty state. Archived exercises keep theirs
- `tests/test_phase_3a.py`: 28 cases. Visual check at 390×844 on a seeded copy of the 1E1 database: first time, weighted, and BW/+load lines, plus the detail list. No horizontal overflow

##### 3B — Pre-fill from last time (1 sitting) — DONE 2026-12-07
- Adding an exercise to a workout creates as many rows as last time, showing last time's numbers as ghost values (placeholders), not real values
- Ticking Done on an untouched row saves the ghost values; typing over them saves what you typed; untouched rows are dropped on finish like blank ones are today
- Doesn't change what "logged" means (`WorkoutSet.is_logged`) or the finish rules

Shipped:
- `WorkoutSet.suggested_weight` / `suggested_reps`, added on boot through `ADDED_COLUMNS`; verified on the real pre-3B visual-check database. Phase 5's "start from plan" can fill the same columns
- Adding an exercise creates one row per set from your last finished session with it (the 3A lookup), each suggesting that set's numbers in that set's unit. With no history it's one blank row as before. A custom exercise created from the picker skips the lookup: it has no id yet, and the query would autoflush it outside the slug-race handling
- The rule: a row you touch (by typing in it or ticking Done) takes its suggestion for any field you left blank. So typing only reps keeps last time's weight. An untouched row stays blank and is dropped on finish. Open workouts only; History edits never refill
- It runs twice, identically. In the browser, an `htmx:configRequest` listener in `base.html` fills blank `data-suggested` inputs just before the request, so the row shows real values with no swap (saves stay 204, the 1C2 no-swap-while-typing rule). On the server, `_save_set()` does the same for no-JS posts
- **Changed 1C2 behavior:** "+ Add set" now *suggests* the row above (what was entered, otherwise its suggestion) instead of copying it as real values, which saved a row you never did. The 1C2 test and its end-to-end flow were updated to tick Done on the added set
- Visual check at 390×844: three greyed rows from last time. Typing 12 reps on row 1 filled its weight 50 in place, ticking Done on row 3 saved 55 × 7, and row 2 stayed blank (confirmed in the database, both saves 204)
- `tests/test_phase_3b.py`: 24 cases, including a migration test that rebuilds the old table rather than using DROP COLUMN, so it runs on older SQLite too

##### 3C — PRs (1 sitting) — DONE 2026-12-08
- Pure-Python records module: heaviest weight, best estimated 1RM (Epley), most reps at a given weight. Compared across lb and kg, so a unit switch can't fake a PR. Rep-progressed moves only get rep PRs
- Detected on finish against your prior history; a "New PR" flash plus PR badges in History
- Derived from `workout_sets` at query time (see Data model); no cache table yet

Shipped:
- `records.py` (no Flask or DB imports) replays sessions oldest first. Three kinds: **Heaviest** (load above every earlier set), **Est. 1RM** (Epley, only sets of 12 reps or fewer, needs an earlier estimate to beat), and **reps** ("12 reps at 50 lb": more reps than ever done at that weight *or heavier*, reporting the heaviest such set). Your first session with an exercise sets no PRs, and ties aren't PRs
- Loads compare in lb (1 kg = 2.2046 lb) and display in the unit logged; estimates round to whole lb or half kg, halves up. Rep-progressed moves get only rep PRs, with bodyweight as load 0 ("16 reps at BW", "9 reps at +10 lb")
- `_pr_index()` gathers every finished workout in History's order (`started_at`, then id), combining two cards of one exercise and skipping warm-ups. Nothing is stored, so editing, deleting, or backdating history moves PRs. A backdated workout competes only with workouts before it
- Finish adds an amber "New PR! Goblet Squat: Heaviest 55 lb, Est. 1RM 70 lb." flash under "Workout saved". History rows get an "N PRs" badge; History's cards get a PR line on the first card of each exercise (it survives htmx swaps); the exercise page marks PR sessions
- Visual check at 390×844 on a copy of the 3B database: finished a workout with three PRs and checked the flash, list badges, detail lines, and exercise page. Two layout fixes came out of it: long PR labels now wrap beside the badge, and the exercise page puts labels on their own line so the date isn't squeezed
- `tests/test_phase_3c.py`: 25 cases (13 rule tests, 12 through the app). The rounding test was mutation-checked against Python's round-half-to-even

**End state:** the app is noticeably better than a notes app.

### Phase 4 — Templates (split into three sittings)

This is the data shape the plan generator will produce in Phase 5 (`templates` / `template_exercises` in the Data model).

##### 4A — Save a workout as a template (1 sitting) — DONE 2026-12-09
- `Template` and `TemplateExercise` models, plus a nullable `workouts.template_id` through `ADDED_COLUMNS`
- "Save as template" on a finished workout in History: you name it, and each exercise becomes a row with its set count and a rep range taken from the reps you logged (fewest to most). Two cards of one exercise stay two rows, in order
- A Templates screen (reached from Today) lists your templates with their exercises, and lets you rename or delete one. Deleting a template keeps the workouts started from it
- Archived exercises stay in templates but are marked archived; other users' templates are never visible

Shipped:
- "Save as template" button on History's workout page opens a name form with a preview ("Goblet Squat 3 × 8–10"). Rows skip warm-ups and sets without reps, and set counts cap at 10 (`TEMPLATE_SETS_MAX`, the 4C editor's limit). `rest_seconds` stays empty until 4C. No weights are stored
- Names: required, 60 characters max, unique per user ignoring case (rename to your own name in a new case is fine)
- `/templates` (a "Your templates" button on Today, open workout or not) lists them alphabetically with an empty state pointing to History. Each template's page shows its rows, a rename form, and a Delete button whose confirm text is escaped. Deleting nulls `template_id` on its workouts in app code, since SQLite doesn't enforce the foreign key
- **Changed 1E3 behavior:** a custom exercise used in any template is archived instead of deleted, even with no logged sets left, so a template never points at a missing exercise. Its page explains why. Archived rows show an "Archived" badge
- Migration verified on a copy of the 3C visual-check database: the column was added, its 4 workouts kept
- Visual check at 390×844: saved "Full body A" from the Dec 2 workout and checked the preview, the template page, Today's button, and the list
- `tests/test_phase_4a.py`: 20 cases. The archive-instead-of-delete and unlink-on-delete guards were mutation-checked

##### 4B — Start from a template (1 sitting) — DONE 2026-12-10
- "Start from template" on Today and on each template creates the open workout with `template_id` set and its exercises in order
- Each row is a suggestion, not a logged set (the 3B rule): weight from your last session with that exercise, reps at the top of the template's range. Untouched rows are still dropped on finish
- Each card shows the target ("3 × 8–10") next to "Last time"
- Starting is blocked while a workout is already open, the same way Start empty is
- Archived exercises in a template are skipped, with a note saying so

Shipped:
- Today lists your templates under "Start from a template" (hidden while a workout is open); each template's page has a Start workout button, or a "Resume it" note while one is open. Posting a start anyway redirects to the open workout with a flash and changes nothing
- `_fill_from_template()`: one card per row with the row's set count. Each set suggests reps at the top of the range, and the weight and unit of the same set in your newest finished session with that exercise (its last set if it had fewer; warm-ups skipped). With no history, only reps are suggested, in your unit
- The workout is committed before it's filled, so the one-open-workout race is handled where the commit is, not in a history query's autoflush
- Targets are copied onto `workout_exercises` (`target_sets` / `target_rep_min` / `target_rep_max`, via `ADDED_COLUMNS`) so 4C's edits and deleting the template never rewrite a workout. Cards show "Target 3 × 8–10" above "Last time", in open workouts and History; exercises added by hand have none. The workout header shows the template's name while it exists
- Archived exercises are skipped with "Skipped X: archived."; a template that's all archived or empty starts nothing
- Migration verified on a copy of the 4A visual-check database: three columns added, 8 rows kept
- Visual check at 390×844: started "Full body A" from Today, checked targets, the BW row, and greyed suggestions (confirmed in the database), then the blocked template page
- `tests/test_phase_4b.py`: 24 cases. Mutation-checked: suggesting the bottom of the range, saving suggestions as real values, and dropping the open-workout block each fail

##### 4C — Build and edit templates by hand (1 sitting) — DONE 2026-12-11
- Create an empty template and add exercises with the existing picker (search and filter chips, custom exercises included)
- Edit each row's sets, rep range, and rest inline with htmx autosave; validated server-side (1–10 sets, reps 1–999, rep min ≤ rep max)
- Reorder rows (move up and down buttons, no drag) and remove them
- Editing a template never changes workouts already started from it

Shipped:
- "+ New" on Templates (and "build one from scratch" in its empty state) asks for a name, then goes straight to the picker. `workout_add.html` is now the generic picker for workouts and templates (heading, cancel and filter URLs passed in); "Create your own" adds the new exercise to the template
- Rows start at 3 × 8–12 with no rest. Each row autosaves on change (`_template_row.html`); a bad value re-renders the row with an inline error and what you typed, and without JS the form flashes and redirects
- Deviation: the reps cap is `REPS_MAX` (999), not 50, so templates saved from timed sets (a 60-second plank) stay editable
- Move up / down swaps with the neighbour (disabled at the ends) and remove renumbers; both re-render `_template_rows.html` over htmx. Long names wrap instead of truncating
- Workouts keep their copied targets, so edits only apply to workouts started afterwards
- Visual check at 390×844: built "Lower body B" from scratch with three exercises, hit the rep-range error, fixed it, set rest, moved and removed rows, and confirmed each in the database
- `tests/test_phase_4c.py`: 34 cases. Mutation-checked: dropping the min ≤ max rule, the renumber, and the owner check each fail

**End state:** repeatable routines without retyping.

### Phase 5 — Plan builder v1 (the headline feature, split into eight sittings)

Two pure-Python sittings (5B, 5C) sit between the questionnaire and the screens, so the rules can be tested before any UI depends on them. A plan is stored like a template with more structure (`programs` → `program_days` → `program_slots`), and starting a session reuses 4B's fill logic.

Decisions for v1 (change them before 5D1 if they're wrong):
- **"Next up" follows the rotation, not the calendar.** Today's session is the plan day after the last one you finished, so a missed day just waits (the Phase 7 missed-day rule, for free). "Week 3 of 8" counts finished sessions ÷ days per week
- **Plans run 8 weeks** (`programs.weeks`, stored so it can change later)
- **One active plan per user.** Building a new one marks the old one "abandoned" after a confirm; its workouts stay in History
- **No automatic weight progression yet.** Suggested weights come from your last session (3B/4B); the progression model is stored on each slot and applied in Phase 7

##### 5A — Goals questionnaire (1 sitting) — DONE 2026-12-13
- `TrainingProfile` model (one per user): goal, experience, days per week, minutes per session, equipment, limitations
- `/plan/setup`: one question per screen, a progress indicator, Back on every step, answers kept in the session until the last step saves them. Choices only, no free text
- Equipment step offers the profiles in "Exercise library" (full gym, home gym, dumbbells only, bodyweight only) or custom chips from the existing equipment vocabulary; limitations use the `stresses` vocabulary, with "None"
- A summary page with an Edit link per answer; re-running setup pre-fills your saved answers
- Skippable: a "Build me a plan" card on Today until you have a profile, with "Not now" to hide it. Freeform logging and templates are unaffected
- Health disclaimer on the summary page ("not medical advice; check with a doctor if you have injuries or conditions"), shown before the first plan is built

Shipped:
- `planner/` package started with `planner/vocab.py`: goals, experience levels, days (2–6), minutes (30/45/60/90), equipment choices, and the `equipment_for()` / `describe_*()` helpers. No Flask or DB imports (test-enforced for every file in the package)
- `TrainingProfile` (one per user): the six answers, plus `equipment_choice` and the resolved `equipment` list, so the generator only ever sees equipment tags. `users.plan_card_hidden_at` through `ADDED_COLUMNS`
- `/plan/setup/<step>` for goal, experience, days, minutes, equipment, and limitations: a "Question N of 6" bar, Back on every step, and no skipping ahead (a later step redirects to the first unanswered one). Answers are kept in the session; only the last step writes the profile. `/plan/setup` starts over, pre-filled with your saved answers
- Equipment: the four profiles, or "Pick my own" with chips revealed by pure CSS; none ticked means bodyweight. Limitations need "None" or at least one area, not both
- Validation is server-side with one plain message per question ("Pick a goal.") for missing and tampered values
- `/plan/goals`: each answer with an Edit link (`?edit=1` saves that answer straight away and returns), the disclaimer, and "Answer all six again". With no profile it starts setup
- Today: a "Build me a plan" card (hidden while a workout is open) with "Not now", which is stored per user. After that, a "Build me a plan" or "Your goals" button under Your templates
- Migration verified on a copy of the 4C visual-check database
- Visual check at 390×844: walked all six questions, including the missing-goal and None-plus-Knees errors and the custom equipment chips, then edited session length from the summary and confirmed the profile in the database
- `tests/test_phase_5a.py`: 33 cases. Mutation-checked: dropping the skip-ahead guard, allowing None with other areas, and saving before the last step each fail

##### 5B — Generator, part 1: plan skeleton (1 sitting, no UI) — DONE 2026-12-14
- New `planner/` package with no Flask or DB imports (test-enforced, like `records.py`). Its input is a plain profile dataclass and its output is plain dataclasses
- `build_skeleton(profile)`: days per week → split and day names; goal → sets, rep range, and rest per slot (main lift vs accessory); minutes → slot count per day; experience → progression model per slot. Each day is a list of movement-pattern slots with no exercises yet
- A `RULES_VERSION` constant, and a list of structured reasons ("split", "volume", "slot-count") that "Why this plan" will turn into text in 5F
- Answer open question 5 here: pick the well-known programs each split is modelled on and note them in "Plan builder rules"
- Table-driven tests: every days × goal × minutes combination gives the right split, slot count, and set/rep ranges

Shipped:
- `planner/types.py`: frozen `Profile` (rejects unknown answers; `Profile.from_answers()` takes a saved TrainingProfile's values), `Slot`, `Day`, `Reason`, `Skeleton`
- `planner/skeleton.py`: `build_skeleton(profile)` and every rule as a table (`SPLITS`, `DAY_TEMPLATES`, `VOLUME`, `PROGRESSION`, `SLOT_COUNTS`). `RULES_VERSION = 1`; bump it whenever a table changes what a profile produces
- Reasons are plain JSON-safe data: "split", "volume", "slot-count", "progression", plus "finisher" and "slot-cap" when they fire
- The concrete picks within each rule's ranges, and the programs each split is modelled on, are written up under "Plan builder rules"
- Deferred: endurance's circuit-style pairing (needs supersets)
- `tests/test_phase_5b.py`: 497 cases, mostly all 240 goal × experience × days × minutes profiles, checked against values written out from the rules rather than read from the tables. Mutation-checked: full sets for beginners, a 3-day split that ignores experience, no extra slots for the muscle goal, and a wrong rest value each fail

### Phase R — Redesign: "Iron & Electric" (interjected between 5B and 5C, split into four sittings)

RepWise works, but it looks like a calm productivity app: stone greys, one indigo, the system font. A strength app should hand you energy when you open it at 6 a.m. Phase R moves every screen onto a design system with a gym-poster backbone (heavy type, chunky shapes, iron and chalk) lit up with electric color, then adds a few moments that celebrate effort. The full spec is "Design system" below; 5C onwards is built in it.

Why now: only 5A's questionnaire and the planner have new UI so far, while 5D–5F, 6, 7, and 8 are all screen-heavy. Migrating 27 templates now is cheaper than migrating 40 later.

How the migration stays safe:
- **Tokens first.** Today every template types raw Tailwind palette classes (`bg-stone-900`, `text-indigo-700`, 183 `dark:` variants). R1 adds semantic tokens (`bg-surface`, `text-ink`, `bg-volt`) backed by CSS variables, so light and dark come from one class and the palette can change in one file
- **Components over copy-paste.** Buttons, cards, chips, fields, and badges become classes in `@layer components` plus Jinja macros, so a screen is assembled, not restyled
- **Lint-enforced.** A test lists raw palette classes per template. Its allowlist shrinks as each sitting migrates screens and must be empty after R3; from then on new UI can't add raw palette classes
- **Behavior never changes in R1–R3.** Same routes, ids, form fields, and htmx targets; the ~17 test assertions that match class strings are updated to match ids or roles instead

##### R1 — Design foundation (1 sitting) — DONE 2026-12-15
- Starts with a style tile for sign-off: a static mock of Today and a workout card in light and dark, using the real fonts and colors, before any app screen changes
- Light and dark are designed equally and follow the phone's setting (decided 2026-12-14)
- Tokens in `tailwind.config.js` (semantic colors as CSS variables, light and dark), the type scale, radii, and the "sticker" shadow
- Self-hosted fonts (no CDN, so Phase 9 offline works): a heavy, wide display face for headings and big numbers, and a readable text face. Both OFL-licensed, latin subset, `font-display: swap`
- Component layer: `.btn` (primary / secondary / ghost / danger), `.card`, `.chip`, `.field`, `.badge`, `.stat`, `.pattern-*` color tags, and focus rings; `_macros.html` updated to use them
- A dev-only `/styleguide` page (404 in production) showing every token and component in light and dark: the reference for every later phase and the page for visual checks
- The raw-palette lint test, with today's templates on its allowlist

Shipped:
- Style tile signed off 2026-12-15 (`/styleguide/tile`, screens `today`, `workout`, `palette`; `?theme=light|dark` forces a mode). It's the visual target for R2. Dark cards keep the subtle black sticker shadow; color carries the energy in dark
- Tokens are `R G B` CSS variables in `assets/css/app.css`: `:root` is light, `prefers-color-scheme: dark` overrides, and `[data-theme]` forces a mode on any element (the styleguide shows both side by side). `tailwind.config.js` maps them (`bg-canvas`, `text-ink-muted`, `bg-volt`, `text-volt-ink`, `border-edge`, `shadow-sticker`, `bg-pattern-push`...), plus the `display-sm` / `display` / `display-lg` sizes (28 / 40 / 56). Templates on tokens need no `dark:` variants
- Two tokens beyond the spec: `sunk` (inputs, a step below `surface`) and `edge` (card borders: ink in light, a lifted grey in dark). Each fill has an `-ink` token for the text on it
- Fonts: Archivo (variable width and weight; display at `font-stretch: 125%`, black, uppercase for short labels) and Inter (`font-text`), latin woff2 in `static/fonts/` with their OFL licenses, 138 KB total. The app's default font stays system until R2 sets Inter on `<body>`
- Component layer: `.btn` + `-primary` / `-secondary` / `-ghost` / `-danger` / `-lg` (sticker buttons flatten on press), `.card`, `.card-volt`, `.card-charge`, `.eyebrow`, `.chip`, `.label`, `.field`, `.field-error`, `.field-message`, `.badge` + `-pr` / `-charge` / `-muted`, `.stat` / `-value` / `-label`, `.pattern-tag`, `.pattern-dot`, `.pattern-*`, `.knurl`; a global charge `:focus-visible` ring
- `PATTERN_COLORS` in `app.py` (a Jinja global) maps all 11 movement patterns to the six pattern classes
- `_macros.html`: `text_field`, `primary_button`, and the badges now use the components (badges carry `data-badge`); new `button`, `pattern_tag`, `stat`, and `plate` macros. Screens using them show new buttons and fields inside the old shell until R2
- `/styleguide`: every token and component in light and dark; 404 when `FLASK_ENV=production`
- `tests/test_phase_r1.py`: 141 cases. WCAG AA contrast computed from the token values for every text-on-fill pair in both modes; dark and forced-dark blocks identical; every component in the built CSS and on the styleguide; fonts self-hosted, swap, licensed; macros; the styleguide's production 404; and the raw-palette lint (`RAW_COLOR_ALLOWLIST`, 693 classes across 26 templates, exact counts so it can only go down). Mutation-checked: the spec's light danger red, a component missing from the styleguide, a raw class in a styleguide template, the production guard removed, and drift between the two dark blocks each fail
- Found by the visual check: a dynamically built `btn-{{ variant }}` class gets purged by Tailwind. Component classes must appear spelled out in a template or `app.py`; the built-CSS test checks each has its own rule
- `test_phase_3c` counts `data-badge="pr"` instead of an amber class

##### R2 — App shell and the workout loop (1 sitting) — DONE 2026-12-16
- `base.html`: header, flash messages, and bottom nav (active tab lit in volt)
- Today, the workout screen, exercise cards, set rows, and the picker: the screens used mid-set, so they get the biggest type and the most contrast
- Set check-off gets its pop (see "Energy moments"); nothing else animates yet

Shipped:
- `base.html`: canvas body in Inter with both fonts preloaded; the plate wordmark; Sign out as a ghost button; flashes as 2px-bordered tiles carrying `data-flash="<category>"` (PR flashes are lime with a bolt and the sticker shadow); the bottom nav's active tab is a volt pill drawn as the icon's own padding and fill, so the tab's markup didn't change
- Today follows the signed-off tile: the in-progress card is `.card-volt` with the knurl strip, a plate, exercise and set counts as `.stat`s, and "Started …"; template rows show their exercises' pattern colors as up to four `.pattern-dot`s (new `pattern_color` filter over `PATTERN_COLORS`); the plan card is `.card-charge`
- Workout screen: eyebrow with the template name and start time, display "Workout" heading, secondary "+ Add exercise", primary "Finish workout", and a ghost danger "Discard workout"
- Exercise cards: `.card` with the exercise's `pattern_tag` (`pattern_tag` now defaults its label from the color map) and the name in the display face; "Last time" links in charge
- Set rows: the set number in a plate circle; new `.set-input` (20px display numbers; suggestions show as the muted placeholder) and `.set-check` components. Ticking springs the check from 70% to full size with an overshoot curve and fills it green; it's a transition, so sets that load already done don't animate, and it's off under reduced motion
- Picker (shared with `/exercises`): `.field` search, `.chip` filters, eyebrow group headings with their pattern dot, charge add buttons
- Tests that matched classes now match hooks: 1C1 reads the resume card's stats, 1D checks chips are `.chip` (and that `.chip` keeps `h-11` and `relative`), 3C finds the PR flash by `data-flash="pr"`
- `tests/test_phase_r2.py`: 31 cases. The nine migrated templates are off the lint allowlist with no `dark:` variants; shell, flash tones, active tab, Today, cards, set rows (every htmx attribute and id kept), the pop as a transition, and the picker. Mutation-checked: the check as an animation, every tab lit, a raw class back in Today, duplicate pattern dots, the PR flash losing its bolt, and a changed set-row trigger each fail
- `THEME_COLOR`, the manifest colors, and the icons stay indigo until R3

##### R3 — Everything else (1 sitting) — DONE 2026-12-17
- History, exercises (list, detail, forms, archived), templates (list, detail, editor, save), plan setup and goals, landing, login, and signup
- Movement-pattern colors on exercise rows, template rows, and plan slots (one map, `PATTERN_COLORS`)
- New `THEME_COLOR`, manifest colors, and app icons regenerated with `scripts/make_icons.py` (tests compare the PNGs to the generator)
- The lint allowlist ends empty

Shipped:
- All 17 remaining templates on tokens and components; `RAW_COLOR_ALLOWLIST` is empty and no template has a `dark:` variant. Every page heading is the display face, uppercase; back links and Cancel are ghost buttons; destructive actions are ghost danger buttons, like Discard
- Two new components: `.option` (a selectable card for signup units, the exercise form, and plan setup; selected = volt edge, volt tint, small sticker) and `.tag` / `.tag-charge` / `.tag-danger` (read-only pills for muscles, equipment, and stresses on the exercise page)
- Pattern colors: a new `pattern_dots(rows, width)` macro (Today, History, Templates); `pattern_tag` on the exercise page and each template-editor row; a dot per row in archived exercises and the save-as-template preview. Plan slots get theirs when 5D builds the plan screen
- Landing: the plate, a stacked REP / tilted volt WISE sticker wordmark, primary and secondary buttons. Login and signup use fields, options, and charge links
- Template editor rows reuse `.set-input`; the start-blocked note is a charge tint whose link is ink with a charge underline (charge text on that tint is 4.4:1 in light mode)
- Icons: the header's plate (rim, thin ring, hub with the bar hole) in ink on volt, painted as concentric discs by `scripts/make_icons.py`. `THEME_COLOR` is volt, the new `THEME_COLOR_DARK` the dark header surface (both `theme-color` metas now come from `app.py`), and the splash background the light canvas
- Tests that matched old classes now match the new ones (1E1 chips, 4A template names, 4C row errors, 5A answers); 2B checks an ink hub on volt, the maskable safe zone against the new background, and that the hex constants equal the tokens
- `tests/test_phase_r3.py`: 75 cases. Every template is lint-clean, nothing says indigo, headings, forms, pattern colors on each screen, the template row's htmx unchanged, the `pattern_dots` cap, buttons, and AA contrast for text on the volt, charge, success, and danger tints. Mutation-checked: a raw class in login, dots not deduped, charge text back on the charge tint, and a changed icon shape each fail
- Visual check at 390×844: History (light), template editor (light, then dark), exercise page (dark), plan equipment question (light), landing (light), signup (dark). Fixed along the way: a fixed-width dot column left a gap in history cards (width is now opt-in), "Reps from" truncated in the display face (labels are Inter), and the selected option's ink edge vanished in dark mode (now volt)

##### R4 — Energy moments (1 sitting) — DONE 2026-12-18
- Finish screen: "Session complete" with sets, total volume moved, time, and any PRs, instead of a one-line flash
- PR celebration: a CSS-only burst and a lime PR badge; "New PR!" moments get the loudest styling in the app
- Today: a greeting that rotates through a fixed list of short lines (deterministic per day, zero tokens), and this week's sessions as a row of plate-shaped dots
- Copy pass: empty states and confirmations in the RepWise voice (see "Design system")
- Every animation respects `prefers-reduced-motion`

Shipped:
- Finish now redirects to `GET /workouts/<id>/complete` (finished workouts only, yours only; anything else is a 404). It shows the template and date, a cheer line, a volt card with total volume in your unit (`records.volume`: weight × reps over working sets, converted; bodyweight adds nothing) or total reps for a bodyweight-only session, stat cards for sets, exercises, and minutes, and "Saved to History: N exercises, N sets." Done goes to Today; "See it in History" to the workout. An empty finish still discards with a flash
- PRs: a lime card with volt rays (`.pr-burst`) behind an ink "New PR!" sticker in lime, then each exercise's PR labels. It replaces the 3C "New PR!" flash; History's badges and the exercise page are unchanged. The cheer is "Nice work, that's a PR!" / "…that's N PRs!", or "Nice work. Rest up, then come back stronger."
- Count-up: the `count_up(value)` macro draws each comma group with a CSS counter on a registered `@property --n`, padded by `@counter-style pad3`; the real number is in an sr-only span. No JavaScript
- Today: `TODAY_LINES` (ten lines, no "!", no guilt) picked by the date's ordinal. "This week" shows seven `.week-plate`s, Monday first: lit volt for days with a finished session, a charge ring on today, and "N sessions" or "Fresh week". The server fills it in UTC; `lightWeek()` in `base.html` redoes it in the device's timezone from an eight-day list of start times
- Copy: welcome "Welcome to RepWise, Zach. Let's get to work.", discard "Workout discarded. Nothing was saved.", and empty states "Nothing logged yet / Pick an exercise to start.", "No sessions yet", "That's every session", "Not logged yet. Add it to a workout and your sessions land here.", "No exercises yet. Add one below.", and "Nothing archived. Exercises you archive wait here." A test keeps "!" out of every template except PR moments
- Updated older tests for the new copy and the finish screen (1A, 1C1–1C3, 3A–3C, 4B), R1's built-CSS check now accepts a component drawn only by `::after` (`.count-up-pad`), and `scripts/prod_smoke.py` expects the complete screen
- `tests/test_phase_r4.py`: 68 cases. Volume math, the complete route and its 404s, stats, PR card and cheer, `count_up` groups, animation durations, reduced motion covering every animation, the line rotation and voice, the week row (server and script), copy, and contrast for lime on ink. Mutation-checked: an animation left out of the reduced-motion block and a "!" in the no-PR line each fail
- Visual check at 390×844: Today with a workout open (light) and after finishing (dark), the finish screen with two PRs (light and dark)

**End state:** every screen on one design system; lifting feels rewarded.

### Phase 5 (continued) — built in the new design system

##### 5C — Generator, part 2: fill the slots (1 sitting, no UI) — DONE 2026-12-20
- `fill_slots(skeleton, exercises, seed)`: exercises come in as plain records. Keep only exercises whose equipment you all have and that carry none of your limitations
- Main-lift slots prefer compound exercises; difficulty is capped by experience (beginners get difficulty 1–2)
- No exercise twice in one day, and variety across matching days (Upper A and Upper B pick different exercises when there are enough)
- Empty slot → closest movement pattern (a fixed fallback table); still empty → drop the slot and record a "dropped" reason
- Deterministic: the seed is derived from the user and profile, so the same inputs give the same plan. Ties are broken by seeded choice, never by dict order
- Tests across the four equipment profiles and each limitation, including a bodyweight-only + lower-back profile that has to fall back and drop slots

Shipped:
- `planner/fill.py`: `fill_slots(skeleton, profile, exercises, seed)` returns a `Plan` (split, `FilledDay`s of `FilledSlot`s pairing each skeleton slot with an `Exercise`, reasons, rules version, seed). It takes the profile too, since the skeleton doesn't carry equipment, limitations, or experience. `planner.types.Exercise` is the plain record; `Exercise.from_spec()` builds one from a library entry or a row's values and keeps the row `id`
- The rules, as tables: `DIFFICULTY_CAP` (beginner 2, otherwise 3), `FALLBACK` (one closest pattern each, never chained), and `LOAD_RANK`. The order of preferences and the fallback table are written up in "Plan builder rules" §5
- Added beyond the spec: main lifts prefer the most loadable equipment (barbell, then dumbbells or kettlebell, then machine or cable, then bodyweight), because "prefer compound" alone gave a home gym a bodyweight squat as its main lift. It ranks after week variety, so Upper A gets the barbell bench and Upper B the dumbbell press. Also, two slots of one pattern in a day avoid sharing a primary muscle (a curl and a triceps move, not two curls)
- `plan_seed(user_id, profile)` is a SHA-256 of the user and answers (equipment and limitations order-free); each slot draws from `random.Random("seed:day:slot")` over candidates sorted by slug, so input order never matters and a change to one slot doesn't reshuffle the rest
- Reasons added for 5F: "exercise-filter" (equipment, limitations, difficulty cap), "fallback" (day, slot, pattern, the pattern used, the exercise), and "dropped" (day, slot, the patterns tried). `RULES_VERSION` stays 1: no plan has been stored yet
- Known v1 limit: "arms" is one pattern, so a Pull day's arms slot can get a triceps move. The swap in 5F is the fix for a pick you don't like
- `tests/test_phase_5c.py`: 59 cases. A sweep of all 240 answer combinations × the four equipment profiles × no limitation or each of the six (6,720 plans) checks every rule from the outside: allowed picks only, nothing twice a day, a fallback only when the pattern is exhausted, a drop only when the fallback is too, compound main lifts whenever one is free, and a reason for every fallback and drop. Plus a full gym never falls back, A/B days share an exercise only when the week needs more of a pattern than the pool has, the bodyweight + lower-back plan written out slot by slot, bad knees and bad shoulders, custom exercises, the seed, shuffled input, and one golden plan. Mutation-checked: repeats in a day, no compound preference, no fallback, no week variety, ties by first slug, no beginner cap, and unsorted input each fail

##### 5D — Build and view the plan (split into three sittings)
5D1 saves a plan with no UI, so the conversion from the planner's dataclasses to rows is tested on its own; 5D2 adds the screen; 5D3 handles rebuilding and Today.

##### 5D1 — Plan models and saving (1 sitting, no UI) — DONE 2026-12-22
- `Program`, `ProgramDay`, `ProgramSlot` models (see "Data model"), plus nullable `workouts.program_day_id` through `ADDED_COLUMNS`. `inputs_snapshot` (JSON: the profile's answers), `rules_version`, and `seed` are stored on every program
- New: a `reasons` JSON column on `programs`, holding the planner's reasons as built. 5F's "Why this plan" reads them, so it explains the plan you got even after the rules change
- `build_program(user)`: turns the saved `TrainingProfile` into a `Profile`, builds `Exercise` records from your visible exercises (library plus your active custom ones; archived are left out), runs `build_skeleton` and `fill_slots` with `plan_seed`, and saves one `ProgramDay` per day and one `ProgramSlot` per filled slot with its targets. Dropped slots get no row; their reason says why
- One active plan per user: `build_program` marks any active one "abandoned" in the same transaction. `start_date` is the build day; `weeks` is 8; the name is the split ("Upper/Lower × 2")
- `Program.next_day` (the day after the last finished workout from this program, else day 1) and `Program.week_number` ("finished sessions ÷ days per week", capped at `weeks`) as plain methods, ready for 5D2 and 5E
- Tests: the saved rows match the planner's output slot for slot; rebuilding the same answers gives the same exercises; archived and other users' custom exercises never appear; the old plan is abandoned and its days and slots stay; the reasons round-trip; next day and week number from hand-made workouts

Shipped:
- `Program`, `ProgramDay`, `ProgramSlot` in `models.py`, and `workouts.program_day_id` (the last `ADDED_COLUMNS` entry, tested against a pre-5D1 database). Slots also store `role` (main or accessory) for Phase 7; `target_weight` / `target_unit` stay NULL until then. The seed is stored as text: planner seeds use all 64 bits, past SQLite's signed integer
- A partial unique index (`user_id WHERE status = 'active'`) backstops one active plan per user, like the one for open workouts
- `programs.py`: `build_program(user, today=None)`, plus `plan_for(user)` (the planner's output, unsaved), `candidate_exercises(user)`, `answers_of(profile)`, and `active_program(user)`. It raises if there are no answers yet. Slot `position` is the planner's, so a dropped slot leaves a gap that its "dropped" reason names; a fallback slot keeps its own pattern in `movement_pattern`
- `Program.next_day()` and `Program.week_number()` count only finished workouts from that plan; open workouts, other plans, and plain workouts don't move them
- Not in the spec, but needed: a custom exercise used in any plan (abandoned ones too) is archived instead of deleted, with its own note on the exercise page and "your past workouts, templates, and plans keep it." The 4A test follows the new wording
- `tests/test_phase_5d1.py`: 18 cases, including 5C's golden plan saved and read back. Mutation-checked: not abandoning the old plan, archived exercises offered, no wraparound, no week cap, plan use ignored on delete, and renumbered slot positions each fail

##### 5D2 — The plan screen (1 sitting) — DONE 2026-12-22
- "Build my plan" on the questionnaire summary (`/plan/goals`) when you have no active plan: a POST that runs `build_program` and lands on `/plan`
- `/plan`: "Week 1 of 8", then the week's days in order, each a card with its exercises and targets ("Goblet Squat · 3 × 8–12 · rest 90 s") and a movement-pattern dot per row. "Next up" is the highlighted day. A day that lost slots says so in one line ("1 slot skipped: no vertical pull fits your equipment"); the full explanation is 5F's
- No plan yet: an empty state that links to the questionnaire, or to "Build my plan" if you've answered it
- New components on `/styleguide` if the day card needs them; visual check in light and dark

Shipped:
- `POST /plan/build`: with no answers it sends you to the questionnaire; with an active plan it just lands on `/plan` (rebuilding is 5D3); otherwise it builds and flashes "Your plan is ready. First up: Upper A." A double-tap that hits the one-active-plan index is caught and lands on the plan the other request built
- `GET /plan` (`templates/plan.html`): the split as an eyebrow, "Week N of 8", "4 days a week. Finish a day and the next one is up; a missed day just waits.", and an 8-segment week bar (done weeks volt, this week charge). Then a card per day, in order: name, "Day N · 5 exercises", the pattern dots, and one row per exercise with its pattern dot and "5 × 3–6 · rest 3 min". The next-up day is a volt card with the knurl strip, a lime "Next up" badge, and `aria-current="step"`; the others are plain cards
- Rest shows seconds, or whole minutes from two minutes up ("90 s", "2 min", "150 s"): the `rest` filter
- Skipped slots: "Skipped 1 slot: nothing for vertical pull fits your answers." at the foot of that day's card, built from the stored "dropped" reasons. It says "your answers", not "your equipment", because limitations can cause a drop too
- Empty states: no answers → "Get started" to the questionnaire; answers but no plan → a "Build my plan" button
- `/plan/goals` shows "Build my plan" with no active plan, and "View your plan" once there is one
- The Today tab stays highlighted on `/plan`
- No new components: the day card is `card` / `card-volt` with existing badges, knurl, and dots, so the styleguide is unchanged
- `tests/test_phase_5d2.py`: 33 cases. Mutation-checked: Build rebuilding an active plan, next-up stuck on day 1, the skipped note dropped, rest switching to minutes at 60 s, the rest filter unformatted, the goals button inverted, the empty state inverted, the Today tab not highlighted, and the week bar off by one each fail

##### 5D3 — Rebuild and Today (1 sitting) — DONE 2026-12-23
- Rebuilding: after editing your answers, the summary offers "Rebuild my plan", which asks to confirm ("Your current plan ends here. Its workouts stay in History."), then abandons the old plan and builds a new one. Saving unchanged answers never rebuilds on its own
- Today's plan card has three states: no answers → the existing "Build me a plan" card; answers but no plan → "Build my plan"; a plan → "Your plan" with the next-up day's name and its exercise count, linking to `/plan`. The bottom "Your goals" link stays
- Visual check of each Today state and the confirm, in light and dark

Shipped:
- `programs.answers_changed(program, profile)`: the saved answers against the plan's `inputs_snapshot`, ignoring list order
- `/plan/goals` with a plan: "View your plan" while the answers match; once they differ, a "Your answers changed" card with "Rebuild my plan" (a POST behind the browser's confirm, like the app's other destructive actions) and "Keep my current plan". Editing an answer away from the plan's flashes "Saved. Your plan still uses your old answers until you rebuild it."; editing it back hides the offer again
- `POST /plan/rebuild` only rebuilds when there's an active plan and the answers changed; otherwise it lands on `/plan` and changes nothing. It flashes "New plan ready. First up: Upper A. Your old plan's workouts stay in History." The old plan is abandoned, so past workouts keep their plan day
- Today: no answers → the 5A questionnaire card (`#plan-card`, still hidable); answers but no plan → `#plan-build-card`, "Your plan is one tap away" with a Build my plan button; a plan → `#plan-next-card`, a charge card linking to `/plan` with "Your plan · Week N of 8", the next-up day's name, its exercise count, and pattern dots. The plan card sits above "Start empty workout"; neither new card shows while a workout is open. The "Your goals" link stays at the bottom
- No new components; the styleguide is unchanged
- `tests/test_phase_5d3.py`: 28 cases. Mutation-checked: list order counting as a change, answers always "changed", rebuild ignoring unchanged answers, the edit flash always nagging, the confirm removed, the rebuild offer inverted, the build card shown during a workout, Today's next-up stuck on day 1, and no plan on Today each fail. 5D2's phase-marker test moved here

##### 5E — Train from the plan (split into two sittings)

5E1 makes a plan day startable and proves the rotation moves; 5E2 makes the workout screen read like a plan day. Splitting here keeps the shared fill path (which templates already depend on) in a sitting of its own.

##### 5E1 — Start a plan workout (1 sitting)
- Generalize `_fill_from_template()` into one fill path for template rows and plan slots: targets copied, every set a suggestion rather than a logged set, archived exercises skipped and named in the flash. Template starts behave exactly as before (the 3B tests stay green untouched)
- `POST /plan/days/<id>/start`: creates the open workout with `program_day_id` set from the next-up day. Your own active plan only; blocked while a workout is open, as everywhere else
- "Start today's workout" on `/plan`'s next-up card and on Today's plan card
- Finishing a plan workout moves "Next up" to the following day; discarding it doesn't; a plain or template workout never moves it
- Tests: the fill path for both sources, the start route's guards, and the rotation across finish, discard, and wraparound

##### 5E2 — The plan workout screen (1 sitting)
- The workout header shows "Upper A · Week 2" for a plan workout, from its program day; History shows the day name too
- Exercises with no history get a "Find your working weight: pick a load that leaves about 2 reps in reserve" note instead of a suggested weight
- Each plan exercise shows its rest target ("rest 90 s") next to its sets × reps target
- Visual check of a plan workout (first time and with history) in light and dark

##### 5F — Swap exercises and "Why this plan" (1 sitting)
- Swap on each plan slot: a list of alternatives with the same movement pattern that pass your equipment and limitations, current choice marked. Swapping updates the slot only; workouts already started keep theirs
- "Why this plan" panel on `/plan`: templated sentences built from the stored reasons and `inputs_snapshot` ("4 days a week → Upper/Lower × 2", "No barbell → Goblet Squat instead of Back Squat", "Lower back limitation → no conventional deadlift"). No AI
- Old plans still explain themselves after the rules change, because the text comes from their own snapshot and `rules_version`

**End state:** answer six questions, get a real program, train from it.

### Phase 6 — Charts and progress (1–2 sittings)

- Per-exercise chart: best set and estimated 1RM over time
- Weekly volume per muscle group
- Consistency heatmap (calendar of sessions)
- Plan adherence ("Week 3 of 8 — 7 of 9 sessions done")

### Phase 7 — Adaptive plans (2 sittings)

- Progression suggestions applied to the next session's target weight (see rules below)
- Stall detection → suggest a deload
- Missed-day handling: the next workout becomes the missed one; the plan shifts rather than skipping
- End-of-cycle prompt: "Plan finished — regenerate with the same goals, or change them?"
- All suggestions are **accept / reject**, never silently applied

### Phase 8 — Gym-floor UX (2 sittings)

- Rest timer that starts when a set is checked off (vibration where supported)
- Plate calculator ("185 lb = 45 bar + 45 + 25 per side"), configurable bar and plates
- Big-thumb layout, numeric keypads (`inputmode="decimal"`), Screen Wake Lock during workouts
- Dark mode
- Target: logging a set takes ≤ 2 taps when the pre-fill is right

### Phase 9 — Offline logging (2–3 sittings, the hardest phase)

- Service worker caches the app shell
- Sets logged offline queue in IndexedDB and sync when back online
- Conflict rule: client-generated set IDs make sync idempotent (a retry never duplicates a set)

### Phase 10 — Optional AI (only if wanted; respect the zero-token rule)

Candidates, each one call per user action, capped and cached:
- **Paste a program → template**: turn text from Reddit or a PDF into a structured template
- **Free-text goal → profile**: "I want to dunk by summer" → structured questionnaire answers the user confirms
- **Monthly recap**: a short paragraph summarizing the month, generated on request

### Later / à la carte

Body weight + measurements, CSV export/import (Strong / Hevy formats), supersets, RPE/RIR logging, cardio sessions, advanced periodization, sharing a plan with a friend.

---

## Plan builder rules (v1)

The generator works in **slots**: each training day is a list of movement-pattern slots, and each slot is filled from the exercise library.

### 1. Days per week → split

| Days | Split | Day structure |
|---|---|---|
| 2 | Full body A/B | Each day: squat or hinge, push, pull, accessory |
| 3 | Full body A/B/C (beginner) or Upper/Lower/Full (intermediate) | Rotating patterns |
| 4 | Upper/Lower × 2 | Upper: horizontal push, horizontal pull, vertical push, vertical pull, arms. Lower: squat, hinge, single-leg, calves/core |
| 5 | Upper/Lower + Push/Pull/Legs | Mixed |
| 6 | Push/Pull/Legs × 2 | PPL |

Modelled on (open question 5, answered in 5B): 2–3 day full body on the A/B alternation of StrongLifts 5×5 and Greyskull LP; 3-day Upper/Lower/Full and 4-day Upper/Lower on PHUL and Lyle McDonald's Generic Bulking Routine; 5-day on PHAT's upper/lower + push/pull/legs week; 6-day on the Reddit "Metallicadpa" PPL. RepWise borrows their day structure, not their exact exercises or percentages.

**Slots in v1 (`planner/skeleton.py`):** each day is an ordered pattern list (`DAY_TEMPLATES`), trimmed to the session's slot count so a short session keeps the most important patterns. The first two slots of every day are main lifts and always compound patterns; the rest are accessories. Push, pull, and legs days list seven patterns, so a day wanting eight stops at seven (a "slot-cap" reason).

### 2. Goal → sets, reps, rest

| Goal | Main lifts | Accessories | Rest | Extras |
|---|---|---|---|---|
| Strength | 3–5 × 3–6 | 3 × 8–10 | 2–4 min | Compound-heavy slot order |
| Muscle | 3–4 × 6–10 | 3 × 10–15 | 1–2 min | More accessory slots |
| Fat loss / general | 3 × 8–12 | 2–3 × 12–15 | 60–90 s | Optional conditioning finisher |
| Endurance | 2–3 × 12–15 | 2 × 15–20 | 30–60 s | Circuit-style pairing |

Picking within the ranges (v1): beginners get the low end of a set range and everyone else the high end. Rest is fixed per goal and role: strength 180 s main / 120 s accessory, muscle 120 / 60, general 90 / 60, endurance 60 / 30. Compound-heavy order is the main-lifts-first rule above; more accessory slots is rule 4's high end; the general goal's finisher turns the last slot of a day with 4+ slots into conditioning. Circuit pairing for endurance is deferred (it needs superset support, a "Later" item).

### 3. Experience → progression model

| Level | Model | Rule |
|---|---|---|
| Beginner (< 6 months) | Linear | All target reps hit → +5 lb upper body / +10 lb lower body next session |
| Intermediate | Double progression | Work up through the rep range; when the top of the range is hit on all sets → add weight, drop to the bottom of the range |
| Advanced | Deferred | v1 treats advanced as intermediate; real periodization is a "Later" item |

In v1, beginners progress main lifts linearly and accessories by double progression (adding 5 lb to a curl every session isn't realistic).

kg users get +2.5 / +5 kg. Increments round to the user's smallest available plate pair.

### 4. Session length → slot count

| Minutes | Exercises per session |
|---|---|
| 30 | 3–4 |
| 45 | 4–5 |
| 60 | 5–6 |
| 90 | 6–8 |

v1 uses the low end, or the high end for the muscle goal.

### 5. Equipment + limitations → exercise filter

- Exercises need every piece of equipment they're tagged with to be available
- Limitations exclude exercises tagged with that stress (e.g. "lower back" excludes conventional deadlifts and good mornings, keeps hip thrusts and leg curls)
- If a slot can't be filled, fall back to the closest movement pattern; if still empty, drop the slot and say so in "Why this plan"

**In v1 (`planner/fill.py`):** an exercise is allowed if you have all its equipment, it stresses none of your limitations, and its difficulty is at most 2 for beginners (3 otherwise). A slot draws from allowed exercises of its pattern not already in that day. Among those, in order: main lifts keep the compound ones; then the ones picked fewest times so far this week; then ones sharing no primary muscle with that pattern's earlier pick today; then, for main lifts, the most loadable (barbell, then dumbbells or kettlebell, then machine or cable, then bodyweight); then a seeded choice. Fallbacks: squat ↔ single-leg, hinge → single-leg, horizontal ↔ vertical push, horizontal ↔ vertical pull, arms → horizontal pull, core ↔ conditioning, calves → single-leg.

### 6. Adaptation (Phase 7)

- **Stall:** missed target reps on the same exercise 3 sessions in a row → suggest a 10% deload, then resume progression
- **Missed day:** the next session is the missed one; the program end date moves out
- **Starting weights:** first session for each exercise is "find your working weight" (log what feels like ~2 reps in reserve); progression starts from there

---

## Design system — "Iron & Electric" (Phase R)

The reference for every screen from R1 on. If a phase needs something not listed here, add it here and to `/styleguide` first.

### Feel
A gym poster that's switched on: heavy, confident type and chunky shapes (iron, plates, chalk, knurling) with electric color where effort happens. Calm where you read, loud where you lift or win. Never cute; never a dashboard.

### Color tokens
Semantic names only in templates; the values live in one CSS file.

| Token | Role | Light | Dark |
|---|---|---|---|
| `canvas` | Page background | warm chalk `#F6F3EE` | deep iron `#121019` |
| `surface` | Cards, sheets | white | `#1D1A27` |
| `ink` / `ink-muted` | Text | `#16131F` / `#5E5870` | `#F4F1FA` / `#A39CB5` |
| `line` | Borders | `#16131F` at 12% | white at 10% |
| `volt` | Primary action, active tab, "do this now" | electric orange `#FF4D1F` | `#FF6A3D` |
| `charge` | Secondary accent, plan and progress | electric violet `#6D3BFF` | `#9B7BFF` |
| `pr` | PRs and wins only | neon lime `#C6F432` (with ink text) | same |
| `success` / `danger` | Done sets / destructive | `#12B76A` / `#C4281C` | `#32D583` / `#FF5C63` |

Text on `volt`, `pr`, and `success` is dark ink in both modes (white on electric orange fails contrast); text on `charge` and `danger` is white in light and dark ink in dark. Light `danger` is darker than first planned (`#E5333B`) so error text passes 4.5:1 on the chalk canvas. `tests/test_phase_r1.py` computes every pair from the token values.

Movement patterns get their own color, used as a left bar or tag, never as body text: push = coral, pull = electric blue, legs (squat, hinge, single-leg, calves) = lime green, core = violet, arms = amber, conditioning = hot pink.

Contrast: body text is 4.5:1 or better on its background in both modes. Neon colors fill shapes and carry ink-colored text; they never color small text on white.

### Type
- **Display** (headings, set numbers, weights, big stats): a heavy, wide grotesque, uppercase only for short labels. Numbers are tabular so columns line up
- **Text** (everything else): a clean sans at 16px minimum on inputs (iOS zoom rule)
- Scale: 12 / 14 / 16 / 20 / 28 / 40 / 56. Weights and reps in a set row are 20+; the finish screen's headline stat is 56

### Shape and motif
- Radius 16 for cards, full for chips and badges; 2px ink borders plus a hard offset "sticker" shadow on primary cards and buttons (pressing removes the offset, a physical push)
- Plate circles: set numbers, week dots, and progress use circular "plate" shapes
- Knurl stripe: a fine diagonal texture for progress bars and the active workout header
- Icons: one stroke set (Heroicons outline, already used), 24px, 1.75 stroke

### Energy moments
Motion is short (≤ 300 ms), purposeful, CSS-only, and off under `prefers-reduced-motion`.
- Set checked off: the check fills `success` with a small scale pop
- Workout finished: the finish screen counts up its stats. The one exception to 300 ms: 600 ms, eased out, because a count-up shorter than that reads as a flicker
- PR: a burst of volt rays behind the ink-and-lime "New PR!" sticker on a lime card, once
- Nothing animates on page load except those

### Voice
Short, direct, encouraging; a good spotter, not a hype bro. "Bar's loaded." "Nice work, that's a PR." "Nothing logged yet. Pick an exercise to start." No exclamation marks except on PRs. No guilt for missed days.

### Rules for every phase from R1 on
- Templates use tokens and component classes only; the raw-palette lint test fails otherwise
- New components go in `@layer components` + `_macros.html` and on `/styleguide`
- Visual checks at 390×844 in light and dark
- Pattern colors come from `PATTERN_COLORS`, never hand-picked per screen

---

## Exercise library

Seeded from `seed_exercises.py` (idempotent, keyed on `slug`). Target ~60 exercises for v1, covering every movement pattern with options for each equipment profile.

Each exercise is tagged with:

| Field | Example |
|---|---|
| `slug` | `barbell-back-squat` |
| `movement_pattern` | squat, hinge, single-leg, horizontal-push, vertical-push, horizontal-pull, vertical-pull, arms, core, calves, conditioning |
| `primary_muscles` / `secondary_muscles` | quads, glutes / hamstrings, core |
| `equipment` | barbell, rack, bench |
| `difficulty` | 1–3 |
| `is_compound` | true |
| `stresses` | knees, lower-back |
| `increment_lb` / `increment_kg` | 10 / 5 (both empty for bodyweight moves that progress by reps) |

Equipment profiles offered in the questionnaire: full gym, home gym (barbell + rack + dumbbells), dumbbells only, bodyweight only, custom.

---

## Data model (first cut)

```text
users
  id, email, password_hash, name, unit_pref ("lb"|"kg"), created_at,
  plan_card_hidden_at                               -- 5A: "Not now" on Today

exercises
  id, slug (unique), name, movement_pattern, primary_muscles (json),
  secondary_muscles (json), equipment (json), difficulty, is_compound,
  stresses (json), increment_lb, increment_kg (both null = progress by reps),
  is_custom, owner_user_id (null = global)

training_profiles                                   -- Phase 5A
  id, user_id (unique), goal, experience, days_per_week, minutes_per_session,
  equipment_choice ("full-gym"|…|"custom"), equipment (json, resolved tags),
  limitations (json), created_at, updated_at

programs                                            -- Phase 5D1
  id, user_id, name, status ("active"|"finished"|"abandoned"),
  inputs_snapshot (json), rules_version, seed, reasons (json), start_date, weeks, created_at

program_days
  id, program_id, position, name ("Upper A")

program_slots
  id, program_day_id, position, exercise_id, movement_pattern,
  sets, rep_min, rep_max, rest_seconds, progression_model, target_weight, target_unit

templates                                           -- Phase 4
  id, user_id, name, created_at
template_exercises
  id, template_id, position, exercise_id, sets, rep_min, rep_max, rest_seconds

workouts
  id, user_id, program_day_id (nullable), template_id (nullable),
  started_at, finished_at (null = in progress), notes

  -- unique open workout per user: (user_id) WHERE finished_at IS NULL

workout_exercises                                   -- 1C1
  id, workout_id, exercise_id, position,
  target_sets, target_rep_min, target_rep_max       -- 4B: copied from the template, NULL if added by hand

workout_sets
  id, client_id (uuid, unique — for idempotent offline sync), workout_exercise_id,
  position, weight, unit, reps, completed, is_warmup, logged_at

progression_suggestions                             -- Phase 7
  id, user_id, program_slot_id, kind ("increase"|"deload"|"hold"),
  from_weight, to_weight, unit, reason, status ("pending"|"accepted"|"rejected"), created_at
```

PRs are **derived** from `workout_sets` at query time in v1. Add a cache table only if it gets slow.

---

## Why this build order

- **Logger before planner.** Generated plans need somewhere to live. The logger is useful by itself and gets you real data to test the planner against.
- **Deploy at Phase 2.** A gym app is only real when it's on your phone at the gym. Early real use beats speculative features.
- **Templates before the generator.** The generator's output *is* a template with more structure. Building templates by hand first proves the data shape.
- **Generator as a pure Python package.** No Flask, no DB in `planner/`. That makes it the most testable part of the app and the most fun to iterate on.
- **Offline last-ish.** It's the hardest phase and the app works fine without it on decent gym Wi-Fi.

---

## Open questions (answer at the phase they affect)

1. ~~**Final name**~~ — RepWise, decided 2026-11-18.
2. **Charts** — server-rendered SVG vs. a vendored lightweight library. Phase 6.
3. **Advanced lifters** — real periodization or keep treating them as intermediate? After Phase 7, based on actual use.
4. **Warm-up sets** — auto-generate warm-up ramps or let the user log them freely? Phase 8.
5. ~~**Rules sources**~~ — decided in 5B: StrongLifts / Greyskull (full body), PHUL / GBR (upper/lower), PHAT (5-day), Metallicadpa PPL (6-day). See rule 1.

---

## Reference repos

- `../project-pantry-pal` — the playbook. Reuse: app factory, auth, CSRF test client, SQLite hardening, PythonAnywhere deploy + backup scripts, PWA manifest, Tailwind CLI build, toast/undo patterns, the phase/test workflow, and (only if Phase 10 happens) the OpenAI cost-guardrail pattern.
- `../project-pawsitive-coach` — the original Flask skeleton.
