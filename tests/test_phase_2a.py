"""
Phase 2A regression: the repo is deploy-ready for PythonAnywhere.

Covers the preflight script (each setup mistake it must catch), the smoke
script (run end to end against a real HTTP server, so it can't rot as the
app changes), the WSGI template, the README's sample .env, and the
requirements caps.
"""
from __future__ import annotations

import http.cookiejar
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
GOOD_SECRET = "a" * 64
DIST_FOR_MODULE = {
    "flask": "flask",
    "flask_sqlalchemy": "flask-sqlalchemy",
    "flask_wtf": "flask-wtf",
    "flask_login": "flask-login",
    "email_validator": "email-validator",
    "dotenv": "python-dotenv",
}


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(f"repwise_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


preflight = _load_script("pythonanywhere_preflight")
smoke = _load_script("prod_smoke")


# ---- preflight ------------------------------------------------------------

@pytest.fixture
def project(tmp_path):
    """A project folder that passes every file-system check."""
    for rel in ("data", "backups", "static/css"):
        (tmp_path / rel).mkdir(parents=True)
    (tmp_path / "static/css/app.css").write_text("body{margin:0}")
    return tmp_path


def _good_settings(project: Path) -> dict:
    return {
        "FLASK_ENV": "production",
        "FLASK_DEBUG": "0",
        "FLASK_SECRET_KEY": GOOD_SECRET,
        "DATABASE_URL": f"sqlite:///{project / 'data' / 'repwise.sqlite3'}",
        "SQLITE_JOURNAL_MODE": "DELETE",
    }


def _validate(settings: dict, project: Path, **kwargs):
    return preflight.validate_pythonanywhere_settings(settings, project_dir=project, **kwargs)


def test_good_settings_pass_cleanly(project):
    """The baseline every failure test below perturbs: no errors, no warnings."""
    result = _validate(_good_settings(project), project)
    assert result.ok and result.errors == () and result.warnings == ()


@pytest.mark.parametrize("key,value,needle", [
    ("FLASK_ENV", "development", "FLASK_ENV=production"),
    ("FLASK_ENV", None, "FLASK_ENV=production"),
    ("FLASK_DEBUG", "1", "FLASK_DEBUG=0"),
    ("FLASK_DEBUG", None, "FLASK_DEBUG=0"),
    ("FLASK_SECRET_KEY", "", "generated secret"),
    ("FLASK_SECRET_KEY", "dev-secret-change-me-in-env", "generated secret"),
    ("FLASK_SECRET_KEY", "short", "at least 32"),
    ("DATABASE_URL", None, "set DATABASE_URL"),
    ("DATABASE_URL", "sqlite:///data/repwise.sqlite3", "four slashes"),
    ("DATABASE_URL", "postgresql://x/y", "four slashes"),
    ("SQLITE_JOURNAL_MODE", "WAL", "SQLITE_JOURNAL_MODE=DELETE"),
    ("SQLITE_JOURNAL_MODE", None, "SQLITE_JOURNAL_MODE=DELETE"),
])
def test_each_bad_setting_is_an_error(project, key, value, needle):
    """Each mistake fails the preflight on its own, with a message that says
    what to set. A missing key counts the same as a wrong one."""
    settings = _good_settings(project)
    if value is None:
        settings.pop(key)
    else:
        settings[key] = value
    result = _validate(settings, project)
    assert not result.ok
    assert len(result.errors) == 1 and needle in result.errors[0], result.errors


def test_journal_mode_is_case_insensitive(project):
    """app.py upper-cases SQLITE_JOURNAL_MODE, so the preflight does too."""
    settings = dict(_good_settings(project), SQLITE_JOURNAL_MODE="delete")
    assert _validate(settings, project).ok


def test_placeholder_matches_app(project):
    """The preflight's placeholder is the one app.py falls back to, so the
    preflight catches exactly the key production would refuse to boot with."""
    import app as app_module
    assert preflight.PLACEHOLDER_SECRET_KEY == app_module._PLACEHOLDER_SECRET_KEY


def test_missing_database_folder_is_an_error(project, tmp_path):
    settings = dict(_good_settings(project),
                    DATABASE_URL=f"sqlite:///{tmp_path / 'nope' / 'repwise.sqlite3'}")
    result = _validate(settings, project)
    assert any("does not exist" in e for e in result.errors), result.errors


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0,
                    reason="root can write anywhere")
