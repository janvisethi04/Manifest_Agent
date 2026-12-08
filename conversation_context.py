"""Bounded observations from server-held conversation turns."""

import re

CONCEPTS = (
    ("time_compression", re.compile(r"\b(?:time compression|compress(?:ing)? time|shorten the distance)\b", re.I)),
    ("character_economics", re.compile(r"\b(?:character economics|invest\w* in that version of yourself)\b", re.I)),
    ("builder_and_dreamer", re.compile(r"\b(?:builder.{0,100}dreamer|dreamer.{0,100}builder)\b", re.I)),
)
_CORRECTION = re.compile(r"\b(?:actually[,\s]+(?:i|we|my|our)\b|correction(?=[: ,])|i meant\b|what i really want is\b)", re.I)
_DECLINE = re.compile(r"\b(?:let['’]s skip|i['’]d rather not|don['’]t want to (?:discuss|share))\b", re.I)
_PRIVACY = re.compile(r"\b(?:leave|keep|remove|hide|don['’]t (?:put|include|mention|share)).{0,120}\bboard\b", re.I)
_GOAL = re.compile(r"\b(?:i want to|my (?:dream|goal) is|i hope to|i(?:'d| would) like to|mera sapna|main chaht[ai])\b", re.I)
_HELP = re.compile(r"\b(?:can you help|how (?:can|should) i|where do i start|i need help|mujhe madad)\b", re.I)
_SUGGESTION = re.compile(r"\b(?:you could|you might try|one step would be|we could start)\b", re.I)

REFLECTION_INTENTS = {
    "name": re.compile(r"\b(?:what should i call you|what (?:is|was) your name|what name do you (?:go by|prefer))\b", re.I),
    "start_2026": re.compile(r"\b(?:how (?:did|was) (?:your )?2026 (?:start|begin)|how did you (?:start|begin) 2026)\b", re.I),
    "july_2026": re.compile(r"\bwhat happened (?:to you )?in july\b", re.I),
    "ritual_2026": re.compile(r"\b(?:what (?:daily )?(?:habit|ritual) (?:carried|helped|grounded) you|what kept you grounded)\b", re.I),
    "gift_2026": re.compile(r"\bwhat (?:gift|lesson) (?:did 2026 give you|are you taking from 2026)\b", re.I),
    "roar_2027": re.compile(r"\b(?:what(?:'s| is) your (?:dream|vision|goal) for 2027|what do you want (?:to achieve )?in 2027)\b", re.I),
}


def conversation_context(notes: dict, transcript: list[dict]) -> dict:
    covered = []
    corrections = []
    declined = []
    privacy = []
    evidence = []
    covered_reflections = set(notes)
    start = max(0, len(transcript) - 200)
    for index, turn in enumerate(transcript[start:], start=start):
        if turn.get("interrupted"):
            continue
        text = turn.get("text", "")
        if turn.get("role") == "hero":
            if len(covered) < len(CONCEPTS):
                key, pattern = CONCEPTS[len(covered)]
                if pattern.search(text):
                    covered.append(key)
                    evidence.append({"kind": "concept_observed", "turn": index, "intent": key})
            for intent, pattern in REFLECTION_INTENTS.items():
                if intent in covered_reflections and pattern.search(text):
                    evidence.append({"kind": "possible_repeated_intent", "turn": index, "intent": intent})
            if _SUGGESTION.search(text):
                evidence.append({"kind": "suggestion_offered", "turn": index, "quote": text[:280]})
        elif turn.get("role") == "user":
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
    return {
        "answered_prompts": [key for key, answered in notes.items() if answered],
        "skipped_prompts": [key for key, answered in notes.items() if not answered],
        "concepts_observed_in_order": covered,
        "latest_corrections": corrections[-5:],
        "declined_topics": declined[-5:],
        "privacy_requests": privacy[-5:],
        "turn_evidence": evidence[-20:],
    }
