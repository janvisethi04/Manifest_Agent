"""Turn Hero's questionnaire and call into an editable Miro vision board."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from html import escape
from io import BytesIO
import json
import logging
import math
import os
import re
from time import monotonic
from typing import Any, Dict, List, Optional
from urllib.parse import quote
from board_evidence import editorial_evidence

import requests
from google import genai
from google.genai import types
from PIL import Image

import board_poster
from board_artwork import board_palette, design_preferences, generate_illustrations
from board_consent import board_privacy, chosen_character_name, use_written_support_names
from board_images import generate_asset, validate_asset
from questionnaire import SUPPORT_ANSWER_KEYS, usable_questionnaire

logger = logging.getLogger("hero-miro")

MIRO_API_BASE = "https://api.miro.com/v2"

DEFAULT_IMAGE_MODEL = "gemini-3.1-flash-image"
BOARD_TEXT_MODELS = ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite")
board_model_retry_after: dict[str, float] = {}
DEFAULT_AFFIRMATION = "I can take one meaningful step today."
KRAFT_BACKGROUND = "#EBD9C1"
KRAFT_PANEL = "#F5E6D3"
GROUNDING_CARD_LIMIT = 260
MISSING_GROUNDING = "No specific grounding story shared yet."
_UNUSABLE_BOARD_DETAIL = re.compile(
    r"(?:(?:no[, ]+)?not yet|nothing yet|n/?a|none(?: shared| provided)?|unknown|tbd|pending|unsure|"
    r"(?:i )?(?:do not|don['’]t) (?:know(?: yet)?|want to (?:answer|say|share)(?:\b.*)?)|"
    r"i(?:['’]m| am) not sure(?: yet)?|"
    r"(?:i(?:['’]d| would) )?(?:rather not|prefer not to) (?:answer|say|share)(?:\b.*)?|"
    r"(?:let['’]s |please )?skip(?:\b.*)?|nothing (?:shared|provided)(?: yet)?|"
    r"not (?:shared|provided|discussed|decided|set)(?: yet)?|"
    r"no (?:[\w]+[ -])*?(?:information|details?|blockers?|story|plans?|dates?|steps?|timing|answers?|habits?)"
    r"(?: (?:shared|provided|given|set|discussed|decided))?(?: yet)?|"
    r"to be decided when i['’]m ready|to explore as i take my next step|"
    r"clarity and purpose in 2027|trusted people and collaborators|living 2027 with calm clarity)",
    re.I,
)
_OPEN_DETAIL_COMMENT = re.compile(
    r"\b(?:we|i|the user) (?:haven['’]t|hasn['’]t|have not|has not) "
    r"(?:talked about|discussed|decided|chosen|picked|set|shared)\b[^.!?]*\byet[ .!?…]*$",
    re.I,
)
_SKIP_REQUEST = re.compile(
    r"\b(?:skip|leave out|don['’]t want to (?:choose|discuss|share|pick|set|talk about|commit to)|"
    r"not ready to (?:choose|discuss|share|pick|set|talk about|commit to)|"
    r"rather not (?:choose|discuss|share|pick|set|talk about|commit to))\s+([^.!?\n]+)",
    re.I,
)
_SKIPPABLE_FACETS = {
    "time_and_energy": r"\b(?:dates?|timing|schedule|energy|when)\b",
    "unknowns_and_edges": r"\b(?:next step|first step|next action|plan of action)\b",
    "thinking_habits": r"\b(?:mindset|thinking habits)\b",
    "people_and_authority": r"\b(?:support people|people (?:involved|joining))\b",
    "friction_and_reality": r"\b(?:blockers?|obstacles?|friction)\b",
}
GROUNDING_ACTION = re.compile(
    r"\b(?:helped|stayed|sat|taught|led|organized|finished|built|showed|made|"
    r"hosted|ran|started|worked|supported|spoke|shared|created|completed|lost|"
    r"played|performed|practiced|asked|answered|explained|decided)\b", re.IGNORECASE,
)
MIRO_IMAGE_LIMIT = 6_000_000
PRIVATE_SHARING_POLICY = {
    "access": "private",
    "organizationAccess": "private",
    "teamAccess": "private",
    "inviteToAccountAndBoardLinkAccess": "no_access",
}
REFLECTION_FIELDS = ("past_pride", "past_people", "future_pride", "emotion_words", "insights", "requests", "skipped")


@dataclass(frozen=True)
class BoardPublication:
    url: str
    images_added: tuple[str, ...]
    image_errors: tuple[str, ...] = ()
    illustrated_images: tuple[str, ...] = ()


class MiroRequestError(requests.HTTPError):
    """A publishing error with a safe operation name and provider status."""


def _provider_retry_seconds(exc: Exception) -> float:
    details = getattr(exc, "details", None)
    error = details.get("error") if isinstance(details, dict) else None
    if isinstance(error, dict):
        for item in error.get("details") or ():
            if isinstance(item, dict) and item.get("@type") == "type.googleapis.com/google.rpc.RetryInfo":
                delay = re.fullmatch(r"(\d+(?:\.\d+)?)s", str(item.get("retryDelay")))
                if delay:
                    return max(1.0, min(86400.0, float(delay[1])))
    return 60.0


def _normalize_text(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _short_text(value: Any, fallback: str, limit: int) -> str:
    """For short identifiers only (names, titles) — never for narrative card content, which must
    never be ellipsis-truncated. Longer cards get a bigger Miro object instead of cut text."""
    text = _normalize_text(value)
    if len(text) > limit:
        text = text[:limit - 1].rsplit(" ", 1)[0] + "…"
    return text or fallback


def _full_text(value: Any, fallback: str = "") -> str:
    """Narrative/card content: normalize whitespace only, never truncate or add an ellipsis."""
    return _normalize_text(value) or fallback


def _usable_board_detail(value: Any) -> str:
    detail = _normalize_text(value)
    if (not any(char.isalnum() for char in detail)
            or _UNUSABLE_BOARD_DETAIL.fullmatch(detail.strip(" .!?…"))
            or _OPEN_DETAIL_COMMENT.search(detail)):
        return ""
    return detail


def _skipped_board_facets(user_turns: list[str]) -> set[str]:
    declined = [match[1] for line in user_turns for match in _SKIP_REQUEST.finditer(line)]
    return {key for key, scope in _SKIPPABLE_FACETS.items()
            if any(re.search(scope, topic, re.I) for topic in declined)}


def _stated_timing(user_turns: list[str]) -> str:
    """Retain a future schedule explicitly stated by the user."""
    for turn in reversed(user_turns):
        for sentence in re.split(r"(?<=[.!?])\s+", turn):
            if re.search(r"\b(?:i|we) (?:want|plan|hope|aim|will|can|are going)\b|\bwe['’](?:ll|re)\b", sentence, re.I) and re.search(
                r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
                r"january|february|march|april|may(?=\s+\d)|june|july|august|september|october|november|december|"
                r"next (?:week|month|weekend|summer)|every (?:week|month|weekend))\b",
                sentence, re.I,
            ):
                return _usable_board_detail(sentence)
    return ""


def _stated_scene(user_turns: list[str]) -> str:
    """Keep a clearly described scene if board synthesis is unavailable."""
    scene_intro = re.compile(
        r"\b(?:at (?:our|the|my) first stop|(?:our|the|my) first stop (?:would|will|to) be|"
        r"i (?:can |could )?(?:picture|imagine)\b|i can see|"
        r"i (?:want us to|would love to) (?:listen to|hear))\b", re.I,
    )
    for turn in reversed(user_turns):
        for sentence in re.split(r"(?<=[.!?])\s+", turn):
            if scene_intro.search(sentence) and not _SKIP_REQUEST.search(sentence):
                return _usable_board_detail(sentence)
    return ""


def _stated_next_step(transcript: List[Dict[str, str]]) -> str:
    """Recover an explicitly named action from a user turn for the no-model fallback."""
    wording = re.compile(
        r"\b(?:(?:my |the )?(?:only )?(?:first|next|small) step (?:is|will be|would be)"
        r"|i (?:could|can|will) (?:start|begin) by|the first thing i(?:['’]ll| will) do is)\s+([^.!?\n]+)",
        re.IGNORECASE,
    )
    question = re.compile(r"\b(?:first|next|small) (?:step|action)\b[^.!?]*\?", re.I)
    for index in range(len(transcript) - 1, -1, -1):
        turn = transcript[index]
        if turn.get("role") == "user":
            text = turn.get("text") or ""
            steps = list(wording.finditer(text))
            if steps:
                return _full_text(steps[-1].group(1))
            if (index and transcript[index - 1].get("role") == "hero"
                    and question.search(transcript[index - 1].get("text") or "")
                    and not _SKIP_REQUEST.search(text) and "?" not in text
                    and not re.search(r"\b(?:wrap up|end the call|see (?:the|my) (?:vision )?board)\b", text, re.I)):
                value = _usable_board_detail(text)
                if value:
                    return value
    return ""


def _stated_grounding(user_turns: list[str]) -> str:
    """Keep a past event and the concrete actions the user shared about it."""
    past_moment = re.compile(
        r"\b(?:in 2026|last (?:year|winter|spring|summer|fall|autumn|month|week|"
        r"january|february|march|april|may|june|july|august|september|october|november|december)"
        r"|at the (?:workshop|meeting|event|class)|\bago)\b", re.IGNORECASE,
    )
    turns = [re.split(r"(?<=[.!?])\s+", text.strip()) for text in user_turns]
    for turn_index in range(len(turns) - 1, -1, -1):
        sentences = turns[turn_index]
        for index, sentence in enumerate(sentences):
            if not past_moment.search(sentence):
                continue
            evidence = []
            continuation = sentences[index + 1:index + 4]
            if turn_index + 1 < len(turns):
                next_turn = turns[turn_index + 1]
                if not GROUNDING_ACTION.search(sentence) or re.match(r"^(?:then|afterward[s]?|after that|so)\b", next_turn[0], re.I):
                    continuation += next_turn[:2]
            for detail in continuation:
                if past_moment.search(detail):
                    break
                if GROUNDING_ACTION.search(detail):
                    evidence.append(detail)
            if GROUNDING_ACTION.search(sentence) or evidence:
                return _full_text(" ".join([sentence, *evidence]))
    return ""


def _user_stated_detail(text: str, pattern: str) -> str:
    matches = re.findall(pattern, text, re.IGNORECASE)
    return _full_text(matches[-1]) if matches else ""


def _personal_affirmation(questionnaire: Dict[str, Any], stated_step: str) -> str:
    anchor = questionnaire.get("future_self") or stated_step or questionnaire.get("next_prototype")
    anchor = _full_text(anchor)
    if not anchor:
        anchor = _full_text(questionnaire.get("roar_2027") or questionnaire.get("q_2027_goal"))
    if not anchor:
        return DEFAULT_AFFIRMATION
    anchor = re.split(r"[.!?]", anchor, maxsplit=1)[0]
    if re.match(r"^I\b", anchor, re.I):
        return _full_text(anchor, DEFAULT_AFFIRMATION)
    return _full_text(f"My focus: {anchor[0].lower()}{anchor[1:]}", DEFAULT_AFFIRMATION)


def _art_context(board_data: Dict[str, Any]) -> str:
    facets = board_data.get("facets") or {}
    preferences = board_data.get("design_preferences") or {}
    return " ".join(
        value for value in (
            preferences.get("outfit"), board_data.get("movie_scene"),
            facets.get("meaning_and_horizon"), board_data.get("character_name"),
        ) if isinstance(value, str) and value.strip()
    )


def extract_manifestation_board(
    api_key: str,
    profile: Dict[str, Any],
    transcript: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """Synthesize questionnaire and transcript into a privacy-safe board, with dynamic,
    conversation-specific sections as the primary output and the fixed six facets only as a
    backward-compatible fallback when the model can't produce usable dynamic_sections."""
    user_name = profile.get("user_name") or "Friend"
    questionnaire = usable_questionnaire(profile.get("questionnaire"))

    if transcript is None:
        sessions = profile.get("sessions") or []
        transcript = sessions[-1].get("transcript", []) if sessions else []

    # The board is evidence about the user, so the agent's suggestions and interpretations
    # are not source material for personal facts.
    indexed_user_turns = [
        (index, turn["text"]) for index, turn in enumerate(transcript)
        if turn.get("role") == "user" and turn.get("text")
    ]
    user_turns = [text for _, text in indexed_user_turns]
    privacy = board_privacy(questionnaire, user_turns)
    if privacy.unresolved_exclusion:
        return {"generation_mode": "privacy_hold", "user_name": "Your", "facets": {}}
    user_name = privacy.clean_text(user_name)
    questionnaire = privacy.clean(questionnaire)
    future_vision = questionnaire.get("roar_2027") or questionnaire.get("q_2027_goal", "")
    if privacy.omit_support:
        for key in SUPPORT_ANSWER_KEYS:
            questionnaire.pop(key, None)
    support_answers = " · ".join(dict.fromkeys(
        questionnaire[key] for key in SUPPORT_ANSWER_KEYS if questionnaire.get(key)
    ))
    user_turns = privacy.clean(user_turns)
    user_turns = use_written_support_names(support_answers, user_turns)
    goal_correction = next((
        match[1].strip() for turn in reversed(user_turns)
        if (match := re.search(
            r"\b(?:what I really want is|actually,? I (?:want|would rather)(?: to)?|my (?:new|real) goal is)\s+([^.!?\n]+)",
            turn, re.I,
        ))
    ), "")
    if goal_correction:
        future_vision = goal_correction
    skipped_facets = _skipped_board_facets(user_turns)
    convo_text = "\n".join(user_turns)
    character_name = privacy.clean_text(chosen_character_name(transcript))
    preference_lines = [
        questionnaire.get(key) for key in ("roar_2027", "q_2027_goal", "future_self", "next_prototype")
    ]
    design = design_preferences("\n".join([*(value for value in preference_lines if isinstance(value, str)), convo_text]))
    explicit_affirmation = _user_stated_detail(
        convo_text, r"(?:my (?:affirmation|board quote) (?:is|should be)|(?:put|add) this quote)[:\s]+[“\"]?([^.!?\n”\"]+)",
    )
    stated_step = privacy.clean_text(_stated_next_step(transcript))
    support_requests = [
        line[:300] for line in user_turns
        if re.search(r"\b(?:can you help|how (?:can|do|should) I|I (?:need|want|would like) help|mujhe help)\b", line, re.I)
    ][-3:]
    stated_grounding = _stated_grounding(user_turns)
    stated_scene = _stated_scene(user_turns)
    past_pride = [questionnaire[key] for key in (
        "q_2026_highlight", "pride_2026"
    ) if questionnaire.get(key)]
    questionnaire_grounding = next(
        (_full_text(answer) for answer in past_pride if GROUNDING_ACTION.search(answer)),
        MISSING_GROUNDING,
    )

    fallback = {
        "user_name": user_name,
        "character_name": character_name or f"2027 {user_name}",
        "dynamic_sections": [],
        "editorial": {
            "identity_confirmed": bool(character_name),
            "ritual": _usable_board_detail(questionnaire.get("ritual_2026")),
            "gift": _usable_board_detail(questionnaire.get("gift_2026")),
            "direct_quote": explicit_affirmation,
            "support_requests": support_requests,
            # No model call happens on this fallback path, so these stay deterministic/empty rather
            # than inventing anything — board_poster.py falls back to its own generic evergreen
            # copy when iam_lines/letting_go/mantra are empty, same "empty is success" pattern used
            # everywhere else in this fallback dict.
            "iam_lines": [],
            "letting_go": [],
            "mantra": "",
        },
        "generation_mode": "fallback",
        "affirmation": explicit_affirmation or _personal_affirmation(questionnaire, stated_step),
        "design_preferences": design,
        "movie_scene": goal_correction or stated_scene or _usable_board_detail(future_vision),
        "grounding_story": stated_grounding or questionnaire_grounding,
        "reflection": {
            **dict.fromkeys(REFLECTION_FIELDS, ""),
            "past_pride": next(iter(past_pride), ""),
            "future_pride": _user_stated_detail(
                convo_text, r"what I want to be proud of[^:\n]{0,45}:\s*([^.!?\n]+)",
            ) or future_vision or "",
            "emotion_words": _user_stated_detail(convo_text, r"\bI felt\s+([^.!?\n]+)"),
            "requests": _user_stated_detail(convo_text, r"\b((?:let's skip|please don't)\s+[^.!?\n]+)"),
            "skipped": _user_stated_detail(convo_text, r"\blet's skip\s+([^.!?\n]+)"),
        },
        "facets": {
            "meaning_and_horizon": future_vision,
            "people_and_authority": support_answers,
            "time_and_energy": _stated_timing(user_turns) or questionnaire.get("time_energy"),
            "thinking_habits": questionnaire.get("future_self")
            or questionnaire.get("thinking_style"),
            "unknowns_and_edges": stated_step
            or questionnaire.get("next_prototype"),
            "friction_and_reality": questionnaire.get("friction_blocker"),
        },
    }
    fallback["facets"] = {
        key: "" if key in skipped_facets else _usable_board_detail(value)
        for key, value in fallback["facets"].items()
    }
    fallback["evidence"] = editorial_evidence(
        questionnaire,
        [(index, text) for (index, _), text in zip(indexed_user_turns, user_turns)],
        {
            "vision": fallback["movie_scene"],
            "2027_goal": fallback["facets"]["meaning_and_horizon"],
            "future_identity": character_name,
            "grounding": fallback["grounding_story"],
            "user_quote": explicit_affirmation,
            "agreed_first_step": stated_step,
        },
    )
    fallback["evidence"]["copy"] = {
        "title": {"text": character_name or f"{user_name}’s 2027 Vision Board",
                  "kind": "confirmed_identity" if "future_identity" in fallback["evidence"]["sections"]
                  else "display_title"},
        "affirmation": {"text": fallback["affirmation"], "kind": "user_quote" if explicit_affirmation else "generated_affirmation"},
    }
    if "vision" in fallback["evidence"]["sections"]:
        sources = fallback["evidence"]["sections"]["vision"]["sources"]
        fallback["evidence"]["image_concepts"] = [
            {"kind": "scene", "sources": sources}, {"kind": "nonidentifying_future_self", "sources": sources},
        ]

    # If a requested exclusion cannot be resolved, avoid forwarding uncertain
    # personal context to the model and use the conservative board.
    if not api_key or privacy.omit_support:
        return fallback

    prompt = (
        "LANGUAGE RULE (applies to every field below without exception — affirmation, movie_scene, "
        "grounding_story, every dynamic_sections heading and content, every editorial field, and "
        "every reflection/facets value): write ALL output in natural, fluent English only. Never "
        "output Hindi, Hinglish, or any other language or script, even if the user spoke or typed in "
        "Hindi or Hinglish during the call or questionnaire — translate the meaning into natural "
        "English rather than quoting or transliterating their non-English words.\n\n"
        "You are the Manifest 2027 Board Printer. Synthesize the user's pre-call questionnaire and "
        "voice call transcript into a warm, deeply personal Manifestation Board using the "
        "user's own words wherever possible. This is a poster, not a report — every piece of copy must "
        "read as crisp, poster-ready editorial text: short, concrete, and specific, never a paraphrase "
        "or a vague summary.\n\n"
        "Generate dynamic_sections: an array of 0 to 7 objects, each with a 'heading' and 'content'. "
        "'heading' must be a short, punchy, poster-ready title of 3-6 words (e.g. 'A Studio That Runs "
        "Without Me', 'Phone-Free Sundays', 'Kyoto, Alone, In Autumn') — never a generic facet label "
        "like 'Meaning & Horizon', 'Thinking Habits', 'Time & Energy', 'People & Authority', or "
        "'Friction & Reality', and never a full sentence. 'content' must be one crisp, concrete line of "
        "at most 15-20 words that includes a specific number, date, place, or name the user actually "
        "gave whenever one exists in the source material (e.g. '21.1 km under 2:15. Strength training "
        "three times a week, 7 hours of sleep.') — never a vague restatement like 'they want to get "
        "fit.' Only include a section if the questionnaire or conversation genuinely supports a "
        "concrete, distinct theme; do not pad to reach a minimum — output fewer sections, or an empty "
        "array, if that is all the material supports. "
        "Every rule in this prompt (no fabrication, privacy exclusions, rejected-preference exclusion, "
        "stale-friction exclusion, latest-correction-wins, tentative-language, third-party isolation) "
        "applies to dynamic_sections exactly as it applies to every other field, including the heading "
        "text itself — never title or word a heading in a way that implies or restates a connection or "
        "fact the user explicitly rejected. Two sections must never cover the same underlying fact, and "
        "no section may restate the affirmation, movie_scene, or grounding_story — merge or drop the "
        "weaker one instead. Leave facets entirely empty when dynamic_sections is non-empty — never "
        "duplicate the same content into both; only fall back to filling facets if dynamic_sections "
        "cannot be produced with any confidence.\n\n"
        "Also generate, inside the 'editorial' object:\n"
        "- iam_lines (array of 3-6 short first-person declarative sentences, each 6-14 words, in the "
        "style 'I build a business that serves my life.' / 'My body is strong and I keep my promises to "
        "it.') — each line must be grounded in a DISTINCT fact, goal, or value the user actually "
        "expressed (one about their work/goal, one about a relationship or body or money fact if "
        "present, etc.); never near-duplicate lines, never invent a value they never expressed. If "
        "fewer than 3 distinct grounded facts exist, output fewer lines rather than padding.\n"
        "- letting_go (array of 0-4 short phrases, 1-3 words each, e.g. 'Overthinking', 'Doomscrolling') "
        "— ONLY things the user explicitly named as a habit, pattern, or mindset they want to stop, "
        "reduce, or move past (their own friction/blocker language counts). Leave this an empty array "
        "if the user never named anything like this — do not invent generic self-improvement cliches.\n"
        "- mantra (string, 3-6 words) — a punchy, memorable condensation of the user's own affirmation "
        "or ritual in their own tone (e.g. 'Fewer things, done fully.'), never a generic phrase "
        "unconnected to what they actually said. Leave empty if the affirmation/ritual don't support a "
        "clean short phrase.\n\n"
        "Write a concrete future scene. In grounding_story, retain what they actually did and what happened next, "
        "even when the actions came in separate answers. Use one or two complete sentences within 250 characters. "
        "Leave out inferred reactions and filler. "
        "Use an agreed quote or a short first-person affirmation grounded in their goal. "
        "Treat the questionnaire and the user's own spoken or typed words as source material. Keep the facets concise for "
        "goal cards. Omit contact details, surnames and exact addresses. Honor requests to keep "
        "details off the board. Use the user's goals "
        "without inventing milestones. In unknowns_and_edges, use the user's actual next action "
        "and keep its timeframe when they shared one. Use future_self to describe what the user "
        "wants to do with less hesitation. "
        "Use only user-supported evidence. Leave reflection fields and unsupported facets empty when unknown. "
        "For a blank, 'not yet', a refusal, or a skipped topic, use an empty value. These are conversation "
        "signals, never a blocker, habit, next step, or other card content. If a user answers an alternate question, "
        "put that actual detail in its best-fitting field, without completing the skipped topic. "
        "For instance, a sunset picnic at the first stop can belong in movie_scene without implying a trip date. "
        "Capture a distinct 2026 pride in past_pride and the 2027 pride in future_pride. "
        "For past_people, record only people the user explicitly places in the grounding event. "
        "Support people mentioned elsewhere and future participants belong in people_and_authority, "
        "unless the user also says they were there in the past. Copy only feelings the user explicitly named. "
        "For insights, use only realizations the user described as their own, and leave it empty if none. "
        "Distinguish real past actions from imagined scenes. For time_and_energy, use actual timing, "
        "availability, or energy they described. For friction_and_reality, use a limit or doubt the user "
        "still holds by the end of the conversation — if they named a friction early on but resolved it "
        "themselves later (e.g. built a clear vision after saying they had none), that is no longer "
        "current friction; leave the field empty rather than using the now-resolved statement. "
        "If you proposed a connection between two facts and the user said no, drop that connection "
        "entirely — do not reuse the same underlying fact reframed elsewhere unless they raise it again. "
        "Ignore unreadable or placeholder answers. "
        "grounding_story reports only what they actually did and what actually happened — never add a "
        "realization, lesson, or feeling they did not themselves state, even to round out the story. "
        "If the user later replaced an earlier goal ('actually, I want X instead of Y'), use only the "
        "replacement goal everywhere (affirmation, movie_scene, every facet) — never let the superseded "
        "goal resurface anywhere on the board. Make every field say something distinct; if two fields "
        "would end up as the same sentence or a near-paraphrase, keep it in the single best-fitting field "
        "and leave the other empty rather than repeating it.\n\n"
        f"User Name: {user_name}\n"
        f"Pre-Call Questionnaire:\n{json.dumps(questionnaire, indent=2, ensure_ascii=False)}\n\n"
        f"User's Words From The Call:\n{convo_text or 'No call transcript yet.'}"
    )

    fields = {
        **dict.fromkeys(("affirmation", "movie_scene", "grounding_story"), {"type": "string"}),
        **{
            section: {"type": "object", "properties": dict.fromkeys(fallback[section], {"type": "string"})}
            for section in ("reflection", "facets")
        },
    }
    required_fields = list(fields)
    fields["dynamic_sections"] = {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {"heading": {"type": "string"}, "content": {"type": "string"}},
            "required": ["heading", "content"],
        },
    }
    fields["editorial"] = {
        "type": "object",
        "properties": {
            "iam_lines": {"type": "array", "items": {"type": "string"}},
            "letting_go": {"type": "array", "items": {"type": "string"}},
            "mantra": {"type": "string"},
        },
    }
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_json_schema={"type": "object", "properties": fields, "required": required_fields},
        max_output_tokens=1800,
    )
    http_options = types.HttpOptions(timeout=25000, retry_options=types.HttpRetryOptions(attempts=1))
    try:
        with genai.Client(api_key=api_key, http_options=http_options) as client:
            for model in BOARD_TEXT_MODELS:
                if board_model_retry_after.get(model, 0) > monotonic():
                    continue
                try:
                    resp = client.models.generate_content(
                        model=model,
                        contents=prompt,
                        config=config,
                    )
                    parsed = json.loads(resp.text or "{}")
                except Exception as exc:
                    code = getattr(exc, "code", None)
                    if code == 429:
                        cooldown = _provider_retry_seconds(exc)
                        board_model_retry_after[model] = monotonic() + cooldown
                        logger.warning("Board synthesis quota reached model=%s HTTP=429 retry_after_seconds=%.0f", model, cooldown)
                    else:
                        logger.warning("Board synthesis failed model=%s HTTP=%s error=%s", model, code, type(exc).__name__)
                    continue
                raw_sections = parsed.get("dynamic_sections") if isinstance(parsed, dict) else None
                dynamic_sections = [
                    {"heading": heading, "content": content}
                    for entry in (raw_sections if isinstance(raw_sections, list) else [])
                    if isinstance(entry, dict)
                    and (heading := _short_text(entry.get("heading"), "", 80))
                    and (content := _usable_board_detail(entry.get("content")))
                ][:7]
                if not isinstance(parsed, dict) or not (dynamic_sections or isinstance(parsed.get("facets"), dict)):
                    logger.warning("Board model %s returned no usable sections or facets", model)
                    continue
                reflection = parsed.get("reflection")
                if not isinstance(reflection, dict):
                    reflection = {}
                affirmation = explicit_affirmation or _full_text(parsed.get("affirmation"), fallback["affirmation"])
                fallback["evidence"]["copy"]["affirmation"]["text"] = affirmation
                parsed_editorial = parsed.get("editorial") if isinstance(parsed.get("editorial"), dict) else {}
                parsed_iam_lines = [
                    line.strip() for line in (parsed_editorial.get("iam_lines") or [])
                    if isinstance(line, str) and _usable_board_detail(line)
                ][:6]
                parsed_letting_go = [
                    item.strip() for item in (parsed_editorial.get("letting_go") or [])
                    if isinstance(item, str) and _usable_board_detail(item)
                ][:4]
                parsed_mantra = _usable_board_detail(parsed_editorial.get("mantra"))
                merged_editorial = {
                    **fallback["editorial"],
                    "iam_lines": parsed_iam_lines,
                    "letting_go": parsed_letting_go,
                    "mantra": parsed_mantra,
                }
                return privacy.clean({
                    "user_name": user_name,
                    "character_name": fallback["character_name"],
                    "editorial": merged_editorial,
                    "evidence": fallback["evidence"],
                    "generation_mode": "model",
                    "generation_model": model,
                    "affirmation": affirmation,
                    "design_preferences": design,
                    "movie_scene": stated_scene or _usable_board_detail(parsed.get("movie_scene")) or fallback["movie_scene"],
                    "grounding_story": stated_grounding or _full_text(
                        parsed.get("grounding_story"), fallback["grounding_story"],
                    ),
                    "reflection": {
                        key: _full_text(reflection.get(key), default)
                        for key, default in fallback["reflection"].items()
                    },
                    "dynamic_sections": dynamic_sections,
                    # When the model produced usable dynamic_sections, facets is left empty so the
                    # renderer doesn't double-render the same themes in both card styles.
                    "facets": (
                        dict.fromkeys(fallback["facets"], "") if dynamic_sections
                        else {
                            key: default if key in skipped_facets or key == "unknowns_and_edges"
                            else (_usable_board_detail((parsed.get("facets") or {}).get(key)) or default)
                            for key, default in fallback["facets"].items()
                        }
                    ),
                })
    except Exception as exc:
        logger.warning("Could not initialize board synthesis (%s)", type(exc).__name__)

    return fallback


