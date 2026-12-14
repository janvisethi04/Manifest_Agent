"""Render already-sanitized board content into a single high-resolution poster PNG using a real
browser engine (Playwright/Chromium), instead of laying out many small Miro sticky-note objects by
hand.

This module is a pure rendering layer — it takes plain, already-sanitized strings/tuples and knows
nothing about questionnaires, transcripts, privacy rules, or dynamic_sections. All of that logic
stays exactly where it already lives (extract_manifestation_board / BOARD_PROMPT / miro_board.py's
_goal_cards), so the accuracy/privacy/correction rules are untouched. Keeping this one-directional
(miro_board.py imports this module, never the reverse) avoids any circular import.

_build_html itself takes a single board_data dict (user_name, character_name, affirmation,
dynamic_sections) and renders straight from it — nothing here is ever hardcoded per-user; every
board is driven entirely by whatever board_data the caller hands in. render_board_poster assembles
that dict from its own (title_text, character_text, affirmation_text, cards) keyword arguments so
callers (miro_board.py) don't need to change how they call it.
"""
import base64
import math
import re
from html import escape
from pathlib import Path
from typing import Any, Dict, List, Tuple

from playwright.sync_api import sync_playwright

ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
CAVEAT_FONT_PATH = ASSETS_DIR / "Caveat-Bold.ttf"
BODY_FONT_PATH = ASSETS_DIR / "PatrickHand-Regular.ttf"
# Editorial pairing used for each note's own heading/body (the handwritten Caveat/PatrickHand pair
# above stays on the header banner and the affirmation note, which keep their scrapbook voice).
CARD_SERIF_FONT_PATH = ASSETS_DIR / "PlayfairDisplay-Bold.ttf"
CARD_SANS_FONT_PATH = ASSETS_DIR / "Inter-Regular.ttf"

CORK_BACKGROUND = "#8A5A3B"
HEADER_PAPER = "#F6EFE2"
AFFIRMATION_COLOR = "#FDE05C"
CARD_COLORS = ("#FADBE8", "#D9F0DA", "#E2DAF2", "#FBE8A6")
PIN_COLORS = ("#E2574C", "#F4C64C", "#4C8BE2", "#4CAF6E")
INK = "#3B2F2F"
BORDER = "#C9A989"
WOOD_FRAME_DARK = "#5A3A22"
WOOD_FRAME_LIGHT = "#8A5A33"
DEFAULT_SUBTITLE = "A Year of Becoming"

# Fixed 3:2 framed-canvas size (not a growth target anymore — the frame/cork area is a hard
# boundary; note height is solved via CSS grid fr-rows so content always fills it, see _build_html).
POSTER_WIDTH = 1800
POSTER_HEIGHT = 1200
FRAME_THICKNESS = 46

# Small, deterministic per-note tilts so the collage reads as handmade rather than printed, while
# staying well within each note's own padding so a rotated corner never visually clips against a
# neighbor or the page edge (box size is unaffected by transform, only its rendered position).
TILTS = (-1.5, 1.5, -1.3, 1.6, -1.6, 1.3, -1.4, 1.5)


def _pushpin_svg(color: str) -> str:
    return f"""<svg class="pin" width="34" height="34" viewBox="0 0 34 34">
      <ellipse cx="17" cy="30" rx="7" ry="2.4" fill="#000" opacity="0.18"/>
      <circle cx="17" cy="15" r="11" fill="{color}"/>
      <circle cx="13.5" cy="11.5" r="3.4" fill="#ffffff" opacity="0.55"/>
      <circle cx="17" cy="15" r="11" fill="none" stroke="#00000022" stroke-width="1"/>
    </svg>"""


def _heart_svg(size: int = 26, color: str = "#D9697A") -> str:
    return (
        f'<svg class="heart" width="{size}" height="{size}" viewBox="0 0 32 29">'
        f'<path d="M16 28 C 3 19, 0 12, 4 7 C 8 2, 15 3, 16 9 C 17 3, 24 2, 28 7 '
        f'C 32 12, 29 19, 16 28 Z" fill="{color}"/></svg>'
    )


def _sparkle_svg(size: int = 30, color: str = "#D9A94C") -> str:
    return (
        f'<svg class="sparkle" width="{size}" height="{size}" viewBox="0 0 24 24">'
        f'<path d="M12 0 L14 10 L24 12 L14 14 L12 24 L10 14 L0 12 L10 10 Z" fill="{color}"/></svg>'
    )