def test_unwritable_database_folder_is_an_error(project):
    """SQLite needs to write the folder (journal files), not just the file."""
    data = project / "data"
    data.chmod(0o555)
    try:
        result = _validate(_good_settings(project), project)
    finally:
        data.chmod(0o755)
    assert any("not writable" in e for e in result.errors), result.errors


def test_database_outside_project_data_is_only_a_warning(project, tmp_path_factory):
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    settings = dict(_good_settings(project),
                    DATABASE_URL=f"sqlite:///{elsewhere / 'repwise.sqlite3'}")
    result = _validate(settings, project)
    assert result.ok
    assert len(result.warnings) == 1 and "backups default" in result.warnings[0]


@pytest.mark.parametrize("contents", [None, ""])
def test_missing_or_empty_compiled_css_is_an_error(project, contents):
    """The server has no Node, so an uncompiled stylesheet means an unstyled app."""
    css = project / "static/css/app.css"
    if contents is None:
        css.unlink()
    else:
        css.write_text(contents)
    result = _validate(_good_settings(project), project)
    assert len(result.errors) == 1 and "compiled CSS" in result.errors[0]


def test_repo_ships_compiled_css():
    """The CSS check passes against the real checkout: app.css is committed."""
    css = ROOT / preflight.COMPILED_CSS
    assert css.is_file() and css.stat().st_size > 1000


def test_missing_packages_point_at_the_virtualenv(project):
    """Running outside the virtualenv is the common cause, so say so."""
    result = _validate(_good_settings(project), project,
                       module_missing=lambda name: name == "flask_login")
    assert len(result.errors) == 1
    assert "flask_login" in result.errors[0] and "pip install -r requirements.txt" in result.errors[0]


def test_runtime_modules_are_importable_here():
    """Every module the preflight checks really exists, so the check can't
    false-alarm on a correct virtualenv."""
    assert not [m for m in preflight.RUNTIME_MODULES if preflight._module_missing(m)]


def test_missing_dirs_are_an_error_and_create_dirs_fixes_them(tmp_path):
    (tmp_path / "static/css").mkdir(parents=True)
    (tmp_path / "static/css/app.css").write_text("x")
    env = tmp_path / ".env"
    env.write_text("\n".join(f"{k}={v}" for k, v in _good_settings(tmp_path).items()))
    before = preflight.run_preflight(env_file=env, project_dir=tmp_path)
    assert any("missing required directories" in e for e in before.errors)
    after = preflight.run_preflight(env_file=env, project_dir=tmp_path, create_dirs=True)
    assert after.ok, after.errors
    assert (tmp_path / "data").is_dir() and (tmp_path / "backups").is_dir()


def test_missing_env_file_is_the_only_error(project):
    result = preflight.run_preflight(env_file=project / ".env", project_dir=project)
    assert len(result.errors) == 1 and "missing" in result.errors[0]


def test_main_exit_codes(project, capsys):
    env = project / ".env"
    env.write_text("\n".join(f"{k}={v}" for k, v in _good_settings(project).items()))
    assert preflight.main(["--env-file", str(env), "--project-dir", str(project)]) == 0
    assert "preflight OK" in capsys.readouterr().out
    env.write_text("FLASK_ENV=development\n")
    assert preflight.main(["--env-file", str(env), "--project-dir", str(project)]) == 1
    out = capsys.readouterr().out
    assert "FAILED" in out and "[error]" in out


