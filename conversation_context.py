"""Bounded observations from server-held conversation turns."""

import re

CONCEPTS = (
    ("time_compression", re.compile(r"\b(?:time compression|compress(?:ing)? time|shorten the distance|bring(?:ing)? .{0,40}closer in time|future .{0,30}closer)\b", re.I)),
    ("character_economics", re.compile(r"\b(?:character economics|invest\w* (?:in that version of yourself|your (?:time|energy|attention|habits))|present choices)\b", re.I)),
    ("builder_and_dreamer", re.compile(r"\b(?:builder.{0,100}dreamer|dreamer.{0,100}builder)\b", re.I)),
)
_CORRECTION = re.compile(r"\b(?:actually[,\s]+(?:i|we|my|our)\b|correction(?=[: ,])|i meant\b|what i really want is\b)", re.I)
_DECLINE = re.compile(
    r"\b(?:let['’]s (?:skip|not talk about)|i['’]d rather not|don['’]t want to (?:discuss|share|talk about)|"
    r"ke baare mein baat (?:nahi|nahin)|baat mat karo)\b",
    re.I,
)
_PRIVACY = re.compile(r"\b(?:leave|keep|remove|hide|don['’]t (?:put|include|mention|share)).{0,120}\bboard\b", re.I)
_GOAL = re.compile(r"\b(?:i want to|my (?:dream|goal) is|i hope to|i(?:'d| would) like to|mera sapna|main chaht[ai])\b", re.I)
_HELP = re.compile(r"\b(?:can you help|how (?:can|should) i|where do i start|i need help|mujhe madad)\b", re.I)
_PREFERENCE = re.compile(r"\b(?:i prefer|i(?:'d| would) rather|i work best|my preference is|mujhe .{1,60} pasand hai)\b", re.I)
ONGOING_SUPPORT_REQUEST = re.compile(
    r"\b(?:i (?:need|want|would like) ongoing (?:help|support)|i need a mentor|"
    r"i (?:need|want) more structured support)\b", re.I,
)
SUPPORT_WITHDRAWAL = re.compile(
    r"\bi (?:no longer |don['’]t )(?:need|want) (?:ongoing (?:help|support)|a mentor|more structured support)\b",
    re.I,
)
_SUGGESTION = re.compile(r"\b(?:you could|you might try|one step would be|we could start)\b", re.I)
_PRIDE = re.compile(r"\b(?:i(?:'m| am| was) proud|meant a lot to me|i was glad i)\b", re.I)
_MEANING = re.compile(r"\b(?:it matters(?: to me)? because|i care about|because i (?:want|hope))\b", re.I)
_SCENE = re.compile(r"\b(?:i see myself|i can picture|a day in 2027|my future self|who i(?:'m| am) becoming|version of myself)\b", re.I)
_GROUNDING = re.compile(
    r"\b(?:in 2026 i|last year i|i already (?:built|started|helped|tried|made|taught)|"
    r"on (?:saturday|sunday|monday|tuesday|wednesday|thursday|friday)|this weekend|"
    r"i will (?:write|ask|try|build|start|share)|small next action)\b",
    re.I,
)
_MIRROR = re.compile(r"\b(?:what i heard (?:you say|is)|what i hear is|the thread i heard|let me reflect)\b", re.I)
_CLOSURE = re.compile(r"\b(?:i(?:'m| am) done|i(?:'d| would) like to (?:stop|end)|let's (?:wrap up|end here))\b", re.I)
PREMATURE_BOARD_READY = re.compile(
    r"\b(?:your |my |the )?(?:manifestation )?board (?:is|will be|'?s) (?:now |already )?ready to be prepared\b|"
    r"\bready to (?:prepare|start preparing) your (?:manifestation )?board\b",
    re.I,
)

FACETS = {
    "meaning_horizon": re.compile(
        r"\b(?:it matters(?: to me)?|i care about|because i (?:want|hope)|my (?:dream|goal) is|"
        r"mera sapna|what(?:'s| is) your (?:dream|vision|goal))\b", re.I,
    ),
    "people_authority": re.compile(
        r"\b(?:my (?:family|parents|mother|father|mom|dad|mentor|boss|manager|team|friends|partner|spouse|wife|husband)|"
        r"(?:who|the people) (?:supports?|believes? in|guides? you)|collaborat\w*)\b", re.I,
    ),
    "time_energy": re.compile(
        r"\b(?:my (?:schedule|routine|energy|mornings?|evenings?)|when (?:do|are) you (?:work|most productive)|"
        r"how much time|peak energy|time (?:you have|available)|busy (?:with|during))\b", re.I,
    ),
    "thinking_habits": re.compile(
        r"\b(?:how (?:do|did) you (?:build|test|figure out|approach)|my process|i (?:usually|tend to) (?:build|test|plan)|"
        r"trial and error|i learn by)\b", re.I,
    ),
    "unknowns_edges": re.compile(
        r"\b(?:i(?:'m| am) not sure|the (?:hard|tricky|unclear) part|next prototype|still figuring out|"
        r"what i don['’]t know|open question)\b", re.I,
    ),
    "friction_reality": re.compile(
        r"\b(?:what(?:'s| is) holding (?:you|me) back|i(?:'m| am) worried|my doubt|what scares me|"
        r"the thing stopping me|i struggle with)\b", re.I,
    ),
}