# Rich library of 15 distinct, colorful editorial flat-vector SVGs (plus a neutral "abstract"
# fallback below), one per life-theme, each sized to sit inside a corner ".art" box on a note
# (see .art / .art svg). mountains/runner/studio/books/moon keep the exact full-bleed markup from
# an earlier revision (including their own preserveAspectRatio="xMidYMax slice"); the rest use a
# plain 160x90 viewBox scaled by the surrounding box via CSS, which is simpler for a small corner
# composition that doesn't need edge-to-edge cropping.
_SCENIC_SVGS = {
    # mountains / travel
    "mountains": """<svg viewBox="0 0 400 180" preserveAspectRatio="xMidYMax slice" style="width:100%;height:100%;display:block">
  <circle cx="320" cy="45" r="24" fill="#F3D393"/>
  <path d="M0 140 L90 75 L165 125 L255 60 L350 130 L400 100 L400 180 L0 180 Z" fill="#8C99AD"/>
  <path d="M0 155 L110 100 L210 145 L300 85 L400 140 L400 180 L0 180 Z" fill="#46546D"/>
  <path d="M0 165 Q120 140 240 165 T400 155 L400 180 L0 180 Z" fill="#1D2B44"/>
  <path d="M165 180 Q180 155 225 148 Q245 144 235 136" stroke="#E9DFCE" stroke-width="8" fill="none" stroke-linecap="round"/>
  <rect x="195" y="146" width="12" height="7" rx="2" fill="#B85328"/>
</svg>""",
    # running / fitness
    "runner": """<svg viewBox="0 0 400 160" preserveAspectRatio="xMidYMax slice" style="width:100%;height:100%;display:block">
  <circle cx="290" cy="42" r="22" fill="#E5A93B"/>
  <path d="M0 130 Q200 100 400 130" stroke="#D99B78" stroke-width="3" fill="none"/>
  <path d="M0 148 Q200 118 400 148" stroke="#D99B78" stroke-width="3" fill="none"/>
  <circle cx="230" cy="64" r="9" fill="#FAF6EE"/>
  <path d="M230 75 L224 102 L205 125 M224 102 L246 118 M230 82 L210 92 M230 82 L250 88" stroke="#FAF6EE" stroke-width="5" stroke-linecap="round" fill="none"/>
</svg>""",
    # studio / career (lit windows)
    "studio": """<svg viewBox="0 0 400 160" preserveAspectRatio="xMidYMax slice" style="width:100%;height:100%;display:block">
  <rect x="210" y="20" width="160" height="140" rx="4" fill="#2A3A57"/>
  <rect x="228" y="38" width="24" height="24" rx="2" fill="#E5A93B"/>
  <rect x="268" y="38" width="24" height="24" rx="2" fill="#5D6B82"/>
  <rect x="308" y="38" width="24" height="24" rx="2" fill="#E5A93B"/>
  <rect x="228" y="76" width="24" height="24" rx="2" fill="#5D6B82"/>
  <rect x="268" y="76" width="24" height="24" rx="2" fill="#E5A93B"/>
  <rect x="308" y="76" width="24" height="24" rx="2" fill="#5D6B82"/>
</svg>""",
    # books / learning
    "books": """<svg viewBox="0 0 400 160" preserveAspectRatio="xMidYMax slice" style="width:100%;height:100%;display:block">
  <rect x="220" y="128" width="110" height="16" rx="3" fill="#46546D"/>
  <rect x="232" y="110" width="95" height="16" rx="3" fill="#5A6E4E"/>
  <rect x="225" y="92" width="102" height="16" rx="3" fill="#B85328"/>
  <line x1="210" y1="68" x2="345" y2="38" stroke="#7A4B2A" stroke-width="7" stroke-linecap="round"/>
</svg>""",
    # moon / calm / mindfulness
    "moon": """<svg viewBox="0 0 400 160" preserveAspectRatio="xMidYMax slice" style="width:100%;height:100%;display:block">
  <circle cx="315" cy="52" r="24" fill="#FAF6EE"/>
  <circle cx="326" cy="48" r="21" fill="#1D2B44"/>
  <circle cx="240" cy="42" r="2.5" fill="#FAF6EE"/>
  <circle cx="275" cy="82" r="2" fill="#FAF6EE"/>
  <circle cx="355" cy="95" r="2.5" fill="#FAF6EE"/>
</svg>""",
    # family / home
    "family": """<svg viewBox="0 0 160 90" xmlns="http://www.w3.org/2000/svg">
        <circle cx="130" cy="16" r="9" fill="#F4C64C"/>
        <path d="M30 80 V46 L60 26 L90 46 V80 Z" fill="#D9A769"/>
        <path d="M24 46 L60 20 L96 46 Z" fill="#B9794A"/>
        <rect x="52" y="58" width="16" height="22" fill="#7A5438"/>
        <rect x="36" y="50" width="12" height="12" fill="#E8D7B8"/>
        <circle cx="118" cy="68" r="9" fill="#E2574C"/>
        <circle cx="132" cy="72" r="6" fill="#F4A4A4"/>
        <rect x="0" y="80" width="160" height="10" fill="#B9D6A8"/>
      </svg>""",
    # sunrise / fresh-start / calendar
    "sunrise": """<svg viewBox="0 0 160 90" xmlns="http://www.w3.org/2000/svg">
        <circle cx="80" cy="54" r="22" fill="#F4C64C"/>
        <path d="M80 18 V28 M80 80 V90 M44 54 H34 M126 54 H136 M53 27 L46 20 M107 27 L114 20"
          stroke="#F4C64C" stroke-width="4" stroke-linecap="round"/>
        <path d="M0 80 H160" stroke="#8FBB86" stroke-width="10"/>
        <rect x="108" y="10" width="34" height="30" rx="3" fill="#F6EFE2" stroke="#C9A989" stroke-width="2"/>
        <rect x="108" y="10" width="34" height="9" fill="#E2574C"/>
        <circle cx="117" cy="28" r="2.4" fill="#C9A989"/>
        <circle cx="125" cy="28" r="2.4" fill="#C9A989"/>
        <circle cx="133" cy="28" r="2.4" fill="#C9A989"/>
      </svg>""",
    # wealth / growth (finance)
    "wealth": """<svg viewBox="0 0 160 90" xmlns="http://www.w3.org/2000/svg">
        <rect x="18" y="56" width="20" height="30" rx="2" fill="#9BC8A0"/>
        <rect x="46" y="42" width="20" height="44" rx="2" fill="#5A6E4E"/>
        <rect x="74" y="26" width="20" height="60" rx="2" fill="#B85328"/>
        <circle cx="122" cy="30" r="18" fill="#E5A93B"/>
        <path d="M122 22 V38 M115 30 H129" stroke="#7A4B2A" stroke-width="3" stroke-linecap="round"/>
        <path d="M84 36 Q90 20 100 24" stroke="#5A6E4E" stroke-width="3" fill="none" stroke-linecap="round"/>
      </svg>""",
    # creative / art
    "art": """<svg viewBox="0 0 160 90" xmlns="http://www.w3.org/2000/svg">
        <path d="M30 50 A40 32 0 1 1 100 76 Q92 70 96 62 Q100 54 112 56 A40 32 0 0 1 30 50 Z" fill="#F6EFE2" stroke="#C9A989" stroke-width="2"/>
        <circle cx="48" cy="42" r="6" fill="#B85328"/>
        <circle cx="66" cy="34" r="6" fill="#5A6E4E"/>
        <circle cx="84" cy="38" r="6" fill="#4C8BE2"/>
        <circle cx="94" cy="52" r="6" fill="#E5A93B"/>
        <path d="M118 30 L140 8" stroke="#7A4B2A" stroke-width="7" stroke-linecap="round"/>
        <path d="M112 36 L118 30 L124 36 Z" fill="#B85328"/>
      </svg>""",
    # food / cooking
    "food": """<svg viewBox="0 0 160 90" xmlns="http://www.w3.org/2000/svg">
        <circle cx="70" cy="58" r="30" fill="#F6EFE2" stroke="#C9A989" stroke-width="3"/>
        <circle cx="70" cy="58" r="18" fill="none" stroke="#C9A989" stroke-width="2"/>
        <path d="M118 30 V58 M112 30 V46 M124 30 V46 M112 46 Q118 50 124 46" stroke="#46546D" stroke-width="3" fill="none" stroke-linecap="round"/>
        <path d="M140 30 V58 M140 30 Q134 34 140 40 Q146 44 140 48" stroke="#46546D" stroke-width="3" fill="none" stroke-linecap="round"/>
        <path d="M50 22 Q46 14 52 8 M64 22 Q60 12 66 6 M78 22 Q74 14 80 8" stroke="#D99B78" stroke-width="3" fill="none" stroke-linecap="round"/>
      </svg>""",
    # nature / land
    "nature": """<svg viewBox="0 0 160 90" xmlns="http://www.w3.org/2000/svg">
        <path d="M0 80 Q40 55 80 72 T160 68 V90 H0 Z" fill="#B9D6A8"/>
        <rect x="112" y="48" width="8" height="32" fill="#7A5438"/>
        <circle cx="116" cy="38" r="22" fill="#5A6E4E"/>
        <circle cx="96" cy="50" r="13" fill="#6FA06A"/>
        <circle cx="136" cy="52" r="13" fill="#6FA06A"/>
        <path d="M30 70 Q36 58 46 60 Q40 68 30 70 Z" fill="#6FA06A"/>
      </svg>""",
    # ocean / water travel
    "ocean": """<svg viewBox="0 0 160 90" xmlns="http://www.w3.org/2000/svg">
        <circle cx="128" cy="24" r="16" fill="#F4C64C"/>
        <path d="M60 80 L60 40 L92 58 Z" fill="#F6EFE2" stroke="#C9A989" stroke-width="2"/>
        <path d="M44 80 V66 L108 66 V80 Z" fill="#B85328"/>
        <path d="M0 80 Q20 70 40 80 T80 80 T120 80 T160 80 V90 H0 Z" fill="#4C8BE2"/>
        <path d="M0 68 Q20 60 40 68 T80 68 T120 68 T160 68" stroke="#DCE6EC" stroke-width="3" fill="none"/>
      </svg>""",
    # music
    "music": """<svg viewBox="0 0 160 90" xmlns="http://www.w3.org/2000/svg">
        <circle cx="34" cy="66" r="12" fill="#B85328"/>
        <circle cx="96" cy="74" r="12" fill="#5A6E4E"/>
        <path d="M46 66 V22 L112 10 V62" stroke="#46546D" stroke-width="5" fill="none" stroke-linecap="round"/>
        <path d="M46 34 L112 22" stroke="#46546D" stroke-width="5" fill="none" stroke-linecap="round"/>
        <circle cx="132" cy="26" r="14" fill="#E5A93B"/>
      </svg>""",
    # friendship / people
    "friendship": """<svg viewBox="0 0 160 90" xmlns="http://www.w3.org/2000/svg">
        <circle cx="62" cy="34" r="16" fill="#D99B78"/>
        <path d="M30 82 C30 58 46 50 62 50 C78 50 94 58 94 82 Z" fill="#B85328"/>
        <circle cx="106" cy="40" r="14" fill="#8C99AD"/>
        <path d="M78 84 C78 64 92 56 106 56 C120 56 134 64 134 84 Z" fill="#46546D"/>
        <path d="M82 20 C84 12 94 10 97 17 C100 10 110 12 111 20 C112 28 97 36 97 36 C97 36 81 28 82 20 Z" fill="#E2574C"/>
      </svg>""",
    # journal / reflection
    "journal": """<svg viewBox="0 0 160 90" xmlns="http://www.w3.org/2000/svg">
        <path d="M20 20 Q50 10 78 20 V78 Q50 68 20 78 Z" fill="#F6EFE2" stroke="#C9A989" stroke-width="2"/>
        <path d="M136 20 Q106 10 78 20 V78 Q106 68 136 78 Z" fill="#F6EFE2" stroke="#C9A989" stroke-width="2"/>
        <path d="M30 34 H62 M30 46 H60 M30 58 H56" stroke="#C9A989" stroke-width="3" stroke-linecap="round"/>
        <path d="M118 22 L140 2" stroke="#7A4B2A" stroke-width="6" stroke-linecap="round"/>
        <path d="M112 28 L118 22 L124 28 Z" fill="#B85328"/>
      </svg>""",
}
# Neutral editorial fallback used only when a card's own text matches none of the 15 themes above
# — a warm abstract composition rather than reusing (and thus misrepresenting) a literal scene.
_ABSTRACT_SCENIC = """<svg viewBox="0 0 160 90" xmlns="http://www.w3.org/2000/svg">
    <circle cx="40" cy="54" r="26" fill="#E9DFCE"/>
    <circle cx="86" cy="36" r="20" fill="#DCE6EC"/>
    <circle cx="124" cy="62" r="16" fill="#F3D393"/>
    <path d="M0 84 Q80 70 160 84 V90 H0 Z" fill="#C9A989"/>
  </svg>"""
