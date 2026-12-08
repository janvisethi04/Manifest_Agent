"""Rank a reviewed catalog without fetching URLs or generating offers."""

from datetime import date, timedelta, timezone, datetime
from functools import lru_cache
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


@lru_cache(maxsize=1)
def _catalog() -> dict:
    return json.loads(Path(__file__).with_name("resource_catalog.json").read_text(encoding="utf-8"))


def recommend(goal: str, limit: int = 3) -> list[dict]:
    catalog = _catalog()
    verified = date.fromisoformat(catalog["verified_on"])
    now = datetime.now(timezone.utc).date()
    if not now - timedelta(days=90) <= verified <= now:
        return []
    words = set(re.findall(r"[a-z0-9]+", goal.casefold()))
    ranked = []
    for resource in catalog["resources"]:
        url = urlsplit(resource["url"])
        matches = sorted(words.intersection(resource["tags"]))
        if resource["availability"] == "available" and url.scheme == "https" and url.hostname and not url.username and matches:
            ranked.append((len(matches), resource["id"], {
                **resource, "verified_on": catalog["verified_on"], "matched_interests": matches,
            }))
    return [resource for _, _, resource in sorted(ranked, key=lambda row: (-row[0], row[1]))[:limit]]