CENTER_X = 1740
CENTER_Y = 2400
AFFIRMATION_FOCAL_COLOR = "yellow"
CARD_TEXT_BUDGET = 150  # ~18-25 words / 2 lines, so copy stays short and sits clear of the card's illustration
AFFIRMATION_TEXT_BUDGET = 150  # the center focal note stays a short, punchy declaration


def _cap_lines(text: str, max_chars: int = CARD_TEXT_BUDGET) -> str:
    """Keep card content short and punchy (~18-25 words / 2 lines by default). Trims at the last
    full sentence within budget instead of cutting mid-word or mid-sentence, so what remains still
    reads as a complete thought."""
    text = _normalize_text(text)
    if len(text) <= max_chars:
        return text
    truncated = text[:max_chars]
    boundary = max(truncated.rfind(". "), truncated.rfind("! "), truncated.rfind("? "))
    if boundary > max_chars * 0.4:
        return truncated[:boundary + 1].strip()
    return truncated.rsplit(" ", 1)[0].strip()


def _ring_positions(count: int, radius_x: float, radius_y: float, *, gap_degrees: float = 40) -> List[tuple]:
    """Evenly spaced points on a centered ellipse, leaving a top gap (reserved for the header) so the
    arrangement stays mirror-symmetric left/right around the central focal note."""
    if count <= 0:
        return []
    usable_span = 360 - gap_degrees
    start_angle = -90 + gap_degrees / 2
    points = []
    for index in range(count):
        angle = math.radians(start_angle + usable_span * (index + 0.5) / count)
        points.append((CENTER_X + radius_x * math.cos(angle), CENTER_Y + radius_y * math.sin(angle)))
    return points


