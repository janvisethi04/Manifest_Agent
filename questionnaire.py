"""Keep usable questionnaire answers without guessing what the user meant."""

import re
from collections.abc import Mapping


SUPPORT_ANSWER_KEYS = ("thankful_before_july", "thankful_after_july", "people_support")

_WORDS = re.compile(r"[^\W\d_]+", re.UNICODE)
_CONSONANT_RUN = re.compile(r"[b-df-hj-np-tv-xz]{6}", re.IGNORECASE)
_KEYBOARD_FRAGMENTS = re.compile(r"asd|sdf|dfg|fgh|hjk|jkl|qwe|zxc|vbn")
_KEYBOARD_ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm")
_KEYBOARD_RUNS = {
    row[start:start + 4]
    for row in _KEYBOARD_ROWS
    for start in range(len(row) - 3)
}
_KEYBOARD_RUNS |= {run[::-1] for run in _KEYBOARD_RUNS}
_UNANSWERED = re.compile(
    r"(?:not yet|n/?a|unknown|tbd|pending|unsure|"
    r"(?:i )?(?:do not|don['’]t) (?:know|want to (?:answer|say|share)(?:\b.*)?)|"
    r"i(?:['’]m| am) not sure(?: yet)?|(?:let['’]s |please )?skip(?: this(?: one)?| it)?)[ .!?…]*",
    re.I,
)


def _is_keyboard_noise(word: str) -> bool:
    # Keep names, non-Latin scripts, and short acronyms as possible answers.
    if not word.isascii() or len(word) < 4:
        return False
    lower = word.lower()
    if any(run in lower for run in _KEYBOARD_RUNS):
        return True
    if len(set(lower)) == 1 or len(_KEYBOARD_FRAGMENTS.findall(lower)) >= 2:
        return True
    return len(word) >= 7 and bool(_CONSONANT_RUN.search(word))


def usable_questionnaire(answers: Mapping[str, object] | None) -> dict[str, str]:
    """Drop obvious keyboard noise while keeping short and multilingual answers."""
    if not isinstance(answers, Mapping):
        return {}

    usable = {}
    for key, answer in answers.items():
        if not isinstance(answer, str):
            continue
        answer = answer.strip()
        cleaned = _WORDS.sub(
            lambda match: "" if _is_keyboard_noise(match[0]) else match[0],
            answer,
        )
        if cleaned != answer:
            cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip(" \t\n,;–—/")
        if any(char.isalnum() for char in cleaned) and not _UNANSWERED.fullmatch(cleaned):
            usable[key] = cleaned
    return usable
