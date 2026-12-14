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
from html import escape
from pathlib import Path
from typing import List, Tuple

from playwright.sync_api import sync_playwright

ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
CAVEAT_FONT_PATH = ASSETS_DIR / "Caveat-Bold.ttf"

CORK_BACKGROUND = "#8A5A3B"
HEADER_PAPER = "#F6EFE2"
AFFIRMATION_COLOR = "#FDE05C"
CARD_COLORS = ("#FADBE8", "#D9F0DA", "#E2DAF2", "#FBE8A6")
PIN_COLORS = ("#E2574C", "#F4C64C", "#4C8BE2", "#4CAF6E")
INK = "#3B2F2F"
BORDER = "#C9A989"
DEFAULT_SUBTITLE = "A Year of Becoming"

# A landscape default; the actual rendered image can grow taller than this if the content needs
# more room (see render_board_poster), so this is a target, not a hard clipping boundary.
POSTER_WIDTH = 2400
POSTER_HEIGHT = 1500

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


def _card_html(title: str, detail: str, color: str, tilt: float, pin_color: str) -> str:
    return (
        f'<div class="card" style="background:{color}; transform: rotate({tilt}deg);">'
        f'{_pushpin_svg(pin_color)}'
        f'<div class="card-title">{escape(title)}</div>'
        f'<div class="card-body">{escape(detail)}</div>'
        f'{_heart_svg(20)}'
        f"</div>"
    )


def _font_data_uri() -> str:
    # Chromium refuses file:// font loads on a page set via set_content (a different-origin
    # restriction, not a permissions issue) — embedding the font inline sidesteps that entirely.
    encoded = base64.b64encode(CAVEAT_FONT_PATH.read_bytes()).decode("ascii")
    return f"data:font/ttf;base64,{encoded}"


def _cards_html(cards: List[Tuple[str, str]]) -> str:
    return "".join(
        _card_html(
            title, detail,
            CARD_COLORS[index % len(CARD_COLORS)],
            TILTS[index % len(TILTS)],
            PIN_COLORS[index % len(PIN_COLORS)],
        )
        for index, (title, detail) in enumerate(cards)
    )


def _build_html(title_text: str, character_text: str, affirmation_text: str, cards: List[Tuple[str, str]]) -> str:
    font_uri = _font_data_uri()
    subtitle_text = character_text or DEFAULT_SUBTITLE
    cards_markup = _cards_html(cards)

    # Place the affirmation card in the middle row of column 2 of the 3-column grid, so the
    # surrounding pastel notes balance it on every side rather than pushing it to one edge.
    rows = max(1, math.ceil((len(cards) + 1) / 3))
    middle_row = rows // 2 + 1

    return f"""<html><head><style>
      @font-face {{ font-family: 'Caveat'; src: url('{font_uri}') format('truetype'); font-weight: 700; }}
      * {{ box-sizing: border-box; margin: 0; padding: 0; }}
      body {{
        width: {POSTER_WIDTH}px;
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
        font-family: 'Patrick Hand', 'Segoe UI', sans-serif; color: {INK};
        display: flex; flex-direction: column; align-items: center; padding: 60px 70px 90px;
      }}
      .header-wrap {{ position: relative; margin-bottom: 56px; }}
      .header {{
        background: {HEADER_PAPER}; padding: 30px 60px; text-align: center;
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
      .title {{ font-family: 'Caveat', cursive; font-weight: 700; font-size: 96px; line-height: 1.05; }}
      .subtitle {{
        font-family: 'Caveat', cursive; font-weight: 700; font-size: 38px; margin-top: 6px;
        text-decoration: underline; text-decoration-color: {BORDER}; text-underline-offset: 6px;
      }}
      .grid {{
        width: 100%; display: grid; grid-template-columns: repeat(3, 1fr);
        grid-auto-flow: row dense; gap: 44px 40px; align-items: start;
      }}
      .affirmation {{
        grid-column: 2; grid-row: {middle_row};
        position: relative; background: {AFFIRMATION_COLOR}; border: 3px solid {BORDER};
        border-radius: 10px; padding: 40px 36px; text-align: center; z-index: 2;
        transform: rotate(-1.2deg);
        box-shadow: 0 16px 34px rgba(0,0,0,0.32);
      }}
      .affirmation .pin {{ position: absolute; top: -17px; left: 50%; transform: translateX(-50%); }}
      .affirmation .heart {{ position: absolute; right: 14px; bottom: 12px; }}
      .affirmation-label {{
        font-family: 'Caveat', cursive; font-weight: 700; font-size: 32px; margin-bottom: 14px;
        text-decoration: underline; text-decoration-color: {BORDER}; text-underline-offset: 6px;
      }}
      .affirmation-text {{ font-size: 32px; line-height: 1.4; }}
      .card {{
        position: relative; border: 2px solid {BORDER}; border-radius: 6px; padding: 30px 26px 26px;
        display: flex; flex-direction: column; gap: 12px;
        box-shadow: 0 10px 22px rgba(0,0,0,0.26);
      }}
      .card .pin {{ position: absolute; top: -15px; left: 50%; transform: translateX(-50%); }}
      .card .heart {{ position: absolute; right: 12px; bottom: 10px; }}
      .card-title {{
        font-family: 'Caveat', cursive; font-weight: 700; font-size: 30px;
        text-decoration: underline; text-decoration-color: {BORDER}; text-underline-offset: 5px;
      }}
      .card-body {{ font-size: 21px; line-height: 1.42; overflow-wrap: break-word; }}
    </style></head><body>
      <div class="header-wrap">
        <div class="header">
          {_pushpin_svg(PIN_COLORS[0])}
          <div class="doodle-left">{_sparkle_svg(34)}</div>
          <div class="title">{escape(title_text)}</div>
          <div class="subtitle">{escape(subtitle_text)}</div>
          <div class="doodle-right">{_heart_svg(28)}</div>
        </div>
      </div>
      <div class="grid">
        {cards_markup}
        <div class="affirmation">
          {_pushpin_svg(PIN_COLORS[2])}
          <div class="affirmation-label">My 2027 Affirmation</div>
          <div class="affirmation-text">{escape(affirmation_text)}</div>
          {_heart_svg(24)}
        </div>
      </div>
    </body></html>"""


def render_board_poster(
    *, title_text: str, character_text: str, affirmation_text: str, cards: List[Tuple[str, str]],
) -> bytes:
    """Render the poster to PNG bytes. Uses a full-page screenshot (not a fixed-viewport clip) so a
    card-heavy board grows taller instead of ever cutting text off."""
    html = _build_html(title_text, character_text, affirmation_text, cards)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            # A short initial viewport, so the full-page screenshot below sizes to the actual
            # rendered content height (a viewport taller than the content would otherwise pad the
            # image with blank space, since Chromium's full-page capture is max(viewport, content)).
            page = browser.new_page(viewport={"width": POSTER_WIDTH, "height": 100})
            page.set_content(html, wait_until="load")
            # set_content's "load" doesn't wait for @font-face downloads, so without this the
            # screenshot races the font and silently falls back to a serif font for the title.
            page.evaluate("document.fonts.ready")
            return page.screenshot(type="png", full_page=True)
        finally:
            browser.close()