def _board_items(board_data: Dict[str, Any], frame_id: str) -> List[Dict[str, Any]]:
    name = _short_text(board_data.get("user_name"), "Your", 30)
    facets = board_data.get("facets") or {}
    editorial = board_data.get("editorial") or {}
    palette = board_palette(_art_context(board_data), (board_data.get("design_preferences") or {}).get("palette", ""))
    items = []

    title_text = board_data["character_name"] if editorial.get("identity_confirmed") else f"{name}’s 2027 Vision Board"
    items.append({
        "type": "text",
        "data": {"content": f"<p>{escape(title_text)}</p>"},
        "style": {"fontFamily": "caveat", "fontSize": "140", "color": palette.ink, "textAlign": "center"},
        "geometry": {"width": 2400},
        "position": {"x": CENTER_X, "y": 150},
        "parent": {"id": frame_id},
    })

    character = _cap_lines(board_data.get("character_name"))
    if character:
        items.append({
            "type": "text",
            "data": {"content": f"<p><strong>{'Future Self' if editorial.get('identity_confirmed') else 'Suggested Future Self'}</strong></p><p>{escape(character)}</p>"},
            "style": {"fontFamily": "caveat", "fontSize": "70", "color": palette.ink, "textAlign": "center"},
            "geometry": {"width": 1500},
            "position": {"x": CENTER_X, "y": 530},
            "parent": {"id": frame_id},
        })

    # Central focal note: the user's affirmation, large and unmissable in the middle of the board.
    affirmation = _cap_lines(board_data.get("affirmation") or DEFAULT_AFFIRMATION, AFFIRMATION_TEXT_BUDGET)
    items.append({
        "type": "sticky_note",
        "data": {"content": f"<p><strong>My 2027 Affirmation</strong></p><p>{escape(affirmation)}</p>", "shape": "square"},
        "style": {"fillColor": AFFIRMATION_FOCAL_COLOR, "textAlign": "center"},
        "geometry": {"width": 900},
        "position": {"x": CENTER_X, "y": CENTER_Y},
        "parent": {"id": frame_id},
    })

    goals = _goal_cards(board_data)
    # Fixed widths (no per-card scaling) at the full safe ring radius every time — cards are capped
    # to ~6-7 lines (_cap_lines), so there's no unbounded-content case to budget extra room for, and
    # using the full radius consistently gives every card maximum breathing room from its neighbors.
    positions = _ring_positions(len(goals), radius_x=1350, radius_y=1400)
    for (title, detail, width, fill_color), (x, y) in zip(goals, positions):
        items.append({
            "type": "sticky_note",
            "data": {"content": f"<p><strong>{escape(title)}</strong></p><p>{escape(detail)}</p>", "shape": "square"},
            "style": {"fillColor": fill_color, "textAlign": "center"},
            "geometry": {"width": width},
            "position": {"x": x, "y": y},
            "parent": {"id": frame_id},
        })
    return items


