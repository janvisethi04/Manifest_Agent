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


def recommend(goal: str, support_requests: list[str] | None = None, limit: int = 3) -> list[dict]:
    catalog = _catalog()
    verified = date.fromisoformat(catalog["verified_on"])
    now = datetime.now(timezone.utc).date()
    if not now - timedelta(days=90) <= verified <= now:
        return []
    words = set(re.findall(r"[a-z0-9]+", goal.casefold()))
    support_words = set(re.findall(r"[a-z0-9]+", " ".join(support_requests or []).casefold()))
    ranked = []
    for resource in catalog["resources"]:
        url = urlsplit(resource["url"])
        goal_matches = words.intersection(resource["tags"])
        support_matches = support_words.intersection(resource["tags"])
        if (resource["availability"] == "available" and url.scheme == "https" and url.hostname
                and not url.username and (goal_matches or support_matches)):
            ranked.append((len(goal_matches) + 2 * len(support_matches), resource["id"], {
                **resource, "verified_on": catalog["verified_on"],
                "matched_interests": sorted(goal_matches | support_matches),
            }))
    return [resource for _, _, resource in sorted(ranked, key=lambda row: (-row[0], row[1]))[:limit]]
