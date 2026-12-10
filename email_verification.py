"""Browser-bound email ownership challenges with durable rate limits."""

from contextlib import closing, contextmanager
import hashlib
import hmac
import os
from pathlib import Path
import secrets
import sqlite3
import time
from urllib.parse import urlsplit

import requests


def smtp_configured() -> bool:
    return all(os.environ.get(key) for key in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "MANIFEST_STATE_DB"))


def send_smtp_email(to_email: str, subject: str, html_body: str, text_body: str = "") -> str:
    """Send an email via SMTP (STARTTLS or SSL) and return a message-id."""
    import smtplib
    from email.message import EmailMessage

    host = os.environ["SMTP_HOST"].strip()
    port = int(os.environ.get("SMTP_PORT", "587"))
    user = os.environ["SMTP_USER"].strip()
    password = os.environ["SMTP_PASSWORD"]
    sender = (os.environ.get("SMTP_FROM") or os.environ.get("MANIFEST_EMAIL_FROM") or user).strip()
    display_from = sender if "<" in sender else f"The Converse AI <{sender}>"

    msg = EmailMessage()
    msg["From"] = display_from
    msg["To"] = to_email
    msg["Reply-To"] = (os.environ.get("SMTP_REPLY_TO") or sender).strip()
    msg["Subject"] = subject
    msg.set_content(text_body or html_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=15) as server:
            server.login(user, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=15) as server:
            server.starttls()
            server.login(user, password)
            server.send_message(msg)
    return msg["Message-ID"] or f"smtp-{secrets.token_hex(8)}"


def configured() -> bool:
    try:
        origin = urlsplit(os.environ.get("MANIFEST_PUBLIC_ORIGIN", ""))
    except ValueError:
        return False
    resend_ok = all(os.environ.get(key) for key in ("RESEND_API_KEY", "MANIFEST_EMAIL_FROM", "MANIFEST_STATE_DB"))
    return bool(
        origin.scheme == "https" and origin.hostname and not origin.username and
        origin.path in ("", "/") and not origin.query and not origin.fragment and
        (resend_ok or smtp_configured())
    )


@contextmanager
def _state():
    path = Path(os.environ["MANIFEST_STATE_DB"])
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS email_challenges (
            id INTEGER PRIMARY KEY, profile_id TEXT NOT NULL, email TEXT NOT NULL, remote TEXT NOT NULL,
            digest TEXT NOT NULL UNIQUE, created INTEGER NOT NULL, expires INTEGER NOT NULL, used INTEGER
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS email_challenges_email ON email_challenges(email, created)")
        db.execute("CREATE INDEX IF NOT EXISTS email_challenges_remote ON email_challenges(remote, created)")
        db.execute("CREATE INDEX IF NOT EXISTS email_challenges_profile ON email_challenges(profile_id, used)")
        yield db


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def issue_challenge(profile_id: str, email: str, remote: str) -> bool:
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with _state() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM email_challenges WHERE used IS NULL AND created < ?", (now - 86400,))
        recent = db.execute(
            "SELECT COUNT(*) FROM email_challenges WHERE email = ? AND created > ?", (email, now - 3600)
        ).fetchone()[0]
        remote_recent = db.execute(
            "SELECT COUNT(*) FROM email_challenges WHERE remote = ? AND created > ?", (_digest(remote), now - 3600)
        ).fetchone()[0]
        if recent >= 4 or remote_recent >= 15:
            return False
        db.execute(
            "INSERT INTO email_challenges(profile_id,email,remote,digest,created,expires) VALUES(?,?,?,?,?,?)",
            (profile_id, email, _digest(remote), _digest(token), now, now + 900),
        )
    link = os.environ["MANIFEST_PUBLIC_ORIGIN"].rstrip("/") + "/#verify=" + token
    send_email(email, "Verify your Manifest 2027 email",
               "Open this link in the browser where you started your reflection. It expires in 15 minutes.\n\n" + link,
               "verify-" + _digest(token))
    return True


def send_email(email: str, subject: str, message: str, idempotency_key: str, html_body: str = "") -> str:
    if smtp_configured():
        return send_smtp_email(email, subject, html_body, message)
    response = requests.post(
        "https://api.resend.com/emails",
        headers={"Authorization": "Bearer " + os.environ["RESEND_API_KEY"], "Idempotency-Key": idempotency_key},
        json={"from": os.environ["MANIFEST_EMAIL_FROM"], "to": [email], "subject": subject, "text": message},
        timeout=(4, 12), allow_redirects=False,
    )
    if response.status_code not in (200, 201):
        raise requests.HTTPError("Email provider refused the request")
    provider_id = response.json().get("id")
    if not isinstance(provider_id, str) or not provider_id:
        raise requests.HTTPError("Email provider returned no message ID")
    return provider_id


def accept_challenge(profile_id: str, email: str, token: str) -> bool:
    now = int(time.time())
    with _state() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT id,digest FROM email_challenges WHERE profile_id=? AND email=? AND digest=? AND expires>=? AND used IS NULL",
            (profile_id, email, _digest(token), now),
        ).fetchone()
        if not row or not hmac.compare_digest(row[1], _digest(token)):
            return False
        db.execute("UPDATE email_challenges SET used=? WHERE id=?", (now, row[0]))
        db.execute("DELETE FROM email_challenges WHERE profile_id=? AND id<>? AND used IS NULL", (profile_id, row[0]))
        return True


def verified(profile_id: str, email: str) -> bool:
    if not configured():
        return False
    with _state() as db:
        return db.execute(
            "SELECT 1 FROM email_challenges WHERE profile_id=? AND email=? AND used IS NOT NULL LIMIT 1",
            (profile_id, email),
        ).fetchone() is not None
