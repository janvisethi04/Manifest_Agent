"""Render already-sanitized board content into a single high-resolution poster PNG using a real
browser engine (Playwright/Chromium), instead of laying out many small Miro sticky-note objects by
hand.

This module is a pure rendering layer — it takes plain, already-sanitized strings/tuples and knows
nothing about questionnaires, transcripts, privacy rules, or dynamic_sections. All of that logic
stays exactly where it already lives (extract_manifestation_board / BOARD_PROMPT / miro_board.py's
_goal_cards / _poster_payload), so the accuracy/privacy/correction rules are untouched. Keeping this
one-directional (miro_board.py imports this module, never the reverse) avoids any circular import.

Visual language: a warm wooden-framed corkboard shell (kept from the original design) wrapping an
Editorial Bento Grid canvas — a cream, color-blocked, magazine-style layout (serif display heading +
clean sans-serif body, flat minimalist inline-SVG icons auto-matched from each card's own text, no
external image APIs) inspired by the "Manifest 2027" editorial vision-board PDF format. CSS grid
handles wrapping/sizing so cards can't overlap or clip the way hand-computed pixel positions could.
"""
import base64
import math
import re
from html import escape
from pathlib import Path
from typing import List, Tuple

from playwright.sync_api import sync_playwright

ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
DISPLAY_FONT_PATH = ASSETS_DIR / "PlayfairDisplay-Bold.ttf"
BODY_FONT_PATH = ASSETS_DIR / "Inter-Regular.ttf"
BODY_FONT_SEMIBOLD_PATH = ASSETS_DIR / "Inter-SemiBold.ttf"

# Outer wooden frame + cork reveal, kept exactly as the original corkboard design.
WOOD_FRAME_DARK = "#5A3A22"
WOOD_FRAME_LIGHT = "#8A5A33"
CORK_BACKGROUND = "#8A5A3B"

# Editorial Bento Grid canvas + color-blocked card palette.
CANVAS_CREAM = "#F4EFE6"
NAVY = "#1D2B44"
TERRACOTTA = "#B85328"
OCHRE = "#E5A93B"
SAGE = "#5A6E4E"
SAND = "#E9DFCE"
SKY = "#DCE6EC"
CREAM = "#FAF6EE"
AFFIRMATION_COLOR = OCHRE

# Cycled accent order for the goal cards; dark backgrounds get light ink/icon, light backgrounds
# get the canvas's own dark ink — see _CARD_IS_DARK.
CARD_PALETTE = (NAVY, TERRACOTTA, SAGE, SKY, SAND, CREAM)
_CARD_IS_DARK = {NAVY: True, TERRACOTTA: True, OCHRE: False, SAGE: True, SAND: False, SKY: False, CREAM: False}
INK = "#1D2B44"
INK_SOFT = "#5B5648"
PAPER_INK = "#FAF6EE"

# Fixed 16:9 framed-canvas size — a hard boundary; the bento grid adapts its own column/row count
# to the actual card count and stretches to fill it evenly (see _build_html), so there is no growth
# case to budget for.
POSTER_WIDTH = 1920
POSTER_HEIGHT = 1080
FRAME_THICKNESS = 36