def test_readme_sample_env_passes_preflight(project):
    """The README's server .env, with its placeholders filled in, is valid;
    copying it as documented can't fail the preflight."""
    readme = (ROOT / "README.md").read_text()
    m = re.search(r"cat > \.env <<'EOF'\n(.*?)\nEOF", readme, re.DOTALL)
    assert m, "README lost its server .env block"
    text = (m.group(1)
            .replace("/home/<your-pythonanywhere-username>/project-rep-wise", str(project))
            .replace("<paste-the-generated-secret-here>", GOOD_SECRET))
    env = project / ".env"
    env.write_text(text + "\n")
    result = preflight.run_preflight(env_file=env, project_dir=project)
    assert result.ok and not result.warnings, (result.errors, result.warnings)


# ---- smoke script -----------------------------------------------------------

@pytest.mark.parametrize("target,expected", [
    ("zach", "https://zach.pythonanywhere.com"),
    ("zach.pythonanywhere.com", "https://zach.pythonanywhere.com"),
    ("https://example.com/", "https://example.com"),
    ("http://127.0.0.1:8080", "http://127.0.0.1:8080"),
    ("localhost:5002", "http://localhost:5002"),
    ("localhost", "http://localhost"),
])
def test_resolve_base(target, expected):
    """A bare username means the PythonAnywhere site, over HTTPS."""
    assert smoke.resolve_base(target) == expected


def test_resolve_base_default(monkeypatch):
    monkeypatch.delenv("BASE", raising=False)
    assert smoke.resolve_base(None) == "http://127.0.0.1:8080"


def test_expected_phase_comes_from_this_checkout():
    from app import APP_PHASE
    assert smoke.local_app_phase() == APP_PHASE


def _cookie(*, secure: bool, rest: dict) -> http.cookiejar.Cookie:
    return http.cookiejar.Cookie(
        0, "session", "v", None, False, "example.com", False, False, "/", True,
        secure, None, False, None, None, rest)


def test_cookie_flag_checks():
    assert smoke.missing_cookie_security_flags(
        _cookie(secure=True, rest={"HttpOnly": None, "SameSite": "Lax"})) == []
    assert smoke.missing_cookie_security_flags(_cookie(secure=False, rest={})) == [
        "Secure", "HttpOnly", "SameSite=Lax"]
    assert smoke.missing_cookie_security_flags(
        _cookie(secure=True, rest={"HttpOnly": None, "SameSite": "None"})) == ["SameSite=Lax"]


@pytest.fixture
def live_server(app):
    """The test app behind a real threaded HTTP server, like gunicorn."""
    from werkzeug.serving import make_server
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join(timeout=5)


def test_smoke_passes_against_a_live_server(live_server):
    """The whole smoke run passes over real HTTP. If a route, form field, or
    flash message the script relies on changes, this fails here instead of
    on deploy day."""
    from app import APP_PHASE
    out = io.StringIO()
    smoke.Smoke(live_server, expect_phase=APP_PHASE, expect_secure_cookies=False,
                out=out).run()
    text = out.getvalue()
    assert "[FAIL]" not in text and "All prod-shape smoke checks passed." in text
    assert text.count("[PASS]") >= 14


def test_smoke_is_repeatable(live_server):
    """Fresh random users each run, so it's safe against a persistent database."""
    from app import APP_PHASE
    for _ in range(2):
        smoke.Smoke(live_server, expect_phase=APP_PHASE, expect_secure_cookies=False,
                    out=io.StringIO()).run()


def test_smoke_fails_on_a_stale_deploy(live_server):
    """A server reporting a different phase fails the very first check."""
    out = io.StringIO()
    with pytest.raises(smoke.SmokeFailure):
        smoke.Smoke(live_server, expect_phase="0Z", expect_secure_cookies=False,
                    out=out).run()
    assert "[FAIL] phase is 0Z" in out.getvalue()
    assert "Signup" not in out.getvalue()


def test_smoke_main_reports_unreachable_server(capsys):
    assert smoke.main(["http://127.0.0.1:9", "--phase", "x"]) == 1
    assert "couldn't reach" in capsys.readouterr().out


# ---- WSGI template --------------------------------------------------------

