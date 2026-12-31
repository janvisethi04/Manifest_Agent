
def _clean_board_text(val: str) -> str:
    t = (val or "").strip()
    if t.lower().rstrip(".!") in {"nothing", "none", "n/a", "na", "no", "nil"}:
        return ""
    return t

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

Visual style: an "Editorial Bento" vision board — warm paper background, Fraunces display serif for
headings paired with Inter for body copy, an asymmetric bento grid of tall/wide/square borderless
cards (one of seven bold editorial colors each) around a top-center MANIFEST 2027 hero card, each
card carrying a topic-matched, full-opacity flat-vector illustration tucked into its bottom-right
corner so it never competes with the top-left text column.
"""
import base64
import json
import logging
import re
import subprocess
import zlib
from html import escape
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from playwright.sync_api import sync_playwright

logger = logging.getLogger(__name__)

ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
# Fraunces-Bold.ttf is actually the full upright variable family (wght 100-900, opsz 9-144) despite
# its filename — its default named instance just happens to be Black. Fraunces-Italic.ttf is the
# matching italic variable family (same axes), fetched separately since Google Fonts ships upright
# and italic as two distinct variable files.
FRAUNCES_FONT_PATH = ASSETS_DIR / "Fraunces-Bold.ttf"
FRAUNCES_ITALIC_FONT_PATH = ASSETS_DIR / "Fraunces-Italic.ttf"
# Inter-Regular.ttf / Inter-SemiBold.ttf are mislabeled EOT files, not real TTFs (fail to parse as
# fonts) — Inter-Variable.ttf is the only genuine TTF here, and its wght axis (100-900) already
# covers both the 400 and 700 weights this module needs, so one @font-face entry is enough.
INTER_FONT_PATH = ASSETS_DIR / "Inter-Variable.ttf"

# Fixed 1456x819 editorial canvas (not a growth target — a hard boundary; card height is solved via
# the bento grid's explicit row/col spans so content always fills it, see _grid_rect/_bento_layout).
POSTER_WIDTH = 1456
POSTER_HEIGHT = 819

BG = "#efe6d6"
INK = "#2b241c"
MUTED = "#857a6c"
ACCENT = "#b5532a"

# Exact bold, borderless editorial palette — (background, text color) pairs, picked per card so dark
# backgrounds always pair with the cream text and light backgrounds always pair with the ink text.
NAVY = "#1f2749"
TERRACOTTA = "#b5532a"
MUSTARD = "#e3a23a"
SAGE = "#5d6e50"
SKY = "#dce5ec"
SAND = "#f7e3c4"
CREAM = "#fbf6ed"
CARD_PALETTE = (
    (NAVY, CREAM),
    (TERRACOTTA, CREAM),
    (MUSTARD, INK),
    (SAGE, CREAM),
    (SKY, INK),
    (SAND, INK),
    (CREAM, INK),
)
CARD_RADIUS = 22

HEADER_HEIGHT = 108
GRID_GAP = 20
MARGIN_X = 56
MARGIN_BOTTOM = 40
# The bento grid itself: 4 columns wide, 3 rows tall (12 units). The hero (MANIFEST 2027 +
# affirmation) card sits as a compact 2x2 block in the top-left corner of the grid, same as any
# other bento card, instead of a full-width banner; any dynamic cards fill the remaining L-shaped
# area (top-right 2x2 + the full bottom row) — see _BENTO_TEMPLATES.
GRID_COLS = 4
GRID_ROWS = 3
HERO_COLSPAN = 2
HERO_ROWSPAN = 2


def _heart_svg(size: int = 22, color: str = "#D9697A") -> str:
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 32 29">'
        f'<path d="M16 28 C 3 19, 0 12, 4 7 C 8 2, 15 3, 16 9 C 17 3, 24 2, 28 7 '
        f'C 32 12, 29 19, 16 28 Z" fill="{color}"/></svg>'
    )


def _sparkle_svg(size: int = 22, color: str = ACCENT) -> str:
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24">'
        f'<path d="M12 0 L14 10 L24 12 L14 14 L12 24 L10 14 L0 12 L10 10 Z" fill="{color}"/></svg>'
    )


# Rich library of flat-vector, multi-layer editorial illustrations, one per life-theme, each a
# self-contained <svg viewBox="0 0 200 120"> so it can be nested directly inside the poster's root
# <svg> (no foreignObject needed for pure vector shapes) and scaled into any card's illustration box.
_SCENIC_SVGS = {
    # travel / mountains / trip
    "mountains": """<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg">
      <circle cx="158" cy="26" r="13" fill="#F3D393"/>
      <path d="M0 86 L46 46 L84 74 L128 36 L176 80 L200 62 L200 120 L0 120 Z" fill="#8C99AD"/>
      <path d="M0 96 L56 60 L106 90 L150 52 L200 86 L200 120 L0 120 Z" fill="#46546D"/>
      <path d="M0 104 Q60 90 120 104 T200 98 L200 120 L0 120 Z" fill="#1D2B44"/>
      <path d="M84 120 Q92 106 112 102 Q122 100 117 95" stroke="#E9DFCE" stroke-width="4" fill="none" stroke-linecap="round"/>
    </svg>""",
    # running / fitness / health
    "runner": """<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg">
      <circle cx="146" cy="28" r="12" fill="#E5A93B"/>
      <path d="M0 96 Q100 80 200 96" stroke="#D99B78" stroke-width="2.4" fill="none"/>
      <path d="M0 108 Q100 92 200 108" stroke="#D99B78" stroke-width="2.4" fill="none"/>
      <circle cx="114" cy="42" r="7" fill="#FAF6EE"/>
      <path d="M114 50 L110 68 L98 82 M110 68 L124 78 M114 56 L102 62 M114 56 L128 60"
        stroke="#FAF6EE" stroke-width="4" stroke-linecap="round" fill="none"/>
    </svg>""",
    # career / studio / team / hiring
    "studio": """<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg">
      <rect x="104" y="12" width="84" height="100" rx="4" fill="#2A3A57"/>
      <rect x="116" y="26" width="16" height="16" rx="2" fill="#E5A93B"/>
      <rect x="140" y="26" width="16" height="16" rx="2" fill="#5D6B82"/>
      <rect x="164" y="26" width="16" height="16" rx="2" fill="#E5A93B"/>
      <rect x="116" y="52" width="16" height="16" rx="2" fill="#5D6B82"/>
      <rect x="140" y="52" width="16" height="16" rx="2" fill="#E5A93B"/>
      <rect x="164" y="52" width="16" height="16" rx="2" fill="#5D6B82"/>
      <rect x="116" y="78" width="16" height="16" rx="2" fill="#E5A93B"/>
      <rect x="140" y="78" width="16" height="16" rx="2" fill="#5D6B82"/>
    </svg>""",
    # books / reading / learning
    "books": """<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg">
      <rect x="108" y="92" width="76" height="12" rx="2" fill="#46546D"/>
      <rect x="118" y="78" width="66" height="12" rx="2" fill="#5A6E4E"/>
      <rect x="112" y="64" width="70" height="12" rx="2" fill="#B85328"/>
      <line x1="100" y1="48" x2="194" y2="26" stroke="#7A4B2A" stroke-width="5" stroke-linecap="round"/>
    </svg>""",
    # mind / calm / morning / stillness
    "moon": """<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg">
      <circle cx="156" cy="36" r="16" fill="#FAF6EE"/>
      <circle cx="164" cy="32" r="14" fill="#EFE6D6"/>
      <circle cx="110" cy="28" r="1.8" fill="#C9A989"/>
      <circle cx="132" cy="56" r="1.4" fill="#C9A989"/>
      <circle cx="176" cy="64" r="1.8" fill="#C9A989"/>
    </svg>""",
    # family / home
    "family": """<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg">
      <circle cx="162" cy="22" r="11" fill="#F4C64C"/>
      <path d="M38 106 V62 L76 36 L114 62 V106 Z" fill="#D9A769"/>
      <path d="M30 62 L76 30 L122 62 Z" fill="#B9794A"/>
      <rect x="66" y="78" width="20" height="28" fill="#7A5438"/>
      <rect x="46" y="68" width="14" height="14" fill="#E8D7B8"/>
      <circle cx="148" cy="88" r="11" fill="#E2574C"/>
      <circle cx="166" cy="94" r="7" fill="#F4A4A4"/>
    </svg>""",
    # fresh start / growth / goals / calendar
    "sunrise": """<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg">
      <circle cx="100" cy="68" r="26" fill="#F4C64C"/>
      <path d="M100 24 V36 M100 100 V112 M56 68 H44 M156 68 H168 M64 36 L56 28 M136 36 L144 28"
        stroke="#F4C64C" stroke-width="4" stroke-linecap="round"/>
      <path d="M0 100 H200" stroke="#8FBB86" stroke-width="10"/>
      <rect x="136" y="12" width="40" height="34" rx="3" fill="#F6EFE2" stroke="#C9A989" stroke-width="2"/>
      <rect x="136" y="12" width="40" height="10" fill="#E2574C"/>
    </svg>""",
    # money / fund / savings / wealth
    "wealth": """<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg">
      <rect x="20" y="72" width="22" height="36" rx="2" fill="#9BC8A0"/>
      <rect x="52" y="54" width="22" height="54" rx="2" fill="#5A6E4E"/>
      <rect x="84" y="32" width="22" height="76" rx="2" fill="#B85328"/>
      <circle cx="154" cy="36" r="20" fill="#E5A93B"/>
      <path d="M154 26 V46 M146 36 H162" stroke="#7A4B2A" stroke-width="3" stroke-linecap="round"/>
      <path d="M110 46 Q118 26 132 32" stroke="#5A6E4E" stroke-width="3" fill="none" stroke-linecap="round"/>
    </svg>""",
    # creative / art
    "art": """<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg">
      <path d="M30 62 A48 38 0 1 1 118 94 Q108 86 113 76 Q118 66 132 68 A48 38 0 0 1 30 62 Z" fill="#F6EFE2" stroke="#C9A989" stroke-width="2"/>
      <circle cx="52" cy="52" r="7" fill="#B85328"/>
      <circle cx="74" cy="42" r="7" fill="#5A6E4E"/>
      <circle cx="96" cy="47" r="7" fill="#4C8BE2"/>
      <circle cx="108" cy="64" r="7" fill="#E5A93B"/>
      <path d="M140 34 L166 6" stroke="#7A4B2A" stroke-width="6" stroke-linecap="round"/>
    </svg>""",
    # food / cooking
    "food": """<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg">
      <circle cx="86" cy="72" r="34" fill="#F6EFE2" stroke="#C9A989" stroke-width="3"/>
      <circle cx="86" cy="72" r="20" fill="none" stroke="#C9A989" stroke-width="2"/>
      <path d="M146 34 V70 M139 34 V52 M153 34 V52 M139 52 Q146 57 153 52" stroke="#46546D" stroke-width="3" fill="none" stroke-linecap="round"/>
      <path d="M174 34 V70 M174 34 Q167 39 174 46 Q181 50 174 55" stroke="#46546D" stroke-width="3" fill="none" stroke-linecap="round"/>
    </svg>""",
    # nature / outdoors
    "nature": """<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg">
      <path d="M0 100 Q50 70 100 92 T200 86 V120 H0 Z" fill="#B9D6A8"/>
      <rect x="140" y="60" width="10" height="40" fill="#7A5438"/>
      <circle cx="145" cy="48" r="26" fill="#5A6E4E"/>
      <circle cx="120" cy="62" r="16" fill="#6FA06A"/>
      <circle cx="170" cy="64" r="16" fill="#6FA06A"/>
    </svg>""",
    # beach / ocean / water travel
    "ocean": """<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg">
      <circle cx="160" cy="30" r="18" fill="#F4C64C"/>
      <path d="M75 100 L75 50 L115 72 Z" fill="#F6EFE2" stroke="#C9A989" stroke-width="2"/>
      <path d="M55 100 V82 L135 82 V100 Z" fill="#B85328"/>
      <path d="M0 100 Q25 88 50 100 T100 100 T150 100 T200 100 V120 H0 Z" fill="#4C8BE2"/>
      <path d="M0 86 Q25 76 50 86 T100 86 T150 86 T200 86" stroke="#DCE6EC" stroke-width="3" fill="none"/>
    </svg>""",
    # music
    "music": """<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg">
      <circle cx="42" cy="88" r="15" fill="#B85328"/>
      <circle cx="120" cy="98" r="15" fill="#5A6E4E"/>
      <path d="M57 88 V28 L135 14 V82" stroke="#46546D" stroke-width="5" fill="none" stroke-linecap="round"/>
      <path d="M57 44 L135 30" stroke="#46546D" stroke-width="5" fill="none" stroke-linecap="round"/>
      <circle cx="164" cy="34" r="17" fill="#E5A93B"/>
    </svg>""",
    # friendship / people / relationships
    "friendship": """<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg">
      <circle cx="78" cy="44" r="20" fill="#D99B78"/>
      <path d="M38 108 C38 78 58 68 78 68 C98 68 118 78 118 108 Z" fill="#B85328"/>
      <circle cx="132" cy="52" r="17" fill="#8C99AD"/>
      <path d="M98 110 C98 85 115 75 132 75 C149 75 166 85 166 110 Z" fill="#46546D"/>
      <path d="M102 24 C104 14 117 12 120 20 C123 12 136 14 137 24 C138 34 120 44 120 44 C120 44 101 34 102 24 Z" fill="#E2574C"/>
    </svg>""",
    # journal / reflection / gratitude
    "journal": """<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg">
      <path d="M24 26 Q62 12 98 26 V98 Q62 86 24 98 Z" fill="#F6EFE2" stroke="#C9A989" stroke-width="2"/>
      <path d="M172 26 Q134 12 98 26 V98 Q134 86 172 98 Z" fill="#F6EFE2" stroke="#C9A989" stroke-width="2"/>
      <path d="M36 44 H78 M36 58 H76 M36 72 H70" stroke="#C9A989" stroke-width="3" stroke-linecap="round"/>
    </svg>""",
}
_ABSTRACT_SCENIC = """<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg">
    <circle cx="48" cy="72" r="32" fill="#E9DFCE"/>
    <circle cx="106" cy="48" r="24" fill="#DCE6EC"/>
    <circle cx="154" cy="82" r="20" fill="#F3D393"/>
    <path d="M0 112 Q100 94 200 112 V120 H0 Z" fill="#C9A989"/>
  </svg>"""
_DEFAULT_SCENIC = "abstract"

_SCENIC_THEME_ORDER = (
    "mountains", "runner", "studio", "books", "moon", "family", "sunrise", "wealth", "art",
    "food", "nature", "ocean", "music", "friendship", "journal", "abstract",
)

# Checked in order against a card's own heading+content text; first match wins, so more specific /
# higher-priority themes outrank broader ones when a card happens to mention more than one — in
# particular "family"/"home" outranks "mountains"/"travel", which in turn outranks "food"/"cooking".
# _assign_scenic_themes below re-resolves collisions so no two cards on the same board ever end up
# with the same illustration.
_SCENIC_KEYWORDS = (
    ("family", r"\b(?:famil|kid|child|parent|home)\w*\b"),
    ("mountains", r"\b(?:travel|trip|journey|mountain|hike|hiking|explore|adventure|abroad|wander|vision)\w*\b"),
    ("food", r"\b(?:cook|cooking|recipe|kitchen|meal|food|bake|baking|dinner)\w*\b"),
    ("wealth", r"\b(?:money|financ|invest|saving|savings|fund(?:ing)?|budget|income|wealth|salary|"
               r"business|revenue|profit)\w*\b"),
    # Deliberately no bare "work"/"company"/"client" here — those are too generic and were
    # stealing matches from more specific themes (e.g. "wealth") elsewhere in a card's text.
    ("studio", r"\b(?:studio|construct|workshop|renovat|coworking|office space|design(?:ing)?|"
               r"hir(?:e|ing)|contractor|employ\w*|team|colleague|staff|job|career)\w*\b"),
    ("books", r"\b(?:book|read|reading|learn|study|studying|studied|course|podcast)\w*\b"),
    ("music", r"\b(?:music|songs?|sings?|singing|sang|sung|playlists?|instruments?|guitars?|pianos?|concerts?)\b"),
    ("art", r"\b(?:paint|painting|draw|drawing|sketch|creative|canvas|craft|artistic|art)\w*\b"),
    ("runner", r"\b(?:run|running|fitness|health|gym|workout|exercise|marathon|train(?:ing)?|strength|body)\w*\b"),
    ("ocean", r"\b(?:beach|ocean|sea|sail|swim|swimming|surf|island)\w*\b"),
    ("nature", r"\b(?:garden|gardening|plant|tree|outdoors|forest|land|nature)\w*\b"),
    ("moon", r"\b(?:mind|mindset|calm|rest|sleep|peace|reflect|meditat|clarity|quiet|still(?:ness)?|morning)\w*\b"),
    ("sunrise", r"\b(?:grow|growth|progress|step|goal|plan|courage|habit|calendar|schedule|year|new)\w*\b"),
    ("friendship", r"\b(?:friend|partner|relationship|people|together|loved?)\w*\b"),
    ("journal", r"\b(?:journal|diary|gratitude|notebook)\w*\b"),
)


def _match_scenic(heading: str, detail: str) -> str:
    text = f"{heading} {detail}"
    for theme, pattern in _SCENIC_KEYWORDS:
        if re.search(pattern, text, re.I):
            return theme
    return _DEFAULT_SCENIC


def _assign_scenic_themes(cards: List[Tuple[str, str]]) -> List[str]:
    """One theme per card, keyword-matched where possible but never repeated on the same board while
    a distinct theme remains available (fixed rotation order), only reusing once every theme is in
    use (more cards than themes)."""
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


def _font_data_uri(path: Path) -> str:
    # Chromium refuses file:// font loads on a page set via set_content (a different-origin
    # restriction, not a permissions issue) — embedding the font inline sidesteps that entirely.
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:font/ttf;base64,{encoded}"


def _font_face_css() -> str:
    """The @font-face block both the Python-built HTML and the Claude-generated SVG wrapper share,
    so 'Fraunces'/'Inter' font-family references actually resolve to the real embedded variable
    fonts rather than silently falling back to a generic serif/sans-serif in either render path.
    Each @font-face covers its full weight range (100-900) via the variable font's wght axis, so a
    single entry per style serves every weight the CSS below asks for — 500 for headings/MANIFEST/
    2027 (never the font's own heavy default instance), 700 for bold Inter labels, etc."""
    fraunces_uri = _font_data_uri(FRAUNCES_FONT_PATH)
    fraunces_italic_uri = _font_data_uri(FRAUNCES_ITALIC_FONT_PATH)
    inter_uri = _font_data_uri(INTER_FONT_PATH)
    return f"""
      @font-face {{ font-family: 'Fraunces'; src: url('{fraunces_uri}') format('truetype'); font-weight: 100 900; font-style: normal; }}
      @font-face {{ font-family: 'Fraunces'; src: url('{fraunces_italic_uri}') format('truetype'); font-weight: 100 900; font-style: italic; }}
      @font-face {{ font-family: 'Inter'; src: url('{inter_uri}') format('truetype'); font-weight: 100 900; font-style: normal; }}
    """


# Hand-tuned asymmetric bento templates (col, row, colspan, rowspan), absolute within the GRID_COLS
# x GRID_ROWS (4x3) grid, keyed by dynamic-card count — each one an exact tiling of the area left
# over once the hero's block is removed (the hero is a wide 2x3 left half for count==1, otherwise a
# compact 2x2 top-left block leaving the top-right 2x2 plus the full bottom row), mixing tall/wide/
# square shapes for visual variety so no card ever ends up in a single skinny row and nothing is ever
# left as a dead empty gap.
_BENTO_TEMPLATES: Dict[int, List[Tuple[int, int, int, int]]] = {
    1: [(2, 0, 2, 3)],
    2: [(2, 0, 2, 2), (0, 2, 4, 1)],
    3: [(2, 0, 2, 2), (0, 2, 2, 1), (2, 2, 2, 1)],
    4: [(2, 0, 2, 1), (2, 1, 2, 1), (0, 2, 2, 1), (2, 2, 2, 1)],
    5: [(2, 0, 1, 1), (3, 0, 1, 1), (2, 1, 1, 1), (3, 1, 1, 1), (0, 2, 4, 1)],
    6: [(2, 0, 1, 1), (3, 0, 1, 1), (2, 1, 1, 1), (3, 1, 1, 1), (0, 2, 2, 1), (2, 2, 2, 1)],
    7: [
        (2, 0, 1, 1), (3, 0, 1, 1), (2, 1, 1, 1), (3, 1, 1, 1),
        (0, 2, 2, 1), (2, 2, 1, 1), (3, 2, 1, 1),
    ],
    # 8 = the 7-count template with its one wide (2-col) bottom cell split into two 1x1 cells, since
    # a full 8 cards (content cards + the trailing CTA card) exactly fills all 8 free grid cells with
    # no room left for size variety.
    8: [
        (2, 0, 1, 1), (3, 0, 1, 1), (2, 1, 1, 1), (3, 1, 1, 1),
        (0, 2, 1, 1), (1, 2, 1, 1), (2, 2, 1, 1), (3, 2, 1, 1),
    ],
}


def _grid_rect(col: int, row: int, colspan: int, rowspan: int, x0: float, y0: float, w: float, h: float):
    """Pixel (x, y, width, height) for a (col, row, colspan, rowspan) cell in a GRID_COLS x
    GRID_ROWS unit grid filling the (x0, y0, w, h) area, gapped evenly in both directions."""
    col_w = (w - GRID_GAP * (GRID_COLS - 1)) / GRID_COLS
    row_h = (h - GRID_GAP * (GRID_ROWS - 1)) / GRID_ROWS
    x = x0 + col * (col_w + GRID_GAP)
    y = y0 + row * (row_h + GRID_GAP)
    width = colspan * col_w + (colspan - 1) * GRID_GAP
    height = rowspan * row_h + (rowspan - 1) * GRID_GAP
    return x, y, width, height


def _bento_layout(count: int, x0: float, y0: float, w: float, h: float):
    """(hero_rect, [card_rect, ...]) for `count` dynamic cards (0-7+). With zero cards the hero fills
    the whole grid; otherwise the hero sits as a compact 2x2 block in the top-left corner and the
    cards tile the remaining 8-unit L-shaped area with zero empty gaps. Counts beyond the hand-tuned
    templates (count > 7, which shouldn't happen per the 0-7 dynamic_sections contract, but kept as a
    safety net) fall back to a uniform row-packed grid in the leftover area instead of a bento mix."""
    if count <= 0:
        return _grid_rect(0, 0, GRID_COLS, GRID_ROWS, x0, y0, w, h), []
    # With exactly one dynamic card the hero widens to a full-height left half (a clean 2x3/2x3
    # split) instead of its usual compact 2x2 top-left corner, so the lone card never has to share
    # an L-shaped leftover region with nothing else to pair it with.
    hero_rect = (
        _grid_rect(0, 0, HERO_COLSPAN, GRID_ROWS, x0, y0, w, h)
        if count == 1
        else _grid_rect(0, 0, HERO_COLSPAN, HERO_ROWSPAN, x0, y0, w, h)
    )
    template = _BENTO_TEMPLATES.get(count)
    if template is None:
        # Safety-net fallback: pack 1x1 cells left-to-right/top-to-bottom through every grid cell
        # not covered by the hero's 2x2 block.
        hero_cells = {(c, r) for c in range(HERO_COLSPAN) for r in range(HERO_ROWSPAN)}
        open_cells = [
            (c, r) for r in range(GRID_ROWS) for c in range(GRID_COLS) if (c, r) not in hero_cells
        ]
        template = [(c, r, 1, 1) for c, r in open_cells[:count]]
    card_rects = [
        _grid_rect(col, row, colspan, rowspan, x0, y0, w, h)
        for col, row, colspan, rowspan in template
    ]
    return hero_rect, card_rects


def _card_svg(index: int, rect, title: str, detail: str, theme: str) -> str:
    x, y, w, h = rect
    bg, text_color = CARD_PALETTE[index % len(CARD_PALETTE)]
    pad = 22
    # Illustration confined to a bottom-right box at full opacity; the text column is confined to
    # the remaining top-left area (full height, narrower width) so the two never overlap. Capped to
    # an absolute size (not a flat % of card width) so narrow bento columns still leave the text
    # column enough room to wrap words cleanly instead of breaking mid-word.
    ill_w = min(w * 0.4, 110)
    ill_h = min(h * 0.55, 110)
    ill_x = x + w - ill_w
    ill_y = y + h - ill_h
    show_illustration = w >= 150
    text_w = (w - ill_w - pad - 14) if show_illustration else (w - pad)
    text_w = max(text_w, w * 0.45)
    illustration_svg = (
        f"""<g transform="translate({ill_x:.1f},{ill_y:.1f})">
          <svg width="{ill_w:.1f}" height="{ill_h:.1f}" viewBox="0 0 200 120" preserveAspectRatio="xMidYMax slice">{_scenic_svg(theme)}</svg>
        </g>""" if show_illustration else ""
    )
    # Narrow bento columns start the heading smaller so a single long word is less likely to force
    # an awkward multi-line mid-word break (the JS autofit pass still has room to shrink further).
    head_font = 25 if text_w >= 230 else (21 if text_w >= 150 else 19)
    return f"""
      <clipPath id="cardClip{index}"><rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{CARD_RADIUS}"/></clipPath>
      <g clip-path="url(#cardClip{index})">
        <rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{CARD_RADIUS}" fill="{bg}"/>
        {illustration_svg}
        <foreignObject x="{x + pad:.1f}" y="{y + pad:.1f}" width="{max(text_w, 1):.1f}" height="{max(h - 2 * pad, 1):.1f}">
          <div xmlns="http://www.w3.org/1999/xhtml" class="card-text" style="color:{text_color}">
            <div class="card-head" style="font-size:{head_font}px">{escape(title)}</div>
            <div class="card-body">{escape(detail)}</div>
          </div>
        </foreignObject>
      </g>"""


def _kw_match(txt: str, *words: str) -> bool:
    """Whole-word keyword match (word-boundary regex), not a bare substring check — so e.g. "run"
    matches "I want to run a marathon" but never matches inside "running my own studio", and "art"
    never matches inside "started" or "apartment"."""
    pattern = r"\b(?:" + "|".join(words) + r")\b"
    return bool(re.search(pattern, txt, re.I))


def _content_variant(txt: str, modulo: int) -> int:
    """Deterministic (not random — same text always maps to the same variant, across restarts and
    processes) 0..modulo-1 index derived from the card's own text, so e.g. two 'studio' cards with
    different content don't render pixel-identical illustrations."""
    return zlib.crc32(txt.encode("utf-8")) % modulo


_LIGHT_CARD_BGS = {"#d9e4ea", "#f3e7cf", "#ebe2d0", "#e2a538"}
_DARK_CARD_BGS = {"#1b2642", "#a84e2b", "#5b684b"}


def _ink(card_bg: Optional[str]) -> tuple[str, str, str]:
    """(primary, highlight, secondary) illustration ink colors guaranteed to read clearly against
    `card_bg` — every SVG builder below uses these instead of a hardcoded palette, so the same
    illustration never goes low-contrast-on-same-hue (e.g. a navy building on a navy card) or
    renders in faint translucent white that only worked on the original dark reference card.
    Light cards (sky/sand/cream/gold) get solid dark/rich ink; dark cards (navy/terracotta/olive)
    get solid bright gold/cream ink plus a deliberately *different-hue* dark secondary so shapes
    never blend into their own card's background."""
    if card_bg in _DARK_CARD_BGS:
        secondary = {"#1b2642": "#7d351b", "#a84e2b": "#233154", "#5b684b": "#233154"}.get(card_bg, "#233154")
        return "#e5a93b", "#faf6ee", secondary
    return "#1b2642", "#a84e2b", "#5b684b"


def _studio_svg(txt: str, card_bg: Optional[str] = None) -> str:
    # Standard 240x180 viewBox (same aspect ratio as every other theme builder and as the .svg-bg
    # container itself) — the previous version used a much wider 480x185 viewBox with the building
    # pushed to its right edge, so xMidYMid-slice centered-cropping into the container's near-square
    # aspect cut away most of the building, leaving only a narrow 1-column sliver of windows visible
    # ("the sparse 2-square look"). Matching the container's own aspect ratio here means the whole
    # building (with its full 3x3 window grid) renders in-frame every time, like every other theme.
    primary, highlight, secondary = _ink(card_bg)
    lit = {(i + _content_variant(txt, 9)) % 9 for i in (0, 3, 4, 7)}
    cells = []
    idx = 0
    for row in (30, 62, 94):
        for col in (156, 180, 204):
            # Fully opaque fills (not a translucent white overlay) so the building reads clearly
            # against every card background, never just the original navy-only reference card.
            fill = highlight if idx in lit else secondary
            cells.append(f'<rect x="{col}" y="{row}" width="16" height="22" fill="{fill}" />')
            idx += 1
    return (
        '<svg class="svg-bg" viewBox="0 0 240 180" preserveAspectRatio="xMidYMax slice">'
        f'<rect x="145" y="14" width="80" height="156" fill="{primary}" />'
        + "".join(cells) + "</svg>"
    )


def _contribution_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 240 180" preserveAspectRatio="xMidYMax slice">
      <rect x="145" y="118" width="76" height="40" rx="2" fill="{secondary}" />
      <rect x="180" y="158" width="6" height="22" fill="{secondary}" />
      <line x1="158" y1="132" x2="206" y2="132" stroke="{highlight}" stroke-width="2" />
      <line x1="158" y1="142" x2="195" y2="142" stroke="{highlight}" stroke-width="2" />
      <line x1="158" y1="152" x2="200" y2="152" stroke="{highlight}" stroke-width="2" />
    </svg>"""


def _fitness_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 240 380" preserveAspectRatio="xMidYMax slice">
      <circle cx="178" cy="242" r="24" fill="{primary}" />
      <path d="M 0 310 Q 130 280 240 325" fill="none" stroke="{secondary}" stroke-width="1.5" />
      <path d="M 0 332 Q 130 302 240 347" fill="none" stroke="{secondary}" stroke-width="1.5" />
      <path d="M 0 354 Q 130 324 240 369" fill="none" stroke="{secondary}" stroke-width="1.5" />
      <circle cx="128" cy="238" r="7" fill="{highlight}" />
      <path d="M 126 247 L 118 272 L 100 292 M 118 272 L 136 286 L 130 304 M 123 254 L 106 262 M 123 254 L 140 250" fill="none" stroke="{highlight}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" />
    </svg>"""


def _torii_svg(txt: str, card_bg: Optional[str] = None) -> str:
    """Solo / Adventure — a crisp bold torii gate with a scatter of small autumn dots (falling
    leaves), matching the PDF's "Kyoto, alone, in autumn" card."""
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 240 180" preserveAspectRatio="xMidYMax slice">
      <circle cx="128" cy="62" r="2.4" fill="{highlight}" />
      <circle cx="172" cy="48" r="2.8" fill="{secondary}" />
      <circle cx="198" cy="72" r="2.2" fill="{highlight}" />
      <circle cx="148" cy="82" r="1.8" fill="{secondary}" />
      <circle cx="205" cy="92" r="2" fill="{highlight}" />
      <circle cx="118" cy="90" r="2.2" fill="{secondary}" />
      <path d="M 120 102 L 220 102 L 216 110 L 124 110 Z" fill="{primary}" />
      <rect x="132" y="118" width="76" height="6" fill="{primary}" />
      <rect x="142" y="108" width="8" height="72" fill="{primary}" />
      <rect x="190" y="108" width="8" height="72" fill="{primary}" />
    </svg>"""


def _travel_svg(txt: str, card_bg: Optional[str] = None) -> str:
    """Travel / Mountains — layered ridges each with a flush (not floating) triangular snow cap at
    the very tip, a string of prayer flags strung across the sky, a winding road switchbacking
    down to the foreground, and a tiny car on it."""
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 460 360" preserveAspectRatio="xMidYMax slice">
      <circle cx="345" cy="128" r="27" fill="{highlight}" />
      <path d="M 240 60 Q 320 82 405 62" fill="none" stroke="{secondary}" stroke-width="1.5" />
      <rect x="260" y="65" width="12" height="14" fill="{primary}" transform="rotate(6 260 65)" />
      <rect x="278" y="69" width="12" height="14" fill="{highlight}" transform="rotate(4 278 69)" />
      <rect x="296" y="72" width="12" height="14" fill="{secondary}" transform="rotate(2 296 72)" />
      <rect x="314" y="73" width="12" height="14" fill="{primary}" />
      <rect x="332" y="72" width="12" height="14" fill="{highlight}" transform="rotate(-2 332 72)" />
      <polygon points="0,310 95,185 170,245 255,165 360,240 460,185 460,360 0,360" fill="{secondary}" />
      <polygon points="95,185 78,207 95,202 108,210" fill="{highlight}" />
      <polygon points="255,165 235,189 253,184 272,191" fill="{highlight}" />
      <polygon points="360,240 345,258 358,254 372,259" fill="{highlight}" />
      <polygon points="0,320 60,240 165,270 295,205 410,275 460,245 460,360 0,360" fill="{primary}" />
      <polygon points="60,240 46,260 59,256 72,262" fill="{secondary}" />
      <polygon points="295,205 280,227 293,222 307,228" fill="{secondary}" />
      <polygon points="0,360 0,305 120,255 245,310 380,245 460,290 460,360" fill="{secondary}" />
      <path d="M 155 360 C 165 320, 265 305, 252 280 C 245 268, 228 265, 232 255" fill="none" stroke="{highlight}" stroke-width="11" stroke-linecap="round" />
      <rect x="190" y="302" width="16" height="9" rx="2" fill="{primary}" transform="rotate(-18 190 302)" />
    </svg>"""


def _wealth_svg(txt: str, card_bg: Optional[str] = None) -> str:
    """Wealth / Finance — 3 ascending rounded bars, matching the PDF's "₹10 L off the home loan"
    card: bold, evenly-stepped, clearly reading as a growth chart."""
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 240 180" preserveAspectRatio="xMidYMax slice">
      <rect x="150" y="128" width="20" height="40" rx="4" fill="{secondary}" />
      <rect x="178" y="98" width="20" height="70" rx="4" fill="{primary}" />
      <rect x="206" y="68" width="20" height="100" rx="4" fill="{highlight}" />
    </svg>"""


def _music_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 240 180" preserveAspectRatio="xMidYMax slice">
      <g transform="rotate(-18 190 95)">
        <rect x="135" y="88" width="110" height="7" rx="3.5" fill="{primary}" />
        <circle cx="165" cy="91.5" r="1.5" fill="{highlight}" />
        <circle cx="176" cy="91.5" r="1.5" fill="{highlight}" />
        <circle cx="187" cy="91.5" r="1.5" fill="{highlight}" />
        <circle cx="198" cy="91.5" r="1.5" fill="{highlight}" />
      </g>
      <rect x="160" y="152" width="46" height="9" rx="1.5" fill="{primary}" />
      <rect x="164" y="142" width="42" height="9" rx="1.5" fill="{secondary}" />
      <rect x="158" y="132" width="44" height="9" rx="1.5" fill="{highlight}" />
    </svg>"""


def _books_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 240 180" preserveAspectRatio="xMidYMax slice">
      <rect x="160" y="152" width="46" height="9" rx="1.5" fill="{primary}" />
      <rect x="164" y="142" width="42" height="9" rx="1.5" fill="{secondary}" />
      <rect x="158" y="132" width="44" height="9" rx="1.5" fill="{highlight}" />
    </svg>"""


def _mind_svg(txt: str, card_bg: Optional[str] = None) -> str:
    """Mind / Ritual — a crescent moon with a scatter of stars, matching the PDF's "Still
    mornings" card."""
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 240 180" preserveAspectRatio="xMidYMax slice">
      <path d="M 192 50 A 24 24 0 1 0 220 82 A 18.5 18.5 0 1 1 192 50 Z" fill="{primary}" />
      <circle cx="160" cy="52" r="1.6" fill="{highlight}" />
      <circle cx="220" cy="46" r="1.3" fill="{highlight}" />
      <circle cx="168" cy="114" r="1.6" fill="{secondary}" />
      <circle cx="145" cy="80" r="1.1" fill="{highlight}" />
    </svg>"""


def _farm_svg(txt: str, card_bg: Optional[str] = None) -> str:
    """Land / Vision / Horizon — the PDF's "The land in the Aravallis" scene: a warm sun low over
    layered hill ridges, descending into a flat terraced-field foreground (diagonal terrace lines),
    with a small house and a single tree sitting on the near ridge line."""
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 460 360" preserveAspectRatio="xMidYMax slice">
      <circle cx="100" cy="120" r="38" fill="{highlight}" />
      <polygon points="0,230 70,165 150,205 240,150 330,200 420,160 460,180 460,360 0,360" fill="{secondary}" />
      <polygon points="0,250 110,195 210,235 310,185 460,235 460,360 0,360" fill="{primary}" />
      <polygon points="0,270 460,250 460,360 0,360" fill="{secondary}" />
      <polygon points="0,300 460,278 460,360 0,360" fill="{primary}" />
      <line x1="140" y1="268" x2="30" y2="360" stroke="{highlight}" stroke-width="1.5" />
      <line x1="205" y1="266" x2="150" y2="360" stroke="{highlight}" stroke-width="1.5" />
      <line x1="270" y1="263" x2="268" y2="360" stroke="{highlight}" stroke-width="1.5" />
      <line x1="335" y1="260" x2="390" y2="360" stroke="{highlight}" stroke-width="1.5" />
      <line x1="400" y1="258" x2="455" y2="340" stroke="{highlight}" stroke-width="1.5" />
      <rect x="340" y="222" width="34" height="24" fill="{secondary}" />
      <polygon points="335,222 357,206 379,222" fill="{highlight}" />
      <rect x="353" y="232" width="8" height="14" fill="{primary}" />
      <line x1="410" y1="248" x2="410" y2="200" stroke="{primary}" stroke-width="4" stroke-linecap="round" />
      <circle cx="410" cy="188" r="16" fill="{secondary}" />
    </svg>"""


def _family_svg(txt: str, card_bg: Optional[str] = None) -> str:
    """Family / Love — a rolling green hill, a kite overhead, and 3 simple silhouettes (parents +
    child), matching the PDF's "Phone-free Sundays" card exactly."""
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 240 180" preserveAspectRatio="xMidYMax slice">
      <path d="M 0 142 Q 120 112 240 145 L 240 180 L 0 180 Z" fill="{secondary}" />
      <polygon points="190,42 204,58 190,78 176,58" fill="{highlight}" />
      <line x1="190" y1="78" x2="178" y2="128" stroke="{secondary}" stroke-width="1" />
      <circle cx="145" cy="115" r="4.5" fill="{primary}" />
      <rect x="141" y="121" width="8" height="22" rx="4" fill="{primary}" />
      <circle cx="160" cy="124" r="3.5" fill="{primary}" />
      <rect x="157" y="129" width="6" height="14" rx="3" fill="{primary}" />
      <circle cx="174" cy="115" r="4.5" fill="{primary}" />
      <rect x="170" y="121" width="8" height="22" rx="4" fill="{primary}" />
    </svg>"""


# --- Expansion batch: 24 additional curated multi-layer flat-vector theme builders, each at the
# shared viewBox="0 0 360 200" fullbleed size with a bottom hill/ground band, drawing from _ink()
# so they inherit the same editorial palette and contrast-safe inking as every builder above. Added
# to genuinely close gaps (AI/coding/phone-detox/startup/career had zero coverage) or to replace a
# generic shared visual that didn't actually depict its own topic (e.g. yoga/sleep previously only
# ever showed the fitness runner-and-weight scene; cooking previously only showed a coffee cup).
def _hill_band(fill: str, y: float = 165, opacity: float = 0.35) -> str:
    return f'<path d="M 0 {y} Q 180 {y - 25} 360 {y} L 360 200 L 0 200 Z" fill="{fill}" opacity="{opacity}" />'


def _depth_backdrop(primary: str, highlight: str, secondary: str, mood: str = "day") -> str:
    """Adds editorial-style background depth (far hill band, sun/moon glow, a few clouds or
    stars) behind an otherwise icon-only scene, so sparser theme builders match the layered
    richness of the full landscape builders. Kept inside y=15..185 so nothing touches the card
    edge even before the outer preserveAspectRatio safety net."""
    if mood == "night":
        sky = (
            f'<circle cx="276" cy="42" r="20" fill="{highlight}" opacity="0.22" />'
            f'<circle cx="276" cy="42" r="12" fill="{highlight}" opacity="0.55" />'
            f'<circle cx="92" cy="34" r="2.2" fill="{highlight}" opacity="0.8" />'
            f'<circle cx="68" cy="56" r="1.6" fill="{highlight}" opacity="0.6" />'
            f'<circle cx="300" cy="78" r="1.8" fill="{highlight}" opacity="0.7" />'
        )
    else:
        sky = (
            f'<circle cx="86" cy="40" r="22" fill="{highlight}" opacity="0.25" />'
            f'<circle cx="86" cy="40" r="13" fill="{highlight}" opacity="0.6" />'
            f'<path d="M 230 48 q 14 -10 28 0 q 10 -8 20 2 q 2 8 -6 10 l -40 0 q -6 -4 -2 -12 Z" fill="{highlight}" opacity="0.3" />'
            f'<path d="M 270 78 q 11 -8 22 0 q 8 -6 16 2 q 2 6 -5 8 l -32 0 q -5 -3 -1 -10 Z" fill="{highlight}" opacity="0.22" />'
        )
    far_hill = f'<path d="M 0 150 Q 180 128 360 150 L 360 200 L 0 200 Z" fill="{secondary}" opacity="0.18" />'
    return sky + far_hill


def _ai_agents_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="night")}
      {_hill_band(secondary)}
      <rect x="140" y="70" width="80" height="64" rx="12" fill="{primary}" />
      <circle cx="165" cy="98" r="7" fill="{highlight}" /><circle cx="195" cy="98" r="7" fill="{highlight}" />
      <rect x="176" y="48" width="8" height="22" fill="{primary}" /><circle cx="180" cy="44" r="6" fill="{highlight}" />
      <line x1="140" y1="104" x2="122" y2="104" stroke="{secondary}" stroke-width="5" stroke-linecap="round" />
      <line x1="220" y1="104" x2="238" y2="104" stroke="{secondary}" stroke-width="5" stroke-linecap="round" />
      <circle cx="56" cy="150" r="4" fill="{highlight}" opacity="0.5" /><circle cx="308" cy="140" r="3" fill="{secondary}" opacity="0.6" />
    </svg>"""


def _coding_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="night")}
      {_hill_band(secondary)}
      <rect x="120" y="90" width="120" height="78" rx="4" fill="{primary}" />
      <polygon points="108,168 252,168 240,182 120,182" fill="{secondary}" />
      <path d="M 148 112 L 134 129 L 148 146" fill="none" stroke="{highlight}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round" />
      <path d="M 212 112 L 226 129 L 212 146" fill="none" stroke="{highlight}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round" />
      <line x1="172" y1="150" x2="188" y2="108" stroke="{highlight}" stroke-width="5" stroke-linecap="round" />
      <rect x="40" y="158" width="18" height="22" rx="2" fill="{secondary}" opacity="0.4" /><rect x="300" y="150" width="14" height="30" rx="2" fill="{secondary}" opacity="0.3" />
    </svg>"""


def _phone_detox_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      <circle cx="180" cy="90" r="46" fill="{highlight}" opacity="0.3" />
      {_hill_band(secondary)}
      <path d="M 40 178 Q 80 150 120 178" fill="none" stroke="{secondary}" stroke-width="4" opacity="0.4" stroke-linecap="round" />
      <path d="M 240 178 Q 280 156 320 178" fill="none" stroke="{secondary}" stroke-width="4" opacity="0.35" stroke-linecap="round" />
      <rect x="156" y="52" width="48" height="86" rx="10" fill="{primary}" />
      <rect x="163" y="62" width="34" height="56" rx="2" fill="{secondary}" />
      <line x1="140" y1="56" x2="220" y2="134" stroke="{highlight}" stroke-width="5" stroke-linecap="round" />
    </svg>"""