_DEFAULT_SCENIC = "abstract"

# Fixed rotation order used only as a fallback source of *distinct* themes once a card's preferred
# theme is already taken on this board — "abstract" sits last since it's meant to appear at most
# once (a second non-matching card should get a real theme instead of repeating the generic one).
_SCENIC_THEME_ORDER = (
    "mountains", "runner", "studio", "books", "moon", "family", "sunrise", "wealth", "art",
    "food", "nature", "ocean", "music", "friendship", "journal", "abstract",
)

# Checked in order against a card's own heading+content text; first match wins, so a more specific
# theme outranks a broader one if a card happens to mention both. This is only the *preferred*
# theme per card — _assign_scenic_themes below re-resolves collisions so no two cards on the same
# board ever end up with the same illustration.
_SCENIC_KEYWORDS = (
    ("books", r"\b(?:book|read|reading|learn|study|studying|studied|course|podcast)\w*\b"),
    ("music", r"\b(?:music|song|sing|singing|playlist|instrument|guitar|piano|concert)\w*\b"),
    ("art", r"\b(?:paint|painting|draw|drawing|sketch|creative|canvas|craft|artistic|art)\w*\b"),
    ("food", r"\b(?:cook|cooking|recipe|kitchen|meal|food|bake|baking|dinner)\w*\b"),
    ("studio", r"\b(?:studio|construct|workshop|renovat|coworking|office space|design(?:ing)?|"
               r"hir(?:e|ing)|contractor|employ\w*|team|colleague|staff|job|career|work(?:ing)?|"
               r"company|client)\w*\b"),
    ("wealth", r"\b(?:money|financ|invest|saving|savings|budget|income|wealth|salary|business|"
               r"revenue|profit)\w*\b"),
    ("runner", r"\b(?:run|running|fitness|health|gym|workout|exercise|marathon|train(?:ing)?|strength|body)\w*\b"),
    ("ocean", r"\b(?:beach|ocean|sea|sail|swim|swimming|surf|island)\w*\b"),
    ("nature", r"\b(?:garden|gardening|plant|tree|outdoors|forest|land|nature)\w*\b"),
    ("mountains", r"\b(?:travel|trip|journey|mountain|hike|hiking|explore|adventure|abroad|wander|vision)\w*\b"),
    ("family", r"\b(?:famil|kid|child|parent|home)\w*\b"),
    ("friendship", r"\b(?:friend|partner|relationship|people|together|loved?)\w*\b"),
    ("journal", r"\b(?:journal|diary|gratitude|notebook)\w*\b"),
    ("moon", r"\b(?:mind|mindset|calm|rest|sleep|peace|reflect|meditat|clarity|quiet|still(?:ness)?)\w*\b"),
    ("sunrise", r"\b(?:grow|growth|progress|step|goal|plan|courage|habit|calendar|schedule|year|new)\w*\b"),
)


