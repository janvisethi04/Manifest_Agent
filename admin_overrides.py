"""Admin-authored overrides for a user's vision board / board_data, set via the bearer-key
/api/admin/* endpoints in dashboard.py. An override with call_id=NULL applies to whichever
session is currently shown as "the" board (no call_id given); an override with a specific
call_id applies only when that session is selected.
"""

from contextlib import closing, contextmanager
import json
import os
import sqlite3
import time


@contextmanager
def _state():
    with closing(sqlite3.connect(os.environ["MANIFEST_STATE_DB"], timeout=10)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS admin_board_overrides (
            profile_id TEXT NOT NULL, call_id TEXT NOT NULL DEFAULT '',
            png_blob BLOB, board_data_json TEXT, updated INTEGER NOT NULL,
            PRIMARY KEY(profile_id, call_id)
        )""")
        yield db


def _key(call_id: str | None) -> str:
    return call_id or ""


def get_board_override(profile_id: str, call_id: str | None) -> dict | None:
    with _state() as db:
        row = db.execute(
            "SELECT png_blob, board_data_json FROM admin_board_overrides WHERE profile_id=? AND call_id=?",
            (profile_id, _key(call_id)),
        ).fetchone()
    if not row:
        return None
    png_blob, board_data_json = row
    return {
        "png": bytes(png_blob) if png_blob is not None else None,
        "board_data": json.loads(board_data_json) if board_data_json else None,
    }


def set_board_override(profile_id: str, call_id: str | None, *, png: bytes | None = None,
                        board_data: dict | None = None) -> None:
    with _state() as db:
        db.execute(
            """INSERT INTO admin_board_overrides(profile_id, call_id, png_blob, board_data_json, updated)
               VALUES(?,?,?,?,?)
               ON CONFLICT(profile_id, call_id) DO UPDATE SET
                 png_blob=excluded.png_blob, board_data_json=excluded.board_data_json, updated=excluded.updated""",
            (profile_id, _key(call_id), png, json.dumps(board_data) if board_data is not None else None,
             int(time.time())),
        )


def clear_board_override(profile_id: str, call_id: str | None) -> None:
    with _state() as db:
        db.execute("DELETE FROM admin_board_overrides WHERE profile_id=? AND call_id=?",
                   (profile_id, _key(call_id)))