FACET_LABELS = {
    "meaning_horizon": "Meaning & horizon",
    "people_authority": "People & authority",
    "time_energy": "Time & energy",
    "thinking_habits": "Thinking habits",
    "unknowns_edges": "Unknowns & edges",
    "friction_reality": "Friction & reality",
}

FACET_DIRECTION_HINTS = {
    "meaning_horizon": "If natural, ask what this 2027 vision would mean to them, not just what it looks like.",
    "people_authority": "If natural, ask who in their life supports, mentors, or collaborates with them on this.",
    "time_energy": "If natural, ask about their real 2026 schedule or energy rhythm, not just a timeframe.",
    "thinking_habits": "If natural, ask how they tend to build or test ideas before committing to them.",
    "unknowns_edges": "If natural, ask what part of this is still unclear or what they're still figuring out.",
    "friction_reality": "If natural, ask what doubts or friction have made this harder, without dwelling on it.",
}


def facets_touched(transcript: list[dict]) -> dict:
    """Which of the six board facets have been touched by either party, with first-touch turn."""
    touched = {key: None for key in FACETS}
    start = max(0, len(transcript) - 200)
    for index, turn in enumerate(transcript[start:], start=start):
        if turn.get("interrupted"):
            continue
        text = turn.get("text", "")
        if not text:
            continue
        for key, pattern in FACETS.items():
            if touched[key] is None and pattern.search(text):
                touched[key] = index
    return touched


REFLECTION_INTENTS = {
    "name": re.compile(r"\b(?:what should i call you|what (?:is|was) your name|what name do you (?:go by|prefer))\b", re.I),
    "start_2026": re.compile(r"\b(?:how (?:did|was) (?:your )?2026 (?:start|begin)|how did you (?:start|begin) 2026)\b", re.I),
    "july_2026": re.compile(r"\bwhat happened (?:to you )?in july\b", re.I),
    "ritual_2026": re.compile(r"\b(?:what (?:daily )?(?:habit|ritual) (?:carried|helped|grounded) you|what kept you grounded)\b", re.I),
    "gift_2026": re.compile(r"\bwhat (?:gift|lesson) (?:did 2026 give you|are you taking from 2026)\b", re.I),
    "roar_2027": re.compile(r"\b(?:what(?:'s| is) your (?:dream|vision|goal) for 2027|what do you want (?:to achieve )?in 2027)\b", re.I),
}


