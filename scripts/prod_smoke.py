"""
Phase 2A: RepWise prod-shape smoke test.

Drives a running server over real HTTP the way a phone would: health check,
signup, start a workout, add an exercise, log a set over htmx, finish, see
it in History, create a custom exercise, sign out, then sign back in with
"Keep me signed in". Over HTTPS it also checks that the session and
remember-me cookies are Secure, HttpOnly, and SameSite=Lax.

It catches what pytest's in-process client can't: gunicorn or WSGI import
errors, a wrong DATABASE_URL, the migrate-on-boot path, CSRF behind
PythonAnywhere's HTTPS proxy, and cookie flags. Every run signs up a new
randomized throwaway user, so it is safe to repeat against the live app.

Against local gunicorn (prod-shape, before deploying):
    1. rm -f /tmp/repwise-prod-smoke.sqlite3
    2. DATABASE_URL=sqlite:////tmp/repwise-prod-smoke.sqlite3 \\
       FLASK_SECRET_KEY=smoke .venv/bin/gunicorn --bind 127.0.0.1:8080 \\
       --workers 1 --threads 4 'app:app'
    3. .venv/bin/python scripts/prod_smoke.py
    4. Ctrl-C gunicorn.

Against the deploy (HTTPS and cookie checks switch on automatically):
    .venv/bin/python scripts/prod_smoke.py <your-pythonanywhere-username>
    .venv/bin/python scripts/prod_smoke.py https://example.com

The expected /healthz phase is read from this checkout's app.py, so a
stale deploy (forgot to git pull or Reload) fails the first check.
"""
from __future__ import annotations

import argparse
import http.cookiejar
import os
import re
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

DEFAULT_BASE = "http://127.0.0.1:8080"
APP_PY = Path(__file__).resolve().parent.parent / "app.py"
SMOKE_PASSWORD = "smokepass123"
TIMEOUT_SECONDS = 15


class SmokeFailure(Exception):
    pass


def resolve_base(target: Optional[str]) -> str:
    """A bare PythonAnywhere username becomes its https URL."""
    target = (target or os.environ.get("BASE") or DEFAULT_BASE).strip().rstrip("/")
    if "://" in target:
        return target
    if target.startswith(("localhost", "127.")):
        return f"http://{target}"
    if "." not in target and ":" not in target:
        return f"https://{target}.pythonanywhere.com"
    return f"https://{target}"


def local_app_phase(app_py: Path = APP_PY) -> str:
    m = re.search(r'^APP_PHASE = "([^"]+)"', app_py.read_text(), re.MULTILINE)
    if not m:
        raise SystemExit(f"couldn't find APP_PHASE in {app_py}")
    return m.group(1)


def missing_cookie_security_flags(cookie: http.cookiejar.Cookie) -> List[str]:
    rest = {k.lower(): v for k, v in getattr(cookie, "_rest", {}).items()}
    missing = []
    if not cookie.secure:
        missing.append("Secure")
    if "httponly" not in rest:
        missing.append("HttpOnly")
    if str(rest.get("samesite", "")).lower() != "lax":
        missing.append("SameSite=Lax")
    return missing