def _match_scenic(heading: str, detail: str) -> str:
    text = f"{heading} {detail}"
    for theme, pattern in _SCENIC_KEYWORDS:
        if re.search(pattern, text, re.I):
            return theme
    return _DEFAULT_SCENIC


def _assign_scenic_themes(cards: List[Tuple[str, str]]) -> List[str]:
    """One theme per card, keyword-matched where possible but never repeated on the same board
    while a distinct theme remains available. A card whose preferred theme is already taken gets
    the next not-yet-used theme (fixed rotation order) instead; only once every one of the 16
    themes is in use does a board with more cards than that start reusing them, round-robin, since
    at that point a true one-theme-per-card board is no longer possible."""
    preferred = [_match_scenic(title, detail) for title, detail in cards]
    used: List[str] = []
    assigned: List[str] = []
    for theme in preferred:
        if theme not in used:
            pick = theme
        else:
            pick = next((candidate for candidate in _SCENIC_THEME_ORDER if candidate not in used), None)
            if pick is None:
                pick = _SCENIC_THEME_ORDER[len(assigned) % len(_SCENIC_THEME_ORDER)]
        assigned.append(pick)
        used.append(pick)
    return assigned


def _scenic_svg(theme: str) -> str:
    return _SCENIC_SVGS.get(theme, _ABSTRACT_SCENIC)


