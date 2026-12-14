"""Option B: render already-sanitized board content into a single high-resolution warm kraft
scrapbook poster PNG using a real browser engine (Playwright/Chromium), instead of laying out many
small Miro sticky-note objects by hand.

This module is a pure rendering layer — it takes plain, already-sanitized strings/tuples and knows
nothing about questionnaires, transcripts, privacy rules, or dynamic_sections. All of that logic
stays exactly where it already lives (extract_manifestation_board / BOARD_PROMPT / miro_board.py's
_goal_cards), so the accuracy/privacy/correction rules are untouched. Keeping this one-directional
(miro_board.py imports this module, never the reverse) avoids any circular import.

Using CSS flexbox/grid for layout means the browser itself handles wrapping and sizing, so cards
can't overlap or clip the way hand-computed pixel positions could — the main risk Option A's manual
layout math carried.
"""
import base64
import math
import re
from html import escape
from pathlib import Path
from typing import List, Tuple

from playwright.sync_api import sync_playwright

ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
CAVEAT_FONT_PATH = ASSETS_DIR / "Caveat-Bold.ttf"
BODY_FONT_PATH = ASSETS_DIR / "PatrickHand-Regular.ttf"
# Editorial pairing used for each card's own heading/body (the handwritten Caveat/PatrickHand pair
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
# boundary; card height is solved via CSS grid fr-rows so content always fills it, see _build_html).
POSTER_WIDTH = 1800
POSTER_HEIGHT = 1200
FRAME_THICKNESS = 46

# Small, deterministic per-card tilts so the collage reads as handmade rather than printed, while
# staying well within each card's own padding so a rotated corner never visually clips against a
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