def _startup_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="night")}
      {_hill_band(secondary)}
      <g transform="rotate(-10 180 100)">
        <ellipse cx="180" cy="150" rx="16" ry="8" fill="{secondary}" />
        <path d="M 180 50 C 204 78 204 128 180 160 C 156 128 156 78 180 50 Z" fill="{primary}" />
        <circle cx="180" cy="92" r="11" fill="{highlight}" />
        <polygon points="180,160 168,182 192,182" fill="{highlight}" />
      </g>
      <circle cx="238" cy="60" r="2.4" fill="{highlight}" /><circle cx="120" cy="74" r="2" fill="{secondary}" />
      <circle cx="268" cy="96" r="1.8" fill="{highlight}" opacity="0.7" /><circle cx="96" cy="110" r="1.6" fill="{highlight}" opacity="0.6" />
    </svg>"""


def _career_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <rect x="130" y="128" width="100" height="40" rx="6" fill="{primary}" />
      <rect x="166" y="112" width="28" height="18" rx="3" fill="{primary}" />
      <line x1="150" y1="148" x2="210" y2="148" stroke="{highlight}" stroke-width="4" stroke-linecap="round" />
      <path d="M 250 150 L 250 90 L 236 104 M 250 90 L 264 104" fill="none" stroke="{highlight}" stroke-width="6" stroke-linecap="round" stroke-linejoin="round" />
      <circle cx="70" cy="60" r="3" fill="{secondary}" opacity="0.4" /><circle cx="300" cy="170" r="2.4" fill="{highlight}" opacity="0.5" />
    </svg>"""


