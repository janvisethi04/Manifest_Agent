"""Durable board and delivery queue for an app and worker sharing persistent storage."""

from contextlib import closing, contextmanager
import hashlib
import json
import os
import secrets
import sqlite3
import time


def enabled() -> bool:
    return bool(os.getenv("MANIFEST_BOARD_WORKER") == "1" and os.getenv("MANIFEST_STATE_DB")
                and os.getenv("MANIFEST_PROFILE_DIR"))


@contextmanager
def _db():
    with closing(sqlite3.connect(os.environ["MANIFEST_STATE_DB"], timeout=10)) as connection, connection:
        connection.row_factory = sqlite3.Row
        connection.execute("""CREATE TABLE IF NOT EXISTS board_jobs (
            profile_id TEXT NOT NULL, call_id TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'queued',
            available_at INTEGER NOT NULL, attempt INTEGER NOT NULL DEFAULT 0, claim TEXT, result TEXT,
            mail_state TEXT NOT NULL DEFAULT 'waiting', mail_attempt INTEGER NOT NULL DEFAULT 0,
            mail_available_at INTEGER NOT NULL DEFAULT 0, mail_claim TEXT, mail_sequence INTEGER NOT NULL DEFAULT 0,
            provider_id TEXT, PRIMARY KEY(profile_id,call_id)
        )""")
        connection.execute("""CREATE TABLE IF NOT EXISTS board_mail_events (
            event_id TEXT PRIMARY KEY, provider_id TEXT NOT NULL, event_type TEXT NOT NULL, happened TEXT NOT NULL
        )""")
        connection.execute("""CREATE TABLE IF NOT EXISTS board_photos (
            profile_id TEXT NOT NULL, call_id TEXT NOT NULL, kind TEXT NOT NULL, data BLOB NOT NULL, mime TEXT NOT NULL,
            PRIMARY KEY(profile_id,call_id,kind)
        )""")
        connection.execute("""CREATE TABLE IF NOT EXISTS board_context_snapshots (
            profile_id TEXT NOT NULL, call_id TEXT NOT NULL, revision TEXT NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY(profile_id,call_id)
        )""")
        yield connection


def context_revision(snapshot: dict) -> str:
    encoded = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def enqueue(profile_id: str, call_id: str, snapshot: dict | None = None) -> None:
    with _db() as db:
        inserted = db.execute("INSERT OR IGNORE INTO board_jobs(profile_id,call_id,available_at) VALUES(?,?,?)",
                              (profile_id, call_id, int(time.time())))
        if inserted.rowcount and snapshot is not None:
            db.execute("INSERT INTO board_context_snapshots VALUES (?,?,?,?)",
                       (profile_id, call_id, context_revision(snapshot), json.dumps(snapshot, ensure_ascii=False)))


def read_context(profile_id: str, call_id: str) -> tuple[str, dict] | None:
    with _db() as db:
        row = db.execute("SELECT revision,payload FROM board_context_snapshots WHERE profile_id=? AND call_id=?",
                         (profile_id, call_id)).fetchone()
        return (row["revision"], json.loads(row["payload"])) if row else None


def withhold_stale_context(job: dict, *, mail: bool = False) -> None:
    claim_column = "mail_claim" if mail else "claim"
    with _db() as db:
        updated = db.execute(f"""UPDATE board_jobs
            SET state='failed',result=NULL,claim=NULL,mail_state='withheld',mail_claim=NULL
            WHERE profile_id=? AND call_id=? AND {claim_column}=?""",
            (job["profile_id"], job["call_id"], job["token"]))
        if updated.rowcount:
            db.execute("DELETE FROM board_photos WHERE profile_id=? AND call_id=?",
                       (job["profile_id"], job["call_id"]))


def read(profile_id: str, call_id: str) -> dict:
    with _db() as db:
        row = db.execute("SELECT * FROM board_jobs WHERE profile_id=? AND call_id=?", (profile_id, call_id)).fetchone()
        if not row:
            return {"status": "pending"}
        status = {"status": row["state"], "delivery_status": row["mail_state"]}
        if row["result"]:
            status.update(json.loads(row["result"]))
        if row["provider_id"]:
            event = db.execute("""SELECT event_type FROM board_mail_events WHERE provider_id=?
                               ORDER BY happened DESC,event_id DESC LIMIT 1""", (row["provider_id"],)).fetchone()
            if event:
                status["delivery_status"] = event["event_type"].removeprefix("email.")
        return status


def latest_for_profile(profile_id: str) -> dict | None:
    """Most recent completed board for a profile, read the same way as read() but without needing
    a call_id — the dashboard only knows the profile, not which call produced the board it wants.
    finish_board() never calls memory.save_board_result, so this (not memory.load_user_memory) is
    the ground truth for a user's board_data in the real async-worker production path."""
    with _db() as db:
        row = db.execute(
            "SELECT * FROM board_jobs WHERE profile_id=? AND state='ready' ORDER BY available_at DESC LIMIT 1",
            (profile_id,),
        ).fetchone()
        if not row:
            return None
        status = {"status": row["state"], "delivery_status": row["mail_state"], "call_id": row["call_id"]}
        if row["result"]:
            status.update(json.loads(row["result"]))
        return status