def _closing_cta_card() -> tuple:
    """Trailing soft call-to-action card appended last on every board, inviting a paid 1:1
    follow-up without ever using the words "paid" or "entry" on the card itself."""
    return (
        "Go Deeper",
        "Your board is the start. A short 1:1 check-in with Hero can help turn this into a plan "
        "— look out for an invite.",
        560,
    )


def _dynamic_goal_cards(board_data: Dict[str, Any], palette) -> List[tuple]:
    """Conversation-specific heading/content cards, used instead of the fixed facet cards whenever
    the synthesis step produced dynamic_sections. Width scales up for longer headings or content so
    long, free-form headings don't overflow a card sized for the old short, fixed facet labels."""
    scene = _cap_lines(_usable_board_detail(board_data.get("movie_scene")))
    goals = [("My Vision", scene, 700)] if scene else []
    for section in board_data.get("dynamic_sections") or []:
        heading = _short_text(section.get("heading"), "", 80)
        detail = _cap_lines(_usable_board_detail(section.get("content")))
        if not heading or not detail:
            continue
        width = 700 if len(heading) > 28 or len(detail) > 180 else 560
        goals.append((heading, detail, width))
    goals.append(_closing_cta_card())
    return [
        (title, detail, width, palette.note_colors[index % len(palette.note_colors)])
        for index, (title, detail, width) in enumerate(goals)
    ]