def _painting_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <polygon points="150,60 215,60 230,170 135,170" fill="{secondary}" opacity="0.5" />
      <rect x="150" y="60" width="65" height="90" fill="{primary}" />
      <line x1="150" y1="60" x2="130" y2="190" stroke="{primary}" stroke-width="5" />
      <line x1="215" y1="60" x2="235" y2="190" stroke="{primary}" stroke-width="5" />
      <ellipse cx="265" cy="150" rx="22" ry="14" fill="{highlight}" />
      <circle cx="256" cy="146" r="4" fill="{primary}" /><circle cx="268" cy="142" r="4" fill="{secondary}" /><circle cx="276" cy="152" r="4" fill="{primary}" />
    </svg>"""


def _singing_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <ellipse cx="180" cy="80" rx="20" ry="26" fill="{primary}" />
      <rect x="176" y="106" width="8" height="48" fill="{secondary}" />
      <polygon points="150,160 210,160 196,172 164,172" fill="{secondary}" />
      <path d="M 150 86 Q 180 66 210 86" fill="none" stroke="{highlight}" stroke-width="3" />
      <path d="M 155 96 Q 180 80 205 96" fill="none" stroke="{highlight}" stroke-width="3" />
    </svg>"""


def _dance_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <circle cx="180" cy="62" r="11" fill="{primary}" />
      <path d="M 180 73 L 180 118 M 180 85 L 150 70 M 180 85 L 224 100 M 180 118 L 150 160 M 180 118 L 212 152"
            fill="none" stroke="{highlight}" stroke-width="7" stroke-linecap="round" stroke-linejoin="round" />
    </svg>"""


def _yoga_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <circle cx="180" cy="86" r="34" fill="{highlight}" opacity="0.3" />
      <circle cx="180" cy="80" r="11" fill="{primary}" />
      <path d="M 180 91 L 180 120 M 180 100 Q 150 92 142 112 M 180 100 Q 210 92 218 112 M 180 120 L 156 150 M 180 120 L 204 150"
            fill="none" stroke="{secondary}" stroke-width="6" stroke-linecap="round" stroke-linejoin="round" />
    </svg>"""


def _sleep_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      <path d="M 232 56 A 22 22 0 1 0 258 86 A 17 17 0 1 1 232 56 Z" fill="{highlight}" />
      <circle cx="140" cy="48" r="1.6" fill="{highlight}" /><circle cx="200" cy="40" r="1.3" fill="{highlight}" />
      {_hill_band(secondary)}
      <rect x="110" y="140" width="140" height="28" rx="10" fill="{primary}" />
      <rect x="118" y="124" width="40" height="22" rx="10" fill="{secondary}" />
      <path d="M 150 118 Q 160 108 172 118 M 170 118 Q 180 108 192 118" fill="none" stroke="{secondary}" stroke-width="3" />
    </svg>"""


def _fashion_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <line x1="180" y1="46" x2="180" y2="58" stroke="{secondary}" stroke-width="4" />
      <path d="M 150 58 L 180 46 L 210 58 L 224 82 L 200 90 L 200 170 L 160 170 L 160 90 L 136 82 Z" fill="{primary}" />
      <circle cx="180" cy="70" r="7" fill="{highlight}" />
    </svg>"""


def _sneakers_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <path d="M 120 150 L 120 128 Q 140 112 160 124 L 210 124 Q 236 124 246 142 L 246 150 Z" fill="{primary}" />
      <rect x="120" y="150" width="126" height="12" rx="4" fill="{secondary}" />
      <circle cx="150" cy="118" r="3" fill="{highlight}" /><circle cx="166" cy="116" r="3" fill="{highlight}" /><circle cx="182" cy="116" r="3" fill="{highlight}" />
    </svg>"""


def _party_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <circle cx="140" cy="70" r="12" fill="{highlight}" /><circle cx="180" cy="54" r="12" fill="{primary}" /><circle cx="220" cy="72" r="12" fill="{secondary}" />
      <line x1="140" y1="82" x2="140" y2="118" stroke="{secondary}" stroke-width="1.5" />
      <line x1="180" y1="66" x2="180" y2="128" stroke="{highlight}" stroke-width="1.5" />
      <line x1="220" y1="84" x2="220" y2="118" stroke="{primary}" stroke-width="1.5" />
      <polygon points="160,150 172,130 184,150 196,130 208,150" fill="{primary}" />
    </svg>"""


def _gaming_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <path d="M 130 110 Q 130 92 155 92 L 205 92 Q 230 92 230 110 L 234 140 Q 234 156 220 150 L 200 132 L 160 132 L 140 150 Q 126 156 126 140 Z" fill="{primary}" />
      <circle cx="158" cy="112" r="5" fill="{highlight}" /><circle cx="202" cy="108" r="4" fill="{secondary}" /><circle cx="214" cy="116" r="4" fill="{secondary}" />
    </svg>"""


def _school_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <rect x="150" y="90" width="60" height="78" rx="8" fill="{primary}" />
      <rect x="162" y="100" width="36" height="24" rx="3" fill="{secondary}" />
      <line x1="150" y1="140" x2="210" y2="140" stroke="{highlight}" stroke-width="3" />
      <rect x="213" y="104" width="6" height="52" fill="{secondary}" />
      <circle cx="216" cy="98" r="6" fill="{highlight}" />
    </svg>"""


def _graduation_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <polygon points="180,86 248,112 180,138 112,112" fill="{primary}" />
      <polygon points="180,96 228,112 180,128 132,112" fill="{secondary}" />
      <line x1="248" y1="112" x2="248" y2="142" stroke="{highlight}" stroke-width="3" />
      <circle cx="248" cy="148" r="5" fill="{highlight}" />
    </svg>"""


def _nature_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <circle cx="260" cy="58" r="20" fill="{highlight}" opacity="0.4" />
      <ellipse cx="160" cy="88" rx="30" ry="34" fill="{primary}" /><ellipse cx="200" cy="100" rx="24" ry="28" fill="{secondary}" />
      <rect x="152" y="118" width="14" height="46" fill="{primary}" /><rect x="192" y="124" width="12" height="40" fill="{secondary}" />
    </svg>"""


def _romance_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      <circle cx="180" cy="70" r="40" fill="{highlight}" opacity="0.3" />
      {_hill_band(secondary)}
      <path d="M 160 100 C 160 84 138 84 138 104 C 138 122 160 138 160 138 C 160 138 182 122 182 104 C 182 84 160 84 160 100 Z" fill="{primary}" />
      <path d="M 208 110 C 208 98 192 98 192 112 C 192 125 208 136 208 136 C 208 136 224 125 224 112 C 224 98 208 98 208 110 Z" fill="{secondary}" />
    </svg>"""


def _roadtrip_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <polygon points="0,185 360,160 360,200 0,200" fill="{secondary}" />
      <line x1="150" y1="178" x2="180" y2="172" stroke="{highlight}" stroke-width="4" stroke-dasharray="14 10" />
      <rect x="196" y="140" width="70" height="30" rx="8" fill="{primary}" />
      <rect x="210" y="124" width="36" height="20" rx="6" fill="{primary}" />
      <circle cx="214" cy="172" r="10" fill="{secondary}" /><circle cx="252" cy="172" r="10" fill="{secondary}" />
    </svg>"""


def _flights_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <path d="M 120 100 L 180 86 L 260 108 L 232 118 L 190 108 L 160 128 L 172 130 L 150 138 L 132 128 L 144 108 Z" fill="{primary}" />
      <circle cx="90" cy="70" r="2" fill="{highlight}" /><circle cx="300" cy="60" r="1.6" fill="{secondary}" />
    </svg>"""


def _cooking_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <path d="M 140 120 Q 140 150 180 150 Q 220 150 220 120 Z" fill="{primary}" />
      <rect x="136" y="112" width="88" height="10" rx="5" fill="{secondary}" />
      <rect x="150" y="152" width="60" height="8" rx="3" fill="{secondary}" />
      <path d="M 158 108 Q 154 92 164 82 M 180 108 Q 176 88 186 76 M 202 108 Q 198 92 208 82" fill="none" stroke="{highlight}" stroke-width="3" stroke-linecap="round" />
    </svg>"""


def _piggybank_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <ellipse cx="190" cy="128" rx="54" ry="36" fill="{primary}" />
      <rect x="226" y="98" width="10" height="16" rx="3" fill="{primary}" />
      <circle cx="222" cy="120" r="4" fill="{secondary}" />
      <rect x="178" y="92" width="22" height="8" rx="3" fill="{highlight}" />
      <rect x="150" y="150" width="8" height="16" fill="{primary}" /><rect x="214" y="156" width="8" height="16" fill="{primary}" />
    </svg>"""


def _journal_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <rect x="140" y="80" width="90" height="70" rx="4" fill="{primary}" />
      <line x1="185" y1="80" x2="185" y2="150" stroke="{secondary}" stroke-width="2" />
      <line x1="152" y1="98" x2="178" y2="98" stroke="{highlight}" stroke-width="2.5" />
      <line x1="152" y1="112" x2="172" y2="112" stroke="{highlight}" stroke-width="2.5" />
      <line x1="192" y1="98" x2="218" y2="98" stroke="{highlight}" stroke-width="2.5" />
      <line x1="192" y1="112" x2="212" y2="112" stroke="{highlight}" stroke-width="2.5" />
      <line x1="236" y1="140" x2="256" y2="118" stroke="{highlight}" stroke-width="4" stroke-linecap="round" />
    </svg>"""


def _garden_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <rect x="130" y="150" width="100" height="18" rx="4" fill="{secondary}" />
      <ellipse cx="150" cy="140" rx="10" ry="16" fill="{primary}" /><ellipse cx="180" cy="134" rx="12" ry="20" fill="{highlight}" /><ellipse cx="210" cy="142" rx="10" ry="16" fill="{primary}" />
      <line x1="150" y1="150" x2="150" y2="156" stroke="{secondary}" stroke-width="3" /><line x1="180" y1="150" x2="180" y2="156" stroke="{secondary}" stroke-width="3" /><line x1="210" y1="150" x2="210" y2="156" stroke="{secondary}" stroke-width="3" />
    </svg>"""


# --- Expansion batch 2: 48 additional curated theme builders (country/city, places & home, food,
# business, and personal-goals categories), same 360x200 fullbleed convention as expansion batch 1.
def _paris_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <path d="M 180 40 L 160 150 L 150 150 L 172 60 Z" fill="{primary}" />
      <path d="M 180 40 L 200 150 L 210 150 L 188 60 Z" fill="{primary}" />
      <line x1="160" y1="110" x2="200" y2="110" stroke="{primary}" stroke-width="3" />
      <line x1="150" y1="150" x2="210" y2="150" stroke="{primary}" stroke-width="4" />
      <path d="M 40 170 Q 180 158 320 170 L 320 185 L 40 185 Z" fill="{highlight}" opacity="0.5" />
    </svg>"""


def _dubai_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <polygon points="178,30 190,70 186,150 174,150 170,70" fill="{primary}" />
      <rect x="140" y="120" width="16" height="40" fill="{secondary}" />
      <rect x="206" y="105" width="18" height="55" fill="{secondary}" />
    </svg>"""


def _london_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <rect x="130" y="90" width="20" height="60" fill="{primary}" /><rect x="210" y="90" width="20" height="60" fill="{primary}" />
      <rect x="150" y="120" width="60" height="10" fill="{secondary}" />
      <rect x="90" y="150" width="46" height="20" rx="4" fill="{highlight}" />
      <circle cx="100" cy="172" r="6" fill="{secondary}" /><circle cx="126" cy="172" r="6" fill="{secondary}" />
    </svg>"""


def _newyork_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <rect x="172" y="90" width="16" height="60" fill="{primary}" />
      <polygon points="180,60 168,90 192,90" fill="{primary}" />
      <line x1="180" y1="60" x2="180" y2="40" stroke="{primary}" stroke-width="4" /><circle cx="180" cy="36" r="6" fill="{highlight}" />
      <path d="M 40 168 Q 180 155 320 168" fill="none" stroke="{secondary}" stroke-width="3" opacity="0.5" />
    </svg>"""


def _rome_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <path d="M 120 150 Q 180 95 240 150 Z" fill="{primary}" />
      <rect x="128" y="130" width="12" height="20" fill="{secondary}" /><rect x="152" y="118" width="12" height="32" fill="{secondary}" /><rect x="176" y="112" width="12" height="38" fill="{secondary}" /><rect x="200" y="118" width="12" height="32" fill="{secondary}" /><rect x="224" y="130" width="12" height="20" fill="{secondary}" />
    </svg>"""


def _singapore_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="night")}
      {_hill_band(secondary)}
      <rect x="150" y="90" width="14" height="60" fill="{primary}" /><rect x="173" y="80" width="14" height="70" fill="{primary}" /><rect x="196" y="90" width="14" height="60" fill="{primary}" />
      <path d="M 145 80 Q 180 60 215 80 L 210 90 L 150 90 Z" fill="{highlight}" />
    </svg>"""


def _jaipur_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <path d="M 130 150 L 130 100 Q 180 70 230 100 L 230 150 Z" fill="{primary}" />
      <circle cx="150" cy="115" r="5" fill="{highlight}" /><circle cx="170" cy="105" r="5" fill="{highlight}" /><circle cx="190" cy="105" r="5" fill="{highlight}" /><circle cx="210" cy="115" r="5" fill="{highlight}" />
    </svg>"""