class Smoke:
    def __init__(self, base: str, *, expect_phase: str,
                 expect_secure_cookies: bool, out=sys.stdout):
        self.base = base
        self.expect_phase = expect_phase
        self.expect_secure_cookies = expect_secure_cookies
        self.out = out
        self.run_id = secrets.token_hex(4)
        self.email = f"smoke-{self.run_id}@example.com"
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar))
        self.token: Optional[str] = None
        self.headers: Dict[str, str] = {}

    # --- plumbing -------------------------------------------------------

    def say(self, text: str) -> None:
        print(text, file=self.out)

    def check(self, name: str, condition: bool, detail: str = "") -> None:
        self.say(f"  [{'PASS' if condition else 'FAIL'}] {name}"
                 + (f"  -- {detail[:300]}" if detail and not condition else ""))
        if not condition:
            raise SmokeFailure(name)

    def request(self, method: str, path: str, data: Optional[dict] = None, *,
                htmx: bool = False) -> Tuple[int, str, str]:
        """(status, body, final_url). Redirects are followed; CSRF is added
        to every POST from the last page's meta tag."""
        url = f"{self.base}{path}"
        headers = {"User-Agent": "repwise-prod-smoke/1.0"}
        body = None
        if method == "POST":
            form = dict(data or {})
            form.setdefault("csrf_token", self.token or "")
            body = urllib.parse.urlencode(form, doseq=True).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            # Flask-WTF rejects HTTPS POSTs without a same-origin Referer.
            headers["Referer"] = url
        if htmx:
            headers["HX-Request"] = "true"
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            resp = self.opener.open(req, timeout=TIMEOUT_SECONDS)
            status, final, raw = resp.status, resp.url, resp.read()
            self.headers = {k.lower(): v for k, v in resp.headers.items()}
        except urllib.error.HTTPError as e:
            status, final, raw = e.code, e.url, e.read()
            self.headers = {k.lower(): v for k, v in e.headers.items()}
        text = raw.decode("utf-8", "replace")
        m = re.search(r'<meta name="csrf-token" content="([^"]+)"', text)
        if m:
            self.token = m.group(1)
        return status, text, final

    def path_of(self, url: str) -> str:
        return urllib.parse.urlsplit(url).path

    def cookie(self, name: str) -> Optional[http.cookiejar.Cookie]:
        found = [c for c in self.jar if c.name == name]
        return found[-1] if found else None

    def check_cookie_hardened(self, name: str) -> None:
        if not self.expect_secure_cookies:
            self.say(f"  [SKIP] {name} cookie flags (HTTPS targets only)")
            return
        cookie = self.cookie(name)
        self.check(f"{name} cookie present", cookie is not None)
        missing = missing_cookie_security_flags(cookie)
        self.check(f"{name} cookie is Secure, HttpOnly, SameSite=Lax",
                   not missing, "missing " + ", ".join(missing))

    # --- the run --------------------------------------------------------

    def run(self) -> None:
        self.say("RepWise prod-shape smoke test")
        self.say(f"  target: {self.base}")

        self.say("\nHealth:")
        status, body, _ = self.request("GET", "/healthz")
        self.check("/healthz is 200", status == 200, f"got {status}: {body}")
        self.check(f"phase is {self.expect_phase} (deploy is current)",
                   re.search(r'"phase":\s*"%s"' % re.escape(self.expect_phase), body)
                   is not None, body)

        self.say("\nSignup:")
        self.request("GET", "/signup")
        status, body, final = self.request("POST", "/signup", {
            "name": f"Smoke {self.run_id}", "email": self.email,
            "password": SMOKE_PASSWORD, "unit_pref": "lb",
        })
        self.check("signup lands on /today", self.path_of(final) == "/today",
                   f"{status} {final}")
        self.check_cookie_hardened("session")

        self.say("\nLog a workout:")
        status, body, final = self.request("POST", "/workouts/start")
        m = re.fullmatch(r"/workouts/(\d+)", self.path_of(final))
        self.check("start opens a workout", status == 200 and m is not None,
                   f"{status} {final}")
        workout_id = m.group(1)

        status, body, _ = self.request("GET", f"/workouts/{workout_id}/add")
        m = re.search(r'id="exercise-row-goblet-squat".*?name="exercise_id" value="(\d+)"',
                      body, re.DOTALL)
        self.check("picker lists the seeded library", m is not None, body)
        status, body, _ = self.request("POST", f"/workouts/{workout_id}/exercises",
                                       {"exercise_id": m.group(1)})
        m = re.search(r'<form id="set-(\d+)"', body)
        self.check("added exercise has a blank set", status == 200 and m is not None,
                   f"{status} {body}")
        set_id = m.group(1)

        status, body, _ = self.request(
            "POST", f"/workouts/{workout_id}/sets/{set_id}",
            {"weight": "45", "reps": "10", "completed": "y"}, htmx=True)
        self.check("htmx set save is 204", status == 204, f"{status} {body}")

        status, body, final = self.request("POST", f"/workouts/{workout_id}/finish")
        self.check("finish lands on the complete screen",
                   self.path_of(final) == f"/workouts/{workout_id}/complete", final)
        self.check("finish saved the set", "Saved to History: 1 exercise, 1 set." in body, body)

        status, body, _ = self.request("GET", "/history")
        self.check("History shows the workout", status == 200 and "Goblet Squat" in body,
                   f"{status} {body}")

        self.say("\nCustom exercise:")
        name = f"Smoke Press {self.run_id}"
        self.request("GET", "/exercises/new")
        status, body, final = self.request("POST", "/exercises/new", {
            "name": name, "movement_pattern": "horizontal-push",
            "primary_muscles": ["chest"], "is_compound": "yes",
            "difficulty": "2", "progression": "small",
        })
        self.check("create lands on its detail page",
                   re.fullmatch(r"/exercises/u\d+-smoke-press-[0-9a-f]+",
                                self.path_of(final)) is not None, f"{status} {final}")
        self.check("detail page shows the name", name in body, body)

        self.say("\nSign out and back in:")
        status, body, final = self.request("POST", "/logout")
        self.check("sign-out lands on /login", self.path_of(final) == "/login", final)
        self.jar.clear()
        self.request("GET", "/login")
        status, body, final = self.request("POST", "/login", {
            "email": self.email, "password": SMOKE_PASSWORD, "remember": "y",
        })
        self.check("sign-in lands on /today", self.path_of(final) == "/today",
                   f"{status} {final}")
        self.check_cookie_hardened("session")
        self.check_cookie_hardened("remember_token")

        self.say("\nAll prod-shape smoke checks passed.")


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Smoke-test a running RepWise.")
    parser.add_argument(
        "target", nargs="?",
        help=f"PythonAnywhere username, host, or URL. Default: $BASE or {DEFAULT_BASE}")
    parser.add_argument(
        "--phase", help="Expected /healthz phase. Default: APP_PHASE in this checkout")
    parser.add_argument(
        "--expect-secure-cookies", action="store_true",
        help="Check cookie flags even over http (they're on for https anyway)")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    base = resolve_base(args.target)
    smoke = Smoke(
        base,
        expect_phase=args.phase or local_app_phase(),
        expect_secure_cookies=(args.expect_secure_cookies
                               or urllib.parse.urlsplit(base).scheme == "https"),
    )
    try:
        smoke.run()
    except SmokeFailure:
        return 1
    except urllib.error.URLError as e:
        print(f"  [FAIL] couldn't reach {base}: {e.reason}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
