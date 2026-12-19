"""Shared cost-control rate limiting: per-profile and per-IP hourly/daily caps on expensive
operations (live voice sessions, debrief chat calls, board generation jobs), on top of the
pre-existing short-window per-IP connect-attempt limiter in server.py. Backed by SQLite
(MANIFEST_STATE_DB) so caps survive a process restart rather than resetting to zero.
"""

from contextlib import closing, contextmanager
import os
import sqlite3
import time

HOUR = 3600
DAY = 86400


@contextmanager
def _state():
    with closing(sqlite3.connect(os.environ["MANIFEST_STATE_DB"], timeout=10)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS rate_limit_events (
            id INTEGER PRIMARY KEY, scope TEXT NOT NULL, key TEXT NOT NULL, created INTEGER NOT NULL
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS rate_limit_events_lookup ON rate_limit_events(scope, key, created)")
        yield db


def _setting(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def check_and_record(scope: str, key: str, *, max_per_hour: int, max_per_day: int) -> bool:
    """Record one attempt for (scope, key) and return True if it should be REJECTED because
    either the hourly or daily cap for that key is already met (the just-recorded attempt
    counts towards the cap it's being checked against, so repeatedly calling this when already
    at the cap keeps rejecting rather than letting one extra through each time)."""
    now = int(time.time())
    with _state() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM rate_limit_events WHERE created < ?", (now - DAY,))
        db.execute("INSERT INTO rate_limit_events(scope, key, created) VALUES(?,?,?)", (scope, key, now))
        hour_count = db.execute(
            "SELECT COUNT(*) FROM rate_limit_events WHERE scope=? AND key=? AND created > ?",
            (scope, key, now - HOUR),
        ).fetchone()[0]
        if hour_count > max_per_hour:
            return True
        day_count = db.execute(
            "SELECT COUNT(*) FROM rate_limit_events WHERE scope=? AND key=? AND created > ?",
            (scope, key, now - DAY),
        ).fetchone()[0]
        return day_count > max_per_day


# Defaults are overridable via env so limits can be tuned without a code change.
VOICE_PROFILE_PER_HOUR = _setting("MANIFEST_RATE_VOICE_PROFILE_HOUR", 6)
VOICE_PROFILE_PER_DAY = _setting("MANIFEST_RATE_VOICE_PROFILE_DAY", 15)
VOICE_IP_PER_HOUR = _setting("MANIFEST_RATE_VOICE_IP_HOUR", 20)
VOICE_IP_PER_DAY = _setting("MANIFEST_RATE_VOICE_IP_DAY", 60)

CHAT_PROFILE_PER_HOUR = _setting("MANIFEST_RATE_CHAT_PROFILE_HOUR", 30)
CHAT_PROFILE_PER_DAY = _setting("MANIFEST_RATE_CHAT_PROFILE_DAY", 120)
CHAT_IP_PER_HOUR = _setting("MANIFEST_RATE_CHAT_IP_HOUR", 60)
CHAT_IP_PER_DAY = _setting("MANIFEST_RATE_CHAT_IP_DAY", 240)

BOARD_PROFILE_PER_HOUR = _setting("MANIFEST_RATE_BOARD_PROFILE_HOUR", 4)
BOARD_PROFILE_PER_DAY = _setting("MANIFEST_RATE_BOARD_PROFILE_DAY", 10)


def voice_limited(profile_id: str, ip: str) -> bool:
    return (check_and_record("voice_profile", profile_id, max_per_hour=VOICE_PROFILE_PER_HOUR,
                              max_per_day=VOICE_PROFILE_PER_DAY)
            or check_and_record("voice_ip", ip, max_per_hour=VOICE_IP_PER_HOUR, max_per_day=VOICE_IP_PER_DAY))


def chat_limited(profile_id: str, ip: str) -> bool:
    return (check_and_record("chat_profile", profile_id, max_per_hour=CHAT_PROFILE_PER_HOUR,
                              max_per_day=CHAT_PROFILE_PER_DAY)
            or check_and_record("chat_ip", ip, max_per_hour=CHAT_IP_PER_HOUR, max_per_day=CHAT_IP_PER_DAY))


def board_job_limited(profile_id: str) -> bool:
    return check_and_record("board_profile", profile_id, max_per_hour=BOARD_PROFILE_PER_HOUR,
                             max_per_day=BOARD_PROFILE_PER_DAY)
