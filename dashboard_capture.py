"""Server-side delivery to the Manifest dashboard."""
import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID

logger = logging.getLogger(__name__)


def config():
    return os.getenv("MANIFEST_DASHBOARD_URL", "").rstrip("/"), os.getenv("MANIFEST_DASHBOARD_KEY", "")


def capture_enabled():
    return all(config())


def valid_email(email):
    return bool(email and len(email) <= 254 and re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email))


def session_id(value):
    try:
        return str(UUID(str(value)))
    except ValueError:
        return None


def sign_session(session):
    key = config()[1]
    return hmac.new(key.encode(), ("manifest-session:" + session).encode(), hashlib.sha256).hexdigest()


def authorized_session(session, token):
    session = session_id(session)
    return session if capture_enabled() and session and token and hmac.compare_digest(
        sign_session(session).encode(), token.encode()
    ) else None


def _send(agent, payload):
    base, key = config()
    request = Request(base + "/api/ingest", data=json.dumps(payload).encode(), method="POST", headers={
        "Authorization": "Bearer " + key,
        "X-Manifest-Agent": agent,
        "Content-Type": "application/json",
    })
    try:
        with urlopen(request, timeout=2.5) as response:
            return response.status
    except HTTPError as error:
        return error.code
    except OSError:
        return 503


async def capture(agent, session, kind, **fields):
    if not capture_enabled() or not session_id(session):
        return False
    # The dashboard's ingest schema treats optional fields as "may be absent", not "may be null" —
    # an explicit JSON null (e.g. coachUrl=None when no coach link could be minted) fails validation
    # and drops the whole event. Omit None-valued fields entirely instead of sending them as null.
    payload = {"sessionId": session, "type": kind, **{k: v for k, v in fields.items() if v is not None}}
    for attempt in range(2):
        status = await asyncio.to_thread(_send, agent, payload)
        if status == 200:
            return True
        if status < 500 and status != 429:
            break
        if attempt == 0:
            await asyncio.sleep(0.15)
    logger.warning("Dashboard delivery failed agent=%s event=%s status=%d", agent, kind, status)
    return False
