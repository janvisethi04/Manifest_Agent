"""Evidence references for the board and its support assessment."""

import re


_CALENDAR_SECTIONS = (
    ("proud_before_july", "pride_before_july"),
    ("proud_after_july", "pride_after_july"),
    ("july_reflection", "july_2026"),
    ("gratitude_before_july", "thankful_before_july"),
    ("gratitude_after_july", "thankful_after_july"),
    ("ritual", "ritual_2026"),
    ("gift_of_2026", "gift_2026"),
)
_SUPPORT_PATTERNS = {
    "intensity": re.compile(r"\b(?:this is my top priority|i care deeply about|this matters a lot to me)\b", re.I),
    "intentionality": re.compile(r"\b(?:i plan to|i intend to|my first step is|i will start|i've set aside)\b", re.I),
    "complexity": re.compile(r"\b(?:i have several constraints|i need to balance|there are several parts|depends on both)\b", re.I),
    "expressed_emotion": re.compile(r"\bi (?:feel|felt)\b", re.I),
    "readiness": re.compile(r"\b(?:i(?:'ve| have) already started|i am ready to|i'm ready to|i am not ready|i'm not ready|i need help getting started)\b", re.I),
    "additional_support": re.compile(r"\b(?:i (?:need|want|would like) ongoing (?:help|support)|i need a mentor|i (?:need|want) more structured support)\b", re.I),
    "existing_skills": re.compile(r"\b(?:i know how to|i have experience with|i already know|i(?:'ve| have) worked with)\b", re.I),
    "practical_constraints": re.compile(r"\b(?:i only have|i can(?:'t|not) afford|my budget is|i have limited|i have to work around)\b", re.I),
}
_SUPPORT_WITHDRAWN = re.compile(
    r"\bi (?:no longer |don['’]t )(?:need|want) (?:ongoing (?:help|support)|a mentor|more structured support)\b", re.I,
)
_STRENGTH = re.compile(r"\b(?:my strength is|i'm good at|i am good at)\b[:,]?\s+(.+)", re.I)
_ROLE_LABELS = {
    "builder": re.compile(r"\b(?:as a builder|my builder side)\b[:,]?\s+(.+)", re.I),
    "dreamer": re.compile(r"\b(?:as a dreamer|my dreamer side)\b[:,]?\s+(.+)", re.I),
}


def _normalized(value: str) -> str:
    return " ".join(value.casefold().split()).strip(" .,:!?“”\"")


def _source_for(text: str, questionnaire: dict, turns: list[tuple[int, str]]) -> list[dict]:
    needle = _normalized(text.removesuffix("…"))
    if not needle:
        return []
    for index, line in reversed(turns):
        if needle in _normalized(line):
            return [{"kind": "user_turn", "turn": index}]
    for prompt, value in questionnaire.items():
        if isinstance(value, str) and needle in _normalized(value):
            return [{"kind": "calendar", "prompt": prompt}]
    return []


def editorial_evidence(questionnaire: dict, turns: list[tuple[int, str]], details: dict) -> dict:
    sections = {}
    for key, prompt in _CALENDAR_SECTIONS:
        value = questionnaire.get(prompt)
        if value:
            sections[key] = {"text": value, "sources": [{"kind": "calendar", "prompt": prompt}]}
    for key, value in details.items():
        if not value:
            continue
        sources = _source_for(value, questionnaire, turns)
        if sources:
            sections[key] = {"text": value, "sources": sources}
    for key, pattern in _ROLE_LABELS.items():
        for index, line in reversed(turns):
            match = pattern.search(line)
            if match:
                sections[key] = {"text": match[1][:300], "sources": [{"kind": "user_turn", "turn": index}]}
                break
    for index, line in reversed(turns):
        match = _STRENGTH.search(line)
        if match:
            sections["personal_strength"] = {"text": match[1][:300], "sources": [{"kind": "user_turn", "turn": index}]}
            break
    support = {
        key: [{"kind": "user_turn", "turn": index} for index, text in turns if pattern.search(text)][-3:]
        for key, pattern in _SUPPORT_PATTERNS.items()
    }
    for index, line in reversed(turns):
        if _SUPPORT_WITHDRAWN.search(line):
            support["additional_support"] = []
            support["additional_support_declined"] = [{"kind": "user_turn", "turn": index}]
            break
        if _SUPPORT_PATTERNS["additional_support"].search(line):
            break
    return {
        "version": 2,
        "sections": sections,
        "support_assessment": {
            "pathway": "additional_support_requested" if support["additional_support"] else "baseline",
            "signals": support,
            "insufficient_evidence": [key for key in _SUPPORT_PATTERNS if not support[key]],
        },
    }