# Large, rich flat-vector scenic illustrations, one per theme — each a full-width landscape scene
# (not a small glyph icon) meant to sit as a soft watermark across the bottom of a card, behind the
# text layer (see .card-illustration). viewBox is a wide 160x90 "postcard" so every scene reads
# cleanly when stretched to the card's full width.
_SCENIC_SVGS = {
    # mountains / travel
    "mountains": """<svg viewBox="0 0 160 90" xmlns="http://www.w3.org/2000/svg">
        <circle cx="124" cy="22" r="14" fill="#F4C64C"/>
        <path d="M0 80 L34 32 L54 56 L80 20 L112 80 Z" fill="#B9D6A8"/>
        <path d="M40 80 L76 38 L100 66 L136 28 L160 80 Z" fill="#8FBB86"/>
        <path d="M76 38 L84 48 L68 48 Z" fill="#E7EEF0"/>
        <path d="M136 28 L144 38 L128 38 Z" fill="#E7EEF0"/>
        <path d="M0 78 Q40 70 80 78 T160 76 V90 H0 Z" fill="#D9A769"/>
      </svg>""",
    # running / track
    "runner": """<svg viewBox="0 0 160 90" xmlns="http://www.w3.org/2000/svg">
        <circle cx="128" cy="18" r="12" fill="#F4C64C"/>
        <circle cx="52" cy="26" r="7" fill="#4C3A2E"/>
        <path d="M52 34 L42 50 L50 60 L38 78 M52 34 L66 46 L60 78 M66 46 L82 40 M42 50 L26 54"
          fill="none" stroke="#4C3A2E" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>
        <path d="M0 82 H160" stroke="#8FBB86" stroke-width="10"/>
        <path d="M14 82 V72 M46 82 V72 M78 82 V72 M110 82 V72 M142 82 V72"
          stroke="#E8D7B8" stroke-width="4" stroke-dasharray="10 10"/>
      </svg>""",
    # studio / desk
    "studio": """<svg viewBox="0 0 160 90" xmlns="http://www.w3.org/2000/svg">
        <circle cx="132" cy="18" r="10" fill="#F4C64C"/>
        <rect x="18" y="38" width="70" height="38" fill="#D9A769"/>
        <path d="M14 38 L53 16 L92 38 Z" fill="#B9794A"/>
        <rect x="42" y="54" width="18" height="22" fill="#7A5438"/>
        <rect x="96" y="48" width="46" height="28" fill="#E8D7B8"/>
        <path d="M94 48 L119 32 L144 48 Z" fill="#C9986A"/>
        <rect x="0" y="80" width="160" height="10" fill="#B9865A"/>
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
    # books / learning
    "books": """<svg viewBox="0 0 160 90" xmlns="http://www.w3.org/2000/svg">
        <rect x="20" y="58" width="58" height="9" rx="2" fill="#4C8BE2"/>
        <rect x="26" y="47" width="52" height="9" rx="2" fill="#E2574C"/>
        <rect x="18" y="36" width="56" height="9" rx="2" fill="#4CAF6E"/>
        <path d="M94 34 L130 34 L136 76 L100 80 Z" fill="#F6EFE2" stroke="#C9A989" stroke-width="2"/>
        <path d="M100 34 L100 80 M112 38 L112 76 M106 42 L124 42 M106 50 L124 50 M106 58 L122 58"
          stroke="#C9A989" stroke-width="2" fill="none"/>
        <circle cx="132" cy="16" r="8" fill="#F4C64C"/>
        <rect x="0" y="80" width="160" height="10" fill="#E8D7B8"/>
      </svg>""",
    # sunrise / calendar — a new-year, fresh-start motif distinct from the travel mountains scene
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
    # moon / calm
    "moon": """<svg viewBox="0 0 160 90" xmlns="http://www.w3.org/2000/svg">
        <path d="M118 12 A24 24 0 1 0 122 58 A18 18 0 0 1 118 12 Z" fill="#8C8FC9"/>
        <circle cx="30" cy="24" r="2.4" fill="#D9D7F2"/>
        <circle cx="48" cy="14" r="1.8" fill="#D9D7F2"/>
        <circle cx="20" cy="42" r="1.6" fill="#D9D7F2"/>
        <path d="M0 76 Q40 60 80 72 T160 68 V90 H0 Z" fill="#B7B9E6"/>
      </svg>""",
}
_DEFAULT_SCENIC = "mountains"
_SCENIC_THEME_ORDER = ("mountains", "runner", "studio", "family", "books", "sunrise", "moon")

# Checked in order against a card's own heading+content text; first match wins, so a more specific
# theme (e.g. "studio") outranks a broader one if a card happens to mention both. This is only the
# *preferred* theme per card — _assign_scenic_themes below re-resolves collisions so no two cards
# on the same board ever end up with the same illustration. "books" is checked first so any card
# mentioning books/reading/studying/learning always prefers the books scene, even if it also
# touches on a keyword from a later, broader category.
_SCENIC_KEYWORDS = (
    ("books", r"\b(?:book|read|reading|learn|study|studying|studied|course|music|song|write|writing|podcast|craft)\w*\b"),
    ("studio", r"\b(?:studio|build|building|construct|workshop|office|renovat|design(?:ing)?|space)\w*\b"),
    ("runner", r"\b(?:run|running|fitness|health|gym|workout|exercise|marathon|train(?:ing)?|strength|body)\w*\b"),
    ("family", r"\b(?:famil|kid|child|parent|partner|friend|relationship|home|love(?:d)?|people|together)\w*\b"),
    ("moon", r"\b(?:mind|mindset|calm|rest|sleep|peace|reflect|meditat|clarity|quiet|still(?:ness)?)\w*\b"),
    ("sunrise", r"\b(?:grow|growth|progress|step|goal|plan|money|financ|career|business|courage|habit|calendar|schedule|year|new)\w*\b"),
    ("mountains", r"\b(?:travel|trip|journey|mountain|hike|hiking|explore|adventure|abroad|wander|vision)\w*\b"),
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
    the next not-yet-used theme (fixed rotation order) instead; only once every one of the 7
    themes is in use does a board with more than 7 cards start reusing them, round-robin, since at
    that point a true one-theme-per-card board is no longer possible."""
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
    return _SCENIC_SVGS.get(theme, _SCENIC_SVGS[_DEFAULT_SCENIC])


def _card_html(title: str, detail: str, color: str, tilt: float, pin_color: str, theme: str, span: int = 1) -> str:
    span_style = f" grid-column: span {span};" if span > 1 else ""
    return (
        f'<div class="card" style="background:{color}; transform: rotate({tilt}deg);{span_style}">'
        f'{_pushpin_svg(pin_color)}'
        f'<div class="card-text">'
        f'<div class="card-title">{escape(title)}</div>'
        f'<div class="card-body">{escape(detail)}</div>'
        f'</div>'
        f'<div class="card-illustration">{_scenic_svg(theme)}</div>'
        f"</div>"
    )


def _font_data_uri(path: Path) -> str:
    # Chromium refuses file:// font loads on a page set via set_content (a different-origin
    # restriction, not a permissions issue) — embedding the font inline sidesteps that entirely.
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:font/ttf;base64,{encoded}"


def _trailing_span(num_cards: int, rows: int, affirmation_cells: frozenset) -> int:
    """How many grid columns the last card should span so a trailing, less-than-full last row
    (e.g. 7 cards + 1 affirmation leaving one lone card in row 3) stretches to fill the row instead
    of leaving bare cork showing. 1 (no stretch) whenever the row is already full or the only gap
    would overlap a cell the affirmation itself already occupies (affirmation_cells has more than
    one entry when it's spanning multiple columns, e.g. the 5-total-card balance case)."""
    slots = [i for i in range(rows * 3) if i not in affirmation_cells][:num_cards]
    if not slots:
        return 1
    last_slot = slots[-1]
    row, col = divmod(last_slot, 3)
    row_cells = range(row * 3, row * 3 + 3)
    # Cells to the right of the last card, in its row, that nothing else (a card or the
    # affirmation) occupies.
    free_right = [c for c in row_cells if c % 3 > col and c not in affirmation_cells and c not in slots]
    if len(free_right) != (2 - col):
        return 1  # something else (the affirmation) sits in the gap — don't span over it
    return 1 + len(free_right)


def _cards_html(cards: List[Tuple[str, str]], rows: int, affirmation_cells: frozenset) -> str:
    span = _trailing_span(len(cards), rows, affirmation_cells)
    themes = _assign_scenic_themes(cards)
    return "".join(
        _card_html(
            title, detail,
            CARD_COLORS[index % len(CARD_COLORS)],
            TILTS[index % len(TILTS)],
            PIN_COLORS[index % len(PIN_COLORS)],
            themes[index],
            span=span if index == len(cards) - 1 else 1,
        )
        for index, (title, detail) in enumerate(cards)
    )


def _build_html(title_text: str, character_text: str, affirmation_text: str, cards: List[Tuple[str, str]]) -> str:
    caveat_uri = _font_data_uri(CAVEAT_FONT_PATH)
    body_uri = _font_data_uri(BODY_FONT_PATH)
    serif_uri = _font_data_uri(CARD_SERIF_FONT_PATH)
    sans_uri = _font_data_uri(CARD_SANS_FONT_PATH)
    subtitle_text = character_text or DEFAULT_SUBTITLE

    # Place the affirmation card in the middle row of column 2 of the 3-column grid, so the
    # surrounding pastel notes balance it on every side rather than pushing it to one edge.
    rows = max(1, math.ceil((len(cards) + 1) / 3))
    middle_row = rows // 2 + 1
    affirmation_col = 2  # 1-based CSS grid-column

    # Special case: exactly 4 cards + 1 affirmation (5 total) fills a 3x2 grid with one cell of
    # slack left over after 4 single-cell cards. Rather than stretching the last card over that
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
    cards_markup = _cards_html(cards, rows, affirmation_cells)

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
         every card stretches to a full, tall tile instead of a thin strip hugging its own text,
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
      .card {{
        position: relative; border: 2px solid {BORDER}; border-radius: 6px; padding: 22px 24px 18px;
        display: flex; flex-direction: column; justify-content: flex-start;
        box-shadow: 0 10px 22px rgba(0,0,0,0.26); overflow: hidden;
      }}
      .card .pin {{ position: absolute; top: -15px; left: 50%; transform: translateX(-50%); }}
      /* Short, punchy copy (capped upstream to ~18-25 words / 2 lines) sits in its own flex region
         at the TOP of the card — natural height, never stretched — so the full-opacity scenic
         illustration below it always has the card's own bottom ~45% free and clear, with zero
         overlap between the two by construction (document flow, not layering). */
      .card-text {{
        flex: none; display: flex; flex-direction: column; gap: 8px; max-height: 55%; min-height: 0;
        overflow: hidden; text-align: left; align-items: flex-start;
      }}
      /* Editorial pairing: crisp serif heading over clean sans-serif body, both anchored top-left
         (the handwritten Caveat/PatrickHand voice stays on the header banner + affirmation note). */
      .card-title {{
        font-family: 'PlayfairDisplay', Georgia, serif; font-weight: 700; font-size: 26px; flex: none;
        line-height: 1.2; text-align: left;
      }}
      .card-body {{
        font-family: 'Inter', 'Segoe UI', sans-serif;
        font-size: 22px; line-height: 1.4; overflow-wrap: break-word; text-align: left;
        -webkit-font-smoothing: antialiased; text-rendering: optimizeLegibility;
      }}
      /* Vibrant, full-opacity scenic illustration filling whatever vertical room the short card
         copy leaves — flex:1 against .card-text's fixed natural height means it always claims
         roughly the card's bottom 40-50%, growing or shrinking slightly with row height but never
         touching the text above it. Negative margins cancel the card's own padding on all three
         remaining sides so the scene bleeds edge-to-edge to the card's true left/right/bottom
         borders instead of floating inside an inset box — .card's overflow:hidden + border-radius
         clips it back to the card's own rounded corners, so the bleed never escapes the note. */
      .card-illustration {{
        flex: 1 1 auto; min-height: 0; margin: 6px -24px -18px -24px;
        display: flex; align-items: flex-end; justify-content: center;
      }}
      .card-illustration svg {{ width: 100%; height: 100%; display: block; }}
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
          {cards_markup}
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
# a readable floor — run after fonts are loaded and before the screenshot so neither a card's text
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
  document.querySelectorAll('.card-text').forEach((el) => shrink(el, 15));
  document.querySelectorAll('.affirmation-fit').forEach((el) => shrink(el, 16));
}
"""


def render_board_poster(
    *, title_text: str, character_text: str, affirmation_text: str, cards: List[Tuple[str, str]],
) -> bytes:
    """Render the poster to PNG bytes. The canvas is now a hard fixed 3:2 frame (POSTER_WIDTH x
    POSTER_HEIGHT) — card count no longer grows the page; the grid's fr-sized rows stretch cards
    to fill that fixed area evenly instead (see _build_html), so we capture the exact viewport
    rather than a full-page (growing) screenshot."""
    html = _build_html(title_text, character_text, affirmation_text, cards)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": POSTER_WIDTH, "height": POSTER_HEIGHT})
            page.set_content(html, wait_until="load")
            # set_content's "load" doesn't wait for @font-face downloads, so without this the
            # screenshot races the font and silently falls back to a serif font for the title.
            page.evaluate("document.fonts.ready")
            # Auto-shrinks any card/affirmation text that would otherwise overflow and get clipped
            # by the card's own overflow:hidden — must run after fonts are ready (accurate text
            # metrics) and before the screenshot.
            page.evaluate(_AUTOFIT_JS)
            return page.screenshot(type="png", full_page=False)
        finally:
            browser.close()
