
def _is_empty_or_nothing(val: str) -> bool:
    t = (val or "").strip().lower().rstrip(".!")
    return not t or t in {"nothing", "none", "n/a", "na", "no", "nil"}


def _context_blob(board_data: dict) -> str:
    editorial = board_data.get("editorial") or {}
    facets = board_data.get("facets") or {}
    return " ".join([
        str(board_data.get("affirmation") or ""),
        str(board_data.get("movie_scene") or ""),
        str(editorial.get("gift") or ""),
        str(editorial.get("ritual") or ""),
        " ".join(str(v) for v in facets.values() if v),
        " ".join(f"{s.get('heading','')} {s.get('content','')}" for s in (board_data.get("dynamic_sections") or [])),
    ]).lower()


# Themed, format-diverse last-resort sets — each distinct from the others, each mixing a
# talk/tool/book rather than always the same three books — used only when the real catalog
# (recommend(), matched against the expanded resource_catalog.json) finds nothing at all for
# this user's actual words.
_THEME_FALLBACKS: list[tuple[tuple[str, ...], list[dict]]] = [
    (("cafe", "coffee", "bakery", "bistro", "restaurant", "food", "cook", "recipe"), [
        {"title": "4 Elements of Good Cooking — Samin Nosrat (TED Talk)", "url": "https://www.ted.com/talks/samin_nosrat_4_elements_of_good_cooking", "why_it_fits": "A fast, practical way to actually cook better this week, not just plan to."},
        {"title": "Setting the Table — Danny Meyer", "url": "https://www.unionsquarehospitality.com/", "why_it_fits": "Hospitality principles for building a warm, memorable neighborhood spot."},
        {"title": "Allrecipes", "url": "https://www.allrecipes.com/", "why_it_fits": "A practical tool to test new recipes toward your 2027 food goal."},
    ]),
    (("paint", "art", "artist", "draw", "sketch", "canvas", "illustrat"), [
        {"title": "Your Elusive Creative Genius — Elizabeth Gilbert (TED Talk)", "url": "https://www.ted.com/talks/elizabeth_gilbert_your_elusive_creative_genius", "why_it_fits": "Reframes 'showing up' for your art as the actual job, not waiting for inspiration."},
        {"title": "Procreate", "url": "https://procreate.com/", "why_it_fits": "A practical tool to start painting today instead of just planning to."},
        {"title": "Steal Like an Artist — Austin Kleon", "url": "https://austinkleon.com/steal/", "why_it_fits": "Short, practical chapters on building a creative daily practice."},
    ]),
    (("music", "song", "instrument", "guitar", "piano", "sing", "concert"), [
        {"title": "The Transformative Power of Classical Music — Benjamin Zander (TED Talk)", "url": "https://www.ted.com/talks/benjamin_zander_the_transformative_power_of_classical_music", "why_it_fits": "A fresh way to hear what you're working toward, not just the mechanics."},
        {"title": "Yousician", "url": "https://yousician.com/", "why_it_fits": "A practical tool for daily 10-minute practice sessions."},
    ]),
    (("fitness", "run", "running", "train", "marathon", "gym", "workout", "health"), [
        {"title": "Strava", "url": "https://www.strava.com/", "why_it_fits": "A practical way to log and keep the daily habit visible."},
        {"title": "Atomic Habits — James Clear", "url": "https://jamesclear.com/atomic-habits", "why_it_fits": "Build the small, repeatable version of this habit first."},
        {"title": "A Breathing Technique to Promote Calm and Resilience — Wim Hof (TED Talk)", "url": "https://www.ted.com/talks/wim_hof_a_breathing_technique_to_promote_calm_and_resilience", "why_it_fits": "A quick practice to pair with your training this week."},
    ]),
    (("travel", "trip", "mountain", "hike", "trek", "adventure", "flight", "road trip"), [
        {"title": "Life Lessons From a Wandering Adventurer — Rick Ridgeway (TED Talk)", "url": "https://www.ted.com/talks/rick_ridgeway_life_lessons_from_a_wandering_adventurer", "why_it_fits": "Perspective on turning a travel dream into an actual plan."},
        {"title": "Rome2Rio", "url": "https://www.rome2rio.com/", "why_it_fits": "A practical tool to map how you'd really get there."},
    ]),
    (("mind", "mindset", "calm", "meditat", "peace", "mindful", "sleep", "rest"), [
        {"title": "Headspace", "url": "https://www.headspace.com/", "why_it_fits": "A practical daily tool to build the calm you're aiming for."},
        {"title": "Sleep is Your Superpower — Matt Walker (TED Talk)", "url": "https://www.ted.com/talks/matt_walker_sleep_is_your_superpower", "why_it_fits": "The science behind why this part of your routine matters."},
        {"title": "On Being with Krista Tippett (podcast)", "url": "https://onbeing.org/series/podcast/", "why_it_fits": "Reflective listening for the quieter parts of your 2027 goal."},
    ]),
    (("family", "friend", "relationship", "romance", "marriage", "love", "community"), [
        {"title": "The Power of Vulnerability — Brené Brown (TED Talk)", "url": "https://www.ted.com/talks/brene_brown_the_power_of_vulnerability", "why_it_fits": "A practical lens on the honest conversations this goal depends on."},
        {"title": "On Being with Krista Tippett (podcast)", "url": "https://onbeing.org/series/podcast/", "why_it_fits": "Episodes on the relationships and connection at the center of this."},
    ]),
    (("wealth", "money", "fund", "saving", "loan", "invest", "finance", "revenue"), [
        {"title": "Personal Finance Basics — NerdWallet", "url": "https://www.nerdwallet.com/article/finance/personal-finance", "why_it_fits": "A concrete first step for the exact number behind your 2027 goal."},
        {"title": "Freakonomics Radio (podcast)", "url": "https://freakonomics.com/archive/", "why_it_fits": "Real-world thinking on money and decisions, in listenable form."},
    ]),
    (("garden", "plant", "balcony", "nature", "outdoor", "farm"), [
        {"title": "Gardening Basics — RHS", "url": "https://www.rhs.org.uk/advice/grow-your-own", "why_it_fits": "A practical starting guide for this weekend, not just someday."},
    ]),
    (("journal", "diary", "write", "writing"), [
        {"title": "Day One", "url": "https://dayoneapp.com/", "why_it_fits": "A practical daily tool to actually keep the journaling habit."},
        {"title": "Steal Like an Artist — Austin Kleon", "url": "https://austinkleon.com/steal/", "why_it_fits": "Short chapters that work well as a daily writing prompt."},
    ]),
]

