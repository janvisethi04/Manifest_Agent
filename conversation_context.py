"""Bounded observations from server-held conversation turns."""

import re

CONCEPTS = (
    ("time_compression", re.compile(r"\b(?:time compression|compress(?:ing)? time|shorten the distance)\b", re.I)),
    ("character_economics", re.compile(r"\b(?:character economics|invest\w* in that version of yourself)\b", re.I)),
    ("builder_and_dreamer", re.compile(r"\b(?:builder.{0,100}dreamer|dreamer.{0,100}builder)\b", re.I)),
)
_CORRECTION = re.compile(r"\b(?:actually[, ]|correction[: ,]|i meant|what i really want is)\b", re.I)
_DECLINE = re.compile(r"\b(?:let['’]s skip|i['’]d rather not|don['’]t want to (?:discuss|share))\b", re.I)
_PRIVACY = re.compile(r"\b(?:leave|keep|remove|hide|don['’]t (?:put|include|mention|share)).{0,120}\bboard\b", re.I)


def conversation_context(notes: dict, transcript: list[dict]) -> dict:
    covered = []
    corrections = []
    declined = []
    privacy = []
    for turn in transcript[-200:]:
        if turn.get("interrupted"):
            continue
        text = turn.get("text", "")
        if turn.get("role") == "hero" and len(covered) < len(CONCEPTS):
            key, pattern = CONCEPTS[len(covered)]
            if pattern.search(text):
                covered.append(key)
        elif turn.get("role") == "user":
            if _CORRECTION.search(text):
                corrections.append(text[:500])
            if _DECLINE.search(text):
                declined.append(text[:350])
            if _PRIVACY.search(text):
                privacy.append(text[:350])
    return {
        "answered_prompts": [key for key, answered in notes.items() if answered],
        "skipped_prompts": [key for key, answered in notes.items() if not answered],
        "concepts_observed_in_order": covered,
        "latest_corrections": corrections[-5:],
        "declined_topics": declined[-5:],
        "privacy_requests": privacy[-5:],
    }
