"""Resolve user-authored naming choices and publication exclusions before synthesis."""

from dataclasses import dataclass
import re
from typing import Any

from questionnaire import SUPPORT_ANSWER_KEYS


# Code-level PII backstop (independent of model/prompt compliance) — strips emails, phone numbers,
# and street addresses before any board/email content is published. Applied in clean_text() so it
# covers every call site (user_name, questionnaire, user_turns, and the final board dict).
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
# Requires 2+ separator-delimited digit groups so a bare figure like "1200000" (revenue, savings
# target) never matches — real phone numbers are written with separators, plain quantities aren't.
_PHONE = re.compile(
    r"(?<!\d)(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?)?\d{2,5}(?:[\s.-]\d{2,5}){1,4}(?!\d)"
)
_STREET_ADDRESS = re.compile(
    r"\b\d{1,5}[A-Za-z]?\s+(?:[A-Za-z0-9]+\s){0,5}"
    r"(?:street|st|road|rd|avenue|ave|lane|ln|drive|dr|block|sector|nagar|colony|apartment|apt|flat)\b",
    re.I,
)


def _looks_like_phone(match: re.Match) -> bool:
    digits = re.sub(r"\D", "", match[0])
    return 7 <= len(digits) <= 15


def scrub_pii(text: str) -> str:
    """Strip emails, phone numbers, and street addresses from free text."""
    text = _EMAIL.sub("[omitted]", text)
    text = _STREET_ADDRESS.sub("[omitted]", text)
    text = _PHONE.sub(lambda m: "[omitted]" if _looks_like_phone(m) else m[0], text)
    return text


_RELATION = r"best friend|friend|brother|sister|mother|father|mom|dad|partner|husband|wife|son|daughter|mentor|colleague|cousin|bhai|behen"
_ROLE_REFERENCE = re.compile(rf"\b(?:my|mere|mera|meri)\s+({_RELATION})\b", re.I)
_PRIVACY_ACTION = re.compile(
    r"\b(?:keep|leave|take|remove|omit|hide|exclude|do not|don['’]?t|never|no names?|without|mat)\b",
    re.I,
)
_PRIVACY_CONTEXT = re.compile(r"\b(?:board|public|publish|show|include|mention|share|use|rakh\w*|likh\w*|dikh\w*)\b", re.I)
_HINDI_BOARD_EXCLUSION = re.compile(
    r"(?:\b(?:board|बोर्ड)\b.{0,120}(?:\bmat\s+(?:likh|dikha|rakh|daal|share)|मत\s*(?:लिख|दिखा|रख|डाल))"
    r"|(?:\bmat\s+(?:likh|dikha|rakh|daal|share)|मत\s*(?:लिख|दिखा|रख|डाल)).{0,120}\b(?:board|बोर्ड)\b)",
    re.I,
)
_NAME_WORD = r"[A-Z][\w’'-]+"
_ROLE_AND_NAME = re.compile(rf"\b((?i:my\s+({_RELATION}))\s+)({_NAME_WORD})\b")
_NAME_CORRECTION = re.compile(r"\b(?:actually|correction|i meant|i said|spelled|spelt|not)\b", re.I)
_NAMED_PERSON = re.compile(rf"\b({_NAME_WORD}(?:\s+{_NAME_WORD}){{0,2}})\b")
_NAME_PREFIXES = {
    "i", "my", "please", "for", "keep", "leave", "remove", "hide", "omit",
    "don't", "do", "on", "off", "the", "in", "this", "her", "his", "name",
}
_SAME_ROLE = {"bhai": "brother", "behen": "sister", "mom": "mother", "dad": "father"}
_CHOSEN_NAME = re.compile(
    r"\b(?:(?:(?:i|i['’]d|i would|i['’]ll|i will|let['’]s|please)\s+)?call\s+"
    r"(?:that version of me|my future[- ]self|her|him|them|myself)|"
    r"my (?:future[- ]self|character)(?:'s)? (?:name is|name should be)|"
    r"(?:her|his|their|the character['’]s) name (?:is|should be))\s*[:,-]?\s*(.+)",
    re.I,
)
_PROPOSED_NAME = re.compile(
    r"(?:\b(?:how about|what about|shall we call (?:her|him|them|that version of you))\s+"
    r"[\"“]?([^?.!\n]+))",
    re.I,
)
_NAME_READBACK = re.compile(
    r"\bfor (?:your|the) board[,]?\s+i heard[:,\s]*[\"“‘']?(.+?)"
    r"[.?!,\"”’'\s]*\bdid i get (?:that|the name|it) right\b",
    re.I | re.S,
)
_ACCEPT_NAME = re.compile(
    r"^(?:(?:yes|yeah)[, ]+)?(?:let['’]s use (?:that(?: name)?|it)|that(?:['’]s| is) (?:the name|perfect)|"
    r"that works|keep that name|i (?:love|like) (?:that name|it))\b",
    re.I,
)
_CONFIRM_READBACK = re.compile(
    r"(?:yes|yeah|yep|correct|exactly|right)(?:[, ]+(?:that(?:['’]s| is) (?:exactly )?(?:right|correct|it|the name)"
    r"|you got it(?: right)?|exactly|correct))?|that(?:['’]s| is) (?:right|correct|it|the name)",
    re.I,
)