def _sydney_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <path d="M 130 150 Q 150 100 175 150 Z" fill="{primary}" />
      <path d="M 170 150 Q 195 90 220 150 Z" fill="{secondary}" />
      <path d="M 210 150 Q 230 110 245 150 Z" fill="{primary}" />
    </svg>"""


def _postcard_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <rect x="120" y="70" width="120" height="80" rx="4" fill="{secondary}" opacity="0.3" />
      <rect x="120" y="70" width="120" height="80" rx="4" fill="none" stroke="{primary}" stroke-width="3" />
      <circle cx="210" cy="90" r="12" fill="{highlight}" />
      <path d="M 130 130 Q 170 110 210 130" stroke="{primary}" stroke-width="2" stroke-dasharray="4 4" fill="none" />
    </svg>"""


def _beach_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      <circle cx="150" cy="60" r="18" fill="{highlight}" opacity="0.5" />
      {_hill_band(secondary)}
      <path d="M 180 70 L 180 150" stroke="{primary}" stroke-width="3" />
      <path d="M 140 80 Q 180 50 220 80 Z" fill="{secondary}" />
      <path d="M 40 165 Q 180 150 320 165" fill="none" stroke="{primary}" stroke-width="3" opacity="0.4" />
    </svg>"""


def _kerala_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <path d="M 130 140 Q 180 155 230 140 L 220 160 L 140 160 Z" fill="{primary}" />
      <rect x="150" y="110" width="60" height="30" rx="6" fill="{secondary}" />
      <path d="M 270 100 Q 260 80 280 70 Q 290 85 275 100" fill="{highlight}" /><line x1="275" y1="100" x2="275" y2="150" stroke="{primary}" stroke-width="3" />
    </svg>"""


def _desertcamp_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="night")}
      <path d="M 40 160 Q 120 130 200 160 Q 260 140 320 160 L 320 200 L 40 200 Z" fill="{secondary}" opacity="0.4" />
      <polygon points="180,110 150,160 210,160" fill="{primary}" />
      <polygon points="180,110 170,160 190,160" fill="{secondary}" />
    </svg>"""


def _aurora_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="night")}
      <path d="M 60 70 Q 140 40 200 75 Q 260 50 320 80" fill="none" stroke="{highlight}" stroke-width="6" opacity="0.4" />
      <path d="M 60 90 Q 140 60 200 95 Q 260 70 320 100" fill="none" stroke="{highlight}" stroke-width="5" opacity="0.3" />
      {_hill_band(secondary)}
      <polygon points="180,130 150,160 210,160" fill="{primary}" /><rect x="172" y="145" width="16" height="15" fill="{secondary}" />
    </svg>"""


def _scuba_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <circle cx="180" cy="90" r="10" fill="{primary}" />
      <path d="M 180 100 L 180 130 M 180 110 L 160 120 M 180 110 L 200 95 M 180 130 L 165 150 M 180 130 L 198 150" stroke="{secondary}" stroke-width="5" fill="none" stroke-linecap="round" />
      <circle cx="220" cy="70" r="4" fill="{highlight}" opacity="0.5" /><circle cx="235" cy="55" r="3" fill="{highlight}" opacity="0.4" />
    </svg>"""


def _safari_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <rect x="140" y="120" width="80" height="30" rx="6" fill="{primary}" />
      <circle cx="155" cy="155" r="10" fill="{secondary}" /><circle cx="205" cy="155" r="10" fill="{secondary}" />
      <circle cx="260" cy="60" r="18" fill="{highlight}" opacity="0.5" />
      <path d="M 60 160 Q 70 140 80 160 M 90 160 Q 100 142 110 160" stroke="{secondary}" stroke-width="3" fill="none" />
    </svg>"""


def _fort_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <rect x="130" y="110" width="100" height="50" fill="{primary}" />
      <rect x="130" y="100" width="14" height="14" fill="{primary}" /><rect x="153" y="100" width="14" height="14" fill="{primary}" /><rect x="176" y="100" width="14" height="14" fill="{primary}" /><rect x="199" y="100" width="14" height="14" fill="{primary}" /><rect x="216" y="100" width="14" height="14" fill="{primary}" />
      <line x1="180" y1="100" x2="180" y2="70" stroke="{secondary}" stroke-width="3" /><polygon points="180,70 205,80 180,90" fill="{highlight}" />
    </svg>"""


def _firsthome_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <rect x="160" y="100" width="40" height="60" rx="4" fill="{primary}" />
      <circle cx="190" cy="130" r="3" fill="{highlight}" />
      <polygon points="140,100 180,70 220,100 210,100 210,96 150,96 150,100" fill="{secondary}" />
      <circle cx="238" cy="150" r="8" fill="none" stroke="{highlight}" stroke-width="4" /><line x1="246" y1="150" x2="262" y2="150" stroke="{highlight}" stroke-width="4" /><line x1="256" y1="150" x2="256" y2="158" stroke="{highlight}" stroke-width="4" />
    </svg>"""


def _thali_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <circle cx="180" cy="120" r="50" fill="{secondary}" opacity="0.3" />
      <circle cx="180" cy="120" r="46" fill="{primary}" />
      <circle cx="180" cy="120" r="14" fill="{highlight}" />
      <circle cx="150" cy="100" r="8" fill="{secondary}" /><circle cx="210" cy="100" r="8" fill="{secondary}" /><circle cx="150" cy="140" r="8" fill="{secondary}" /><circle cx="210" cy="140" r="8" fill="{secondary}" />
    </svg>"""


def _biryani_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <path d="M 140 130 Q 140 165 180 165 Q 220 165 220 130 Z" fill="{primary}" />
      <ellipse cx="180" cy="128" rx="40" ry="10" fill="{secondary}" />
      <path d="M 160 112 Q 156 96 166 86 M 180 112 Q 176 92 186 80 M 200 112 Q 196 96 206 86" stroke="{highlight}" stroke-width="3" fill="none" stroke-linecap="round" />
    </svg>"""


def _dosa_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <path d="M 130 130 Q 170 110 230 140 Q 190 150 130 130 Z" fill="{primary}" />
      <ellipse cx="250" cy="130" rx="16" ry="8" fill="{highlight}" /><ellipse cx="250" cy="118" rx="16" ry="8" fill="{highlight}" /><ellipse cx="250" cy="106" rx="16" ry="8" fill="{highlight}" />
    </svg>"""


def _sushi_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <circle cx="150" cy="130" r="16" fill="{secondary}" /><circle cx="150" cy="130" r="9" fill="{highlight}" />
      <circle cx="190" cy="140" r="16" fill="{secondary}" /><circle cx="190" cy="140" r="9" fill="{primary}" />
      <circle cx="225" cy="125" r="16" fill="{secondary}" /><circle cx="225" cy="125" r="9" fill="{highlight}" />
      <line x1="110" y1="160" x2="140" y2="110" stroke="{primary}" stroke-width="3" /><line x1="118" y1="160" x2="148" y2="110" stroke="{primary}" stroke-width="3" />
    </svg>"""


def _bread_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <path d="M 140 150 Q 140 110 180 108 Q 220 110 220 150 Z" fill="{primary}" />
      <path d="M 160 112 Q 170 130 160 148 M 180 108 Q 190 128 180 150 M 200 112 Q 210 130 200 148" stroke="{secondary}" stroke-width="2" fill="none" />
      <path d="M 170 96 Q 166 84 174 76 M 190 96 Q 186 84 194 76" stroke="{highlight}" stroke-width="3" fill="none" stroke-linecap="round" />
    </svg>"""


def _cake_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <rect x="150" y="130" width="60" height="26" rx="3" fill="{primary}" />
      <rect x="160" y="104" width="40" height="26" rx="3" fill="{secondary}" />
      <circle cx="180" cy="98" r="6" fill="{highlight}" />
      <path d="M 150 130 Q 160 124 170 130 Q 180 124 190 130 Q 200 124 210 130" stroke="{highlight}" stroke-width="3" fill="none" />
    </svg>"""


def _mealprep_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <rect x="140" y="120" width="40" height="34" rx="4" fill="{primary}" /><rect x="188" y="120" width="40" height="34" rx="4" fill="{secondary}" />
      <rect x="140" y="112" width="40" height="10" rx="3" fill="{highlight}" opacity="0.6" /><rect x="188" y="112" width="40" height="10" rx="3" fill="{highlight}" opacity="0.6" />
      <circle cx="160" cy="137" r="5" fill="{highlight}" /><circle cx="208" cy="137" r="5" fill="{primary}" />
    </svg>"""


def _familyrecipe_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <circle cx="180" cy="130" r="42" fill="{primary}" />
      <circle cx="180" cy="130" r="36" fill="{secondary}" opacity="0.3" />
      <circle cx="180" cy="130" r="10" fill="{highlight}" />
      <circle cx="155" cy="112" r="6" fill="{highlight}" opacity="0.8" /><circle cx="205" cy="112" r="6" fill="{highlight}" opacity="0.8" /><circle cx="155" cy="148" r="6" fill="{highlight}" opacity="0.8" /><circle cx="205" cy="148" r="6" fill="{highlight}" opacity="0.8" />
    </svg>"""


def _healthyeating_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <circle cx="180" cy="125" r="48" fill="{secondary}" opacity="0.2" />
      <path d="M 180 125 L 180 77 A 48 48 0 0 1 222 148 Z" fill="{primary}" />
      <path d="M 180 125 L 222 148 A 48 48 0 0 1 138 148 Z" fill="{highlight}" />
      <path d="M 180 125 L 138 148 A 48 48 0 0 1 180 77 Z" fill="{secondary}" />
    </svg>"""


def _projectdelivery_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <line x1="110" y1="140" x2="280" y2="140" stroke="{secondary}" stroke-width="3" />
      <circle cx="150" cy="140" r="6" fill="{primary}" /><circle cx="200" cy="140" r="6" fill="{primary}" /><circle cx="250" cy="140" r="8" fill="{highlight}" />
      <path d="M 244 134 L 248 140 L 258 126" stroke="{secondary}" stroke-width="3" fill="none" stroke-linecap="round" stroke-linejoin="round" />
    </svg>"""


def _leadership_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <circle cx="180" cy="90" r="12" fill="{highlight}" /><rect x="166" y="104" width="28" height="36" rx="8" fill="{primary}" />
      <circle cx="140" cy="110" r="8" fill="{secondary}" /><rect x="130" y="120" width="20" height="26" rx="6" fill="{secondary}" opacity="0.7" />
      <circle cx="220" cy="110" r="8" fill="{secondary}" /><rect x="210" y="120" width="20" height="26" rx="6" fill="{secondary}" opacity="0.7" />
    </svg>"""


def _onboarding_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <rect x="150" y="100" width="40" height="52" rx="3" fill="{primary}" />
      <line x1="158" y1="114" x2="182" y2="114" stroke="{highlight}" stroke-width="2.5" /><line x1="158" y1="126" x2="178" y2="126" stroke="{highlight}" stroke-width="2.5" />
      <path d="M 205 140 L 225 130 L 235 138 L 215 150 Z" fill="{secondary}" /><path d="M 205 140 L 190 150" stroke="{secondary}" stroke-width="5" stroke-linecap="round" />
    </svg>"""


def _qa_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <rect x="150" y="90" width="60" height="70" rx="4" fill="{primary}" />
      <line x1="160" y1="106" x2="196" y2="106" stroke="{highlight}" stroke-width="2.5" /><line x1="160" y1="120" x2="196" y2="120" stroke="{highlight}" stroke-width="2.5" /><line x1="160" y1="134" x2="188" y2="134" stroke="{highlight}" stroke-width="2.5" />
      <circle cx="236" cy="110" r="14" fill="none" stroke="{secondary}" stroke-width="4" /><line x1="246" y1="120" x2="258" y2="132" stroke="{secondary}" stroke-width="4" stroke-linecap="round" />
    </svg>"""


def _businessgrowth_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <rect x="130" y="130" width="22" height="30" fill="{primary}" /><rect x="160" y="110" width="22" height="50" fill="{secondary}" /><rect x="190" y="90" width="22" height="70" fill="{primary}" /><rect x="220" y="70" width="22" height="90" fill="{highlight}" />
      <path d="M 130 128 L 168 100 L 200 112 L 240 62" stroke="{highlight}" stroke-width="3" fill="none" />
    </svg>"""


def _ecommerce_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <rect x="140" y="110" width="80" height="50" fill="{primary}" />
      <path d="M 134 110 L 150 84 L 210 84 L 226 110 Z" fill="{secondary}" />
      <rect x="238" y="130" width="34" height="30" fill="{highlight}" /><line x1="238" y1="145" x2="272" y2="145" stroke="{primary}" stroke-width="2" /><line x1="255" y1="130" x2="255" y2="160" stroke="{primary}" stroke-width="2" />
    </svg>"""


def _digitalmarketing_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <path d="M 140 130 L 180 110 L 180 160 L 140 140 Z" fill="{primary}" />
      <rect x="128" y="128" width="12" height="14" fill="{secondary}" />
      <path d="M 190 100 Q 210 120 190 150" stroke="{highlight}" stroke-width="3" fill="none" /><path d="M 200 90 Q 230 120 200 165" stroke="{highlight}" stroke-width="3" fill="none" opacity="0.6" />
    </svg>"""


def _exportbusiness_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <rect x="150" y="120" width="30" height="30" fill="{primary}" /><rect x="186" y="120" width="30" height="30" fill="{secondary}" />
      <path d="M 130 150 Q 180 165 230 150 L 230 160 L 130 160 Z" fill="{highlight}" opacity="0.5" />
      <path d="M 150 100 Q 190 80 230 100" stroke="{secondary}" stroke-width="3" stroke-dasharray="4 4" fill="none" />
    </svg>"""


def _manufacturing_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <rect x="140" y="120" width="100" height="40" fill="{primary}" />
      <rect x="150" y="95" width="14" height="30" fill="{secondary}" /><rect x="180" y="85" width="14" height="40" fill="{secondary}" />
      <circle cx="230" cy="105" r="14" fill="none" stroke="{highlight}" stroke-width="4" /><circle cx="230" cy="105" r="4" fill="{highlight}" />
    </svg>"""


def _retailshop_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <rect x="140" y="95" width="100" height="65" rx="4" fill="{primary}" />
      <line x1="140" y1="120" x2="240" y2="120" stroke="{secondary}" stroke-width="2" /><line x1="140" y1="142" x2="240" y2="142" stroke="{secondary}" stroke-width="2" />
      <circle cx="160" cy="108" r="6" fill="{highlight}" /><circle cx="190" cy="108" r="6" fill="{highlight}" /><circle cx="220" cy="108" r="6" fill="{highlight}" />
      <polygon points="250,130 268,130 272,146 258,154 250,142" fill="{highlight}" />
    </svg>"""


def _salon_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <rect x="155" y="90" width="50" height="64" rx="10" fill="{primary}" />
      <rect x="162" y="98" width="36" height="48" rx="6" fill="{secondary}" opacity="0.4" />
      <path d="M 220 120 L 240 100 M 220 120 L 240 140 M 220 120 L 212 120" stroke="{highlight}" stroke-width="4" stroke-linecap="round" fill="none" />
    </svg>"""


def _foodtruck_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <rect x="130" y="110" width="110" height="36" rx="6" fill="{primary}" />
      <rect x="150" y="98" width="40" height="18" rx="4" fill="{primary}" />
      <rect x="156" y="118" width="26" height="18" rx="2" fill="{secondary}" />
      <circle cx="155" cy="150" r="9" fill="{secondary}" /><circle cx="215" cy="150" r="9" fill="{secondary}" />
    </svg>"""


def _productlaunch_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <g transform="rotate(-8 180 110)">
        <path d="M 180 70 C 198 92 198 128 180 150 C 162 128 162 92 180 70 Z" fill="{primary}" />
        <circle cx="180" cy="100" r="8" fill="{highlight}" />
      </g>
      <rect x="225" y="130" width="34" height="28" fill="{secondary}" /><line x1="225" y1="144" x2="259" y2="144" stroke="{highlight}" stroke-width="2" />
    </svg>"""


def _contentcreation_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_depth_backdrop(primary, highlight, secondary, mood="day")}
      {_hill_band(secondary)}
      <rect x="150" y="100" width="60" height="44" rx="6" fill="{primary}" />
      <circle cx="180" cy="122" r="14" fill="{secondary}" /><circle cx="180" cy="122" r="7" fill="{highlight}" />
      <rect x="206" y="92" width="10" height="10" fill="{primary}" />
      <rect x="238" y="110" width="14" height="30" rx="7" fill="{secondary}" /><line x1="245" y1="140" x2="245" y2="156" stroke="{secondary}" stroke-width="3" />
    </svg>"""


def _timemanagement_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <rect x="140" y="95" width="80" height="65" rx="4" fill="{primary}" />
      <line x1="140" y1="112" x2="220" y2="112" stroke="{secondary}" stroke-width="2" />
      <circle cx="158" cy="130" r="3" fill="{highlight}" /><circle cx="180" cy="130" r="3" fill="{highlight}" /><circle cx="202" cy="130" r="3" fill="{highlight}" />
      <circle cx="180" cy="145" r="3" fill="{highlight}" />
      <circle cx="245" cy="120" r="16" fill="none" stroke="{secondary}" stroke-width="3" /><line x1="245" y1="120" x2="245" y2="110" stroke="{secondary}" stroke-width="3" /><line x1="245" y1="120" x2="252" y2="124" stroke="{secondary}" stroke-width="3" />
    </svg>"""


def _worklifebalance_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <rect x="150" y="128" width="60" height="6" fill="{secondary}" />
      <path d="M 155 128 L 160 100 L 200 100 L 205 128 Z" fill="{primary}" />
      <circle cx="250" cy="80" r="16" fill="{highlight}" opacity="0.5" />
      <ellipse cx="130" cy="150" rx="8" ry="14" fill="{secondary}" opacity="0.5" />
    </svg>"""


def _habits_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <rect x="140" y="95" width="100" height="65" rx="4" fill="{primary}" opacity="0.15" />
      <rect x="150" y="105" width="18" height="18" rx="3" fill="{highlight}" /><rect x="174" y="105" width="18" height="18" rx="3" fill="{highlight}" /><rect x="198" y="105" width="18" height="18" rx="3" fill="{secondary}" opacity="0.3" />
      <rect x="150" y="129" width="18" height="18" rx="3" fill="{highlight}" /><rect x="174" y="129" width="18" height="18" rx="3" fill="{secondary}" opacity="0.3" /><rect x="198" y="129" width="18" height="18" rx="3" fill="{secondary}" opacity="0.3" />
    </svg>"""


def _confidence_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <ellipse cx="180" cy="115" rx="32" ry="42" fill="none" stroke="{primary}" stroke-width="5" />
      <circle cx="180" cy="100" r="10" fill="{highlight}" /><path d="M 165 140 Q 180 122 195 140" fill="{highlight}" />
    </svg>"""


def _boundaries_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <line x1="130" y1="150" x2="230" y2="150" stroke="{primary}" stroke-width="4" />
      <line x1="150" y1="110" x2="150" y2="150" stroke="{primary}" stroke-width="4" /><line x1="180" y1="105" x2="180" y2="150" stroke="{primary}" stroke-width="4" /><line x1="210" y1="110" x2="210" y2="150" stroke="{primary}" stroke-width="4" />
      <circle cx="180" cy="80" r="10" fill="{highlight}" />
    </svg>"""


