# AGENTS.md — onboarding for AI coding agents

If you're an AI agent working in `project-rep-wise`, read this first, then
`PLAN.md`.

## Boundary — this is a personal project

This repo is **not** Nike work. Drop any carried-over Nike context, rules,
terminology, or frameworks. Just a hobby Flask app.

Git author: `Zachariah Phillips <zachariah.r.phillips@gmail.com>` → GitHub
`@zachariahphillips` (personal). Never commit or push under a work identity.

## What it is (1-liner)

Flask + htmx + SQLite mobile-first workout app that builds a training plan
from the user's goals, logs workouts, and adapts the plan over time.

## The zero-token rule

**Core features never call an LLM.** Plan generation, progression, PRs,
stall detection, rescheduling, stats, and charts are deterministic Python.
The app must work fully with no AI API key set. Optional AI features are a
Phase 10 decision with per-user caps and cached results (see `PLAN.md`).
`tests/test_phase_0.py::TestZeroTokenRule` fails if an AI SDK appears in
`requirements.txt`; changing that is a deliberate decision, not a drive-by.

## Local dev

```bash
source .venv/bin/activate         # system Python 3.9 locally; CI runs 3.12
npm ci                            # Tailwind CLI, only when changing CSS/classes
npm run build:css                 # rebuild committed static/css/app.css
python app.py                     # http://127.0.0.1:5002
pytest -q                         # full regression
```

Port 5002 is intentional: Pawsitive Coach uses 5000, PantryPal uses 5001.

Code must stay **Python 3.9 compatible** (`from __future__ import
annotations`, `Optional[...]` instead of `X | None` at runtime).

## Repo layout

