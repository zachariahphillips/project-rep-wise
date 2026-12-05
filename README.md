# RepWise

A mobile-first workout app: answer a few questions about your goals, get a
training plan, then log your workouts against it. The plan adapts as you
get stronger. No AI calls are needed to run it.

See `PLAN.md` for the roadmap and `AGENTS.md` for development conventions.

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # optional for local dev
python app.py                     # http://127.0.0.1:5002
pytest -q
```

CSS changes need the Tailwind CLI:

```bash
npm ci
npm run build:css                 # or: npm run watch:css
```

The compiled `static/css/app.css` is committed, so the server never needs
Node. Rebuild and commit it whenever templates change.

App icons are generated, not drawn by hand. To change them, edit
`scripts/make_icons.py`, then run `python scripts/make_icons.py` and commit
`static/icons/`.

## Deploy to PythonAnywhere

RepWise runs on one free PythonAnywhere web app: one virtualenv, one SQLite
file. That's plenty for a personal workout log. If it ever has real traffic,
move to Postgres.

### Every deploy, short version

1. **Pull:** `cd ~/project-rep-wise && git pull && workon repwise && pip install -r requirements.txt`
2. **Preflight:** `python scripts/pythonanywhere_preflight.py --create-dirs`, then fix every `[error]`.
3. **Reload:** press **Reload** in the Web tab.
4. **Smoke test** from your laptop: `.venv/bin/python scripts/prod_smoke.py <your-pythonanywhere-username>`

The detail behind each step is below.

### One-time setup

Create a free PythonAnywhere account, then open a **Bash console** there:

```bash
git clone https://github.com/zachariahphillips/project-rep-wise.git
cd project-rep-wise

# Pick the same Python version in the Web tab later. CI runs 3.12.
mkvirtualenv --python=/usr/bin/python3.12 repwise
pip install -r requirements.txt
mkdir -p data backups
```

Generate a secret key, then create the server-side `.env` in the project
folder. It is gitignored: it lives on the server and is never committed.

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

```bash
cat > .env <<'EOF'
FLASK_ENV=production
FLASK_DEBUG=0
FLASK_SECRET_KEY=<paste-the-generated-secret-here>
DATABASE_URL=sqlite:////home/<your-pythonanywhere-username>/project-rep-wise/data/repwise.sqlite3
SQLITE_JOURNAL_MODE=DELETE
EOF
```

Two details matter:

- `DATABASE_URL` has **four** slashes after `sqlite:` because it's an
  absolute path. With three, the database lands in Flask's `instance/`
  folder instead.
- `SQLITE_JOURNAL_MODE=DELETE` is for PythonAnywhere's network filesystem,
  where WAL's sidecar files misbehave. Locally RepWise defaults to WAL.

RepWise needs no AI API key.

### Preflight

Before every Reload, run this inside the `repwise` virtualenv:

```bash
python scripts/pythonanywhere_preflight.py --create-dirs
```

It checks that `.env` exists and sets `FLASK_ENV=production`,
`FLASK_DEBUG=0`, a real `FLASK_SECRET_KEY` (32+ characters, not the dev
placeholder), an absolute `DATABASE_URL` whose folder exists and is
writable, and `SQLITE_JOURNAL_MODE=DELETE`. It also checks that `data/`,
`backups/`, and the compiled CSS exist, and that the app's packages import
(the usual failure when you forgot `workon repwise`). It exits 1 on any
error. A `DATABASE_URL` outside the project's `data/` folder is only a
warning.

Then create the database once. Importing the app runs `db.create_all()`,
the in-place column migrations, and the exercise library seed:

```bash
python -c "from app import app; print(app.config['SQLALCHEMY_DATABASE_URI'])"
```

### Web tab

1. **Add a new web app** and choose **Manual configuration** (not "Flask").
2. Choose the same Python version you used for `mkvirtualenv`.
3. **Source code:** `/home/<your-pythonanywhere-username>/project-rep-wise`
4. **Virtualenv:** `/home/<your-pythonanywhere-username>/.virtualenvs/repwise`
5. Open the **WSGI configuration file** (usually
   `/var/www/<your-pythonanywhere-username>_pythonanywhere_com_wsgi.py`),
   replace its contents with `pythonanywhere_wsgi.py.example`, and put your
   username in `PROJECT_DIR`.
6. Under **Security**, turn on **Force HTTPS**.
7. Press **Reload**.

The WSGI file only imports `app` as `application`. Never call `app.run()`
there; PythonAnywhere runs the server. A static-files mapping is optional
at this traffic, but if you add one, map `/static/` to
`/home/<your-pythonanywhere-username>/project-rep-wise/static/`.

If the site shows an error page, check the **error log** link on the Web
tab first. Most first-deploy problems show up there as an import error or
the `FLASK_SECRET_KEY` guard refusing to boot.

### Smoke test the deploy

From your laptop, in this repo:

```bash
.venv/bin/python scripts/prod_smoke.py <your-pythonanywhere-username>
```

A bare username becomes `https://<username>.pythonanywhere.com`, and a full
URL works too. The script signs up a fresh throwaway account, then starts a
workout, logs a set over htmx, finishes it, and checks History. It creates a
custom exercise, signs out, and signs back in with "Keep me signed in". Over
HTTPS it also checks that the session and remember-me cookies are `Secure`,
`HttpOnly`, and `SameSite=Lax`.

It also checks that `/healthz` reports the same phase as your local checkout.
If that check fails, the server is behind: you forgot to `git pull` or press
Reload.

To run the same checks prod-shape on your laptop before deploying:

```bash
rm -f /tmp/repwise-prod-smoke.sqlite3
DATABASE_URL=sqlite:////tmp/repwise-prod-smoke.sqlite3 FLASK_SECRET_KEY=smoke \
  .venv/bin/gunicorn --bind 127.0.0.1:8080 --workers 1 --threads 4 'app:app'
# in a second terminal:
.venv/bin/python scripts/prod_smoke.py
```

Keep `--workers 1`, because SQLite allows only one writer.

### Install on your phone

Open `https://<your-pythonanywhere-username>.pythonanywhere.com` in Safari,
tap **Share**, then **Add to Home Screen**. It opens full screen on Today,
with the RepWise icon and name. On Android, use Chrome's **Install app**.

### Redeploys

```bash
cd ~/project-rep-wise
git pull
workon repwise
pip install -r requirements.txt
python scripts/pythonanywhere_preflight.py --create-dirs
# Press Reload in the Web tab, then run the smoke test from your laptop.
```

New columns are added on boot (`ADDED_COLUMNS` in `app.py`), so redeploys
need no separate migration step.

### Backups

Not yet. Backup and restore scripts are Phase 2D. Until then, the database
is the single file `data/repwise.sqlite3`; download it from the **Files**
tab if you want a copy.
