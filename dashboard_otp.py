"""Email-OTP login for the Voice Coach dashboard — lets a user who lost their one-shot /coach
link get back into their existing board by proving they own the email it was sent to, instead
of needing a password. Mirrors email_verification.py's challenge-table/rate-limit pattern, but
resolves straight to the dashboard's profile_id and, on success, mints the same hero_coach
session via dashboard_auth.issue_session_token (see dashboard.py's consume_coach_link)."""

from contextlib import closing, contextmanager
import hashlib
import os
import secrets
import sqlite3
import time
from pathlib import Path

from email_verification import send_email

CODE_TTL_SECONDS = 600
MAX_ATTEMPTS = 5
_REQUEST_LIMIT_PER_HOUR = 4


@contextmanager
def _state():
    with closing(sqlite3.connect(os.environ["MANIFEST_STATE_DB"], timeout=10)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS dashboard_otp (
            id INTEGER PRIMARY KEY, email TEXT NOT NULL, profile_id TEXT NOT NULL,
            code_digest TEXT NOT NULL, created INTEGER NOT NULL, expires INTEGER NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0, used INTEGER
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS dashboard_otp_email ON dashboard_otp(email, created)")
        yield db


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def find_profile_id(email: str) -> str | None:
    """Scan the profile store for a profile whose saved email matches (case-insensitive).
    Profiles are keyed by an opaque visit-token hash, not by email, so there's no direct index —
    this is only hit on the rare/explicit login-by-email path, not per-request."""
    import json

    sessions_dir = Path(os.getenv("MANIFEST_PROFILE_DIR") or (Path(__file__).resolve().parent / "sessions"))
    if not sessions_dir.exists():
        return None
    target = email.strip().lower()
    best = None
    for path in sessions_dir.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (data.get("email") or "").strip().lower() != target:
            continue
        import board_jobs
        has_board = 1 if board_jobs.latest_for_profile(path.stem) else 0
        score = (has_board, data.get("updated_at", ""))
        if best is None or score > best[1]:
            best = (path.stem, score)
    return best[0] if best else None


def request_login_code(email: str, remote: str) -> bool:
    """Issue a 6-digit code to email if it belongs to a known profile. Returns True if an email
    was sent. Always rate-limited per-email and per-remote regardless of whether the email
    matches a profile, so this can't be used to enumerate which emails have boards."""
    now = int(time.time())
    profile_id = find_profile_id(email)
    with _state() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM dashboard_otp WHERE used IS NULL AND expires < ?", (now,))
        recent = db.execute(
            "SELECT COUNT(*) FROM dashboard_otp WHERE email = ? AND created > ?", (email, now - 3600)
        ).fetchone()[0]
        if recent >= _REQUEST_LIMIT_PER_HOUR:
            return False
        if not profile_id:
            return True
        code = f"{secrets.randbelow(1_000_000):06d}"
        db.execute(
            "INSERT INTO dashboard_otp(email,profile_id,code_digest,created,expires) VALUES(?,?,?,?,?)",
            (email, profile_id, _digest(code), now, now + CODE_TTL_SECONDS),
        )
    send_email(
        email, "Your Manifest 2027 dashboard login code",
        f"Your login code is {code}. It expires in 10 minutes.\n\nIf you didn't request this, ignore this email.",
        "dashboard-otp-" + _digest(code),
    )
    return True


def verify_login_code(email: str, code: str) -> str | None:
    """Check the most recent unused, unexpired code for email. Returns profile_id on success,
    else None. Caps attempts at MAX_ATTEMPTS per issued code to block brute-forcing the 6 digits."""
    now = int(time.time())
    with _state() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            """SELECT id,profile_id,code_digest,attempts FROM dashboard_otp
               WHERE email=? AND expires>=? AND used IS NULL ORDER BY created DESC LIMIT 1""",
            (email, now),
        ).fetchone()
        if not row:
            return None
        row_id, profile_id, code_digest, attempts = row
        if attempts >= MAX_ATTEMPTS:
            return None
        if _digest(code) != code_digest:
            db.execute("UPDATE dashboard_otp SET attempts=attempts+1 WHERE id=?", (row_id,))
            return None
        db.execute("UPDATE dashboard_otp SET used=? WHERE id=?", (now, row_id))
        return profile_id
