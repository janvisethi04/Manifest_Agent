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
from html import escape
from pathlib import Path
from typing import List, Tuple

from playwright.sync_api import sync_playwright

ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
CAVEAT_FONT_PATH = ASSETS_DIR / "Caveat-Bold.ttf"

KRAFT_BACKGROUND = "#EBD9C1"
KRAFT_PANEL = "#F5E6D3"
AFFIRMATION_COLOR = "#FFF2CF"
CARD_COLORS = ("#FCE4EC", "#E8F5E9", "#EDE7F6", "#E3F2FD", "#FFF3E0", "#FDE9E0")
INK = "#3B2F2F"
BORDER = "#C9A989"

# A landscape default; the actual rendered image can grow taller than this if the content needs
# more room (see render_board_poster), so this is a target, not a hard clipping boundary.
POSTER_WIDTH = 2400
POSTER_HEIGHT = 1500


def _card_html(title: str, detail: str, color: str) -> str:
    return (
        f'<div class="card" style="background:{color};">'
        f'<div class="card-title">{escape(title)}</div>'
        f'<div class="card-body">{escape(detail)}</div>'
        f"</div>"
    )


def _font_data_uri() -> str:
    # Chromium refuses file:// font loads on a page set via set_content (a different-origin
    # restriction, not a permissions issue) — embedding the font inline sidesteps that entirely.
    encoded = base64.b64encode(CAVEAT_FONT_PATH.read_bytes()).decode("ascii")
    return f"data:font/ttf;base64,{encoded}"


def _build_html(title_text: str, character_text: str, affirmation_text: str, cards: List[Tuple[str, str]]) -> str:
    font_uri = _font_data_uri()
    card_markup = "".join(
        _card_html(title, detail, CARD_COLORS[index % len(CARD_COLORS)])
        for index, (title, detail) in enumerate(cards)
    )
    character_markup = f'<div class="character">{escape(character_text)}</div>' if character_text else ""
    return f"""<html><head><style>
      @font-face {{ font-family: 'Caveat'; src: url('{font_uri}') format('truetype'); font-weight: 700; }}
      * {{ box-sizing: border-box; margin: 0; padding: 0; }}
      body {{
        width: {POSTER_WIDTH}px; background: {KRAFT_BACKGROUND};
        font-family: 'Open Sans', sans-serif; color: {INK};
        display: flex; flex-direction: column; align-items: center; padding: 48px 64px 64px;
      }}
      .panel {{
        width: 100%; background: {KRAFT_PANEL}; border-radius: 18px; padding: 24px 32px;
        text-align: center; margin-bottom: 36px;
      }}
      .title {{ font-family: 'Caveat', cursive; font-weight: 700; font-size: 88px; line-height: 1.05; }}
      .character {{ font-family: 'Caveat', cursive; font-weight: 700; font-size: 40px; margin-top: 6px; }}
      .affirmation {{
        width: 70%; max-width: 1200px; background: {AFFIRMATION_COLOR}; border: 3px solid {BORDER};
        border-radius: 22px; padding: 28px 40px; text-align: center; margin-bottom: 40px;
      }}
      .affirmation-label {{ font-weight: 700; font-size: 26px; margin-bottom: 10px; }}
      .affirmation-text {{ font-size: 30px; line-height: 1.35; }}
      .grid {{
        width: 100%; display: grid; gap: 24px; align-content: start;
        grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
      }}
      .card {{
        border: 2px solid {BORDER}; border-radius: 18px; padding: 22px 26px;
        display: flex; flex-direction: column; gap: 10px;
      }}
      .card-title {{ font-weight: 700; font-size: 24px; }}
      .card-body {{ font-size: 20px; line-height: 1.4; overflow-wrap: break-word; }}
    </style></head><body>
      <div class="panel"><div class="title">{escape(title_text)}</div>{character_markup}</div>
      <div class="affirmation">
        <div class="affirmation-label">My 2027 Affirmation</div>
        <div class="affirmation-text">{escape(affirmation_text)}</div>
      </div>
      <div class="grid">{card_markup}</div>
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