def _goal_cards(board_data: Dict[str, Any]) -> List[tuple]:
    """Supported goal/reflection cards with their fill colors and content-aware widths, in display
    order. Content is capped to about 6-7 lines per card so the fixed-radius layout below stays
    overlap-free without needing to know Miro's actual rendered height in advance. A trailing soft
    call-to-action card is always appended last, from both the dynamic and fixed-facet branches."""
    facets = board_data.get("facets") or {}
    editorial = board_data.get("editorial") or {}
    palette = board_palette(_art_context(board_data), (board_data.get("design_preferences") or {}).get("palette", ""))
    if board_data.get("dynamic_sections"):
        return _dynamic_goal_cards(board_data, palette)
    goals = [
        (title, detail, width)
        for title, text, width in (
            ("My 2027 Goals", facets.get("meaning_and_horizon"), 560),
            ("Gratitude and People", facets.get("people_and_authority"), 560),
            ("My Daily Ritual", editorial.get("ritual"), 560),
            ("The Gift of 2026", editorial.get("gift"), 560),
            ("Creative Rhythm", facets.get("time_and_energy"), 560),
            ("Mindset", facets.get("thinking_habits"), 560),
            ("Friction & Reality", facets.get("friction_and_reality"), 560),
            ("My 2026 Courage", board_data.get("grounding_story"), 600),
            ("My First Step", facets.get("unknowns_and_edges"), 560),
        )
        if (detail := _cap_lines(_usable_board_detail(text)))
    ]
    scene = _cap_lines(_usable_board_detail(board_data.get("movie_scene")))
    if scene:
        goals.insert(0, ("My Vision", scene, 700))
    goals.append(_closing_cta_card())
    return [
        (title, detail, width, palette.note_colors[index % len(palette.note_colors)])
        for index, (title, detail, width) in enumerate(goals)
    ]