_GENERIC_FALLBACK = [
    {"title": "Start With Why — Simon Sinek", "url": "https://simonsinek.com/books/start-with-why/", "why_it_fits": "Clarify your core 2027 direction and turn uncertainty into momentum."},
    {"title": "Atomic Habits — James Clear", "url": "https://jamesclear.com/atomic-habits", "why_it_fits": "Build small, repeatable daily rituals that compound toward your vision."},
    {"title": "Designing Your Life — Bill Burnett", "url": "https://designingyour.life/", "why_it_fits": "Practical prototyping steps when you feel unsure where to begin."},
]


def _context_fallback_recs(board_data: dict, limit: int = 4) -> list[dict]:
    """Only reached when recommend() (the real, tag-matched catalog) found nothing for this
    user's actual words — tried first below, using the full context blob rather than just the
    narrower text passed at board-generation time, so an expanded catalog match is still possible
    here. Only drops to a theme-keyword set (never identical across different goals), and only to
    the fully generic trio as a true last resort when nothing about this board matches any known
    theme at all."""
    blob = _context_blob(board_data)
    catalog_hit = recommend(blob, limit=limit)
    if catalog_hit:
        return catalog_hit
    for keywords, recs in _THEME_FALLBACKS:
        if any(k in blob for k in keywords):
            return recs[:limit]
    return _GENERIC_FALLBACK[:limit]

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
    sections (affirmation / ritual / meditation / non_negotiable / todo / resource).

    IMPORTANT: static/dashboard.html's practice list only ever renders `item["title"]` — `detail`
    is not displayed anywhere. So `title` must carry the actual concrete, personalized instruction
    itself (e.g. editorial.ritual's "A 20-minute walk every morning before anyone else wakes up."),
    not a generic category label with the real content hidden in an unused field. `detail` is kept
    as a short kind label for API/debugging use only. When a field is genuinely empty, a clearly
    generic evergreen instruction fills that slot instead of leaving the section missing — these
    fallbacks are deliberately generic, not fabricated personalization."""
    editorial = board_data.get("editorial") or {}
    facets = board_data.get("facets") or {}
    dynamic_sections = board_data.get("dynamic_sections") or []
    items = []

    affirmation = (board_data.get("affirmation") or "").strip()
    items.append({
        "id": "affirmation",
        "kind": "affirmation",
        "title": f'Say aloud: "{affirmation}"' if affirmation else _GENERIC_AFFIRMATION,
        "detail": "affirmation",
    })

    ritual = (editorial.get("ritual") or "").strip()
    items.append({
        "id": "ritual",
        "kind": "ritual",
        "title": ritual or "Pick one steady, repeatable habit this week and do it at the same time each day.",
        "detail": "ritual",
    })

    scene = (board_data.get("movie_scene") or "").strip()
    items.append({
        "id": "meditation",
        "kind": "meditation",
        "title": f"Picture this for 2 minutes: {scene}" if scene else _GENERIC_MEDITATION,
        "detail": "meditation",
    })

    non_negotiable = (facets.get("time_and_energy") or facets.get("thinking_habits") or "").strip()
    items.append({
        "id": "non_negotiable",
        "kind": "non_negotiable",
        "title": f"Protect this every day: {non_negotiable}" if non_negotiable else _GENERIC_NON_NEGOTIABLE,
        "detail": "non_negotiable",
    })

    next_step = (facets.get("unknowns_and_edges") or "").strip()
    if not next_step and dynamic_sections:
        next_step = (dynamic_sections[0].get("content") or "").strip()
    items.append({
        "id": "todo",
        "kind": "todo",
        "title": f"Do this next: {next_step}" if next_step else _GENERIC_TODO,
        "detail": "todo",
    })

    gift = (editorial.get("gift") or "").strip()
    if gift:
        items.append({"id": "gift", "kind": "gift", "title": f"Remember: {gift}", "detail": "gift"})

    top_recommendation = next(iter(board_data.get("recommendations") or []), None)
    if top_recommendation and top_recommendation.get("title"):
        items.append({
            "id": "recommendation",
            "kind": "resource",
            "title": f"Try this today: {top_recommendation['title']}",
            "detail": "resource",
        })

    return [it for it in items if not _is_empty_or_nothing(it.get("title", "")) and "remember: nothing" not in it.get("title", "").lower()][:3]