def _sentences(text: str) -> list[str]:
    return re.split(r"(?<=[.!?])\s*|\n+", text)


def _canonical_role(role: str) -> str:
    role = role.casefold()
    return _SAME_ROLE.get(role, role)


def use_written_support_names(written: str, spoken: list[str]) -> list[str]:
    """Prefer a typed spelling for a near-match of the same relative's name."""
    names = {}
    for match in _ROLE_AND_NAME.finditer(written):
        names.setdefault(_canonical_role(match[2]), set()).add(match[3])

    def use_written_name(match: re.Match) -> str:
        candidates = names.get(_canonical_role(match[2]), set())
        if len(candidates) != 1:
            return match[0]
        name = next(iter(candidates))
        heard = match[3]
        if len(name) == len(heard) >= 4 and sum(a != b for a, b in zip(name.casefold(), heard.casefold())) <= 1:
            return match[1] + name
        return match[0]

    return [line if _NAME_CORRECTION.search(line) else _ROLE_AND_NAME.sub(use_written_name, line) for line in spoken]


def _person_names(text: str) -> set[str]:
    names = set()
    for match in _NAMED_PERSON.finditer(text):
        words = match[1].split()
        while words and words[0].casefold().replace("’", "'") in _NAME_PREFIXES:
            words.pop(0)
        if words:
            names.add(" ".join(words))
    return names


def _role_names(role: str, sources: list[str]) -> set[str]:
    spellings = [role, *(name for name, canonical in _SAME_ROLE.items() if canonical == role)]
    relation = "|".join(spellings)
    after = re.compile(
        rf"\b(?:my|mere|mera|meri)\s+(?:{relation})\b(?:['’]s name is|\s+named|\s+called|[:,])?\s+"
        rf"(?-i:({_NAME_WORD}(?:\s+{_NAME_WORD}){{0,2}}))\b", re.I,
    )
    before = re.compile(rf"({_NAME_WORD}(?:\s+{_NAME_WORD}){{0,2}}),\s+(?i:my\s+(?:{relation})\b)")
    lowercase = re.compile(
        rf"\bmy\s+(?:{relation})\s+([a-z]{{2,}})(?=\s+(?:would|will|helped|said|says)\b|\s*[.!?,]|$)", re.I,
    )
    matches = {match[1] for line in sources for pattern in (after, before, lowercase) for match in pattern.finditer(line)}
    matches = {match for match in matches if match.casefold() not in {
        "who", "also", "and", "wanted", "named", "called", "is", "was", "would", "will",
    }}
    return {word for match in matches for word in (match, *match.split()) if word.casefold() not in _NAME_PREFIXES}