def _poster_payload(board_data: Dict[str, Any]) -> tuple[str, str, str, List[tuple], str, str, str, List[str], List[str], str]:
    """Plain, already-sanitized strings for board_poster's pure rendering layer — reuses the exact
    same card selection (_goal_cards) as the sticky-note fallback, so both layouts always agree on
    which cards appear; only presentation differs."""
    name = _short_text(board_data.get("user_name"), "Your", 30)
    editorial = board_data.get("editorial") or {}
    title_text = f"{name}’s Manifest 2027"
    character_text = _cap_lines(board_data.get("character_name")) if editorial.get("identity_confirmed") else ""
    affirmation_text = _cap_lines(board_data.get("affirmation") or DEFAULT_AFFIRMATION, AFFIRMATION_TEXT_BUDGET)
    cards = [(card_title, detail) for card_title, detail, _, _ in _goal_cards(board_data)]
    ritual_text = _cap_lines(editorial.get("ritual"))
    gift_text = _cap_lines(editorial.get("gift"))
    grounding_text = _cap_lines(board_data.get("grounding_story"))
    iam_lines = [_cap_lines(line, 90) for line in (editorial.get("iam_lines") or []) if _usable_board_detail(line)][:6]
    letting_go = [_short_text(item, "", 24) for item in (editorial.get("letting_go") or []) if _usable_board_detail(item)][:5]
    mantra_text = _cap_lines(editorial.get("mantra"), 48)
    return (
        title_text, character_text, affirmation_text, cards, ritual_text, gift_text, grounding_text,
        iam_lines, letting_go, mantra_text,
    )


