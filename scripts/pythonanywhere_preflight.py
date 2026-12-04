"""
Phase 2A: PythonAnywhere preflight check.

Run this from the PythonAnywhere Bash console, inside the project's
virtualenv, before pressing Reload in the Web tab. It catches the
easy-to-miss setup mistakes: a missing `.env`, dev-mode Flask settings, a
placeholder secret key, a relative or unwritable SQLite path, WAL-mode
SQLite on PythonAnywhere's network filesystem, missing `data/` or
`backups/` directories, missing compiled CSS, and the wrong virtualenv.

Usage:
    python scripts/pythonanywhere_preflight.py
    python scripts/pythonanywhere_preflight.py --create-dirs
"""
from __future__ import annotations

import argparse
import importlib.util
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from dotenv import dotenv_values

DEFAULT_ENV_FILE = Path(".env")
DEFAULT_PROJECT_DIR = Path(".")
REQUIRED_DIRECTORIES = (Path("data"), Path("backups"))
DEFAULT_DB_FILE = Path("data") / "repwise.sqlite3"
COMPILED_CSS = Path("static") / "css" / "app.css"
PLACEHOLDER_SECRET_KEY = "dev-secret-change-me-in-env"
MIN_SECRET_KEY_LENGTH = 32
FALSEY_ENV_VALUES = {"0", "false", "no", "off"}
ABSOLUTE_SQLITE_PREFIX = "sqlite:////"
# Import names, not pip names: these are what app.py actually imports.
RUNTIME_MODULES = (
    "flask",
    "flask_sqlalchemy",
    "flask_wtf",
    "flask_login",
    "email_validator",
    "dotenv",
)


@dataclass(frozen=True)
class PreflightResult:
    errors: Tuple[str, ...] = ()
    warnings: Tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.errors


def _clean(value: Optional[str]) -> str:
    return (value or "").strip()


def _is_falsey_env(value: Optional[str]) -> bool:
    return _clean(value).lower() in FALSEY_ENV_VALUES


def _required_dirs(project_dir: Path) -> Tuple[Path, ...]:
    return tuple(project_dir / rel for rel in REQUIRED_DIRECTORIES)


def _module_missing(name: str) -> bool:
    return importlib.util.find_spec(name) is None


def _check_database_url(database_url: str, project_dir: Path,
                        errors: List[str], warnings: List[str]) -> None:
    if not database_url:
        errors.append("set DATABASE_URL to the absolute SQLite path, e.g. "
                      f"{ABSOLUTE_SQLITE_PREFIX}home/<you>/project-rep-wise/"
                      f"{DEFAULT_DB_FILE}")
        return
    if not database_url.startswith(ABSOLUTE_SQLITE_PREFIX):
        errors.append("DATABASE_URL must start with sqlite://// (four slashes) "
                      "so the database is an absolute path, not Flask's "
                      "instance folder")
        return

    db_path = Path(database_url[len("sqlite:///"):])
    db_dir = db_path.parent
    if not db_dir.is_dir():
        errors.append(f"the database folder {db_dir} does not exist; "
                      "run with --create-dirs or mkdir -p it")
    elif not os.access(db_dir, os.W_OK):
        errors.append(f"the database folder {db_dir} is not writable")
    elif db_path.exists() and not os.access(db_path, os.W_OK):
        errors.append(f"the database file {db_path} is not writable")

    expected = (project_dir / DEFAULT_DB_FILE).resolve()
    if db_path.resolve() != expected:
        warnings.append(f"DATABASE_URL points at {db_path}, not {expected}; "
                        "backups default to the project data/ file")


def validate_pythonanywhere_settings(
        settings: Dict[str, Optional[str]],
        *,
        project_dir: Path = DEFAULT_PROJECT_DIR,
        module_missing: Callable[[str], bool] = _module_missing,
) -> PreflightResult:
    errors: List[str] = []
    warnings: List[str] = []
    project_dir = project_dir.expanduser()

    if _clean(settings.get("FLASK_ENV")) != "production":
        errors.append("set FLASK_ENV=production in the server-side .env")

    if not _is_falsey_env(settings.get("FLASK_DEBUG")):
        errors.append("set FLASK_DEBUG=0 in the server-side .env")

    secret_key = _clean(settings.get("FLASK_SECRET_KEY"))
    if not secret_key or secret_key == PLACEHOLDER_SECRET_KEY:
        errors.append("set FLASK_SECRET_KEY to a generated secret, not the "
                      "dev placeholder")
    elif len(secret_key) < MIN_SECRET_KEY_LENGTH:
        errors.append(f"FLASK_SECRET_KEY should be at least "
                      f"{MIN_SECRET_KEY_LENGTH} characters")

    _check_database_url(_clean(settings.get("DATABASE_URL")), project_dir,
                        errors, warnings)

    if _clean(settings.get("SQLITE_JOURNAL_MODE")).upper() != "DELETE":
        errors.append("set SQLITE_JOURNAL_MODE=DELETE for PythonAnywhere")

    missing_dirs = [p for p in _required_dirs(project_dir) if not p.is_dir()]
    if missing_dirs:
        joined = ", ".join(str(p) for p in missing_dirs)
        errors.append(f"missing required directories: {joined}; "
                      "run with --create-dirs")

    css = project_dir / COMPILED_CSS
    if not css.is_file() or css.stat().st_size == 0:
        errors.append(f"missing compiled CSS at {css}; it is committed, so "
                      "git pull (or run npm run build:css locally and push)")

    missing_modules = [m for m in RUNTIME_MODULES if module_missing(m)]
    if missing_modules:
        errors.append("missing Python packages ("
                      + ", ".join(missing_modules)
                      + "); activate the repwise virtualenv and run "
                      "pip install -r requirements.txt")

    return PreflightResult(tuple(errors), tuple(warnings))


def run_preflight(
        *,
        env_file: Path = DEFAULT_ENV_FILE,
        project_dir: Path = DEFAULT_PROJECT_DIR,
        create_dirs: bool = False,
) -> PreflightResult:
    env_file = env_file.expanduser()
    project_dir = project_dir.expanduser()
    if create_dirs:
        for directory in _required_dirs(project_dir):
            directory.mkdir(parents=True, exist_ok=True)

    if not env_file.is_file():
        return PreflightResult(errors=(
            f"missing {env_file}; create the server-side .env from the README",
        ))

    settings = dict(dotenv_values(env_file))
    return validate_pythonanywhere_settings(settings, project_dir=project_dir)


def print_result(result: PreflightResult) -> None:
    print("PythonAnywhere preflight OK." if result.ok
          else "PythonAnywhere preflight FAILED.")
    for error in result.errors:
        print(f"  [error] {error}")
    for warning in result.warnings:
        print(f"  [warning] {warning}")


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check RepWise's PythonAnywhere deploy settings.",
    )
    parser.add_argument(
        "--env-file", type=Path, default=DEFAULT_ENV_FILE,
        help=f"Path to the server-side .env file. Default: {DEFAULT_ENV_FILE}",
    )
    parser.add_argument(
        "--project-dir", type=Path, default=DEFAULT_PROJECT_DIR,
        help=f"Project directory to check. Default: {DEFAULT_PROJECT_DIR}",
    )
    parser.add_argument(
        "--create-dirs", action="store_true",
        help="Create data/ and backups/ before checking.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    result = run_preflight(
        env_file=args.env_file,
        project_dir=args.project_dir,
        create_dirs=args.create_dirs,
    )
    print_result(result)
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
