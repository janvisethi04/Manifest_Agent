"""Magic-link auth for the Voice Coach dashboard, separate from journey.py's onboarding cookie.

Mirrors email_verification.py's challenge-table pattern (digest(token)->profile_id, expiry,
single-use), but reversible by design: journey.py's hero_journey cookie derives profile_id via a
one-way hash of the token itself, which only works for freshly-minted profiles. The dashboard needs
to link back into an EXISTING profile_id (the one a real voice call already generated a board for),
so it needs an actual reversible table instead.

The same table backs two uses, distinguished by `consume`:
- the one-shot email link (`issue_dashboard_token` with a short TTL, consumed on first visit)
- the long-lived `hero_coach` session cookie minted right after that first visit (same table, a
  much longer TTL, looked up with consume=False on every dashboard request so the cookie keeps
  working across repeat visits without being single-used).
"""

from contextlib import closing, contextmanager
import hashlib
import os
import secrets
import sqlite3
import time

COOKIE = "hero_coach"
LINK_TTL_SECONDS = 31536000
SESSION_TTL_SECONDS = 365 * 86400
_RATE_LIMIT_MAX_PER_HOUR = 100


@contextmanager
def _state():
    with closing(sqlite3.connect(os.environ["MANIFEST_STATE_DB"], timeout=10)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS dashboard_tokens (
            id INTEGER PRIMARY KEY, profile_id TEXT NOT NULL, digest TEXT NOT NULL UNIQUE,
            created INTEGER NOT NULL, expires INTEGER NOT NULL, used INTEGER
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS dashboard_tokens_profile ON dashboard_tokens(profile_id, created)")
        db.execute("""CREATE TABLE IF NOT EXISTS admin_access_logs (
            id INTEGER PRIMARY KEY, profile_id TEXT NOT NULL, call_id TEXT,
            source TEXT NOT NULL, ip TEXT, created INTEGER NOT NULL
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS admin_access_logs_profile ON admin_access_logs(profile_id, created)")
        yield db


def log_dashboard_access(profile_id: str, *, call_id: str | None = None, source: str = "coach_link",
                          ip: str | None = None) -> None:
    """Audit-log a dashboard open reached via a minted token (/coach/{token}) — covers both the
    user's own 7-day email link and any admin-minted link, since both consume the same endpoint.
    There is no way from the token alone to tell "the user" from "an admin impersonating the
    user" apart — this log at least gives a timestamped trail of every such open so that can be
    reviewed after the fact, which previously did not exist at all."""
    now = int(time.time())
    with _state() as db:
        db.execute(
            "INSERT INTO admin_access_logs(profile_id,call_id,source,ip,created) VALUES(?,?,?,?,?)",
            (profile_id, call_id, source, ip, now),
        )


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def issue_dashboard_token(profile_id: str, *, ttl_seconds: int = LINK_TTL_SECONDS) -> str | None:
    """Mint a new opaque token mapped to profile_id. Returns None if profile_id has issued too
    many tokens in the last hour (rate limit), else the raw token (caller embeds/sets it)."""
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with _state() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM dashboard_tokens WHERE used IS NULL AND expires < ?", (now,))
        recent = db.execute(
            "SELECT COUNT(*) FROM dashboard_tokens WHERE profile_id = ? AND created > ?",
            (profile_id, now - 3600),
        ).fetchone()[0]
        if recent >= _RATE_LIMIT_MAX_PER_HOUR:
            return None
        db.execute(
            "INSERT INTO dashboard_tokens(profile_id,digest,created,expires) VALUES(?,?,?,?)",
            (profile_id, _digest(token), now, now + ttl_seconds),
        )
    return token


def accept_dashboard_token(token: str, *, consume: bool = False) -> str | None:
    """Look up profile_id for token if it exists, hasn't expired, and (for single-use link
    tokens) hasn't already been used. consume=True marks it used (one-shot email link);
    consume=False just validates without mutating (ongoing session-cookie checks)."""
    now = int(time.time())
    with _state() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT id,profile_id FROM dashboard_tokens WHERE digest=? AND expires>=? AND used IS NULL",
            (_digest(token), now),
        ).fetchone()
        if not row:
            return None
        if consume:
            db.execute("UPDATE dashboard_tokens SET used=? WHERE id=?", (now, row[0]))
        return row[1]


def issue_session_token(profile_id: str) -> str | None:
    """Mint the long-lived token used as the hero_coach cookie value, right after a one-shot
    email-link token is consumed."""
    return issue_dashboard_token(profile_id, ttl_seconds=SESSION_TTL_SECONDS)


def revoke_dashboard_token(token: str) -> None:
    """Invalidate a session token server-side (logout). Without this, deleting the cookie
    client-side is cosmetic only — the same token would still pass accept_dashboard_token."""
    now = int(time.time())
    with _state() as db:
        db.execute("UPDATE dashboard_tokens SET used=? WHERE digest=? AND used IS NULL", (now, _digest(token)))