def _recoverybreak_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <rect x="150" y="120" width="40" height="34" rx="4" fill="{primary}" /><rect x="150" y="100" width="40" height="22" rx="6" fill="{primary}" />
      <ellipse cx="225" cy="148" rx="10" ry="6" fill="{secondary}" /><rect x="218" y="130" width="14" height="20" rx="4" fill="{secondary}" />
      <rect x="255" y="85" width="40" height="55" rx="3" fill="none" stroke="{highlight}" stroke-width="3" /><line x1="275" y1="85" x2="275" y2="140" stroke="{highlight}" stroke-width="2" />
    </svg>"""


def _financialfreedom_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <circle cx="150" cy="130" r="14" fill="none" stroke="{secondary}" stroke-width="5" /><circle cx="176" cy="112" r="14" fill="none" stroke="{secondary}" stroke-width="5" />
      <rect x="205" y="120" width="40" height="10" rx="3" fill="{highlight}" /><rect x="205" y="132" width="40" height="10" rx="3" fill="{highlight}" /><rect x="205" y="144" width="40" height="10" rx="3" fill="{highlight}" />
    </svg>"""


def _selfcompassion_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice">
      {_hill_band(secondary)}
      <path d="M 180 100 C 180 86 160 86 160 104 C 160 120 180 136 180 136 C 180 136 200 120 200 104 C 200 86 180 86 180 100 Z" fill="{primary}" />
      <path d="M 140 150 Q 180 170 220 150" stroke="{highlight}" stroke-width="5" fill="none" stroke-linecap="round" />
    </svg>"""


# The four fixed-role bottom panels (Go Deeper / Daily Ritual / Letting Go / Affirmations) each
# always use one of these, rather than the keyword-matched _THEME_REGISTRY below — their role on
# the board is fixed by position, not by what the card's own text happens to mention, so they need
# a dedicated, always-on-theme illustration instead of a generic topic match.
def _archway_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 240 180" preserveAspectRatio="xMidYMax slice">
      <path d="M140 170 V110 A40 40 0 0 0 60 110 V170" fill="none" stroke="{highlight}" stroke-width="5" stroke-linecap="round" />
      <path d="M126 170 V112 A26 26 0 0 0 74 112 V170" fill="none" stroke="{primary}" stroke-width="3" />
      <rect x="54" y="170" width="92" height="6" rx="2" fill="{secondary}" />
      <rect x="62" y="162" width="76" height="6" rx="2" fill="{secondary}" />
      <rect x="70" y="154" width="60" height="6" rx="2" fill="{secondary}" />
    </svg>"""


def _sunrise_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 240 180" preserveAspectRatio="xMidYMax slice">
      <path d="M 68 70 A 18 18 0 1 0 90 92 A 14 14 0 1 1 68 70 Z" fill="{primary}" />
      <circle cx="40" cy="55" r="1.5" fill="{highlight}" />
      <circle cx="104" cy="40" r="1.2" fill="{highlight}" />
      <circle cx="60" cy="102" r="1.5" fill="{highlight}" />
      <path d="M 140 160 A 40 40 0 0 0 220 160 Z" fill="{highlight}" />
      <line x1="180" y1="100" x2="180" y2="112" stroke="{highlight}" stroke-width="2" />
      <line x1="150" y1="115" x2="159" y2="123" stroke="{highlight}" stroke-width="2" />
      <line x1="210" y1="115" x2="201" y2="123" stroke="{highlight}" stroke-width="2" />
      <rect x="130" y="160" width="100" height="4" fill="{secondary}" />
    </svg>"""


def _leaves_svg(txt: str, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    return f"""<svg class="svg-bg" viewBox="0 0 240 180" preserveAspectRatio="xMidYMax slice">
      <g transform="rotate(-18 150 70)"><ellipse cx="150" cy="70" rx="22" ry="12" fill="{primary}" /><line x1="128" y1="70" x2="172" y2="70" stroke="{secondary}" stroke-width="1" /></g>
      <g transform="rotate(14 194 112)"><ellipse cx="194" cy="112" rx="18" ry="10" fill="{secondary}" /><line x1="176" y1="112" x2="212" y2="112" stroke="{primary}" stroke-width="1" /></g>
      <g transform="rotate(-6 160 142)"><ellipse cx="160" cy="142" rx="16" ry="9" fill="{highlight}" /><line x1="144" y1="142" x2="176" y2="142" stroke="{primary}" stroke-width="1" /></g>
      <path d="M150 82 Q155 112 160 133" fill="none" stroke="{secondary}" stroke-width="1" />
    </svg>"""


# Three visually-distinct neutral/abstract fallbacks (not tied to any specific content) used only
# when a card's own real theme match(es) are all already taken by other cards on the same board —
# see _pick_fullbleed_svg. Picking from here (rather than reassigning some OTHER card's unrelated
# content theme, e.g. a studio card showing a runner) keeps every illustration thematically honest.
def _abstract_svg(variant: int, card_bg: Optional[str] = None) -> str:
    primary, highlight, secondary = _ink(card_bg)
    variants = (
        f"""<svg class="svg-bg" viewBox="0 0 200 120" preserveAspectRatio="xMidYMax slice">
          <circle cx="48" cy="72" r="32" fill="{secondary}" />
          <circle cx="106" cy="48" r="24" fill="{primary}" />
          <circle cx="154" cy="82" r="20" fill="{highlight}" />
          <path d="M0 112 Q100 94 200 112 V120 H0 Z" fill="{primary}" />
        </svg>""",
        f"""<svg class="svg-bg" viewBox="0 0 200 120" preserveAspectRatio="xMidYMax slice">
          <circle cx="40" cy="30" r="2" fill="{highlight}" />
          <circle cx="70" cy="50" r="1.4" fill="{secondary}" />
          <circle cx="100" cy="25" r="1.8" fill="{primary}" />
          <circle cx="140" cy="45" r="2.2" fill="{highlight}" />
          <circle cx="170" cy="20" r="1.5" fill="{secondary}" />
          <path d="M0 108 Q60 88 120 106 T200 100" fill="none" stroke="{primary}" stroke-width="1.5" />
        </svg>""",
        f"""<svg class="svg-bg" viewBox="0 0 200 120" preserveAspectRatio="xMidYMax slice">
          <path d="M0 70 Q100 50 200 70 V120 H0 Z" fill="{secondary}" />
          <path d="M0 90 Q100 74 200 90 V120 H0 Z" fill="{primary}" />
          <circle cx="164" cy="34" r="16" fill="{highlight}" />
        </svg>""",
    )
    return variants[variant % len(variants)]


_ABSTRACT_SVG_COUNT = 3

# (theme_name, keyword-args-for-_kw_match, svg_builder) in priority order. Studio is checked before
# contribution (unlike the previous linear version) so a card like "Leading My Design Studio...
# actively mentor first-time founders" gets the studio/building scene it's actually about instead
# of being swallowed by the broader mentorship keyword match.
_THEME_REGISTRY: Tuple[Tuple[str, Tuple[str, ...], Any], ...] = (
    # --- Expansion batch 2 (48 new themes): country/city, places & home, food, business, and
    # personal-goals categories, placed ahead of the original catch-alls for the same priority
    # reason as expansion batch 1 above. ---
    ("paris", ("paris\\w*", "eiffel\\w*"), _paris_svg),
    ("dubai", ("dubai\\w*", "burj khalifa\\w*", "burj\\b"), _dubai_svg),
    ("london", ("london\\w*", "tower bridge\\w*"), _london_svg),
    ("newyork", ("new york\\w*", "manhattan\\w*", "statue of liberty\\w*", "nyc\\b"), _newyork_svg),
    ("rome", ("rome\\w*", "roman\\w*", "colosseum\\w*"), _rome_svg),
    ("singapore", ("singapore\\w*", "marina bay\\w*"), _singapore_svg),
    ("jaipur", ("jaipur\\w*", "hawa mahal\\w*", "rajasthan\\w*"), _jaipur_svg),
    ("sydney", ("sydney\\w*", "opera house\\w*"), _sydney_svg),
    ("postcard", ("postcard\\w*", "passport stamp\\w*", "world tour\\w*", "bucket list travel\\w*"),
     _postcard_svg),
    ("beach", ("beach\\w*", "seaside\\w*", "beach holiday\\w*"), _beach_svg),
    ("kerala", ("kerala\\w*", "backwater\\w*", "houseboat\\w*"), _kerala_svg),
    ("desertcamp", ("desert camp\\w*", "dune\\w*", "camping\\w*"), _desertcamp_svg),
    ("aurora", ("aurora\\w*", "northern lights\\w*"), _aurora_svg),
    ("scuba", ("scuba\\w*", "snorkel\\w*", "dive\\w*", "diving\\w*"), _scuba_svg),
    ("safari", ("safari\\w*", "wildlife\\w*"), _safari_svg),
    ("fort", ("heritage fort\\w*", "fort\\w*", "heritage palace\\w*"), _fort_svg),
    ("firsthome", ("first home\\w*", "own home\\w*", "dream house\\w*", "house warming\\w*",
                   "housewarming\\w*", "house key\\w*"), _firsthome_svg),
    ("thali", ("thali\\w*", "indian thali\\w*"), _thali_svg),
    ("biryani", ("biryani\\w*", "handi\\w*"), _biryani_svg),
    ("dosa", ("dosa\\w*", "idli\\w*"), _dosa_svg),
    ("sushi", ("sushi\\w*",), _sushi_svg),
    ("bread", ("sourdough\\w*", "bread\\w*", "bak\\w* bread\\w*"), _bread_svg),
    ("cake", ("cake\\w*", "frosting\\w*", "icing\\w*"), _cake_svg),
    ("mealprep", ("meal prep\\w*", "meal plan\\w*"), _mealprep_svg),
    ("familyrecipe", ("family recipe\\w*", "masala dabba\\w*", "grandmother\\w* recipe\\w*"),
     _familyrecipe_svg),
    ("healthyeating", ("healthy eating\\w*", "balanced plate\\w*", "nutrition\\w*", "diet\\w*"),
     _healthyeating_svg),
    ("projectdelivery", ("milestone\\w*", "project delivery\\w*", "deadline\\w*"),
     _projectdelivery_svg),
    ("leadership", ("leadership\\w*", "lead\\w* team\\w*", "manager\\w*"), _leadership_svg),
    ("onboarding", ("client onboarding\\w*", "onboard\\w*"), _onboarding_svg),
    ("qa", ("quality assurance\\w*", "qa\\b"), _qa_svg),
    ("businessgrowth", ("business growth\\w*", "revenue growth\\w*", "scale up\\w*"),
     _businessgrowth_svg),
    ("ecommerce", ("e-?commerce\\w*", "storefront\\w*", "online store\\w*"), _ecommerce_svg),
    ("digitalmarketing", ("digital marketing\\w*", "social media marketing\\w*", "seo\\b"),
     _digitalmarketing_svg),
    ("exportbusiness", ("export\\w*", "cargo\\w*", "shipment\\w*"), _exportbusiness_svg),
    ("manufacturing", ("manufactur\\w*", "factory\\w*", "production line\\w*"), _manufacturing_svg),
    ("retailshop", ("retail\\w*", "retail shop\\w*"), _retailshop_svg),
    ("salon", ("salon\\w*", "beauty studio\\w*", "spa\\b"), _salon_svg),
    ("foodtruck", ("food truck\\w*",), _foodtruck_svg),
    ("productlaunch", ("product launch\\w*", "prototype\\w*", "packaging\\w*"), _productlaunch_svg),
    ("contentcreation", ("content creation\\w*", "influencer\\w*", "podcast\\w*"),
     _contentcreation_svg),
    ("timemanagement", ("time management\\w*", "focus block\\w*"), _timemanagement_svg),
    ("worklifebalance", ("work-life balance\\w*", "work life balance\\w*"), _worklifebalance_svg),
    ("habits", ("habit\\w*", "consisten\\w*", "tracker\\w*"), _habits_svg),
    ("confidence", ("self-trust\\w*", "self trust\\w*", "confidence\\w*"), _confidence_svg),
    ("boundaries", ("boundar\\w*",), _boundaries_svg),
    ("recoverybreak", ("recovery break\\w*", "burnout\\w*"), _recoverybreak_svg),
    ("financialfreedom", ("financial freedom\\w*", "debt-free\\w*", "debt free\\w*"),
     _financialfreedom_svg),
    ("selfcompassion", ("self-compassion\\w*", "self compassion\\w*", "self-kindness\\w*"),
     _selfcompassion_svg),
    # --- Expansion batch (24 new themes) — placed ahead of the broader catch-alls below (studio's
    # "build\w*"/"design\w*", fitness's "health"/"body"/"energy") so a specific match like "AI
    # agents" or "career" wins priority over an incidental broad-keyword hit on the same text. ---
    ("ai_agents", ("ai agent\\w*", "ai", "automat\\w*", "artificial intelligence",
                   "machine learning", "chatbot\\w*", "algorithm\\w*"), _ai_agents_svg),
    ("coding", ("cod\\w*", "laptop\\w*", "program\\w*", "develop\\w*", "software", "app\\w*"),
     _coding_svg),
    ("phone_detox", ("phone\\w*", "screen time", "digital detox", "unplug\\w*", "offline"),
     _phone_detox_svg),
    ("startup", ("startup\\w*", "entrepreneur\\w*", "founder\\w*", "venture\\w*", "launch\\w*"),
     _startup_svg),
    ("career", ("career\\w*", "promot\\w*", "job\\w*", "interview\\w*", "hire\\w*", "appraisal\\w*",
                "offer letter\\w*"), _career_svg),
    ("painting", ("paint\\w*", "artist\\w*", "sketch\\w*", "canvas\\w*", "draw\\w*",
                  "illustrat\\w*"), _painting_svg),
    ("singing", ("sing\\w*", "sang", "sung", "singer\\w*", "vocal\\w*", "microphone\\w*",
                 "choir\\w*"), _singing_svg),
    ("dance", ("danc\\w*", "ballet\\w*", "choreograph\\w*"), _dance_svg),
    ("yoga", ("yoga\\w*", "stretch\\w*", "flexib\\w*", "asana\\w*"), _yoga_svg),
    ("sleep", ("sleep\\w*", "rest\\w*", "nap\\w*", "insomnia"), _sleep_svg),
    ("fashion", ("cloth\\w*", "fashion\\w*", "outfit\\w*", "wardrobe\\w*", "style\\w*"),
     _fashion_svg),
    ("sneakers", ("shoe\\w*", "sneaker\\w*", "footwear"), _sneakers_svg),
    ("party", ("part\\w*", "celebrat\\w*", "birthday\\w*", "festiv\\w*"), _party_svg),
    ("gaming", ("game\\w*", "gaming", "console\\w*", "esport\\w*", "playstation\\w*",
                "controller\\w*"), _gaming_svg),
    ("school", ("school\\w*", "classroom\\w*", "exam\\w*", "homework\\w*"), _school_svg),
    ("graduation", ("graduat\\w*", "college\\w*", "university\\w*", "degree\\w*",
                    "convocation\\w*"), _graduation_svg),
    ("nature", ("nature\\w*", "outdoor\\w*", "forest\\w*", "tree\\w*"), _nature_svg),
    ("romance", ("relationship\\w*", "romance\\w*", "romantic\\w*", "partner\\w*", "marriage\\w*",
                "wedding\\w*", "love\\w*"), _romance_svg),
    ("roadtrip", ("road trip\\w*", "drive\\w*", "highway\\w*", "car journey\\w*"), _roadtrip_svg),
    ("flights", ("flight\\w*", "airport\\w*", "fly\\w*", "airplane\\w*"), _flights_svg),
    ("cooking", ("cook\\w*", "recipe\\w*", "kitchen\\w*"), _cooking_svg),
    ("piggybank", ("saving\\w* account", "piggy bank\\w*", "nest egg\\w*", "fd\\b", "deposit\\w*"),
     _piggybank_svg),
    ("journal", ("journal\\w*", "diary", "diaries"), _journal_svg),
    ("garden", ("garden\\w*", "balcony", "plant\\w*"), _garden_svg),
    # --- Original 11 themes ---
    ("studio", ("studio", "architect\\w*", "design\\w*", "build\\w*", "construct\\w*", "workshop",
                "office", "atelier", "compan\\w*"), _studio_svg),
    ("contribution", ("mentor\\w*", "volunteer\\w*", "contribut\\w*", "legacy", "give back",
                      "open doors", "govern\\w* school", "first-time founder\\w*"), _contribution_svg),
    ("fitness", ("health", "run", "running", "train\\w*", "marathon", "fitness", "gym",
                 "workout", "body", "energy"), _fitness_svg),
    ("torii", ("kyoto", "japan\\w*", "torii", "shrine\\w*", "temple\\w*"), _torii_svg),
    ("travel", ("travel", "trip", "mountain\\w*", "leh", "goa", "hike", "hiking", "trek\\w*",
                "adventure\\w*"), _travel_svg),
    ("wealth", ("wealth", "money", "fund\\w*", "saving\\w*", "loan\\w*", "invest\\w*", "finance\\w*",
                "revenue"), _wealth_svg),
    ("music", ("music", "song\\w*", "instrument\\w*", "guitar\\w*",
               "piano\\w*", "bansuri", "flute\\w*", "concert\\w*"), _music_svg),
    ("books", ("book\\w*", "read\\w*", "learn\\w*", "study", "studied", "studying", "write\\w*"),
     _books_svg),
    ("mind", ("mind", "mindset", "calm\\w*", "still\\w*", "meditat\\w*", "morning\\w*", "peace\\w*",
              "spirit\\w*", "mindful\\w*", "clarity"), _mind_svg),
    ("farm", ("farm\\w*", "land", "crop\\w*", "harvest\\w*", "borewell", "soil", "acre\\w*",
              "monsoon", "village"), _farm_svg),
    ("family", ("famil\\w*", "friend\\w*", "home", "dinner", "parent\\w*", "kid", "kids",
                "community", "sunday\\w*", "weekend\\w*", "date night\\w*"), _family_svg),
)


def _pick_abstract_svg(txt: str, used_themes: set, card_bg: Optional[str] = None) -> str:
    """Neutral/abstract fallback, itself deduped against used_themes so 3+ collisions on one board
    each still get a visually distinct look rather than silently repeating. Shared by both the
    keyword-matched path (_pick_fullbleed_svg) and the fixed-role panels (_pick_fixed_svg) so every
    illustrated card on the board — dynamic or fixed-role — draws from the exact same pool."""
    n = _ABSTRACT_SVG_COUNT
    start = _content_variant(txt, n)
    for i in range(n):
        name = f"abstract-{(start + i) % n}"
        if name not in used_themes:
            used_themes.add(name)
            return _abstract_svg((start + i) % n, card_bg)
    # More than n+len(matched-exhausted) collisions on one board (8+ cards) — genuinely out of
    # distinct options; reuse deterministically rather than erroring.
    return _abstract_svg(start, card_bg)



_LUCIDE_DIR = "/root/Manifest_Agent/assets/lucide/node_modules/lucide-static/icons"

def _lucide_svg(txt: str) -> str | None:
    import os, re
    if not os.path.isdir(_LUCIDE_DIR):
        return None
    words = [w for w in re.findall(r"[a-z]{3,}", txt.lower()) if w not in {"the","and","for","with","this","that","from","into","your","will","have","are","not","but","2027","2026","year","goal","want","make","build","my","our"}]
    for w in words:
        for cand in (w, w.rstrip("s")):
            p = os.path.join(_LUCIDE_DIR, f"{cand}.svg")
            if os.path.isfile(p):
                raw = open(p, encoding="utf-8").read()
                inner = re.sub(r"^.*?<svg[^>]*>|</svg>$", "", raw.strip(), flags=re.I | re.S)
                return f'<svg class="svg-bg" viewBox="0 0 240 180" preserveAspectRatio="xMidYMax slice"><g transform="translate(76, 46) scale(3.6)" stroke="#1b2642" stroke-opacity="0.75" fill="none">{inner}</g></svg>'
    return None

def _ai_generate_svg(heading: str, content: str) -> str | None:
    import os, re, requests
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        return None
    try:
        prompt = f"Return ONLY a valid <svg class='svg-bg' viewBox='0 0 360 200' preserveAspectRatio='xMidYMax slice'>...</svg> mid-century flat-vector illustration for: {heading} - {content}. Include a soft bottom hill band (y=155..200) and a clean central object/scene in solid fills (#1b2642, #a84e2b, #e2a538, #5b684b, #faf6ee). No text, no markdown."
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={key}",
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=8,
        )
        if r.status_code != 200:
            return None
        txt = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        txt = re.sub(r"^```[a-z]*\s*|```$", "", txt, flags=re.I).strip()
        if txt.startswith("<svg") and txt.endswith("</svg>"):
            return txt
    except Exception:
        return None
    return None

def _pick_fullbleed_svg(
    heading: str, content: str, used_themes: Optional[set] = None, card_bg: Optional[str] = None,
) -> str:
    """used_themes is a set the caller shares across every card on ONE board — each call adds its
    own chosen theme name to it, so no two cards on the same board ever render the same SVG. A
    card's own keyword matches (in priority order) are tried first; only once every theme that
    card actually matches is already taken does it fall back to a neutral abstract illustration
    (never to some OTHER unrelated theme just because it happens to be unused — that would surface
    as e.g. a design-studio card showing a runner). card_bg is forwarded to the chosen builder so
    its ink colors (see _ink) always contrast against this specific card's background."""
    if used_themes is None:
        used_themes = set()
    txt = f"{heading} {content}".lower()

    # Choose a work motif from the card's own details. Both phrases can occur
    # on one board, so the heading breaks ties before the body is considered.
    for details in (heading.lower(), content.lower()):
        for topic, words in (
            ("handshake", ("client services?", "client relationships?", "customer relationships?")),
            ("workflow", ("operations?", "agency", "agencies", "client delivery", "delivery process")),
        ):
            if _kw_match(details, *words):
                icon = _lucide_svg(topic)
                if icon:
                    return icon.replace('stroke="#1b2642"', f'stroke="{_ink(card_bg)[0]}"')
    if _kw_match(txt, "guitar\\w*", "acoustic\\w*", "ukulele\\w*", "chord\\w*"):
        return '<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice"><path d="M 0 165 Q 180 140 360 165 L 360 200 L 0 200 Z" fill="#8b9670" opacity="0.35"/><g transform="translate(135, 35) rotate(-25 45 70)"><ellipse cx="45" cy="95" rx="32" ry="38" fill="#a84e2b"/><ellipse cx="45" cy="58" rx="22" ry="26" fill="#a84e2b"/><circle cx="45" cy="78" r="10" fill="#1b2642"/><rect x="40" y="2" width="10" height="52" rx="3" fill="#1b2642"/><rect x="37" y="0" width="16" height="10" rx="2" fill="#e2a538"/></g></svg>'
    if _kw_match(txt, "camera\\w*", "photograph\\w*", "photo\\w*", "lens\\w*", "street\\w*"):
        return '<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice"><path d="M 0 165 Q 180 140 360 165 L 360 200 L 0 200 Z" fill="#7d8ca3" opacity="0.35"/><rect x="115" y="72" width="130" height="84" rx="12" fill="#1b2642"/><rect x="148" y="56" width="44" height="18" rx="5" fill="#1b2642"/><circle cx="180" cy="114" r="28" fill="#faf6ee"/><circle cx="180" cy="114" r="19" fill="#a84e2b"/><circle cx="180" cy="114" r="9" fill="#1b2642"/><circle cx="226" cy="88" r="5" fill="#e2a538"/></svg>'

    if _kw_match(txt, "brace\\w*", "smile\\w*", "teeth", "dental\\w*", "aligner\\w*"):
        return '<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice"><circle cx="180" cy="110" r="68" fill="#e2a538" opacity="0.25"/><path d="M 115 105 Q 180 165 245 105" fill="none" stroke="#1b2642" stroke-width="10" stroke-linecap="round"/><path d="M 135 120 L 145 120 M 160 128 L 170 128 M 190 128 L 200 128 M 215 120 L 225 120" stroke="#a84e2b" stroke-width="6" stroke-linecap="round"/><circle cx="265" cy="55" r="5" fill="#a84e2b"/><circle cx="95" cy="65" r="4" fill="#5b684b"/></svg>'
    if _kw_match(txt, "gym\\w*", "dumbbell\\w*", "strength\\w*", "lift\\w*", "workout\\w*"):
        return '<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice"><path d="M 0 155 Q 180 125 360 155 L 360 200 L 0 200 Z" fill="rgba(255,255,255,0.14)"/><rect x="125" y="108" width="110" height="12" rx="6" fill="#faf6ee"/><rect x="102" y="84" width="18" height="60" rx="5" fill="#e2a538"/><rect x="86" y="94" width="12" height="40" rx="4" fill="#faf6ee"/><rect x="240" y="84" width="18" height="60" rx="5" fill="#e2a538"/><rect x="262" y="94" width="12" height="40" rx="4" fill="#faf6ee"/></svg>'
    if _kw_match(txt, "communicat\\w*", "speak\\w*", "meeting\\w*", "presentation\\w*", "voice\\w*", "pitch\\w*"):
        return '<svg class="svg-bg" viewBox="0 0 360 200" preserveAspectRatio="xMidYMax slice"><rect x="125" y="65" width="110" height="70" rx="14" fill="#1b2642"/><polygon points="155,135 140,162 178,135" fill="#1b2642"/><circle cx="155" cy="100" r="6" fill="#e2a538"/><circle cx="180" cy="100" r="6" fill="#faf6ee"/><circle cx="205" cy="100" r="6" fill="#e2a538"/></svg>'
    if _kw_match(txt, "cafe\\w*", "coffee\\w*", "tea", "bakery\\w*", "bistro\\w*", "restaurant\\w*"):
        return '<svg class="svg-bg" viewBox="0 0 460 360" preserveAspectRatio="xMidYMax slice"><path d="M 0 300 L 460 285 L 460 360 L 0 360 Z" fill="#e5d5bc" /><rect x="275" y="215" width="90" height="72" rx="14" fill="#a84e2b" /><path d="M 365 232 C 392 232, 392 268, 365 268" fill="none" stroke="#a84e2b" stroke-width="8" /><ellipse cx="320" cy="292" rx="68" ry="10" fill="#1b2642" /><path d="M 298 196 Q 290 178 302 162" fill="none" stroke="#b8562e" stroke-width="3" stroke-linecap="round" /><path d="M 320 192 Q 312 172 324 155" fill="none" stroke="#b8562e" stroke-width="3" stroke-linecap="round" /><path d="M 342 196 Q 334 178 346 162" fill="none" stroke="#b8562e" stroke-width="3" stroke-linecap="round" /></svg>'
    matched = [name for name, words, _builder in _THEME_REGISTRY if _kw_match(txt, *words)]
    builders = {name: builder for name, _words, builder in _THEME_REGISTRY}
    chosen = next((name for name in matched if name not in used_themes), matched[0] if matched else None)
    if chosen is not None:
        used_themes.add(chosen)
        return builders[chosen](txt, card_bg)
    if _kw_match(txt, "overthinking", "comparison", "rushing", "letting go"):
        return _leaves_svg(txt, card_bg)
    if _kw_match(txt, "daily presence", "morning ritual", "honest progress"):
        return _sunrise_svg(txt, card_bg)
    if _kw_match(txt, "check-in", "mentoring", "coaching"):
        return _career_svg(txt, card_bg)
    if not matched:
        # Zero keyword matches across all 6 inline + 35 registry themes — a genuinely unmatched
        # topic, not just a matched-but-already-taken collision. Only here (never for the
        # already-taken case above) is it worth the network round-trip to try an AI-generated
        # illustration; _ai_generate_svg already fails closed (returns None) on any missing key,
        # timeout, or malformed response, so this is always safe to fall through from.
        ai_svg = _ai_generate_svg(heading, content)
        if ai_svg:
            if 'class="svg-bg"' not in ai_svg:
                ai_svg = ai_svg.replace("<svg", '<svg class="svg-bg"', 1)
            return ai_svg
    # When no specific motif is available, illustrate a handwritten intention
    # card with an excerpt of the actual answer, instead of unrelated scenery.
    import textwrap
    primary, accent, secondary = _ink(card_bg)
    excerpt = textwrap.shorten(content or heading, width=74, placeholder="…")
    lines = textwrap.wrap(excerpt, width=21)[:4]
    lettering = "".join(
        f'<text x="120" y="{55 + i * 19}" text-anchor="middle" font-family="sans-serif" '
        f'font-size="12" fill="{primary}">{escape(line)}</text>' for i, line in enumerate(lines)
    )
    return (f'<svg class="svg-bg" viewBox="0 0 240 150"><rect x="24" y="17" width="192" '
            f'height="116" rx="10" fill="{secondary}" fill-opacity=".16" stroke="{primary}"/>'
            f'<path d="M90 29h60" stroke="{accent}" stroke-width="4"/>{lettering}</svg>')