def conversation_context(notes: dict, transcript: list[dict], *, completed: bool = False) -> dict:
    covered = []
    observed_any_order = []
    corrections = []
    declined = []
    privacy = []
    evidence = []
    covered_reflections = set(notes)
    objectives = {
        "welcome_and_offer": {"state": "open"},
        "2026_proud_moment": {"state": "open"},
        "2027_meaning": {"state": "open"},
        "future_scene_or_identity": {"state": "open"},
        "grounding_action": {"state": "open"},
        "mirror_the_essence": {"state": "open"},
        "close_on_user_or_deadline": {"state": "open"},
    }
    for objective, prompts in (
        ("2026_proud_moment", ("pride_before_july", "pride_after_july")),
        ("2027_meaning", ("meaning_2027", "roar_2027")),
    ):
        answered = next((prompt for prompt in prompts if notes.get(prompt)), None)
        if answered:
            objectives[objective] = {"state": "user_evidence", "prompt": answered}
        elif all(prompt in notes for prompt in prompts) and all(notes[prompt] is False for prompt in prompts):
            objectives[objective] = {"state": "skipped", "prompts": list(prompts)}
    start = max(0, len(transcript) - 200)
    for index, turn in enumerate(transcript[start:], start=start):
        if turn.get("interrupted"):
            continue
        text = turn.get("text", "")
        if turn.get("role") == "hero":
            output_state = "browser_output_drained" if turn.get("playback") == "drained" else "assistant_generated"
            if objectives["welcome_and_offer"]["state"] == "open":
                objectives["welcome_and_offer"] = {"state": output_state, "turn": index}
            if _MIRROR.search(text):
                objectives["mirror_the_essence"] = {"state": output_state, "turn": index}
            for key, pattern in CONCEPTS:
                if key not in observed_any_order and pattern.search(text):
                    observed_any_order.append(key)
            if len(covered) < len(CONCEPTS):
                key, pattern = CONCEPTS[len(covered)]
                if pattern.search(text):
                    covered.append(key)
                    evidence.append({"kind": "concept_observed", "turn": index, "intent": key})
            for intent, pattern in REFLECTION_INTENTS.items():
                if intent in covered_reflections and pattern.search(text):
                    evidence.append({"kind": "possible_repeated_intent", "turn": index, "intent": intent})
            if _SUGGESTION.search(text):
                evidence.append({"kind": "suggestion_offered", "turn": index, "quote": text[:280],
                                 "delivery": output_state})
        elif turn.get("role") == "user":
            for objective, pattern in (
                ("2026_proud_moment", _PRIDE),
                ("2027_meaning", _MEANING),
                ("future_scene_or_identity", _SCENE),
                ("grounding_action", _GROUNDING),
                ("close_on_user_or_deadline", _CLOSURE),
            ):
                if pattern.search(text):
                    objectives[objective] = {"state": "user_evidence", "turn": index}
            if _CORRECTION.search(text):
                corrections.append(text[:500])
                evidence.append({"kind": "correction", "turn": index, "quote": text[:500]})
            if _DECLINE.search(text):
                declined.append(text[:350])
                evidence.append({"kind": "decline", "turn": index, "quote": text[:350]})
            if _PRIVACY.search(text):
                privacy.append(text[:350])
                evidence.append({"kind": "privacy", "turn": index, "quote": text[:350]})
            if _GOAL.search(text):
                evidence.append({"kind": "goal", "turn": index, "quote": text[:350]})
            if _HELP.search(text):
                evidence.append({"kind": "help_requested", "turn": index, "quote": text[:350]})
            if _PREFERENCE.search(text):
                evidence.append({"kind": "preference", "turn": index, "quote": text[:350]})
            if SUPPORT_WITHDRAWAL.search(text):
                evidence.append({"kind": "support_withdrawn", "turn": index, "quote": text[:350]})
            elif ONGOING_SUPPORT_REQUEST.search(text):
                evidence.append({"kind": "ongoing_support_requested", "turn": index, "quote": text[:350]})
    if completed and objectives["close_on_user_or_deadline"]["state"] == "open":
        objectives["close_on_user_or_deadline"] = {"state": "session_completed"}
    roadmap = roadmap_observations(objectives, covered, evidence, transcript)
    return {
        "answered_prompts": [key for key, answered in notes.items() if answered],
        "skipped_prompts": [key for key, answered in notes.items() if not answered],
        "concepts_observed_in_order": covered,
        "concepts_observed_any_order": observed_any_order,
        "latest_corrections": corrections[-5:],
        "declined_topics": declined[-5:],
        "privacy_requests": privacy[-5:],
        "turn_evidence": evidence[-20:],
        "objectives": objectives,
        "roadmap_objectives": roadmap,
    }


def roadmap_observations(objectives: dict, covered: list[str], evidence: list[dict], transcript: list[dict]) -> dict:
    """Separate audit of product objectives without turning observations into completion claims."""
    fields = {
        "understand_user_and_context": "grounding_action",
        "understand_2027_dream": "2027_meaning",
        "recognize_possible_future_identity": "future_scene_or_identity",
        "personalized_support_and_action": None,
    }
    roadmap = {}
    for key, source in fields.items():
        item = objectives[source] if source else {}
        if item.get("state") == "user_evidence":
            roadmap[key] = {"status": "engaged", **{k: v for k, v in item.items() if k != "state"}}
        elif item.get("state") == "skipped":
            roadmap[key] = {"status": "skipped", "prompts": item["prompts"]}
        else:
            roadmap[key] = {"status": "not_addressed"}
    for key, pattern in CONCEPTS:
        item = next((item for item in evidence if item.get("intent") == key), None)
        roadmap[key] = {"status": "not_addressed"}
        if key not in covered or not item:
            continue
        turn = item["turn"]
        delivery = "browser_output_drained" if transcript[turn].get("playback") == "drained" else "assistant_generated"
        roadmap[key] = {"status": "introduced", "turn": turn, "delivery": delivery}
        for index in range(turn + 1, len(transcript)):
            response = transcript[index]
            if response.get("role") == "hero":
                break
            if response.get("role") == "user" and pattern.search(response.get("text", "")):
                roadmap[key].update(status="engaged", user_turn=index)
                break
    help_request = next((item for item in reversed(evidence) if item["kind"] in {"help_requested", "ongoing_support_requested"}), None)
    if help_request:
        roadmap["personalized_support_and_action"] = {"status": "engaged", "turn": help_request["turn"]}
    elif objectives["grounding_action"].get("state") == "user_evidence":
        roadmap["personalized_support_and_action"] = {
            "status": "engaged",
            **{k: v for k, v in objectives["grounding_action"].items() if k != "state"},
        }
    return roadmap