def _generate_image(api_key: str, prompt: str, aspect_ratio: str) -> tuple[bytes, str]:
    with genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=42000)) as client:
        response = client.models.generate_content(
            model=os.getenv("GEMINI_IMAGE_MODEL") or DEFAULT_IMAGE_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_modalities=["IMAGE"],
                image_config=types.ImageConfig(aspect_ratio=aspect_ratio, image_size="1K"),
            ),
        )
        for part in response.parts or []:
            image = part.inline_data
            if image and image.mime_type in ("image/png", "image/jpeg") and image.data:
                if len(image.data) <= MIRO_IMAGE_LIMIT:
                    return validate_asset(image.data, image.mime_type)
    raise ValueError("Gemini returned no PNG or JPEG within Miro's upload limit")


def _miro_post(session: requests.Session, path: str, **kwargs: Any) -> Any:
    response = session.post(f"{MIRO_API_BASE}{path}", timeout=(5, 12), **kwargs)
    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        logger.warning("Miro POST %s failed (%s)", path.rsplit("/", 1)[-1], response.status_code)
        try:
            details = response.json()
        except ValueError:
            details = {}
        details = details if isinstance(details, dict) else {}
        code = details.get("code")
        hints = [code] if isinstance(code, str) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,60}", code) else []
        context = details.get("context")
        if isinstance(context, dict) and isinstance(context.get("fields"), list):
            for entry in context["fields"][:3]:
                field = entry.get("field") if isinstance(entry, dict) else None
                if isinstance(field, str) and re.fullmatch(r"[a-zA-Z0-9_.\[\]-]{1,60}", field):
                    hints.append(field)
        suffix = f", {', '.join(hints)}" if hints else ""
        raise MiroRequestError(f"Miro rejected {path.rsplit('/', 1)[-1]} (HTTP {response.status_code}{suffix}).") from exc
    return response.json()


def generate_board_photos(board_data: Dict[str, Any], api_key: str) -> tuple[dict, dict]:
    if board_data.get("generation_mode") == "privacy_hold":
        return {}, {}
    scene = _short_text(board_data.get("movie_scene"), "A welcoming place to work toward my goal.", 250)
    identity = _short_text(board_data.get("character_name"), "A confident future self", 70)
    meaning = _short_text((board_data.get("facets") or {}).get("meaning_and_horizon"), scene, 145)
    preferences = board_data.get("design_preferences") or {}
    outfit = _short_text(preferences.get("outfit"), "", 50)
    preferred = preferences.get("palette", "")
    palette = board_palette(_art_context(board_data), preferred)
    context = (
        "Use the context as inspiration only. Omit personal identifiers and exact locations. "
        f"Goal: {meaning}. Scene: {scene}. Future identity: {identity}. "
        f"Use a palette with accent {palette.accent} and background notes of {palette.background}."
    )
    scene_prompt = (
        "A single editorial photograph of the setting and objects from this goal. "
        "Warm natural light. No lettering, collage or identifiable faces. " + context
    )
    avatar_prompt = (
        "A photorealistic editorial image of a non-identifiable future self, shot from behind "
        "or from a first-person point of view. Use clothes and props that fit the goal, including "
        "colors explicitly mentioned. Do not infer the user's appearance. No lettering or collage. "
        + (f"The avatar specifically wears a {outfit}. " if outfit else "") + context
    )

    api_keys = [key for key in dict.fromkeys(
        (api_key, os.getenv("GEMINI_API_KEY_SECONDARY", "").strip())
    ) if key]

    images = {}
    generation_errors = {}
    def gemini(prompt: str, ratio: str) -> tuple[bytes, str]:
        last_exc = None
        for key in api_keys:
            try:
                return _generate_image(key, prompt, ratio)
            except Exception as exc:
                last_exc = exc
        raise last_exc

    image_provider = gemini if api_keys else None
    with ThreadPoolExecutor(max_workers=2) as executor:
        pending = {
            "scene": executor.submit(generate_asset, scene_prompt, "3:2", image_provider),
            "avatar": executor.submit(generate_asset, avatar_prompt, "1:1", image_provider),
        } if api_keys or os.getenv("OPENAI_API_KEY") else {}
        for kind, future in pending.items():
            try:
                images[kind] = future.result()
            except Exception as exc:
                detail = type(exc).__name__
                code = getattr(exc, "code", None)
                if isinstance(code, int):
                    detail += f" (HTTP {code})"
                generation_errors[kind] = f"{kind}: {detail}"
                logger.warning("Photographic asset unavailable kind=%s error=%s", kind, detail)

    return images, generation_errors