def _pick_fixed_svg(
    theme_name: str, builder: Any, txt: str, used_themes: set, card_bg: Optional[str] = None,
) -> str:
    """For the board's fixed-role panels (Go Deeper / Daily Ritual / Letting Go / I Am·I Have·I
    Give) — each has one dedicated, always-on-brand illustration (it does not keyword-match its
    own text the way dynamic cards do, since its role on the board is fixed by position). But that
    dedicated illustration must still participate in the SAME board-wide used_themes dedup as every
    other card: if a dynamic card elsewhere on the board already claimed this exact theme (e.g. a
    'land/legacy' dynamic card and the I Am panel both want the sun-and-hills land scene), this
    panel falls back to the shared neutral pool instead of rendering a visually duplicate card."""
    if theme_name not in used_themes:
        used_themes.add(theme_name)
        return builder(txt, card_bg)
    return _pick_abstract_svg(txt, used_themes, card_bg)


# Asymmetric 5-column x 2-row placements for the bottom-left bento area (the 6th column is the
# fixed-width I-AM/mantra aside rendered separately, so together these five + that one reproduce
# the reference board's 6-column asymmetric grid). Keyed by how many bottom cards actually exist
# (1-5, per the dynamic_sections contract of up to 5 cards after the two top-row slots are taken);
# each entry covers every column/row cell exactly once so no gap is ever left empty, with earlier
# cards getting the tall/wide "anchor" slots (mirroring the reference's health/career treatment)
# and later cards folding into shared wide bands rather than being dropped.
_BOTTOM_BENTO_PLACEMENTS: Dict[int, List[str]] = {
    1: ["grid-column: 1 / span 5; grid-row: 1 / span 2;"],
    2: [
        "grid-column: 1 / span 2; grid-row: 1 / span 2;",
        "grid-column: 3 / span 3; grid-row: 1 / span 2;",
    ],
    3: [
        "grid-column: 1 / span 1; grid-row: 1 / span 2;",
        "grid-column: 2 / span 4; grid-row: 1;",
        "grid-column: 2 / span 4; grid-row: 2;",
    ],
    4: [
        "grid-column: 1 / span 1; grid-row: 1 / span 2;",
        "grid-column: 2 / span 1; grid-row: 1;",
        "grid-column: 2 / span 1; grid-row: 2;",
        "grid-column: 3 / span 3; grid-row: 1 / span 2;",
    ],
    5: [
        "grid-column: 1 / span 1; grid-row: 1 / span 2;",
        "grid-column: 2 / span 1; grid-row: 1;",
        "grid-column: 2 / span 1; grid-row: 2;",
        "grid-column: 3 / span 3; grid-row: 1;",
        "grid-column: 3 / span 3; grid-row: 2;",
    ],
}


def _bottom_bento_placement(count: int, position: int) -> str:
    """Inline grid-column/grid-row CSS for the `position`-th (0-based) of `count` bottom cards.
    Falls back to plain auto-placement for the 6+ case, which shouldn't occur per the
    dynamic_sections contract but is kept non-fatal rather than raising."""
    template = _BOTTOM_BENTO_PLACEMENTS.get(count)
    if template is None or position >= len(template):
        return ""
    return template[position]


_DEFAULT_IAM_LINES = (
    "I build a business that serves my life.",
    "I keep the promises I make to myself.",
    "What I learn, I pass on.",
)
_DEFAULT_LETTING_GO = ("Overthinking", "Rushing", "Comparison")
_DEFAULT_MANTRA = "Steady, honest progress."