WSGI_TEMPLATE = ROOT / "pythonanywhere_wsgi.py.example"
TEMPLATE_DIR = 'Path("/home/<your-pythonanywhere-username>/project-rep-wise")'


def _run_wsgi(project: Path, env_lines: list):
    """Execute the template, pointed at `project`, in a clean process."""
    (project / ".env").write_text("\n".join(env_lines) + "\n")
    source = WSGI_TEMPLATE.read_text()
    assert TEMPLATE_DIR in source
    source = source.replace(TEMPLATE_DIR, f"Path({str(project)!r})")
    source += ("\nimport json\nprint(json.dumps({"
               "'uri': application.config['SQLALCHEMY_DATABASE_URI'],"
               "'secure': application.config.get('SESSION_COOKIE_SECURE'),"
               "'journal': os.environ['SQLITE_JOURNAL_MODE']}))\n")
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(ROOT),
           "HOME": str(project)}
    return subprocess.run([sys.executable, "-c", source], cwd=project, env=env,
                          capture_output=True, text=True, timeout=60)


def test_wsgi_template_defaults_fill_gaps(tmp_path):
    """With only a secret in .env, the template boots production against
    data/repwise.sqlite3 (absolute) with DELETE journaling."""
    (tmp_path / "data").mkdir()
    proc = _run_wsgi(tmp_path, [f"FLASK_SECRET_KEY={GOOD_SECRET}"])
    assert proc.returncode == 0, proc.stderr
    config = json.loads(proc.stdout.strip().splitlines()[-1])
    assert config["uri"] == f"sqlite:////{str(tmp_path / 'data' / 'repwise.sqlite3').lstrip('/')}"
    assert config["secure"] is True
    assert config["journal"] == "DELETE"


def test_wsgi_template_env_file_wins_over_defaults(tmp_path):
    """.env is loaded before the defaults; load_dotenv never overrides a set
    variable, so the other order would silently ignore .env."""
    other = tmp_path / "elsewhere"
    other.mkdir()
    proc = _run_wsgi(tmp_path, [
        f"FLASK_SECRET_KEY={GOOD_SECRET}",
        f"DATABASE_URL=sqlite:///{other / 'custom.sqlite3'}",
        "SQLITE_JOURNAL_MODE=WAL",
    ])
    assert proc.returncode == 0, proc.stderr
    config = json.loads(proc.stdout.strip().splitlines()[-1])
    assert config["uri"].endswith("/elsewhere/custom.sqlite3")
    assert config["journal"] == "WAL"


def test_wsgi_template_refuses_to_boot_without_a_secret(tmp_path):
    """The template defaults to production, so the secret-key guard applies."""
    (tmp_path / "data").mkdir()
    proc = _run_wsgi(tmp_path, ["FLASK_DEBUG=0"])
    assert proc.returncode != 0
    assert "FLASK_SECRET_KEY" in proc.stderr


def test_wsgi_template_never_runs_the_dev_server():
    source = WSGI_TEMPLATE.read_text()
    assert ".run(" not in source
    assert "from app import app as application" in source


# ---- requirements and repo hygiene ---------------------------------------

def _requirements() -> dict:
    reqs = {}
    for line in (ROOT / "requirements.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            name = re.match(r"[A-Za-z0-9_.-]+", line).group(0).lower()
            reqs[name] = line[len(name):]
    return reqs


def test_every_requirement_has_a_floor_and_a_cap():
    """A server-side pip install can't jump a major version CI never ran."""
    for name, spec in _requirements().items():
        assert ">=" in spec and "<" in spec.replace("<=", ""), f"{name}{spec}"


def test_preflight_modules_are_all_required():
    reqs = _requirements()
    for module in preflight.RUNTIME_MODULES:
        assert DIST_FOR_MODULE[module] in reqs, module


def test_server_data_is_gitignored():
    """The production database and backups never get committed."""
    ignored = (ROOT / ".gitignore").read_text().splitlines()
    assert "data/" in ignored and "backups/" in ignored