def live_text_context(notes: dict, transcript: list[dict]) -> dict:
    """Small source-linked context refresh for a live session."""
    context = conversation_context(notes, transcript)
    support_decision = next((item for item in reversed(context["turn_evidence"])
                             if item["kind"] in {"support_withdrawn", "ongoing_support_requested"}), None)
    roadmap = context["roadmap_objectives"]
    unexplored = [
        key for key in (
            "recognize_possible_future_identity",
            "time_compression",
            "builder_and_dreamer",
            "personalized_support_and_action",
        )
        if roadmap.get(key, {}).get("status") in {"not_addressed", "introduced"}
    ]
    _DIRECTION_HINTS = {
        "recognize_possible_future_identity": "If natural, invite them to picture who they are becoming in 2027.",
        "time_compression": "If natural, connect their 2027 vision to one small step they can bring closer today.",
        "builder_and_dreamer": "If natural, recognize both the dreamer and the practical builder inside them.",
        "personalized_support_and_action": "If natural, help them land on one concrete, realistic next action.",
    }
    touched = facets_touched(transcript)
    untouched_facets = [key for key, turn in touched.items() if turn is None]
    return {
        "covered_reflections": [*context["answered_prompts"], *context["skipped_prompts"]],
        "latest_corrections": context["latest_corrections"][-2:],
        "declined_topics": context["declined_topics"][-2:],
        "privacy_requests": context["privacy_requests"][-2:],
        "latest_goals": [item["quote"] for item in context["turn_evidence"] if item["kind"] == "goal"][-2:],
        "latest_preferences": [item["quote"] for item in context["turn_evidence"] if item["kind"] == "preference"][-2:],
        "latest_support_decision": support_decision["quote"] if support_decision else None,
        "offers_already_made": [item["quote"] for item in context["turn_evidence"]
                                if item["kind"] == "suggestion_offered"
                                and item["delivery"] == "browser_output_drained"][-2:],
        "unexplored_objectives": unexplored,
        "next_natural_direction": _DIRECTION_HINTS.get(unexplored[0]) if unexplored else None,
        "untouched_board_facets": [FACET_LABELS[key] for key in untouched_facets],
        "next_facet_direction": (
            FACET_DIRECTION_HINTS[untouched_facets[0]] if len(untouched_facets) >= 2 else None
        ),
    }


def needs_spoken_context_refresh(text: str) -> bool:
    return any(pattern.search(text) for pattern in (
        _CORRECTION, _DECLINE, _PRIVACY, _PREFERENCE, _GOAL, SUPPORT_WITHDRAWAL, ONGOING_SUPPORT_REQUEST,
    ))


def evaluate_objectives_semantically(notes: dict, transcript: list[dict], *, api_key: str | None = None) -> dict:
    """Bounded semantic evaluation of the 7 objectives using Gemini Generate Content, with deterministic fallback."""
    import json
    import os
    base = conversation_context(notes, transcript, completed=True)
    fallback = base["roadmap_objectives"]
    key = (api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")).strip()
    if not key or not transcript:
        return {"provider": "deterministic_fallback", "objectives": fallback}
    model = os.getenv("GEMINI_TEXT_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash"
    dialogue = "\n".join(
        f"{t.get('role', 'user').upper()}: {t.get('text', '')}"
        for t in transcript[-40:]
        if not t.get("interrupted") and t.get("text")
    )
    try:
        from google import genai
        from google.genai import types
        with genai.Client(api_key=key, http_options={"api_version": "v1beta"}) as client:
            resp = client.models.generate_content(
                model=model,
                contents=(
                    "Evaluate these 7 Manifest 2027 objectives from the transcript only. "
                    "Do not mark achieved from assistant-only mentions or hypothetical/negated actions. "
                    "Return JSON mapping each key (understand_user_and_context, understand_2027_dream, "
                    "recognize_possible_future_identity, time_compression, character_economics, "
                    "builder_and_dreamer, personalized_support_and_action) to "
                    "{status: not_addressed|introduced|explored|user_engaged|achieved, evidence: string}.\n\n"
                    + dialogue
                ),
                config=types.GenerateContentConfig(response_mime_type="application/json"),
            )
        parsed = json.loads(resp.text or "{}")
        if isinstance(parsed, dict) and parsed:
            return {"provider": model, "objectives": parsed}
    except Exception:
        pass
    return {"provider": "deterministic_fallback", "objectives": fallback}