def _build_html(board_data: Dict[str, Any]) -> str:
    user_name = (board_data.get("user_name") or "Your").strip()
    character_name = (board_data.get("character_name") or "Grounded Builder").strip()
    affirmation_text = (board_data.get("affirmation") or "I build steady, honest progress every day.").strip()
    ritual_text = (board_data.get("ritual") or "Daily presence · Honest progress · Protecting my energy").strip()
    grounding_text = (board_data.get("grounding_story") or board_data.get("gift") or "Grateful for what is already here — the people, the work, the path ahead.").strip()
    sections = list(board_data.get("dynamic_sections") or [])

    # I AM/I HAVE/I GIVE, LETTING GO OF, and MANTRA are per-user content (board_data passes them
    # through flat, same convention as ritual/gift/grounding_story above) — these three used to be
    # hardcoded boilerplate identical on every single board; a generic evergreen fallback only
    # fills in when the upstream synthesis genuinely found nothing to say here, same "empty is
    # success, not failure" philosophy used everywhere else in this pipeline.
    iam_lines = [str(line).strip() for line in (board_data.get("iam_lines") or []) if str(line).strip()][:6]
    if not iam_lines:
        iam_lines = [affirmation_text, *_DEFAULT_IAM_LINES[1:]]
    letting_go_items = [str(item).strip() for item in (board_data.get("letting_go") or []) if str(item).strip()][:5]
    letting_go_text = " · ".join(letting_go_items) if letting_go_items else " · ".join(_DEFAULT_LETTING_GO)
    mantra_text = (board_data.get("mantra") or "").strip() or _DEFAULT_MANTRA

    themes = [
        ("#d9e4ea", "#1b2642", "badge-navy"),
        ("#f3e7cf", "#1b2642", "badge-navy"),
        ("#a84e2b", "#ffffff", "badge-light"),
        ("#1b2642", "#ffffff", "badge-gold"),
        ("#e2a538", "#1b2642", "badge-navy"),
        ("#5b684b", "#ffffff", "badge-light"),
        ("#ebe2d0", "#1b2642", "badge-navy"),
    ]

    used_themes: set = set()

    def _card_html(idx: int, sec: Dict[str, Any], extra_cls: str = "", grid_style: str = "") -> str:
        bg, fg, bcls = themes[idx % len(themes)]
        head = escape(str(sec.get("heading") or "Vision"))
        body = escape(str(sec.get("content") or ""))
        svg = _pick_fullbleed_svg(str(sec.get("heading") or "Vision"), str(sec.get("content") or ""), used_themes, bg)
        return (
            f'<article class="card {extra_cls}" style="background:{bg};color:{fg};{grid_style}">'
            f'<div class="card-pad">'
            f'<div class="eyebrow"><span class="badge {bcls}">0{idx+1}</span><span>{head.upper()}</span></div>'
            f'<h2 class="serif-title card-head">{head}</h2>'
            f'<p class="desc card-body">{body}</p>'
            f'</div>{svg}</article>'
        )

    top_left = _card_html(0, sections[0]) if len(sections) > 0 else ""
    top_right = _card_html(1, sections[1]) if len(sections) > 1 else ""
    hero_span = ' style="grid-column: 1 / -1;"' if len(sections) == 0 else (' style="grid-column: 2 / 4;"' if len(sections) == 1 else "")
    # Fixed 4-panel bottom row — each panel has a permanent role/color/illustration (never
    # keyword-matched or reshuffled), populated from the next real dynamic_section when one exists,
    # falling back to the board's own ritual/CTA/editorial content rather than inventing anything.
    cta_heading = sections[2]["heading"] if len(sections) > 2 and sections[2].get("heading") else "Go Deeper"
    cta_content = sections[2]["content"] if len(sections) > 2 and sections[2].get("content") else (
        "Your board is the start. A short 1:1 check-in with Hero can help turn this into a plan "
        "— look out for an invite."
    )
    ritual_content = sections[3]["content"] if len(sections) > 3 and sections[3].get("content") else ritual_text
    panel_defs = (
        ("#a84e2b", "#ffffff", cta_heading, cta_content),
        ("#1b2642", "#ffffff", "Daily Ritual", ritual_content),
        ("#5b684b", "#ffffff", "Letting Go", letting_go_text),
        ("#faf6ee", "#1b2642", "I Am · I Have · I Give", ""),
    )

    def _bottom_panel(idx: int, bg: str, fg: str, head: str, body: str) -> str:
        illustration_text = " ".join(iam_lines) if idx == 3 else body
        svg = _pick_fullbleed_svg(head, illustration_text, used_themes, bg)
        bcls = "badge-navy" if fg != "#ffffff" else "badge-light"
        if idx == 3:
            # Affirmations panel: each iam_line is its own stacked italic line (not one paragraph),
            # same visual treatment the old sidebar used for this content.
            body_html = "".join(f'<p class="iam-line">{escape(line)}</p>' for line in iam_lines)
        else:
            body_html = f'<p class="desc card-body">{escape(body)}</p>'
        return (
            f'<article class="card bottom-panel" style="background:{bg};color:{fg};">'
            f'<div class="card-pad">'
            f'<div class="eyebrow"><span class="badge {bcls}">0{idx+1}</span><span>{escape(head.upper())}</span></div>'
            f'<h2 class="serif-title card-head">{escape(head)}</h2>'
            f'{body_html}'
            f'</div>{svg}</article>'
        )

    bottom_cards = "".join(
        _bottom_panel(i, bg, fg, head, body)
        for i, (bg, fg, head, body) in enumerate(panel_defs)
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<style>
  {_font_face_css()}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ background: #efe9dc; color: #1e2433; font-family: "Inter", sans-serif; width: 1456px; height: 819px; padding: 16px 20px 12px; overflow: hidden; }}
  .board-wrapper {{ width: 100%; height: 100%; display: flex; flex-direction: column; gap: 10px; }}
  .top-row {{ display: grid; grid-template-columns: 1fr 1.04fr 1fr; gap: 10px; height: 345px; }}
  .top-row > .card:last-child {{ text-align: right; }}
  .top-row > .card:last-child .eyebrow {{ justify-content: flex-end; }}
  .bottom-row {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; flex: 1; min-height: 0; }}
  .bottom-panel {{ padding: 0; }}
  .card {{ border-radius: 6px; position: relative; overflow: hidden; display: flex; flex-direction: column; }}
  .card-pad {{ padding: 18px 20px; position: relative; z-index: 2; }}
  .eyebrow {{ display: flex; align-items: center; gap: 8px; font-size: 9px; font-weight: 700; letter-spacing: 0.14em; text-transform: uppercase; margin-bottom: 8px; }}
  .badge {{ width: 19px; height: 19px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 9px; font-weight: 700; flex-shrink: 0; }}
  .badge-navy {{ background: #1b2642; color: #fff; }}
  .badge-light {{ background: rgba(255,255,255,0.22); color: #fff; }}
  .badge-gold {{ background: #e2a538; color: #1b2642; }}
  h2.serif-title {{ font-family: "Fraunces", Georgia, serif; font-weight: 500; font-style: normal; font-size: 31px; line-height: 1.1; }}
  .desc {{ font-family: "Inter", sans-serif; font-weight: 400; font-size: 15px; line-height: 1.48; margin-top: 8px; opacity: 0.96; }}
  /* Confined to the card's bottom-right quadrant (not a full-bleed inset:0) so it can never creep
     under the text column, however long a card's heading/body happens to run. */
  .svg-bg {{ position: absolute; left: 0; right: 0; bottom: 0; width: 100%; height: 56%; z-index: 1; pointer-events: none; }}
  .card-manifest {{ background: #faf6ee; padding: 20px 26px 16px; text-align: center; justify-content: space-between; align-items: center; }}
  .manifest-top-label {{ font-family: "Inter", sans-serif; font-size: 8.5px; font-weight: 700; letter-spacing: 0.2em; color: #5c606b; text-transform: uppercase; }}
  .manifest-word {{ font-family: "Fraunces", Georgia, serif; font-size: 28px; font-weight: 500; font-style: normal; letter-spacing: 0.22em; color: #1b2642; margin-top: 4px; padding-left: 0.22em; }}
  .manifest-year {{ font-family: "Fraunces", Georgia, serif; font-size: 68px; font-weight: 500; font-style: normal; line-height: 0.92; color: #b8562e; }}
  .word-of-year {{ font-family: "Fraunces", Georgia, serif; font-style: italic; font-size: 20px; font-weight: 500; color: #1b2642; margin-top: 4px; }}
  .manifest-quote {{ font-family: "Fraunces", Georgia, serif; font-weight: 400; font-style: normal; font-size: 14px; line-height: 1.4; color: #2f3542; max-width: 360px; margin: 6px auto 0; }}
  .iam-line {{ font-family: "Inter", -apple-system, BlinkMacSystemFont, sans-serif; font-style: normal; font-weight: 400; font-size: 12.5px; line-height: 1.38; margin-top: 6px; }}
  .board-footer {{ display: flex; align-items: center; gap: 14px; font-family: "Inter", sans-serif; padding: 0 4px; }}
  .footer-rule {{ flex: 1; height: 1px; background: #d8cfba; }}
  .footer-mantra {{ font-family: "Fraunces", Georgia, serif; font-style: italic; font-weight: 400; font-size: 13.5px; color: #2f3542; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 900px; }}
</style>
</head>
<body>
  <main class="board-wrapper">
    <section class="top-row">
      {top_left}
      <article class="card card-manifest"{hero_span}>
        <div>
          <div class="manifest-top-label">{escape(user_name.upper())} · A YEAR DESIGNED ON PURPOSE</div>
          <div class="manifest-word">MANIFEST</div>
          <div class="manifest-year">2027</div>
          <div class="manifest-top-label" style="margin-top:8px;">WORD OF THE YEAR</div>
          <div class="word-of-year">{escape(character_name)}</div>
          <p class="manifest-quote center-affirmation">{escape(affirmation_text)}</p>
        </div>
        <div style="display:grid;grid-template-columns:repeat(5,1fr);gap:6px;width:100%;border-top:1px solid #e6dfd0;padding-top:10px;margin-top:8px;text-align:left;">
          <div><div style="font-size:7.5px;font-weight:700;letter-spacing:0.1em;color:#b8562e;">BE</div><div style="font-size:9px;color:#3a3f4b;line-height:1.25;">Calm, present</div></div>
          <div><div style="font-size:7.5px;font-weight:700;letter-spacing:0.1em;color:#b8562e;">DO</div><div style="font-size:9px;color:#3a3f4b;line-height:1.25;">Show up daily</div></div>
          <div><div style="font-size:7.5px;font-weight:700;letter-spacing:0.1em;color:#b8562e;">HAVE</div><div style="font-size:9px;color:#3a3f4b;line-height:1.25;">Time &amp; choice</div></div>
          <div><div style="font-size:7.5px;font-weight:700;letter-spacing:0.1em;color:#b8562e;">EXPERIENCE</div><div style="font-size:9px;color:#3a3f4b;line-height:1.25;">Wonder, together</div></div>
          <div><div style="font-size:7.5px;font-weight:700;letter-spacing:0.1em;color:#b8562e;">CONTRIBUTE</div><div style="font-size:9px;color:#3a3f4b;line-height:1.25;">Share &amp; build</div></div>
        </div>
      </article>
      {top_right}
    </section>
    <section class="bottom-row">{bottom_cards}</section>
    <footer class="board-footer" style="justify-content:space-between;">
      <div style="font-size:9.5px;color:#3f434e;"><strong style="letter-spacing:0.08em;color:#1b2642;">NON-NEGOTIABLES</strong> · {escape(ritual_text[:90])}</div>
      <div class="footer-mantra" style="font-size:12px;">{escape(grounding_text[:85])}</div>
    </footer>
  </main>
</body>
</html>"""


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
  document.querySelectorAll('.card-body').forEach((el) => shrink(el, 12));
  document.querySelectorAll('.card-head').forEach((el) => shrink(el, 17));
  document.querySelectorAll('.center-affirmation').forEach((el) => shrink(el, 16));
}
"""


# Generation time scales with card count (each card needs its own rich 6-12+ shape illustration),
# so the timeout is scaled too: 5-7 card boards reliably take well over 90s (measured up to ~135s at
# 5 cards), so the large-board ceiling is raised to 180s to leave headroom.
CLAUDE_SVG_TIMEOUT_SECONDS_DEFAULT = 90
CLAUDE_SVG_TIMEOUT_SECONDS_LARGE = 180
CLAUDE_SVG_LARGE_BOARD_CARD_THRESHOLD = 5


def _claude_svg_timeout_seconds(card_count: int) -> int:
    return (
        CLAUDE_SVG_TIMEOUT_SECONDS_LARGE
        if card_count >= CLAUDE_SVG_LARGE_BOARD_CARD_THRESHOLD
        else CLAUDE_SVG_TIMEOUT_SECONDS_DEFAULT
    )

_CLAUDE_SVG_PROMPT_TEMPLATE = """You are the art director of a glossy print magazine, laying out a
one-page "Editorial Bento" vision-board feature. Produce ONE complete, valid inline SVG — and
nothing else, no markdown fences, no commentary before or after it — at magazine-cover quality, for
the exact person described by this JSON (and ONLY this person — every word of copy, every topic, and
every illustration must be derived fresh from these specific fields; never reuse a name, scene, or
illustration idea from any other board, and never fall back to generic stock imagery when a field
gives you something specific to draw instead):

{board_json}

Note: `ritual`, `gift`, and `grounding_story` are plain already-sanitized strings (any of which may be
empty) used later below by the reserved footer bar and sidebar card — they are not extra
dynamic_sections and must never be turned into their own bento card.

Note: the LAST entry in dynamic_sections is always a closing call-to-action card (heading "Go
Deeper"), not a reflection card — give it a visibly distinct, lighter treatment (e.g. a subtle
accent border, a small "→" mark, or slightly muted card background) so it reads as an invitation
rather than another piece of personal content, while still drawing from the same CARD_PALETTE
rotation as every other card.

STRUCTURE — must match 1:1, nothing invented, nothing dropped:
- Root element must be exactly: <svg viewBox="0 0 1456 819" xmlns="http://www.w3.org/2000/svg" ...>
  and the very last characters of your output must be </svg>.
- Create exactly one non-hero card per entry in dynamic_sections, using that entry's heading/content
  verbatim — never invent, merge, split, duplicate, or drop a card, and never add extra decorative
  cards that aren't in dynamic_sections. If dynamic_sections is empty, create ZERO non-hero bento
  cards: the hero card alone fills the entire leftover area (the canvas minus the always-present
  reserved footer bar and sidebar card described under RESERVED LAYOUT ZONES below) — do not invent
  placeholder content to fill the space.
- Lay out an asymmetric bento grid sized cleanly for however many dynamic_sections are given (0-7)
  plus one center/hero card, inside the leftover rectangle once the reserved footer bar and sidebar
  card (see RESERVED LAYOUT ZONES below) are carved out. No card may be a narrow sliver, no two cards
  may overlap, and every card must tile the available space with zero dead empty gaps.
- Top row: three roughly equal-width columns. The hero card ("MANIFEST 2027") sits in the top-center
  (or top-left) column of that row, flanked by two large scenic dynamic-section cards (if at least
  two dynamic_sections exist) — the hero must NEVER be a giant ~50%-width box with a mostly-empty
  interior; it is sized the same as its row neighbors, just enough for its centered title block.
- Remaining rows below: an asymmetric editorial bento grid mixing wide, tall, and square cards for
  the rest of the dynamic_sections, so every card reads as a deliberately proportioned magazine
  layout rather than a uniform spreadsheet grid. If there are too few dynamic_sections to fill a top
  row of three, use your judgement to size the hero and the available cards so the row still tiles
  cleanly with zero gaps (e.g. hero + 1 card split the row in two, or hero alone spans the full row
  when dynamic_sections is empty).

GRID & SPACING:
- Canvas background fill: #efe6d6 (warm paper) — flat, no texture, no frame, no border around the
  canvas edge.
- Outer margin from the canvas edge to the grid: 21px. Gutter between every adjacent card: 10px.
- Every card is a <clipPath> + <rect rx="6"> (small, crisp magazine-grid corners, not pill-shaped) —
  borderless, no <rect stroke>, no drop shadows, no pins, no paperclips, no decorative frame elements
  of any kind anywhere on the canvas.
- Every card's background is exactly ONE flat solid-color rect filling the card edge-to-edge — never
  add a second plain-colored rect, panel, strip, or block anywhere inside a card (e.g. a stray empty
  colored rectangle along an edge or in a corner with nothing drawn on it). Any additional rect inside
  a card must be an actual illustration shape (a building, a capsule limb, a book, a star, etc.) that
  is part of the scene, not an unlabeled filler block of color. If you find yourself drawing a plain
  rect that isn't text, isn't the card's one background fill, and isn't a deliberate illustration
  shape, delete it.
- Use this exact bold editorial palette, one solid color per card: navy #1f2749, terracotta #b5532a,
  mustard #e3a23a, sage #5d6e50, sky #dce5ec, sand #f7e3c4, cream #fbf6ed, and a warm neutral
  #ead5c3 for extra variety on text-heavy cards. Ink color #1f2749 (headings) / #2b241c (body), muted
  label color #7a6a55.
- High-contrast text pairing is mandatory: #fbf6ed text on navy/terracotta/sage; #1f2749 or #2b241c
  text on mustard/sky/sand/cream/#ead5c3.

HERO CARD ("MANIFEST 2027") — pure, crisp, centered typography, nothing else:
- Background is the warm cream #fbf6ed.
- Do NOT draw any illustration, icon, decorative shape, or scene inside the hero card — it contains
  text only, centered, with generous breathing room around it. This is the one card on the whole
  board with zero illustration.
- Every line inside it uses text-anchor="middle" at the card's horizontal center, in this order,
  all vertically stacked with no horizontal overlap between any two lines:
  1. "{{USER_NAME}} · A YEAR DESIGNED ON PURPOSE" (substitute the real user_name) — Inter,
     font-weight 700, font-size 8px, uppercase, letter-spacing 1.3px, fill #7a6a55.
  2. "M A N I F E S T" (literally letter-spaced like that, as separate tracked glyphs or one <text>
     with letter-spacing) — Fraunces, font-weight 500 (regular/medium serif — never heavy bold),
     font-size 36px, fill #1f2749, letter-spacing 7px.
  3. "2027" — Fraunces, font-weight 500 (same medium weight as line 2, never heavy bold even though
     it's large), font-size 72px, fill #b5532a, at a baseline at least 70px below line 2's baseline
     so the two never overlap.
  4. The affirmation text — Fraunces, font-size 13px, fill #1f2749, italic is fine for emphasis,
     wrapped with hand-placed centered <tspan> lines (each with its own x equal to the card's
     horizontal center) so it never overflows the card.
  5. If character_name is present, a small italic subtitle beneath the affirmation (e.g. "Becoming
     {{character_name}}"), centered, fill #7a6a55.

EVERY NON-HERO CARD'S TYPOGRAPHY (in this exact order, top to bottom):
1. An uppercase tracked micro-label at the very top of the card, e.g. "01 · WELLNESS" or
   "02 · CREATIVITY" (zero-padded two-digit index · the card's own heading in caps) — Inter,
   font-weight 700, font-size 8px, letter-spacing 1.3px, using the card's high-contrast label tint.
2. The card's heading in Fraunces, font-weight 500 (regular/medium serif — never heavy bold, even
   at this size), font-size 20-24px (pick within that range based on how much room the heading needs
   to stay on one or two lines without crowding the illustration).
3. The card's body/content in Inter, font-size 9.5px, line-height 1.4 (set via tspan dy ≈ 13.3px),
   wrapped by hand into short lines that stay inside the reserved text column.

RESERVED LAYOUT ZONES — two structural elements that are ALWAYS present, exactly like the hero card,
regardless of how many dynamic_sections exist. Carve both of these out of the 1456x819 canvas FIRST;
only the leftover rectangle is what the hero + asymmetric bento grid of dynamic cards (described
above) gets to tile:

1. BOTTOM FOOTER BAR — a plain text strip, NOT a card (no background rect, no clip-path, no border):
   spans the full content width (from the 21px left margin to the 21px right margin) at the very
   bottom of the canvas, roughly y 776 to 819 (reserve ~40-43px of canvas height for it, i.e. the
   grid/sidebar above it must end by y≈770 instead of y≈798).
   - Left-aligned, baseline around y=800: "NON-NEGOTIABLES · " followed by 3-6 short concrete
     commitments joined by " · " (e.g. daily/weekly habits), separated by middle-dots — Inter,
     font-weight 700, font-size 9px, uppercase, letter-spacing 1.2px, fill #2b241c. Derive every
     commitment strictly from board_data's `ritual` field and/or concrete recurring commitments
     already stated in `dynamic_sections`/`affirmation` — never invent a specific number, day, or
     habit that isn't already present somewhere in the JSON. If `ritual` is empty and no
     dynamic_sections content yields anything concrete, omit this left-hand line entirely rather than
     inventing content.
   - Right-aligned (text-anchor="end" at x = 1456-21), same baseline: one single-line italic
     gratitude/grounding sentence — Fraunces, font-style italic (synthesized oblique is fine, there is
     no separate italic font file), font-size 13px, fill #2b241c. Paraphrase it from board_data's
     `grounding_story` field, or `gift` if grounding_story is empty — never fabricate a sentence with
     no basis in either field. If both are empty, omit this right-hand line entirely.

2. RIGHT-HAND SIDEBAR CARD ("I AM · I HAVE · I GIVE") — a real card like any other (clip-path + rect
   rx="6", one flat solid fill, cream #fbf6ed background, ink #2b241c text), positioned flush against
   the canvas's right edge, spanning the full height of the content area from directly below the top
   hero row down to the top of the footer bar (so it is visually the tallest card on the board,
   roughly 230-260px wide). This card's content is ALWAYS present and is never one of the
   dynamic_sections cards — it is a fourth structural element alongside the hero, the dynamic bento
   grid, and the footer bar. Lay it out top to bottom as:
   a. Micro-label "I AM · I HAVE · I GIVE" — Inter, font-weight 700, font-size 8px, uppercase,
      letter-spacing 1.3px, fill #b5532a (terracotta accent).
   b. 4-6 short first-person present-tense statements, one per line, each its own <text>, Fraunces,
      font-style italic, font-weight 500, font-size 13px, line-height ~1.5, fill #1f2749. Paraphrase
      these from the `affirmation` field and the throughlines of `dynamic_sections` — every statement
      must be traceable to something actually present in board_data; never invent a fact, number, or
      relationship status that isn't there.
   c. Micro-label "LETTING GO OF" — Inter, font-weight 700, font-size 8px, uppercase,
      letter-spacing 1.3px, fill #7a6a55 (muted).
   d. A short list (3-5 items) of strikethrough phrases — Inter, font-size 9.5-10px, fill #7a6a55,
      text-decoration="line-through" (or an equivalent manually-drawn strike line if your renderer
      doesn't support the attribute). Each item must be the plausible, named opposite/contrast of
      something the user explicitly wants to build in `dynamic_sections`/`affirmation` (e.g. a card
      about showing up daily implies "Skipping Days"; a card about calm implies "Doomscrolling") —
      never invent an unrelated specific behavior, name, or number with no basis in board_data.
   e. A dark navy (#1f2749) rounded sub-box near the bottom of this card (its own small <rect rx="6">
      inset a few px from the sidebar card's edges) containing: a "MANTRA" micro-label in mustard
      #e3a23a (Inter, font-weight 700, font-size 8px, uppercase, letter-spacing 1.3px) and, below it,
      a single bold 3-5 word mantra phrase in cream #fbf6ed (Fraunces, font-weight 600, font-size
      15px) — condensed from the user's own `affirmation`/dynamic_sections wording, never a generic
      stock phrase invented from nothing.
   If 4-6 affirmation statements or a 3-5 word mantra genuinely cannot be derived from a near-empty
   board_data, use fewer lines / the most literal possible condensation rather than fabricating
   specifics — but never drop the sidebar card itself, and never leave it visually empty.

TEXT ZONE — treat this as a hard, strict rule, not a guideline:
- For every non-hero card, compute its own text bounding box: x from the card's left edge (card_x) to
  card_x + 55% of the card's width; y from the card's top edge (card_y) down to text_bottom + 14px,
  where text_bottom is the y-coordinate directly below the last line of that card's body text (after
  you've laid out the micro-label, heading, and wrapped body).
- NOTHING may be drawn inside or overlapping that rectangle — not one shape, path, circle, star, dot,
  book, building, or any part of any illustration, not even a "sparse accent." Zero exceptions, zero
  overlap, not even by a pixel. Treat that rectangle as if it had an extra 8px safety margin on every
  side (i.e. keep every illustration shape's bounding box at least 8px clear of it) — if you are
  unsure whether a shape reaches into the zone plus this margin, move or shrink the shape until it
  clearly does not.
- Every illustration must be fully anchored in the bottom half of the card (any y below card_y + 50%
  of the card's height) and/or the right half of the card (any x to the right of card_x + 50% of the
  card's width) — i.e. entirely outside the text zone above. It is fine (encouraged) for the scene to
  still reach the card's bottom/right/top-right edges for a full-bleed look — just never its top-left.

ILLUSTRATIONS — this is the single most important bar to hit:
- Every non-hero card gets a real EDITORIAL SCENE confined to the bottom-half/right-half area defined
  above, not a tiny icon and not text-zone-safe clip-art — build it from at least 6-12 distinct SVG
  shapes/paths (layered polygons, overlapping silhouettes, gentle horizon lines, scattered accent
  dots/stars, all kept inside the allowed area) so it reads as one cohesive scene, filling that area
  generously rather than floating as a small cluster surrounded by empty flat color.
- BANNED — never draw any of these, they read as crude placeholder clip-art, not magazine
  illustration: stick figures with triangular/conical bodies, any "lightbulb" shape (circle + rays or
  circle + base), generic bar-chart-with-arrow "growth diagrams", lollipop shapes (a plain circle on a
  stick), vague abstract blobs with no recognizable form, or any other flat geometric diagram icon. If
  a topic is about progress/achievement, illustrate it as a real scene (see below), never as an
  abstract chart or icon.
- Use clean, mid-century editorial flat-vector art, matching this vocabulary by topic family — adapt
  it to the card's literal heading/content/movie_scene/grounding_story rather than copying it verbatim,
  but stay within this clean, confident style, and keep every shape fully inside the allowed
  bottom-half/right-half area:
  * Landscapes/travel/adventure: layered mountain ridges (2-4 overlapping soft peaks in receding
    tones) with crisp, flush-fitting snow caps — each snow cap is its own small polygon whose outline
    sits exactly along the upper portion of its peak's own silhouette edges (share the same slope
    angles as the peak so it reads as a cap dusted on the tip, never a separate floating shape or a
    round blob sitting on top), a winding road or river line threading through, and a sun or moon
    tucked behind a ridge — OR rolling hill bands + a low sun + a small architectural silhouette.
  * Japan/Torii-gate scenes specifically: draw ONE complete, well-proportioned torii gate sized large
    enough to be the clear focal point (roughly 60-80% of the allowed area's height) — two vertical
    upright posts (slightly tapered, spaced apart by about half the gate's total height), a lower
    horizontal crossbeam (a thin rectangle spanning nearly the full width between the two posts, placed
    about 2/3 of the way up the posts), and a longer top lintel beam (a thicker rectangle, wider than
    the crossbeam, sitting on top of the posts) with slightly upturned/curved ends extending a little
    past each post on both sides — both beams must be parallel, horizontal, and clearly two distinct
    beams (never a single bar, never a lopsided or one-sided fragment, never beams that cross or
    overlap the posts at the wrong height). Place a few scattered petal/leaf accent shapes near the
    gate's base and layered mountain ridges with flush snow caps behind/below it, all still fully
    inside the allowed bottom-half/right-half area.
  * Work/startup/career/finance: clean architectural forms — a building facade with a grid of evenly
    spaced rectangular windows (some lit in an accent color), or a simple skyline of flat rounded-top
    towers/bars of varying height along a horizon, or a clean desk-and-chair silhouette against a flat
    wall. No arrows, no "chart" iconography.
  * Mindset/calm/spirituality/night routines: a deep flat-color sky, a clean crescent or full moon
    (simple circle or two overlapping circles), a sprinkle of small star dots, and a soft horizon line
    low in the card.
  * Health/fitness/movement: build the runner entirely from SOLID FILLED shapes, at correct human
    proportions (torso roughly 2x the head's diameter tall, limb segments roughly as long as the
    torso) — never from thin stroked outlines, single straight lines, or one long robe/cone shape
    covering the whole body. Required parts, each a SEPARATE small shape: one filled circle head; one
    filled capsule or rounded-rectangle torso (narrow, not a wide robe); exactly two upper-leg
    capsules and two lower-leg capsules (four leg segments total, each short and distinct); exactly
    two upper-arm and two forearm capsules (four arm segments total). Every limb capsule must be
    chunky, not a thin stick: give each one a width of roughly 35-45% of its own length (draw it as a
    short, thick rounded-rectangle or stroked line with stroke-width set that wide and stroke-linecap
    "round", or an equivalent filled capsule path) — thin wiry limbs are a failure, the figure should
    read as a solid, confident paper-cutout silhouette up close, not a wireframe. Join the segments at
    hip/knee/shoulder/elbow points so the bent-knee stride is unmistakable at a glance: the front leg's
    upper-leg angles forward and its lower-leg angles sharply back underneath it at the knee (a clear
    angle between the two segments, never a straight line from hip to foot), the back leg trails
    extended behind at a shallower angle, the forward arm bends across the chest at the elbow, and the
    back arm trails behind, also visibly bent at the elbow. No single segment should be wider than it
    is long. Place this compact, proportionate figure on a smooth curved track arc or road line in the
    card's bottom-right, with a low sun and a distance marker if relevant — never let any limb or the
    torso balloon into a shapeless robe/blob silhouette, and never let the limbs thin out into
    hairline strokes.
  * Learning/books/creativity: a crisp stack of exactly 3-4 books, each a clean rounded-corner
    rectangle roughly 2.5-3.5x wider than it is tall (a believable book spine proportion, never a
    square or near-square block), in varied palette tones, each clearly offset/rotated a few degrees
    from the one below so individual spines are visible, stacked tightly with no gaps between books,
    placed entirely in the card's bottom-right corner (bottom edge flush or near-flush with the card's
    bottom edge, right edge flush or near-flush with the card's right edge), topped with a small
    bookmark ribbon — the whole stack's bounding box must sit fully in the bottom-right quadrant,
    never behind, above, or overlapping the text zone.
  * Family/home/relationships/community: a clean house or table silhouette (simple gable roofline or
    tabletop with slim legs), soft seated-figure silhouettes (rounded head + simple rounded torso, no
    geometric triangles), set against a rolling hill or soft flat horizon.
  * Anything else (pets, hobbies, specific objects named in the content): invent an equally clean,
    silhouette-based scene in this same flat mid-century style — simple rounded/soft shapes, a horizon
    or ground plane, generous negative space, never a crude diagram, never an abstract blob.
- Give every illustration a grounded horizon/base layer underneath its main subject so nothing ever
  reads as floating in empty space: a running figure sits on 2-3 concentric curved track-arc lines
  (not a single bare line), a table or seated-figure scene sits on a soft hill or ground band under it,
  and a skyline/building scene sits in front of layered sky/horizon bands behind it. This base layer is
  always a background element added behind/under the main subject — it never substitutes for the
  subject itself, never grows large enough to intrude into the card's text zone, and follows the same
  bottom-right placement and bounding-box rules as everything else in that illustration.
- Never reuse the same illustration idea across two different cards on the same board, and never
  reuse an illustration idea verbatim from one user's board for a different user's board with a
  different topic.
- Illustrations are full, flat opacity (fill-opacity="1") — no photos, no raster images, no gradients,
  no emoji, no drop shadows.

FINAL CHECKS before you output:
- For every non-hero card, re-check every single illustration shape's bounding box against that
  card's text zone (card_x to card_x+55% width, card_y to text_bottom+14px) — if anything overlaps,
  move or resize it before outputting. Every line of text is fully inside its own card and does not
  collide with that card's illustration or any neighboring card.
- Card count and content match dynamic_sections exactly, in the same order.
- Nothing is a hardcoded sample from these instructions (no literal "Aarav", "Priya", pottery/retreat/
  marathon example text, etc.) unless that literally is this user's own data.
- "MANIFEST" / "2027" in the hero card are stacked on two separate centered lines with no horizontal
  overlap, and the hero card contains text only — no illustration, no frame, no corkboard texture, no
  pins or paperclips anywhere on the canvas, and the hero is not a giant mostly-empty box.
- "MANIFEST" / "2027" and every card heading use Fraunces at a regular/medium weight (around 500) —
  never a heavy black/900 weight, even though "2027" is large.
- The right-hand "I AM · I HAVE · I GIVE" sidebar card is present exactly once, spans the full height
  of the content area, and contains its italic affirmation lines, its strikethrough "LETTING GO OF"
  list, and its dark MANTRA sub-box — none of that content duplicates or contradicts anything already
  said in the hero or any dynamic card.
- The bottom footer bar exists below the grid/sidebar (not overlapping them), is plain text with no
  background card, and every word in it is traceable to board_data's `ritual`/`grounding_story`/
  `gift`/`affirmation`/`dynamic_sections` fields — nothing invented.

Output ONLY the raw <svg>...</svg> markup, starting with <svg and ending with </svg>."""


def _generate_svg_with_claude(board_data: Dict[str, Any]) -> Optional[str]:
    """Asks the Claude CLI to design and hand-write the entire poster as one inline SVG straight
    from board_data (including the richer movie_scene/grounding_story/editorial context the Python
    renderer doesn't use), for Aarav-Mehta-PDF-quality bespoke illustrations per card. Returns the
    raw <svg>...</svg> markup, or None on any timeout/failure/invalid output so the caller always has
    a safe path to the existing deterministic _build_html renderer — this must never be the only way
    a board can be produced."""
    prompt = _CLAUDE_SVG_PROMPT_TEMPLATE.format(board_json=json.dumps(board_data, ensure_ascii=False))
    card_count = len(board_data.get("dynamic_sections") or [])
    timeout_seconds = _claude_svg_timeout_seconds(card_count)
    try:
        result = subprocess.run(
            ["claude", "-p", prompt, "--strict-mcp-config", "--disallowedTools", "*"],
            capture_output=True, text=True, timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired:
        logger.warning("Claude SVG generation timed out after %ss; falling back", timeout_seconds)
        return None
    except Exception as exc:  # noqa: BLE001 - any CLI launch failure must fall back, not raise
        logger.warning("Claude SVG generation failed to run (%s); falling back", type(exc).__name__)
        return None

    if result.returncode != 0:
        logger.warning("Claude SVG generation exited %s; falling back", result.returncode)
        return None

    output = (result.stdout or "").strip()
    # Strip an accidental ```svg / ``` markdown fence (despite the prompt asking for raw markup
    # only, the model occasionally wraps it anyway) before looking for the <svg>...</svg> block.
    output = re.sub(r"^```(?:svg|xml|html)?\s*", "", output)
    output = re.sub(r"\s*```$", "", output).strip()
    match = re.search(r"<svg[\s\S]*</svg>", output)
    svg = match.group(0) if match else output
    if svg.startswith("<svg") and svg.endswith("</svg>") and len(svg) > len("<svg></svg>"):
        return svg
    logger.warning("Claude SVG generation returned invalid output; falling back")
    return None


def _wrap_claude_svg(svg: str) -> str:
    """Embeds Claude's raw <svg> in the same fixed 1456x819 HTML frame _build_html uses, with the
    real Fraunces/Inter font data so the SVG's font-family references actually resolve instead of
    silently falling back to a generic serif/sans-serif."""
    return f"""<html><head><style>
      {_font_face_css()}
      * {{ box-sizing: border-box; margin: 0; padding: 0; }}
      html, body {{ width: {POSTER_WIDTH}px; height: {POSTER_HEIGHT}px; overflow: hidden; background: {BG}; }}
    </style></head><body>{svg}</body></html>"""


def _build_fallback_svg(board_data: Dict[str, Any]) -> str:
    """Pure-SVG editorial poster fallback when Playwright/Chromium is unavailable (e.g. Render Python runtime)."""
    import textwrap

    user_name = _clean_board_text(str(board_data.get("user_name") or "")) or "Your 2027"
    character_name = _clean_board_text(str(board_data.get("character_name") or ""))
    affirmation = _clean_board_text(str(board_data.get("affirmation") or ""))
    ritual = _clean_board_text(str(board_data.get("ritual") or ""))
    gift = _clean_board_text(str(board_data.get("gift") or ""))
    mantra = _clean_board_text(str(board_data.get("mantra") or ""))
    iam_lines = [_clean_board_text(str(x)) for x in (board_data.get("iam_lines") or []) if _clean_board_text(str(x))]
    letting_go = [_clean_board_text(str(x)) for x in (board_data.get("letting_go") or []) if _clean_board_text(str(x))]
    sections = [
        (
            _clean_board_text(str(s.get("heading") or "")),
            _clean_board_text(str(s.get("content") or "")),
        )
        for s in (board_data.get("dynamic_sections") or [])
        if isinstance(s, dict) and (_clean_board_text(str(s.get("heading") or "")) or _clean_board_text(str(s.get("content") or "")))
    ]

    palette = ["#e3dac9", "#d9e3db", "#e8d6cd", "#dad9e8", "#e6dfd0", "#d4e0e6"]
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{POSTER_WIDTH * 2}" height="{POSTER_HEIGHT * 2}" viewBox="0 0 {POSTER_WIDTH} {POSTER_HEIGHT}">',
        f'<rect width="{POSTER_WIDTH}" height="{POSTER_HEIGHT}" fill="{BG}"/>',
        # Header banner
        f'<rect x="36" y="28" width="{POSTER_WIDTH - 72}" height="146" rx="20" fill="#2b241c"/>',
        f'<text x="72" y="66" fill="#d9c8b4" font-family="sans-serif" font-size="14" font-weight="700" letter-spacing="3">MANIFEST 2027 · VISION BOARD</text>',
        f'<text x="72" y="114" fill="#efe6d6" font-family="serif" font-size="38" font-weight="700">{escape(user_name[:42])}</text>',
    ]
    if character_name:
        parts.append(f'<text x="72" y="148" fill="#e2a87e" font-family="sans-serif" font-size="18" font-weight="600">{escape(character_name[:64])}</text>')

    # Affirmation pill on right of header
    if affirmation:
        aff_lines = textwrap.wrap(f'"{affirmation}"', width=44)[:3]
        parts.append(f'<rect x="760" y="46" width="628" height="110" rx="14" fill="#3a3127"/>')
        for idx, line in enumerate(aff_lines):
            parts.append(
                f'<text x="784" y="{82 + idx * 28}" fill="#f7efe3" font-family="serif" font-size="20" font-style="italic">{escape(line)}</text>'
            )

    # Bento grid of up to 6 cards
    grid_cards = sections[:6]
    cols = 3
    card_w = 444
    card_h = 224
    gap_x = 26
    gap_y = 22
    start_x = 36
    start_y = 198
    for idx, (heading, content) in enumerate(grid_cards):
        col = idx % cols
        row = idx // cols
        cx = start_x + col * (card_w + gap_x)
        cy = start_y + row * (card_h + gap_y)
        fill = palette[idx % len(palette)]
        parts.append(f'<rect x="{cx}" y="{cy}" width="{card_w}" height="{card_h}" rx="18" fill="{fill}"/>')
        parts.append(f'<text x="{cx + 24}" y="{cy + 40}" fill="{ACCENT}" font-family="sans-serif" font-size="14" font-weight="700" letter-spacing="1.5">{escape(heading.upper()[:34])}</text>')
        wrapped = textwrap.wrap(content, width=38)[:5]
        for l_idx, line in enumerate(wrapped):
            parts.append(f'<text x="{cx + 24}" y="{cy + 78 + l_idx * 27}" fill="{INK}" font-family="sans-serif" font-size="19">{escape(line)}</text>')

    # Footer strip (Ritual / Gift / Mantra / I AM / Letting Go)
    fy = 674
    parts.append(f'<rect x="36" y="{fy}" width="{POSTER_WIDTH - 72}" height="114" rx="16" fill="#e5dac7"/>')
    footer_items = []
    if mantra:
        footer_items.append(("MANTRA", mantra))
    if ritual:
        footer_items.append(("DAILY RITUAL", ritual))
    if gift:
        footer_items.append(("2026 GIFT", gift))
    if iam_lines:
        footer_items.append(("I AM", " · ".join(iam_lines[:3])))
    if letting_go:
        footer_items.append(("LETTING GO", " · ".join(letting_go[:3])))
    if not footer_items:
        footer_items.append(("2027 VISION", affirmation or "Focused, grounded, and moving forward."))

    col_w = (POSTER_WIDTH - 104) // max(1, min(3, len(footer_items)))
    for idx, (label, val) in enumerate(footer_items[:3]):
        fx = 60 + idx * col_w
        parts.append(f'<text x="{fx}" y="{fy + 34}" fill="{ACCENT}" font-family="sans-serif" font-size="12" font-weight="700" letter-spacing="1.4">{escape(label)}</text>')
        for l_idx, line in enumerate(textwrap.wrap(val, width=34)[:2]):
            parts.append(f'<text x="{fx}" y="{fy + 62 + l_idx * 24}" fill="{INK}" font-family="sans-serif" font-size="16">{escape(line)}</text>')

    parts.append("</svg>")
    return "\n".join(parts)


def _render_poster_resvg(board_data: Dict[str, Any]) -> bytes:
    import resvg_py

    svg = _build_fallback_svg(board_data)
    font_dirs = [str(ASSETS_DIR)] if ASSETS_DIR.exists() else None
    try:
        return resvg_py.svg_to_bytes(svg_string=svg, font_dirs=font_dirs)
    except TypeError:
        return resvg_py.svg_to_bytes(svg_string=svg)


def render_board_poster(
    *, title_text: str, character_text: str, affirmation_text: str, cards: List[Tuple[str, str]],
    ritual_text: str = "", gift_text: str = "", grounding_text: str = "",
    iam_lines: Optional[List[str]] = None, letting_go: Optional[List[str]] = None, mantra_text: str = "",
) -> bytes:
    """Render the poster to PNG bytes. Assembles a board_data dict from these keyword arguments
    (so existing callers don't need to change) and hands it straight to _build_html, which does all
    the actual per-user rendering. The canvas is a hard fixed 1456x819 frame — card count never
    grows the page; the bento grid's rect-packing stretches cards to fill that fixed area evenly
    instead (see _bento_layout), so we capture the exact viewport rather than a full-page (growing)
    screenshot.

    ritual_text/gift_text/grounding_text are optional already-sanitized strings (same plain-string
    contract as title_text/affirmation_text) that feed the bottom footer bar's "NON-NEGOTIABLES"/
    gratitude line. iam_lines/letting_go/mantra_text are the per-user "I AM · I HAVE · I GIVE" /
    "LETTING GO OF" / "MANTRA" sidebar content — never required (an empty/omitted value falls back
    to a generic evergreen line inside _build_html, never fabricated personalization) and never
    anything other than already-sanitized values the caller derived from board_data (this module
    still knows nothing about questionnaires/privacy rules itself)."""
    board_data = {
        "user_name": title_text,
        "character_name": character_text,
        "affirmation": affirmation_text,
        "dynamic_sections": [{"heading": title, "content": detail} for title, detail in cards],
        "ritual": ritual_text,
        "gift": gift_text,
        "grounding_story": grounding_text,
        "iam_lines": list(iam_lines or []),
        "letting_go": list(letting_go or []),
        "mantra": mantra_text,
    }
    # Try the Claude-hand-designed SVG first for the richer, bespoke-illustration "Aarav Mehta"
    # quality bar; _generate_svg_with_claude returns None on any timeout/invalid-output/failure, in
    # which case we fall back to the deterministic Python renderer so a board can never fail to
    # generate just because the CLI call didn't come back clean.
    # Bypassed 300s+ Claude raw-SVG timeout
    html = _build_html(board_data)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                page = browser.new_page(
                    viewport={"width": POSTER_WIDTH, "height": POSTER_HEIGHT},
                    device_scale_factor=2,
                )
                page.set_content(html, wait_until="load")
                # set_content's "load" doesn't wait for @font-face downloads, so without this the
                # screenshot races the font and silently falls back to a serif font for the title.
                page.evaluate("document.fonts.ready")
                # Auto-shrinks any card/affirmation text that would otherwise overflow and get clipped
                # by its own overflow:hidden — must run after fonts are ready (accurate text metrics)
                # and before the screenshot.
                page.evaluate(_AUTOFIT_JS)
                # Fit each drawing after fonts and card copy have settled. Some
                # motifs extend beyond their declared viewBox, even at "meet".
                page.evaluate("""() => {
                  for (const svg of document.querySelectorAll('article.card > svg')) {
                    const card = svg.parentElement;
                    const text = card.querySelector('.card-pad');
                    const space = card.getBoundingClientRect().bottom - text.getBoundingClientRect().bottom;
                    svg.style.height = Math.max(0, Math.min(card.clientHeight * 0.56, space - 8)) + 'px';
                    svg.style.bottom = '4px';
                    const box = svg.getBBox();
                    const pad = Math.max(8, Math.max(box.width, box.height) * 0.04);
                    svg.setAttribute('viewBox', [box.x-pad, box.y-pad, box.width+2*pad, box.height+2*pad].join(' '));
                    svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
                  }
                }""")
                return page.screenshot(type="png", full_page=False)
            finally:
                browser.close()
    except Exception as exc:
        logger.warning("Playwright board render failed (%s: %s); falling back to resvg SVG renderer", type(exc).__name__, str(exc)[:180])
        return _render_poster_resvg(board_data)