# ---------------------------------------------------------------------------
# Minimalist flat inline-SVG icon set, one per theme, drawn in `currentColor` so a single CSS rule
# flips them light-on-dark or dark-on-light per card without touching the markup. The theme for
# each card is auto-matched from keywords in its own heading/content text — see _match_icon.
# ---------------------------------------------------------------------------
_ICONS = {
    "mountains": (
        '<path d="M2 20 L8 9 L12 15 L16 8 L22 20 Z" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linejoin="round"/>'
        '<circle cx="17.5" cy="5.5" r="1.6" fill="currentColor"/>'
    ),
    "studio": (
        '<path d="M3 20 V10 L12 4 L21 10 V20 Z" fill="none" stroke="currentColor" stroke-width="1.6" '
        'stroke-linejoin="round"/>'
        '<rect x="10" y="14" width="4" height="6" fill="none" stroke="currentColor" stroke-width="1.4"/>'
    ),
    "runner": (
        '<circle cx="15.5" cy="5" r="2" fill="currentColor"/>'
        '<path d="M4 20 L10 15 L8 11 L12 9 L15 13 L20 11 M8 11 L13 12 L13 17 L18 20" fill="none" '
        'stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "books": (
        '<rect x="3" y="4" width="6" height="16" fill="none" stroke="currentColor" stroke-width="1.5"/>'
        '<rect x="9" y="6" width="6" height="14" fill="none" stroke="currentColor" stroke-width="1.5"/>'
        '<path d="M15 20 V6 L21 8 V20 Z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/>'
    ),
    "moon": (
        '<path d="M16 3 A9 9 0 1 0 16 21 A7.2 7.2 0 0 1 16 3 Z" fill="currentColor"/>'
        '<circle cx="19" cy="6" r="1" fill="currentColor"/>'
    ),
    "family": (
        '<circle cx="8" cy="6.5" r="2.3" fill="currentColor"/>'
        '<circle cx="16" cy="6.5" r="2.3" fill="currentColor"/>'
        '<path d="M3 20 C3 15 5.5 12.5 8 12.5 C10.5 12.5 13 15 13 20 M11 20 C11 15.5 13 13 16 13 C19 13 21 15.5 21 20" '
        'fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>'
    ),
    "growth": (
        '<path d="M3 20 H21 M6 20 V13 L11 15 L15 9 L19 11 V20" fill="none" stroke="currentColor" '
        'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>'
        '<path d="M15 9 L19 7.5 L18.5 11.5" fill="none" stroke="currentColor" stroke-width="1.5" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "star": (
        '<path d="M12 2.5 L14.3 9.3 L21.5 9.3 L15.7 13.5 L17.9 20.3 L12 16.1 L6.1 20.3 L8.3 13.5 '
        'L2.5 9.3 L9.7 9.3 Z" fill="currentColor"/>'
    ),
}
_DEFAULT_ICON = "star"

# Ordered so a more specific theme (e.g. "studio") wins over a broader one if a card's text happens
# to mention both; checked in this order against the card's own heading+content text.
_ICON_KEYWORDS = (
    ("mountains", r"\b(?:travel|trip|journey|mountain|hike|hiking|explore|adventure|abroad|wander)\w*\b"),
    ("studio", r"\b(?:studio|build|building|construct|workshop|office|space|renovat|design(?:ing)?)\w*\b"),
    ("runner", r"\b(?:run|running|fitness|health|gym|workout|exercise|marathon|train(?:ing)?|strength)\w*\b"),
    ("books", r"\b(?:book|read|reading|learn|study|course|music|song|write|writing|podcast)\w*\b"),
    ("moon", r"\b(?:mind|mindset|calm|rest|sleep|peace|reflect|meditat|clarity|quiet|still(?:ness)?)\w*\b"),
    ("family", r"\b(?:famil|kid|child|parent|partner|friend|relationship|home|love|people|together)\w*\b"),
    ("growth", r"\b(?:grow|growth|progress|step|goal|plan|money|financ|career|business|courage|habit)\w*\b"),
)


def _match_icon(heading: str, detail: str) -> str:
    text = f"{heading} {detail}"
    for icon, pattern in _ICON_KEYWORDS:
        if re.search(pattern, text, re.I):
            return icon
    return _DEFAULT_ICON


def _font_data_uri(path: Path) -> str:
    # Chromium refuses file:// font loads on a page set via set_content (a different-origin
    # restriction, not a permissions issue) — embedding the font inline sidesteps that entirely.
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:font/ttf;base64,{encoded}"


def _icon_svg(name: str, size: int = 30) -> str:
    body = _ICONS.get(name, _ICONS[_DEFAULT_ICON])
    return f'<svg class="icon" width="{size}" height="{size}" viewBox="0 0 24 24">{body}</svg>'


def _card_html(title: str, detail: str, color: str, ink_color: str, span: int = 1) -> str:
    span_style = f" grid-column: span {span};" if span > 1 else ""
    icon = _match_icon(title, detail)
    return (
        f'<div class="card" style="background:{color}; color:{ink_color};{span_style}">'
        f'<div class="card-icon">{_icon_svg(icon)}</div>'
        f'<div class="card-title">{escape(title)}</div>'
        f'<div class="card-body">{escape(detail)}</div>'
        f"</div>"
    )


def _trailing_span(num_cards: int, rows: int, cols: int, affirmation_index: int) -> int:
    """How many grid columns the last card should span so a trailing, less-than-full last row
    stretches to fill the row instead of leaving bare canvas showing. 1 (no stretch) whenever the
    row is already full or the only gap would overlap the affirmation's own cell."""
    slots = [i for i in range(rows * cols) if i != affirmation_index][:num_cards]
    if not slots:
        return 1
    last_slot = slots[-1]
    row, col = divmod(last_slot, cols)
    row_cells = range(row * cols, row * cols + cols)
    free_right = [c for c in row_cells if c % cols > col and c != affirmation_index and c not in slots]
    if len(free_right) != (cols - 1 - col):
        return 1  # something else (the affirmation) sits in the gap — don't span over it
    return 1 + len(free_right)