def latest_job_for_profile(profile_id: str) -> dict | None:
    """Most recent board job for a profile in ANY state (queued/working/ready/failed) — unlike
    latest_for_profile() (which only ever returns a completed 'ready' job), this lets callers
    tell "a board is genuinely still queued/working" apart from "no board exists at all" or
    "the job failed/was withheld", instead of collapsing all three into the same None."""
    with _db() as db:
        row = db.execute(
            "SELECT * FROM board_jobs WHERE profile_id=? ORDER BY available_at DESC LIMIT 1",
            (profile_id,),
        ).fetchone()
        if not row:
            return None
        status = {"state": row["state"], "delivery_status": row["mail_state"], "call_id": row["call_id"]}
        if row["result"]:
            status.update(json.loads(row["result"]))
        return status


def claim_job(*, mail: bool = False) -> dict | None:
    now = int(time.time())
    state, attempt, available, claim = (
        ("mail_state", "mail_attempt", "mail_available_at", "mail_claim")
        if mail else ("state", "attempt", "available_at", "claim")
    )
    board_ready = "AND state = 'ready'" if mail else ""
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(f"""UPDATE board_jobs SET {state}='failed'
                    WHERE {state}='working' AND {available}<=? AND {attempt}>=4""", (now,))
        row = db.execute(f"""SELECT * FROM board_jobs WHERE {state} IN ('queued','working')
                         AND {available}<=? AND {attempt}<4 {board_ready}
                         ORDER BY {available} LIMIT 1""", (now,)).fetchone()
        if not row:
            return None
        token = secrets.token_hex(16)
        db.execute(f"""UPDATE board_jobs SET {state}='working',{claim}=?,{available}=?,{attempt}={attempt}+1
                    WHERE profile_id=? AND call_id=?""", (token, now + 600, row["profile_id"], row["call_id"]))
        return {**dict(row), "token": token, "tries": row[attempt] + 1}


def finish_board(job: dict, result: dict, photos: dict | None = None, *, mail_delay_seconds: int = 0) -> None:
    board_ready = result["board_data"].get("generation_mode") != "privacy_hold"
    with _db() as db:
        updated = db.execute("""UPDATE board_jobs SET state='ready',result=?,claim=NULL,
                   mail_state=?,mail_available_at=? WHERE profile_id=? AND call_id=? AND claim=?""",
                   (json.dumps(result), "queued" if board_ready else "withheld",
                    int(time.time()) + (mail_delay_seconds if board_ready else 0),
                    job["profile_id"], job["call_id"], job["token"]))
        if updated.rowcount:
            db.executemany("INSERT OR REPLACE INTO board_photos VALUES(?,?,?,?,?)", [
                (job["profile_id"], job["call_id"], kind, data, mime)
                for kind, (data, mime) in (photos or {}).items()
            ])


def read_photo(profile_id: str, call_id: str, kind: str) -> tuple[bytes, str] | None:
    with _db() as db:
        row = db.execute("SELECT data,mime FROM board_photos WHERE profile_id=? AND call_id=? AND kind=?",
                         (profile_id, call_id, kind)).fetchone()
        return (row["data"], row["mime"]) if row else None


def withhold_delivery(job: dict) -> None:
    with _db() as db:
        db.execute("""UPDATE board_jobs SET mail_state='withheld',mail_claim=NULL
                   WHERE profile_id=? AND call_id=? AND mail_claim=?""",
                   (job["profile_id"], job["call_id"], job["token"]))


def finish_mail(job: dict, provider_id: str) -> None:
    with _db() as db:
        db.execute("""UPDATE board_jobs SET mail_state='submitted',provider_id=?,mail_claim=NULL
                   WHERE profile_id=? AND call_id=? AND mail_claim=?""",
                   (provider_id, job["profile_id"], job["call_id"], job["token"]))


def wait_for_verification(job: dict) -> None:
    with _db() as db:
        db.execute("""UPDATE board_jobs SET mail_state='queued',mail_attempt=mail_attempt-1,
                   mail_claim=NULL,mail_available_at=? WHERE profile_id=? AND call_id=? AND mail_claim=?""",
                   (int(time.time()) + 60, job["profile_id"], job["call_id"], job["token"]))


def fail_job(job: dict, *, mail: bool = False, terminal: bool = False) -> None:
    state, available, claim = (
        ("mail_state", "mail_available_at", "mail_claim") if mail else ("state", "available_at", "claim")
    )
    with _db() as db:
        db.execute(f"""UPDATE board_jobs SET {state}=?,{available}=?,{claim}=NULL
                    WHERE profile_id=? AND call_id=? AND {claim}=?""",
                   ("failed" if terminal or job["tries"] >= 4 else "queued",
                    int(time.time()) + min(60 * 2 ** job["tries"], 900),
                    job["profile_id"], job["call_id"], job["token"]))


def request_resend(profile_id: str, call_id: str) -> bool:
    now = int(time.time())
    with _db() as db:
        cursor = db.execute("""UPDATE board_jobs SET mail_state='queued',mail_attempt=0,
            mail_sequence=mail_sequence+1,provider_id=NULL,mail_available_at=?
            WHERE profile_id=? AND call_id=? AND state='ready' AND mail_sequence<2
            AND mail_available_at<? AND (
                mail_state='failed' OR (mail_state='submitted' AND
                (SELECT event_type FROM board_mail_events WHERE provider_id=board_jobs.provider_id
                 ORDER BY happened DESC,event_id DESC LIMIT 1) IN ('email.failed','email.bounced'))
            )""", (now, profile_id, call_id, now - 60))
        return cursor.rowcount == 1


def record_mail_event(event_id: str, provider_id: str, event_type: str, happened: str) -> None:
    with _db() as db:
        db.execute("INSERT OR IGNORE INTO board_mail_events VALUES (?,?,?,?)", (event_id, provider_id, event_type, happened))