@dataclass(frozen=True)
class BoardPrivacy:
    aliases: dict[str, str]
    omitted_roles: tuple[str, ...]
    omit_support: bool = False
    unresolved_exclusion: bool = False

    def clean_text(self, text: str) -> str:
        text = scrub_pii(text)
        omitted = tuple(re.compile(rf"\b{re.escape(role)}\b", re.I) for role in self.omitted_roles)
        if omitted:
            text = " ".join(line for line in _sentences_with_punctuation(text) if not any(
                pattern.search(line) for pattern in omitted
            ))
        for alias, role in sorted(self.aliases.items(), key=lambda item: -len(item[0])):
            token = rf"(?<!\w){re.escape(alias)}(?!\w)"
            if role:
                text = re.sub(rf"\b(my\s+{re.escape(role)})\s+{token}", r"\1", text, flags=re.I)
            text = re.sub(token, f"my {role}" if role else "someone I trust", text, flags=re.I)
        return text

    def clean(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.clean_text(value)
        if isinstance(value, dict):
            return {key: self.clean(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.clean(item) for item in value]
        return value


def _sentences_with_punctuation(text: str) -> list[str]:
    return re.split(r"(?<=[.!?])\s+|\n+", text)


def board_privacy(questionnaire: dict, user_turns: list[str]) -> BoardPrivacy:
    sources = [value for value in questionnaire.values() if isinstance(value, str)] + user_turns
    support_aliases = {
        alias for key in SUPPORT_ANSWER_KEYS
        for name in _person_names(str(questionnaire.get(key) or ""))
        for alias in (name, *name.split())
    }
    requests = [
        line for text in sources for line in _sentences(text)
        if _PRIVACY_ACTION.search(line) and _PRIVACY_CONTEXT.search(line)
    ]
    aliases = {}
    omitted = set()
    omit_support = False
    unresolved_exclusion = any(_HINDI_BOARD_EXCLUSION.search(line) for line in sources)
    for request in requests:
        roles = {_canonical_role(match[1]) for match in _ROLE_REFERENCE.finditer(request)}
        names_only = bool(re.search(r"\b(?:names?|naam)\b", request, re.I))
        for role in roles:
            role_names = _role_names(role, sources)
            if not names_only:
                omitted.add(role)
            if not role_names:
                omit_support = True
                for alias in support_aliases:
                    aliases.setdefault(alias, "")
                continue
            for name in role_names:
                if not names_only or name not in aliases:
                    aliases[name] = role if names_only else ""
        if not roles and names_only and re.search(r"\b(?:no|any|all|people['’]s|everyone['’]s)\b", request, re.I):
            omit_support = True
            aliases.update({alias: "" for alias in support_aliases})
        elif not roles:
            # A directly named exclusion is valid even if the questionnaire never mentioned the person.
            target = re.search(
                r"^\s*(?:please\s+)?(?:keep|leave|remove|hide|omit|exclude|(?:do not|don['’]t)\s+"
                r"(?:put|include|mention|show|use|share|publish|print|reveal|export))\s+"
                r"(.+?)(?:\s+(?:off|from|on|in)\s+(?:the |my )?board|$)", request, re.I,
            )
            if target:
                names = _person_names(target[1])
                if not names and re.search(r"\bboard\b", request, re.I):
                    unresolved_exclusion = True
                for name in names:
                    aliases.update({part: "" for part in (name, *name.split())})
    return BoardPrivacy(aliases, tuple(sorted(omitted)), omit_support, unresolved_exclusion)


def chosen_character_name(transcript: list[dict]) -> str:
    selected = proposal = readback = ""
    for turn in transcript:
        if turn.get("interrupted"):
            proposal = readback = ""
            continue
        text = turn.get("text") or ""
        if turn.get("role") == "hero":
            match = _NAME_READBACK.search(text)
            readback = _name_candidate(match[1]) if match else ""
            match = _PROPOSED_NAME.search(text) if not readback else None
            proposal = _name_candidate(match[1]) if match else ""
            continue
        if turn.get("role") != "user":
            continue
        for line in _sentences(text):
            match = _CHOSEN_NAME.search(line)
            candidate = _name_candidate(match[1]) if match else ""
            if candidate:
                # A fresh choice replaces the old one only after Hero reads it back.
                selected = ""
            elif readback and (
                _CONFIRM_READBACK.fullmatch(line.strip(" .!?")) or _ACCEPT_NAME.search(line.strip())
            ):
                selected = readback
            elif proposal and _ACCEPT_NAME.search(line.strip()):
                selected = proposal
        proposal = readback = ""
    return selected


def _name_candidate(value: str) -> str:
    name = re.split(r"[,;]|\s+(?:and|but)\s+(?:i|we|please)\b", value, maxsplit=1, flags=re.I)[0]
    name = " ".join(name.split()).strip(' .,:;"“”')
    if not name or len(name) > 70 or name.casefold() in {"that", "that name", "this", "it"}:
        return ""
    # Speech recognition supplies casing, even though the words came from the user.
    connectors = {"a", "an", "and", "at", "by", "for", "from", "in", "of", "on", "the", "to", "with"}
    words = name.split()
    return " ".join(
        word.lower() if index and word.lower() in connectors else
        word[:1].upper() + word[1:] if word.islower() else word
        for index, word in enumerate(words)
    )
