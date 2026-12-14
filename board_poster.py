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

# Small, deterministic per-card tilts/lifts so the collage reads as handmade rather than printed,
# while staying well within each card's own padding so a rotated corner never visually clips against
# a neighbor or the page edge (box size is unaffected by transform, only its rendered position).
TILTS = (-1.6, 1.4, -1.1, 1.8, -1.9, 1.1, -1.3, 1.6)
LIFTS = (-10, 8, -6, 12, -8, 6, -12, 10)  # px, alternating so a wing's two rows interlock organically


def _card_html(title: str, detail: str, color: str, tilt: float, lift: int) -> str:
    return (
        f'<div class="card" style="background:{color}; '
        f'transform: rotate({tilt}deg) translateY({lift}px);">'
        f'<div class="card-title">{escape(title)}</div>'
        f'<div class="card-body">{escape(detail)}</div>'
        f"</div>"
    )


def _font_data_uri() -> str:
    # Chromium refuses file:// font loads on a page set via set_content (a different-origin
    # restriction, not a permissions issue) — embedding the font inline sidesteps that entirely.
    encoded = base64.b64encode(CAVEAT_FONT_PATH.read_bytes()).decode("ascii")
    return f"data:font/ttf;base64,{encoded}"


def _wing_html(cards: List[Tuple[str, str]], indices: List[int]) -> str:
    return "".join(
        _card_html(
            title, detail, CARD_COLORS[index % len(CARD_COLORS)],
            TILTS[index % len(TILTS)], LIFTS[index % len(LIFTS)],
        )
        for index, (title, detail) in zip(indices, cards)
    )


def _build_html(title_text: str, character_text: str, affirmation_text: str, cards: List[Tuple[str, str]]) -> str:
    font_uri = _font_data_uri()
    # Alternate cards left/right of the center affirmation; each wing wraps into two rows on its
    # own (fixed wing width fits two cards per row), so the whole poster reads as a balanced 2-row
    # collage flanking the affirmation rather than one flat strip of cards.
    left_cards, right_cards = cards[0::2], cards[1::2]
    left_markup = _wing_html(left_cards, list(range(0, len(cards), 2)))
    right_markup = _wing_html(right_cards, list(range(1, len(cards), 2)))
    character_markup = f'<div class="character">{escape(character_text)}</div>' if character_text else ""
    return f"""<html><head><style>
      @font-face {{ font-family: 'Caveat'; src: url('{font_uri}') format('truetype'); font-weight: 700; }}
      * {{ box-sizing: border-box; margin: 0; padding: 0; }}
      body {{
        width: {POSTER_WIDTH}px; background: {KRAFT_BACKGROUND};
        font-family: 'Open Sans', sans-serif; color: {INK};
        display: flex; flex-direction: column; align-items: center; padding: 56px 72px 72px;
      }}
      .panel {{
        width: 100%; background: {KRAFT_PANEL}; border-radius: 18px; padding: 26px 32px;
        text-align: center; margin-bottom: 44px; box-shadow: 0 8px 18px rgba(59,47,47,0.12);
      }}
      .title {{ font-family: 'Caveat', cursive; font-weight: 700; font-size: 100px; line-height: 1.05; }}
      .character {{ font-family: 'Caveat', cursive; font-weight: 700; font-size: 44px; margin-top: 8px; }}
      .collage {{
        width: 100%; display: flex; flex-direction: row; align-items: flex-start;
        justify-content: center; gap: 40px;
      }}
      .wing {{
        width: 740px; display: flex; flex-wrap: wrap; align-content: flex-start;
        justify-content: center; gap: 32px;
      }}
      .affirmation {{
        flex: 0 0 auto; width: 560px; background: {AFFIRMATION_COLOR}; border: 3px solid {BORDER};
        border-radius: 24px; padding: 32px 40px; text-align: center; z-index: 2; align-self: center;
        box-shadow: 0 14px 30px rgba(59,47,47,0.26); transform: rotate(-1deg);
      }}
      .affirmation-label {{ font-weight: 700; font-size: 26px; margin-bottom: 14px; }}
      .affirmation-text {{ font-size: 34px; line-height: 1.38; }}
      .card {{
        width: 350px; border: 2px solid {BORDER}; border-radius: 18px; padding: 24px 26px;
        display: flex; flex-direction: column; gap: 12px; box-shadow: 0 10px 22px rgba(59,47,47,0.18);
      }}
      .card-title {{ font-weight: 700; font-size: 26px; }}
      .card-body {{ font-size: 21px; line-height: 1.42; overflow-wrap: break-word; }}
    </style></head><body>
      <div class="panel"><div class="title">{escape(title_text)}</div>{character_markup}</div>
      <div class="collage">
        <div class="wing">{left_markup}</div>
        <div class="affirmation">
          <div class="affirmation-label">My 2027 Affirmation</div>
          <div class="affirmation-text">{escape(affirmation_text)}</div>
        </div>
        <div class="wing">{right_markup}</div>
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