def _add_board_images(
    session: requests.Session, board_path: str, frame_id: str, board_data: Dict[str, Any], api_key: str,
    *, illustration_fallback: bool = False,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    images, generation_errors = generate_board_photos(board_data, api_key)
    preferred = (board_data.get("design_preferences") or {}).get("palette", "")
    fallback = {}
    needed = tuple(kind for kind in ("scene", "avatar") if kind not in images)
    if needed and illustration_fallback:
        try:
            fallback = generate_illustrations(_art_context(board_data), needed, preferred)
        except (RuntimeError, ValueError) as exc:
            logger.warning("Could not render local artwork (%s)", type(exc).__name__)
    for kind, image in fallback.items():
        images[kind] = (image, "image/png")

    added = []
    errors = []
    for kind, label, alt, x, width in (
        ("scene", "2027 goal scene", "Aspirational visualization of the setting for this vision", 700, 1230),
        ("avatar", "Future self", "Aspirational visualization of a non-identifiable future self", 2700, 820),
    ):
        if kind not in images:
            errors.append(generation_errors.get(kind, f"{kind}: photographic asset unavailable"))
            continue
        image, mime_type = images[kind]
        metadata = {
            "data": {"title": label, "altText": alt},
            "position": {"x": x, "y": 690},
            "geometry": {"width": width},
            "parent": {"id": frame_id},
        }
        extension = "png" if mime_type == "image/png" else "jpg"
        try:
            _miro_post(session, f"{board_path}/images", files={
                "data": (None, json.dumps(metadata), "application/json"),
                "resource": (f"{kind}.{extension}", image, mime_type),
            })
            added.append(kind)
        except (requests.RequestException, ValueError) as exc:
            detail = str(exc) if isinstance(exc, MiroRequestError) else type(exc).__name__
            errors.append(f"{kind}: {detail}")
    illustrated = tuple(kind for kind in added if kind in fallback)
    return tuple(added), tuple(errors), illustrated


POSTER_IMAGE_WIDTH = 3200  # target render width on the board; frame height is derived to match exactly


def _render_poster(board_data: Dict[str, Any]) -> Optional[tuple[bytes, int, int]]:
    """Render board_data into one high-res PNG (Option B). Returns (png_bytes, width, height) at the
    board's target resolution, or None on any rendering failure so the caller can fall back to the
    original sticky-note layout — the board must never end up with neither."""
    (title_text, character_text, affirmation_text, cards, ritual_text, gift_text, grounding_text,
     iam_lines, letting_go, mantra_text) = _poster_payload(board_data)
    try:
        poster_png = board_poster.render_board_poster(
            title_text=title_text, character_text=character_text, affirmation_text=affirmation_text, cards=cards,
            ritual_text=ritual_text, gift_text=gift_text, grounding_text=grounding_text,
            iam_lines=iam_lines, letting_go=letting_go, mantra_text=mantra_text,
        )
    except Exception as exc:
        logger.warning("Poster rendering failed (%s); falling back to sticky-note layout", type(exc).__name__)
        return None
    with Image.open(BytesIO(poster_png)) as probe:
        actual_width, actual_height = probe.size
    return poster_png, POSTER_IMAGE_WIDTH, round(POSTER_IMAGE_WIDTH * actual_height / actual_width)


def _upload_poster(
    session: requests.Session, board_path: str, frame_id: str, poster_png: bytes, width: int, height: int,
) -> bool:
    """Upload the poster so it exactly fills a frame already sized to (width, height) — same aspect
    ratio in both, so there's no letterboxing or wasted frame margin. Returns False on upload failure
    so the caller can fall back to the original sticky-note layout."""
    metadata = {
        "data": {"title": "2027 Vision Board", "altText": "The full manifestation board poster"},
        "position": {"x": width / 2, "y": height / 2},
        "geometry": {"width": width},
        "parent": {"id": frame_id},
    }
    try:
        _miro_post(session, f"{board_path}/images", files={
            "data": (None, json.dumps(metadata), "application/json"),
            "resource": ("board_poster.png", poster_png, "image/png"),
        })
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Poster upload failed (%s); falling back to sticky-note layout", type(exc).__name__)
        return False
    return True


def create_miro_board(
    miro_token: str, board_data: Dict[str, Any], api_key: str = "", *, illustration_fallback: bool = False
) -> BoardPublication:
    """Publish a frame whose text, goal cards, and artwork are separate Miro objects."""
    if board_data.get("generation_mode") == "privacy_hold":
        raise MiroRequestError("Board publication is withheld pending privacy clarification.")
    name = _short_text(board_data.get("user_name"), "Your", 30)
    title = f"{name}’s 2027 Vision Board"
    palette = board_palette(_art_context(board_data), (board_data.get("design_preferences") or {}).get("palette", ""))
    with requests.Session() as session:
        session.headers.update({"Authorization": f"Bearer {miro_token}", "Accept": "application/json"})
        board = _miro_post(session, "/boards", json={
            "name": title, "description": "An editable Manifest Agent vision board for 2027.",
            "policy": {"sharingPolicy": PRIVATE_SHARING_POLICY},
        })
        board_id = board["id"]
        board_path = f"/boards/{quote(board_id, safe='')}"

        def require_private():
            response = session.get(f"{MIRO_API_BASE}{board_path}", timeout=(5, 8))
            response.raise_for_status()
            policy = response.json().get("policy", {}).get("sharingPolicy", {})
            if any(policy.get(key) != value for key, value in PRIVATE_SHARING_POLICY.items()):
                raise MiroRequestError("Miro did not confirm that the board is private.")

        try:
            require_private()
            # Render the poster before the frame exists, so a successful render can size the frame to
            # its exact aspect ratio instead of always creating the tall sticky-note-layout frame first.
            poster = _render_poster(board_data)
            if poster is not None:
                poster_png, frame_width, frame_height = poster
                frame = _miro_post(session, f"{board_path}/frames", json={
                    "data": {"title": title, "format": "custom"},
                    "style": {"fillColor": KRAFT_BACKGROUND},
                    "geometry": {"width": frame_width, "height": frame_height},
                    "position": {"x": 0, "y": 0},
                })
                frame_id = frame["id"]
                # No header panel or illustration photos here — the poster already renders the title,
                # affirmation, and every card, and the frame is sized to exactly match it, so there is
                # no empty margin left to put anything else in.
                if not _upload_poster(session, board_path, frame_id, poster_png, frame_width, frame_height):
                    poster = None
            if poster is None:
                frame = _miro_post(session, f"{board_path}/frames", json={
                    "data": {"title": title, "format": "custom"},
                    "style": {"fillColor": KRAFT_BACKGROUND},
                    "geometry": {"width": 3480, "height": 4300},
                    "position": {"x": 0, "y": 0},
                })
                frame_id = frame["id"]
                # Lighter kraft panel behind the title/affirmation header, same background family as the frame.
                _miro_post(session, f"{board_path}/shapes", json={
                    "data": {"shape": "rectangle"},
                    "style": {"fillColor": KRAFT_PANEL, "borderOpacity": "0"},
                    "geometry": {"width": 3200, "height": 300},
                    "position": {"x": 1740, "y": 160},
                    "parent": {"id": frame_id},
                })
                for item in _board_items(board_data, frame_id):
                    endpoint = "texts" if item["type"] == "text" else "sticky_notes"
                    body = {key: value for key, value in item.items() if key != "type"}
                    _miro_post(session, f"{board_path}/{endpoint}", json=body)
            if poster is not None:
                images_added, image_errors, illustrated = (), (), ()
            else:
                images_added, image_errors, illustrated = _add_board_images(
                    session, board_path, frame_id, board_data, api_key, illustration_fallback=illustration_fallback
                )
            require_private()
        except (requests.RequestException, ValueError, KeyError):
            try:
                session.delete(f"{MIRO_API_BASE}{board_path}", timeout=(5, 8)).raise_for_status()
            except requests.RequestException:
                logger.warning("Could not remove an incomplete Miro board %s", board_id)
            raise
    url = board.get("viewLink") or f"https://miro.com/app/board/{board_id}/"
    return BoardPublication(url, images_added, image_errors, illustrated)
