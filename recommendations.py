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


_GENERIC_MEDITATION = (
    "Sit for 2 minutes, breathe slowly, and picture the scene from your vision board as "
    "if it's already true today."
)
_GENERIC_NON_NEGOTIABLE = "Show up for one small, honest action toward your 2027 self today — no zero days."
_GENERIC_TODO = "Write down the very next physical step toward your goal, however small."
_GENERIC_AFFIRMATION = "I am becoming the person my 2027 self needs me to be, one honest day at a time."


def daily_practice(board_data: dict) -> list[dict]:
    """A richer, still-deterministic practice set derived only from fields board_data already has
    (affirmation, editorial, facets, dynamic_sections, recommendations) — no new LLM call, no new
    persisted state. Each item is tagged with a `kind` so the UI can group them into themed
    sections (affirmation / ritual / meditation / non_negotiable / todo / resource). When a field
    is genuinely empty, a clearly-generic evergreen prompt fills that slot instead of leaving the
    section missing — these fallbacks are deliberately generic, not fabricated personalization."""
    editorial = board_data.get("editorial") or {}
    facets = board_data.get("facets") or {}
    dynamic_sections = board_data.get("dynamic_sections") or []
    items = []

    affirmation = (board_data.get("affirmation") or "").strip()
    items.append({
        "id": "affirmation",
        "kind": "affirmation",
        "title": "Today's affirmation",
        "detail": affirmation or _GENERIC_AFFIRMATION,
    })

    ritual = (editorial.get("ritual") or "").strip()
    items.append({
        "id": "ritual",
        "kind": "ritual",
        "title": "Daily ritual",
        "detail": ritual or "Pick one steady, repeatable habit this week and do it at the same time each day.",
    })

    items.append({
        "id": "meditation",
        "kind": "meditation",
        "title": "2-minute visualization",
        "detail": (board_data.get("movie_scene") or "").strip() or _GENERIC_MEDITATION,
    })

    non_negotiable = (facets.get("time_and_energy") or facets.get("thinking_habits") or "").strip()
    items.append({
        "id": "non_negotiable",
        "kind": "non_negotiable",
        "title": "Non-negotiable",
        "detail": non_negotiable or _GENERIC_NON_NEGOTIABLE,
    })

    next_step = (facets.get("unknowns_and_edges") or "").strip()
    if not next_step and dynamic_sections:
        next_step = (dynamic_sections[0].get("content") or "").strip()
    items.append({
        "id": "todo",
        "kind": "todo",
        "title": "Next step",
        "detail": next_step or _GENERIC_TODO,
    })

    gift = (editorial.get("gift") or "").strip()
    if gift:
        items.append({"id": "gift", "kind": "gift", "title": "Remember this gift", "detail": gift})

    top_recommendation = next(iter(board_data.get("recommendations") or []), None)
    if top_recommendation and top_recommendation.get("title"):
        items.append({
            "id": "recommendation",
            "kind": "resource",
            "title": "Try this resource",
            "detail": top_recommendation["title"],
        })

    return items