def _note_html(title: str, detail: str, color: str, tilt: float, pin_color: str, theme: str, span: int = 1) -> str:
    span_style = f" grid-column: span {span};" if span > 1 else ""
    return (
        f'<div class="note" style="background:{color}; transform: rotate({tilt}deg);{span_style}">'
        f'{_pushpin_svg(pin_color)}'
        f'<div class="art">{_scenic_svg(theme)}</div>'
        f'<div class="note-text">'
        f'<div class="note-title">{escape(title)}</div>'
        f'<div class="note-body">{escape(detail)}</div>'
        f'</div>'
        f"</div>"
    )


def _font_data_uri(path: Path) -> str:
    # Chromium refuses file:// font loads on a page set via set_content (a different-origin
    # restriction, not a permissions issue) — embedding the font inline sidesteps that entirely.
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:font/ttf;base64,{encoded}"


def _trailing_span(num_cards: int, rows: int, affirmation_cells: frozenset) -> int:
    """How many grid columns the last note should span so a trailing, less-than-full last row
    (e.g. 7 notes + 1 affirmation leaving one lone note in row 3) stretches to fill the row instead
    of leaving bare cork showing. 1 (no stretch) whenever the row is already full or the only gap
    would overlap a cell the affirmation itself already occupies (affirmation_cells has more than
    one entry when it's spanning multiple columns, e.g. the 5-total-note balance case)."""
    slots = [i for i in range(rows * 3) if i not in affirmation_cells][:num_cards]
    if not slots:
        return 1
    last_slot = slots[-1]
    row, col = divmod(last_slot, 3)
    row_cells = range(row * 3, row * 3 + 3)
    # Cells to the right of the last note, in its row, that nothing else (a note or the
    # affirmation) occupies.
    free_right = [c for c in row_cells if c % 3 > col and c not in affirmation_cells and c not in slots]
    if len(free_right) != (2 - col):
        return 1  # something else (the affirmation) sits in the gap — don't span over it
    return 1 + len(free_right)