def _cards_html(cards: List[Tuple[str, str]], rows: int, cols: int, affirmation_index: int) -> str:
    span = _trailing_span(len(cards), rows, cols, affirmation_index)
    return "".join(
        _card_html(
            title, detail,
            CARD_PALETTE[index % len(CARD_PALETTE)],
            PAPER_INK if _CARD_IS_DARK.get(CARD_PALETTE[index % len(CARD_PALETTE)]) else INK,
            span=span if index == len(cards) - 1 else 1,
        )
        for index, (title, detail) in enumerate(cards)
    )


def _grid_dims(num_cards: int) -> Tuple[int, int]:
    """Column/row count that keeps every bento cell roomy for 0-7 dynamic_sections cards plus the
    affirmation cell: a single full cell for zero cards, 2 columns for a small board, 3 columns
    once there's enough content to fill them."""
    if num_cards == 0:
        return 1, 1
    cols = 3 if num_cards + 1 > 4 else 2
    rows = max(1, math.ceil((num_cards + 1) / cols))
    return cols, rows


def _build_html(title_text: str, character_text: str, affirmation_text: str, cards: List[Tuple[str, str]]) -> str:
    display_uri = _font_data_uri(DISPLAY_FONT_PATH)
    body_uri = _font_data_uri(BODY_FONT_PATH)
    body_semibold_uri = _font_data_uri(BODY_FONT_SEMIBOLD_PATH)
    subtitle_text = character_text or "A Year Designed On Purpose"

    # Place the affirmation card near the middle so the surrounding color-blocked cards balance
    # it on every side rather than pushing it to one edge — except whenever the grid doesn't
    # divide evenly (slack > 0), where it's pinned to a row *before* the trailing, partially-full
    # row instead. That keeps the only possible empty cells confined to "to the right of the last
    # card in its row", which _trailing_span already fills by stretching that card — if the
    # affirmation itself sat in that trailing row, its cell could leave a second, unfillable gap.
    cols, rows = _grid_dims(len(cards))
    total_cells = rows * cols
    slack = total_cells - (len(cards) + 1)
    middle_row = (rows - 1) if slack > 0 else (rows // 2 + 1)
    middle_col = cols // 2
    affirmation_index = (middle_row - 1) * cols + middle_col
    cards_markup = _cards_html(cards, rows, cols, affirmation_index)

    return f"""<html><head><style>
      @font-face {{ font-family: 'PlayfairDisplay'; src: url('{display_uri}') format('truetype'); font-weight: 700; }}
      @font-face {{ font-family: 'Inter'; src: url('{body_uri}') format('truetype'); font-weight: 400; }}
      @font-face {{ font-family: 'Inter'; src: url('{body_semibold_uri}') format('truetype'); font-weight: 600; }}
      * {{ box-sizing: border-box; margin: 0; padding: 0; }}
      html, body {{ width: {POSTER_WIDTH}px; height: {POSTER_HEIGHT}px; overflow: hidden; }}
      body {{ font-family: 'Inter', 'Segoe UI', sans-serif; color: {INK}; }}

      /* Outer warm wooden frame — a hard 16:9 boundary the editorial canvas sits inside, never
         grown past. Kept exactly as the original corkboard design. */
      .frame {{
        width: {POSTER_WIDTH}px; height: {POSTER_HEIGHT}px; padding: {FRAME_THICKNESS}px;
        background:
          repeating-linear-gradient(115deg, rgba(0,0,0,0.08) 0 3px, transparent 3px 9px),
          linear-gradient(135deg, {WOOD_FRAME_LIGHT} 0%, {WOOD_FRAME_DARK} 55%, {WOOD_FRAME_LIGHT} 100%);
        box-shadow: inset 0 0 0 4px rgba(0,0,0,0.25), 0 0 40px rgba(0,0,0,0.5);
      }}
      /* A cork reveal between the wood frame and the cream canvas, so the board still reads as a
         corkboard at a glance while the editorial bento grid does the real work inside it. */
      .cork-mat {{
        width: 100%; height: 100%; padding: 16px; border-radius: 4px;
        background-color: {CORK_BACKGROUND};
        background-image: radial-gradient(circle at 20% 30%, rgba(0,0,0,0.12) 0, transparent 2.5px),
          radial-gradient(circle at 70% 60%, rgba(0,0,0,0.1) 0, transparent 2.5px),
          radial-gradient(circle at 45% 85%, rgba(0,0,0,0.1) 0, transparent 2.5px);
        background-size: 64px 64px;
        box-shadow: inset 0 0 30px rgba(0,0,0,0.35);
      }}
      .canvas {{
        width: 100%; height: 100%; border-radius: 3px; background: {CANVAS_CREAM};
        display: flex; flex-direction: column; gap: 18px; padding: 30px 38px;
      }}

      .header {{
        flex: none; text-align: center; background: {CREAM}; border: 1px solid #E1D6C1;
        border-radius: 10px; padding: 16px 32px; box-shadow: 0 6px 18px rgba(29,43,68,0.08);
      }}
      .title {{
        font-family: 'PlayfairDisplay'; font-weight: 700; font-size: 44px; letter-spacing: 1px;
      }}
      .subtitle {{
        font-family: 'Inter'; font-weight: 600; font-size: 17px; letter-spacing: 1.5px;
        color: {INK_SOFT}; margin-top: 4px; text-transform: uppercase;
      }}

      /* Tight bento grid that fills the remaining canvas height evenly: fr-sized rows mean every
         card stretches to a full, tall tile instead of a thin strip hugging its own text, and
         dense packing + the trailing-span logic above keep the canvas from ever showing a bare,
         empty box regardless of how many of the 0-7 dynamic_sections cards are present. */
      .grid {{
        width: 100%; flex: 1; min-height: 0; display: grid;
        grid-template-columns: repeat({cols}, 1fr);
        grid-template-rows: repeat({rows}, 1fr);
        grid-auto-flow: row dense; gap: 18px; align-items: stretch;
      }}
      .affirmation {{
        grid-column: {middle_col + 1}; grid-row: {middle_row};
        position: relative; background: {AFFIRMATION_COLOR}; border-radius: 10px;
        padding: 26px 30px; text-align: center; z-index: 2; color: {INK};
        box-shadow: 0 14px 30px rgba(29,43,68,0.28);
        display: flex; flex-direction: column; justify-content: center; gap: 10px;
      }}
      .affirmation-label {{
        font-family: 'Inter'; font-weight: 700; font-size: 13px; letter-spacing: 2px;
      }}
      .affirmation-text {{
        font-family: 'PlayfairDisplay'; font-weight: 700; font-size: 26px; line-height: 1.3;
      }}
      .card {{
        position: relative; border-radius: 10px; padding: 22px 24px;
        display: flex; flex-direction: column; gap: 10px; justify-content: flex-start;
        box-shadow: 0 8px 20px rgba(29,43,68,0.16); overflow: hidden;
      }}
      .card-icon {{ opacity: 0.92; }}
      .card-icon .icon {{ color: currentColor; }}
      .card-title {{
        font-family: 'PlayfairDisplay'; font-weight: 700; font-size: 24px; flex: none; line-height: 1.2;
      }}
      .card-body {{
        font-family: 'Inter'; font-weight: 400; font-size: 17px; line-height: 1.42;
        overflow-wrap: break-word; -webkit-font-smoothing: antialiased; text-rendering: optimizeLegibility;
        opacity: 0.94;
      }}
    </style></head><body>
      <div class="frame"><div class="cork-mat"><div class="canvas">
        <div class="header">
          <div class="title">{escape(title_text)}</div>
          <div class="subtitle">{escape(subtitle_text)}</div>
        </div>
        <div class="grid">
          {cards_markup}
          <div class="affirmation">
            <div class="affirmation-label">MY 2027 AFFIRMATION</div>
            <div class="affirmation-text">{escape(affirmation_text)}</div>
          </div>
        </div>
      </div></div></div>
    </body></html>"""


def render_board_poster(
    *, title_text: str, character_text: str, affirmation_text: str, cards: List[Tuple[str, str]],
) -> bytes:
    """Render the poster to PNG bytes. The canvas is a hard fixed 16:9 frame (POSTER_WIDTH x
    POSTER_HEIGHT) — card count never grows the page; the bento grid's fr-sized rows/columns
    stretch cards to fill that fixed area evenly instead (see _build_html), so we capture the
    exact viewport rather than a full-page (growing) screenshot."""
    html = _build_html(title_text, character_text, affirmation_text, cards)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": POSTER_WIDTH, "height": POSTER_HEIGHT})
            page.set_content(html, wait_until="load")
            # set_content's "load" doesn't wait for @font-face downloads, so without this the
            # screenshot races the fonts and silently falls back to default serif/sans-serif.
            page.evaluate("document.fonts.ready")
            return page.screenshot(type="png", full_page=False)
        finally:
            browser.close()