| Path | What lives there |
|---|---|
| `app.py` | App factory, config guards, routes (public, auth, signed-in app). |
| `models.py` | SQLAlchemy models. |
| `forms.py` | Flask-WTF forms. |
| `exercise_vocab.py` | Tag vocabularies + `validate_exercise()`. Pure Python: no Flask/DB imports (test-enforced). |
| `exercise_library.py` | The global exercise data. Edit entries here; never delete one that may have logged sets. If you fill a coverage gap, update `KNOWN_GAPS` in `tests/test_phase_1b2.py`. |
| `seed_exercises.py` | Upserts the library by slug on every app start. Logic only. |
| `extensions.py` | `db`, `login_manager`, `csrf` singletons. |
| `templates/_macros.html` | Shared macros on the component layer: `text_field`, `primary_button`, `button(label, variant)`, the badges, `pattern_tag`, `stat`, `plate`. |
| `assets/css/app.css`, `tailwind.config.js`, `/styleguide` | The "Iron & Electric" design system (PLAN.md, "Design system"). Color tokens are CSS variables (light, dark via `prefers-color-scheme`, `[data-theme]` to force one); components live in `@layer components`. `/styleguide` shows every token and component in both modes and `/styleguide/tile` the signed-off screen mocks; both 404 in production. `PATTERN_COLORS` in `app.py` is the only movement-pattern → color map. |
| `templates/_exercise_list.html` | htmx swap target for exercise search; with `pick_action` set, rows become add-to-workout buttons. |
| `templates/_exercise_filters.html` | Search + equipment / muscle chips as one GET form; include with `filter_url` set. Filtering logic is `_filter_exercises()` in `app.py`. |
| `templates/exercise_form.html` | Create and edit form for custom exercises (`CustomExerciseForm` in `forms.py`; `exercise` set means editing). Edits keep the slug. On create, `?workout_id=` adds the result to that open workout; `?name=`, `eq`, `muscle` prefill. Custom slugs are `u<id>-…` (`CUSTOM_SLUG_RE`); never give a library exercise a slug in that shape. |
| `templates/exercises_archived.html` | Your archived custom exercises; restore happens on each one's detail page. |
| `templates/workout.html` | Active workout screen. `workout_add.html` is the generic exercise picker for workouts and templates: pass `heading`, `cancel_url`, `filter_url` and the list context from `_exercise_list_context(workout=…/template=…)`. |
| `templates/_workout_exercises.html`, `_workout_exercise.html`, `_set_row.html` | Swap targets for the workout screen and history detail: whole list (remove exercise), one card (add / delete set), one row (rejected edit). `workout.is_open` picks `/workouts/…` vs `/history/…` routes. All requests share `hx-sync="#workout-exercises:queue all"`. |
| `last_session()` / `_recent_sessions()` / `_format_sets()` in `app.py` | "Last time" on open-workout cards (a Jinja global, cached per request in `g`) and recent sessions on the exercise page. "Last" means the newest finished workout by `started_at`, History's order. Reuse `_format_sets()` anywhere sets are summarized in one line. |
| `records.py` | Pure-Python PR rules (heaviest, Epley e1RM up to 12 reps, rep PRs at that weight or heavier), compared in lb, plus `volume()` for the finish screen. No Flask or DB imports (test-enforced). `_pr_index()` in `app.py` feeds it every finished workout in History's order; `workout_prs(workout)` is the per-request-cached Jinja global the templates use. |
| `templates/templates.html`, `template_detail.html`, `template_save.html` | Workout templates (`Template` / `TemplateExercise`). Saved from a History workout by `_template_rows_from()`; started by `_fill_from_template()`, which copies each row's target onto `WorkoutExercise.target_*` (never read targets back from the template). Phase 5's generator produces the same rows. `_macros.template_rows()` renders a read-only row list. |
| `templates/template_new.html`, `_template_rows.html`, `_template_row.html` | The hand-built template editor. Each row autosaves on change (`template_row_update`, 204 on success, the row re-rendered with an error otherwise); move / remove re-render the whole `#template-rows`. Row values are validated by `_parse_template_row()` (sets 1–`TEMPLATE_SETS_MAX`, reps 1–`REPS_MAX`, rest 0–`TEMPLATE_REST_MAX`); positions stay contiguous via `_renumber()`. |
| `templates/history.html`, `history_detail.html` | Past workouts. Times are UTC in the DB; use `<time datetime="…Z" data-local="date\|time">` and `base.html` rewrites them to local time. |
| `templates/` | Jinja. `_partial.html` files will be htmx swap targets. |
| `assets/css/app.css` | Tailwind entry; compiled to `static/css/app.css` (committed, so rebuild after changing classes). |
| `static/fonts/` | Self-hosted Archivo and Inter (latin woff2) with their OFL licenses. No font CDNs (test-enforced). |
| `scripts/make_icons.py`, `static/icons/` | App icons and favicon (the weight plate, ink on volt), generated from one set of shapes in pure Python. Edit the script and rerun it; never hand-edit the PNGs (tests compare them to the generator's pixels). The manifest is the `webmanifest` route in `app.py`; `THEME_COLOR`, `THEME_COLOR_DARK`, and `MANIFEST_BACKGROUND_COLOR` there are hex copies of tokens (test-enforced). |
| `pythonanywhere_wsgi.py.example` | Template for the PythonAnywhere WSGI file. Loads `.env` before its defaults (order is test-enforced). |
| `scripts/pythonanywhere_preflight.py` | Run on the server before every Reload; exits 1 on setup mistakes. New required env vars or files belong here too. |
| `scripts/prod_smoke.py` | Real-HTTP smoke run against local gunicorn or the live URL (`<username>` works). `tests/test_phase_2a.py` runs it against a live server, so if you change a route, form field, or flash message it relies on, update the script. |
| `tests/conftest.py` | CSRF-aware `Client` wrapper, per-test SQLite file. |
| `tests/test_phase_XX.py` | One file per phase. |
| `PLAN.md` | Roadmap, plan-builder rules, data model. |
| `planner/` | Pure-Python plan builder. No Flask or DB imports (test-enforced for every file). `planner/vocab.py` holds the questionnaire answers (goals, experience, days, minutes, equipment choices) and `equipment_for()`. `planner/skeleton.py` is `build_skeleton(Profile)` with every rule as a table; bump `RULES_VERSION` when a table changes what a profile produces. `tests/test_phase_5b.py` hardcodes the expected numbers from PLAN.md, so change both together. `planner/fill.py` is `fill_slots(skeleton, profile, exercises, seed)` over plain `planner.types.Exercise` records (build them with `Exercise.from_spec`) and `plan_seed(user_id, profile)`; its tables (`DIFFICULTY_CAP`, `FALLBACK`, `LOAD_RANK`) are part of `RULES_VERSION` too. Ties go to a `random.Random` seeded per slot over candidates sorted by slug: never iterate a set or dict to pick. `GOLDEN` in `tests/test_phase_5c.py` pins one whole plan, so an intended rule change updates it. |
| `programs.py` | The seam between the pure planner and the database: `build_program(user)` runs the planner over the saved answers and `candidate_exercises(user)` (library plus active custom), abandons any active plan, and saves `Program` → `ProgramDay` → `ProgramSlot`. Plans are never deleted, only abandoned, so workouts' `program_day_id` stays valid; a partial unique index allows one active plan per user. Slot `position` is the planner's, so a dropped slot leaves a gap its "dropped" reason points at. `Program.next_day()` follows the rotation, not the calendar. A custom exercise used in any plan is archived, not deleted. |
| `templates/plan.html` | The plan screen (5D2): `/plan` shows the active plan's days in order with the next-up day as a `card-volt`, or an empty state. `POST /plan/build` builds only when there's no active plan; `POST /plan/rebuild` (5D3) replaces one, but only when `programs.answers_changed` says the answers differ from the plan's `inputs_snapshot`. Today shows one of three plan states: `#plan-card` (no answers), `#plan-build-card` (answers, no plan), `#plan-next-card` (a plan). A day's "Skipped N slots" line comes from the plan's stored "dropped" reasons (`_skipped_by_day`), not from re-running the planner. Rest times go through the `rest` filter. |
| `templates/plan_setup.html`, `plan_goals.html` | The goals questionnaire (5A). Steps are the `SETUP_STEPS` table in `app.py` (slug, form, layout, the `TrainingProfile` keys it answers); one template renders every step. Answers sit in `session["plan_setup"]` until the last step saves the profile; `?edit=1` from `/plan/goals` saves one answer directly. Add a question by adding a form in `forms.py` (with `load()` / `answers()`) and a `SETUP_STEPS` entry. |

## Development workflow

Work happens in **phases** from `PLAN.md`. Each phase:

1. **Plan** — confirm scope against the `PLAN.md` section.
2. **Implement.**
3. **Test** — add `tests/test_phase_XX.py`; docstrings say what each test
   guards and why.
4. **Run** — `pytest tests/test_phase_XX.py -v`, then full `pytest -q`.
5. **Visual verify (UI phases)** — local server + Chrome DevTools MCP at
   390×844. Screenshots go in `/tmp/`, never committed.
6. **Update `PLAN.md`** — mark the phase done with a short summary.
   Once deployed (Phase 2C on), also deploy and run
   `scripts/prod_smoke.py <username>`. The smoke test checks that
   `/healthz` reports the local `APP_PHASE`.
7. **Commit** — `Phase XX: <short description>`, push to `main` (single-dev
   repo, no PR flow).

Bump `APP_PHASE` in `app.py` when a phase ships.

## Code conventions

- Comments explain constraints the code can't show, not what the next line does.
- Tests carry docstrings explaining what they guard.
- No new dependencies without a reason; pin them in `requirements.txt` with
  a comment, a `>=` floor, and a below-next-major `<` cap (test-enforced).
  If the app imports a new runtime package, add it to `RUNTIME_MODULES` in
  the preflight too.
- Weights are stored **with their unit** per set; convert only for display.
- UI uses design tokens and component classes, never raw Tailwind palette
  classes (`bg-stone-50`, `text-indigo-700`) or `dark:` variants. The lint in
  `tests/test_phase_r1.py` fails on any; its `RAW_COLOR_ALLOWLIST` is empty
  and stays empty. A new component goes in `@layer components`, on
  `/styleguide`, and in a macro if it repeats.
- Colored text on a tint of the same color can miss AA (charge on
  `bg-charge/10` does). Check new tint pairs in `TINT_PAIRS`
  (`tests/test_phase_r3.py`).
- Motion is CSS-only. Every `animation:` in `app.css` needs its selector in
  the `prefers-reduced-motion` block's `animation: none` rule, and stays
  ≤ 300 ms except the 600 ms count-up (`tests/test_phase_r4.py` checks both).
- Voice: no "!" in templates except PR moments (test-enforced), no guilt
  for missed days. Finish redirects to `/workouts/<id>/complete`, not a
  flash; Today's lines are `TODAY_LINES` in `app.py`.
- Spell component classes out in full in a template or `app.py`
  (`btn-danger`, not `btn-{{ variant }}`): Tailwind drops any class it can't
  find in the content files.
- Visual checks run at 390×844 in light and dark.
- Nothing animates on page load. Feedback on a state change (like the set
  check-off) is a CSS transition, which only runs when the state changes;
  an animation would also run on every row that renders in that state.

## Gotchas inherited from PantryPal

- **CSRF is on in tests.** Use the `Client` wrapper; a 400 on POST usually
  means a missing token.
- **htmx skips requests from forms that fail browser validation**, with no
  visible error. Don't put `pattern` / `min` / `required` on htmx autosave
  forms; mark them `novalidate` and validate server-side.
- **Horizontal scroll rows can still widen the page.** A `<fieldset>`
  wrapper needs `min-w-0`, and an `sr-only` input inside needs a `relative`
  parent within the row, or it escapes the row's clipping.
- **`db.create_all()` only creates missing tables, never columns.** Adding a
  column to an existing table: add it to the model *and* append it to
  `ADDED_COLUMNS` in `app.py`, which runs an idempotent `ALTER TABLE` on boot.
  New columns must be nullable or have a SQL default.
- **Suggested set values** (`suggested_weight` / `suggested_reps`) are
  not logged values. Touching a row adopts them for blank fields, in two
  places that must agree: `_save_set()` and the `htmx:configRequest`
  listener in `base.html` (forms marked `data-set-row`, inputs with
  `data-suggested`). Change both or neither. Anything that pre-loads sets
  (templates do, via `_fill_from_template()`; plans will) must fill
  suggestions, not `weight`/`reps`, or skipped rows get saved.
- **PRs are derived, never stored.** Each finished workout competes only
  with earlier ones by `started_at`, so editing or deleting history (or
  backdating) moves PRs. Don't add a PR flag column; if this gets slow,
  cache per request or add a derived table rebuilt from `workout_sets`.
- **An exercise referenced anywhere can't be deleted.** `exercise_delete`
  archives instead when it has logged sets or appears in a template. New
  tables that point at exercises (plans, programs) must join that check.
- **Archived exercises** (`archived_at`) must stay out of anything that
  offers exercises to pick: use `_visible_exercises_query()`, which excludes
  them unless `include_archived=True`.
- **SQLite URLs:** 4 slashes = absolute path, 3 = relative to `instance/`.
- **gunicorn `--workers=1`** while on SQLite.
- **Stop the dev server before wiping or migrating the DB** — debug
  auto-reload runs `create_app()` on every save.
- **ProxyFix only applies through `test_client()`,** not `test_request_context`.

## Fresh-clone git-identity pin

```bash
git config --local --replace-all credential.https://github.com.helper ""
git config --local --add credential.https://github.com.helper \
  '!f() { test "$1" = "get" && printf "username=zachariahphillips\npassword=%s\n" "$(gh auth token --user zachariahphillips -h github.com)"; }; f'
```