def _notes_html(cards: List[Tuple[str, str]], rows: int, affirmation_cells: frozenset) -> str:
    span = _trailing_span(len(cards), rows, affirmation_cells)
    themes = _assign_scenic_themes(cards)
    return "".join(
        _note_html(
            title, detail,
            CARD_COLORS[index % len(CARD_COLORS)],
            TILTS[index % len(TILTS)],
            PIN_COLORS[index % len(PIN_COLORS)],
            themes[index],
            span=span if index == len(cards) - 1 else 1,
        )
        for index, (title, detail) in enumerate(cards)
    )


def _build_html(board_data: Dict[str, Any]) -> str:
    """Renders straight from board_data — user_name, character_name, affirmation, and
    dynamic_sections (0-7 {"heading", "content"} dicts) — so every board is unique to whoever it
    was generated for. Nothing here is ever a hardcoded sample name or sentence; an empty/missing
    field just falls back to a generic label (e.g. "Your", the default subtitle)."""
    user_name = (board_data.get("user_name") or "").strip() or "Your"
    character_name = (board_data.get("character_name") or "").strip()
    affirmation_text = (board_data.get("affirmation") or "").strip()
    dynamic_sections = board_data.get("dynamic_sections") or []
    cards: List[Tuple[str, str]] = [
        (str(section.get("heading") or "").strip(), str(section.get("content") or "").strip())
        for section in dynamic_sections
        if section.get("heading") and section.get("content")
    ]

    title_text = user_name if "Manifest" in user_name else f"{user_name}’s Manifest 2027"
    subtitle_text = character_name or DEFAULT_SUBTITLE

    caveat_uri = _font_data_uri(CAVEAT_FONT_PATH)
    body_uri = _font_data_uri(BODY_FONT_PATH)
    serif_uri = _font_data_uri(CARD_SERIF_FONT_PATH)
    sans_uri = _font_data_uri(CARD_SANS_FONT_PATH)

    # Place the affirmation note in the middle row of column 2 of the 3-column grid, so the
    # surrounding pastel notes balance it on every side rather than pushing it to one edge.
    rows = max(1, math.ceil((len(cards) + 1) / 3))
    middle_row = rows // 2 + 1
    affirmation_col = 2  # 1-based CSS grid-column

    # Special case: exactly 4 notes + 1 affirmation (5 total) fills a 3x2 grid with one cell of
    # slack left over after 4 single-cell notes. Rather than stretching the last note over that
    # gap, the affirmation itself spans 2 columns in the final row, so there's no empty corner and
    # the affirmation reads as the deliberately bigger, bottom-right anchor of the board.
    if len(cards) == 4:
        affirmation_row = rows
        affirmation_span = 2
    else:
        affirmation_row = middle_row
        affirmation_span = 1
    affirmation_start = (affirmation_row - 1) * 3 + (affirmation_col - 1)
    affirmation_cells = frozenset(range(affirmation_start, affirmation_start + affirmation_span))
    affirmation_grid_column = (
        f"{affirmation_col} / span {affirmation_span}" if affirmation_span > 1 else str(affirmation_col)
    )
    notes_markup = _notes_html(cards, rows, affirmation_cells)

    return f"""<html><head><style>
      @font-face {{ font-family: 'Caveat'; src: url('{caveat_uri}') format('truetype'); font-weight: 700; }}
      @font-face {{ font-family: 'PatrickHand'; src: url('{body_uri}') format('truetype'); font-weight: 400; }}
      @font-face {{ font-family: 'PlayfairDisplay'; src: url('{serif_uri}') format('truetype'); font-weight: 700; }}
      @font-face {{ font-family: 'Inter'; src: url('{sans_uri}') format('truetype'); font-weight: 400; }}
      * {{ box-sizing: border-box; margin: 0; padding: 0; }}
      html, body {{ width: {POSTER_WIDTH}px; height: {POSTER_HEIGHT}px; overflow: hidden; }}
      body {{
        font-family: 'PatrickHand', 'Segoe UI', sans-serif; color: {INK};
      }}
      /* Outer warm wooden frame — a hard 3:2 boundary the cork canvas sits inside, never grown past. */
      .frame {{
        width: {POSTER_WIDTH}px; height: {POSTER_HEIGHT}px; padding: {FRAME_THICKNESS}px;
        background:
          repeating-linear-gradient(115deg, rgba(0,0,0,0.08) 0 3px, transparent 3px 9px),
          linear-gradient(135deg, {WOOD_FRAME_LIGHT} 0%, {WOOD_FRAME_DARK} 55%, {WOOD_FRAME_LIGHT} 100%);
        box-shadow: inset 0 0 0 4px rgba(0,0,0,0.25), 0 0 40px rgba(0,0,0,0.5);
      }}
      .board {{
        width: 100%; height: 100%; border-radius: 4px;
        background-color: {CORK_BACKGROUND};
        background-image:
          radial-gradient(circle at 15% 20%, rgba(0,0,0,0.10) 0, transparent 3px),
          radial-gradient(circle at 65% 45%, rgba(0,0,0,0.10) 0, transparent 3px),
          radial-gradient(circle at 40% 80%, rgba(0,0,0,0.10) 0, transparent 3px),
          radial-gradient(circle at 85% 15%, rgba(0,0,0,0.08) 0, transparent 3px),
          radial-gradient(circle at 25% 60%, rgba(0,0,0,0.08) 0, transparent 3px),
          repeating-linear-gradient(0deg, rgba(0,0,0,0.05) 0 2px, transparent 2px 7px),
          repeating-linear-gradient(90deg, rgba(255,255,255,0.03) 0 2px, transparent 2px 9px);
        background-size: 70px 70px, 90px 90px, 80px 80px, 110px 110px, 95px 95px, auto, auto;
        box-shadow: inset 0 0 50px rgba(0,0,0,0.35);
        display: flex; flex-direction: column; align-items: center; padding: 34px 40px 36px;
      }}
      .header-wrap {{ position: relative; margin-bottom: 26px; flex: none; }}
      .header {{
        background: {HEADER_PAPER}; padding: 18px 46px; text-align: center;
        transform: rotate(-1deg);
        clip-path: polygon(
          1% 6%, 8% 1%, 20% 4%, 33% 0%, 48% 3%, 60% 0%, 74% 4%, 88% 1%, 99% 5%,
          97% 40%, 100% 60%, 96% 78%, 99% 94%, 86% 99%, 70% 96%, 55% 100%,
          40% 97%, 25% 100%, 10% 96%, 2% 92%
        );
        box-shadow: 0 10px 26px rgba(0,0,0,0.35);
      }}
      .header .pin {{ position: absolute; top: -16px; left: 50%; transform: translateX(-50%); }}
      .doodle-left {{ position: absolute; left: -36px; top: 10px; }}
      .doodle-right {{ position: absolute; right: -34px; bottom: 6px; }}
      .title {{ font-family: 'Caveat', cursive; font-weight: 700; font-size: 64px; line-height: 1.05; }}
      .subtitle {{
        font-family: 'Caveat', cursive; font-weight: 700; font-size: 28px; margin-top: 4px;
        text-decoration: underline; text-decoration-color: {BORDER}; text-underline-offset: 5px;
      }}
      /* Tight 3-column collage that fills the remaining board height evenly: fr-sized rows mean
         every note stretches to a full, tall tile instead of a thin strip hugging its own text,
         and dense packing + small gaps keep the canvas from ever showing big empty gaps. */
      .grid {{
        width: 100%; flex: 1; min-height: 0; display: grid;
        grid-template-columns: repeat(3, 1fr);
        grid-template-rows: repeat({rows}, 1fr);
        grid-auto-flow: row dense; gap: 22px 22px; align-items: stretch;
      }}
      .affirmation {{
        grid-column: {affirmation_grid_column}; grid-row: {affirmation_row};
        position: relative; background: {AFFIRMATION_COLOR}; border: 3px solid {BORDER};
        border-radius: 10px; padding: 24px 28px; text-align: center; z-index: 2;
        transform: rotate(-1.2deg);
        box-shadow: 0 16px 34px rgba(0,0,0,0.32);
        display: flex; flex-direction: column; justify-content: center; overflow: hidden;
      }}
      .affirmation .pin {{ position: absolute; top: -17px; left: 50%; transform: translateX(-50%); }}
      .affirmation .heart {{ position: absolute; right: 14px; bottom: 12px; }}
      /* Wrapped together so the autofit pass (see render_board_poster) can shrink label+text as
         one unit without the label and the sentence drifting out of proportion with each other. */
      .affirmation-fit {{ display: flex; flex-direction: column; min-height: 0; }}
      .affirmation-label {{
        font-family: 'Caveat', cursive; font-weight: 700; font-size: 26px; margin-bottom: 10px;
        text-decoration: underline; text-decoration-color: {BORDER}; text-underline-offset: 5px;
        flex: none;
      }}
      .affirmation-text {{ font-size: 26px; line-height: 1.35; }}
      .note {{
        position: relative; border: 2px solid {BORDER}; border-radius: 6px; padding: 22px 24px 18px;
        display: flex; flex-direction: column; justify-content: flex-start;
        box-shadow: 0 10px 22px rgba(0,0,0,0.26); overflow: hidden;
      }}
      .note .pin {{ position: absolute; top: -15px; left: 50%; transform: translateX(-50%); z-index: 2; }}
      /* Short, punchy copy (capped upstream to ~18-25 words / 2 lines) fills the note's entire
         content box above the background illustration (z-index 1 vs. the art's z-index 0).
         flex:1 (not a fixed max-height) means it claims the note's full available height, so the
         autofit pass (see render_board_poster) always has the most room possible to shrink into
         before anything could be clipped by this element's own overflow:hidden. */
      .note-text {{
        position: relative; z-index: 1; flex: 1 1 auto; display: flex; flex-direction: column; gap: 8px;
        min-height: 0; overflow: hidden; text-align: left; align-items: flex-start;
      }}
      /* Editorial pairing: crisp serif heading over clean sans-serif body, both anchored top-left
         (the handwritten Caveat/PatrickHand voice stays on the header banner + affirmation note). */
      .note-title {{
        font-family: 'PlayfairDisplay', Georgia, serif; font-weight: 700; font-size: 26px; flex: none;
        line-height: 1.2; text-align: left;
      }}
      .note-body {{
        font-family: 'Inter', 'Segoe UI', sans-serif;
        font-size: 22px; line-height: 1.4; overflow-wrap: break-word; text-align: left;
        -webkit-font-smoothing: antialiased; text-rendering: optimizeLegibility;
      }}
      /* Colorful editorial illustration filling the note's entire background at a very soft
         opacity, behind the text layer (z-index 0 vs. the text's z-index 1) — a subtle textured
         backdrop rather than a competing corner graphic, so it never reduces text readability. */
      .art {{
        position: absolute; inset: 0; z-index: 0; opacity: 0.14; pointer-events: none;
      }}
      .art svg {{ width: 100%; height: 100%; display: block; }}
    </style></head><body>
      <div class="frame"><div class="board">
        <div class="header-wrap">
          <div class="header">
            {_pushpin_svg(PIN_COLORS[0])}
            <div class="doodle-left">{_sparkle_svg(28)}</div>
            <div class="title">{escape(title_text)}</div>
            <div class="subtitle">{escape(subtitle_text)}</div>
            <div class="doodle-right">{_heart_svg(24)}</div>
          </div>
        </div>
        <div class="grid">
          {notes_markup}
          <div class="affirmation">
            {_pushpin_svg(PIN_COLORS[2])}
            <div class="affirmation-fit">
              <div class="affirmation-label">My 2027 Affirmation</div>
              <div class="affirmation-text">{escape(affirmation_text)}</div>
            </div>
            {_heart_svg(22)}
          </div>
        </div>
      </div></div>
    </body></html>"""


