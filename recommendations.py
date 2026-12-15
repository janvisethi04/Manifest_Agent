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


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (text or "").casefold()))


def recommend(
    goal: str,
    support_requests: list[str] | None = None,
    limit: int = 3,
    *,
    skill_level: str = "",
    constraints: list[str] | None = None,
    excluded_topics: list[str] | None = None,
) -> list[dict]:
    catalog = _catalog()
    verified = date.fromisoformat(catalog["verified_on"])
    now = datetime.now(timezone.utc).date()
    if not now - timedelta(days=90) <= verified <= now:
        return []

    words = _tokens(goal)
    support_words = _tokens(" ".join(support_requests or []))
    constraint_words = _tokens(" ".join(constraints or []))
    excluded_words = _tokens(" ".join(excluded_topics or []))
    normalized_skill = (skill_level or "").strip().casefold()

    ranked = []
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()

    for resource in catalog["resources"]:
        res_id = resource["id"]
        res_url = resource["url"]
        if res_id in seen_ids or res_url in seen_urls:
            continue
        url = urlsplit(res_url)
        if not (resource["availability"] == "available" and url.scheme == "https" and url.hostname and not url.username):
            continue

        tags = set(resource.get("tags", []))
        if excluded_words and excluded_words.intersection(tags | _tokens(resource.get("title", ""))):
            continue

        goal_matches = words.intersection(tags)
        support_matches = support_words.intersection(tags)
        if not (goal_matches or support_matches):
            continue

        score = len(goal_matches) + 3 * len(support_matches)
        if normalized_skill and resource.get("skill_level", "").casefold() == normalized_skill:
            score += 1
        if constraint_words & {"nontechnical", "nocode", "non"} and resource.get("category") in {
            "nontechnical",
            "communication",
            "personal_development",
            "book_podcast",
        }:
            score += 1

        matched = sorted(goal_matches | support_matches)
        seen_ids.add(res_id)
        seen_urls.add(res_url)
        ranked.append((
            score,
            res_id,
            {
                **resource,
                "verified_on": catalog["verified_on"],
                "matched_interests": matched,
                "why_it_fits": f"Matches your focus on {', '.join(matched[:3])}.",
            },
        ))

    return [resource for _, _, resource in sorted(ranked, key=lambda row: (-row[0], row[1]))[:limit]]


def daily_practice(board_data: dict) -> list[dict]:
    """A small, deterministic checklist derived from fields board_data already has — no new
    persisted state, no separate subsystem. Client-side localStorage handles check/uncheck."""
    editorial = board_data.get("editorial") or {}
    facets = board_data.get("facets") or {}
    items = []

    ritual = (editorial.get("ritual") or "").strip()
    if ritual:
        items.append({"id": "ritual", "title": "Today's ritual", "detail": ritual})

    time_and_energy = (facets.get("time_and_energy") or "").strip()
    if time_and_energy:
        items.append({"id": "time", "title": "Protect your time", "detail": time_and_energy})

    top_recommendation = next(iter(board_data.get("recommendations") or []), None)
    if top_recommendation and top_recommendation.get("title"):
        items.append({
            "id": "recommendation",
            "title": "Try this",
            "detail": top_recommendation["title"],
        })

    return items