# Shrinks font-size on any element whose content overflows its box, one pixel at a time, down to
# a readable floor — run after fonts are loaded and before the screenshot so neither a note's text
# nor the affirmation sentence is ever clipped at the bottom, however long the underlying copy is.
_AUTOFIT_JS = """
() => {
  const shrink = (el, minPx) => {
    if (!el) return;
    let size = parseFloat(getComputedStyle(el).fontSize);
    let guard = 0;
    while (el.scrollHeight > el.clientHeight + 1 && size > minPx && guard < 60) {
      size -= 1;
      el.style.fontSize = size + 'px';
      guard += 1;
    }
  };
  document.querySelectorAll('.note-text').forEach((el) => shrink(el, 15));
  document.querySelectorAll('.affirmation-fit').forEach((el) => shrink(el, 16));
}
"""


def render_board_poster(
    *, title_text: str, character_text: str, affirmation_text: str, cards: List[Tuple[str, str]],
) -> bytes:
    """Render the poster to PNG bytes. Assembles a board_data dict from these keyword arguments
    (so existing callers don't need to change) and hands it straight to _build_html, which does
    all the actual per-user rendering. The canvas is a hard fixed 3:2 frame (POSTER_WIDTH x
    POSTER_HEIGHT) — note count never grows the page; the grid's fr-sized rows stretch notes to
    fill that fixed area evenly instead (see _build_html), so we capture the exact viewport rather
    than a full-page (growing) screenshot."""
    board_data = {
        "user_name": title_text,
        "character_name": character_text,
        "affirmation": affirmation_text,
        "dynamic_sections": [{"heading": title, "content": detail} for title, detail in cards],
    }
    html = _build_html(board_data)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": POSTER_WIDTH, "height": POSTER_HEIGHT})
            page.set_content(html, wait_until="load")
            # set_content's "load" doesn't wait for @font-face downloads, so without this the
            # screenshot races the font and silently falls back to a serif font for the title.
            page.evaluate("document.fonts.ready")
            # Auto-shrinks any note/affirmation text that would otherwise overflow and get clipped
            # by the note's own overflow:hidden — must run after fonts are ready (accurate text
            # metrics) and before the screenshot.
            page.evaluate(_AUTOFIT_JS)
            return page.screenshot(type="png", full_page=False)
        finally:
            browser.close()
