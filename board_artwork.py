"""Draw original, goal-themed PNGs locally when Gemini image generation is unavailable."""

import re
from dataclasses import dataclass
from hashlib import blake2s

import resvg_py


_MOTIFS = (
    (r"\b(pottery|ceramics?|clay|kiln|mugs?)\b", "pottery"),
    (r"\b(music|guitar|piano|sing|songs?|concert|band|stage)\b", "music"),
    (r"\b(beach|ocean|coast|seaside|surf)\b", "coast"),
    (r"\b(travel|mountain|hike|hiking|nature|garden|outdoors)\b", "outdoors"),
    (r"\b(running|fitness|yoga|gym|exercise|marathon|dance|health)\b", "movement"),
    (r"\b(coding|software|computer|developer|startup|business|career|office)\b", "workspace"),
    (r"\b(book|books|read|reading|study|learn|learning|teach|school|college|writing)\b", "books"),
)
_COLORS = {
    "blue": "#355CA1", "green": "#347565", "purple": "#743F77",
    "pink": "#A24F73", "red": "#A34E48", "yellow": "#8F651F", "orange": "#A35A3B",
    "teal": "#277F8D", "navy": "#233F67", "black": "#303238", "white": "#F8F2DF",
}
_COLOR_WORD = "|".join(_COLORS)
_GARMENT = r"apron|jacket|shirt|sweater|uniform|hoodie|jersey|coat|kurta|dress"
_OUTFIT = re.compile(rf"\b(?:(cobalt|sage|olive|deep|light|dark)\s+)?({_COLOR_WORD})\s+({_GARMENT})\b", re.I)
_PALETTE_REQUEST = re.compile(
    rf"\b({_COLOR_WORD})\s+(?:board|palette|colou?r scheme)\b"
    rf"|\b(?:board|palette|colou?r(?:s| scheme)?)\b[^.!?\n]{{0,28}}?\b({_COLOR_WORD})\b(?!\s+(?:{_GARMENT})\b)",
    re.I,
)


@dataclass(frozen=True)
class BoardPalette:
    background: str
    ink: str
    accent: str
    note_colors: tuple[str, ...]


_PALETTES = {
    "blue": BoardPalette("#DFEBFA", "#20375D", "#355CA1", ("light_blue", "cyan", "light_yellow")),
    "green": BoardPalette("#E3F1E3", "#234C38", "#347565", ("light_green", "green", "light_yellow")),
    "purple": BoardPalette("#EDE4F7", "#4B2D57", "#743F77", ("violet", "light_pink", "light_blue")),
    "pink": BoardPalette("#F8E6F0", "#631F48", "#A24F73", ("light_pink", "pink", "light_yellow")),
    "red": BoardPalette("#F7E2DE", "#752B29", "#A34E48", ("light_pink", "orange", "light_yellow")),
    "yellow": BoardPalette("#FFF2CF", "#644813", "#8F651F", ("light_yellow", "yellow", "light_green")),
    "orange": BoardPalette("#F8E7D5", "#6F3929", "#A35A3B", ("orange", "light_yellow", "light_pink")),
    "teal": BoardPalette("#DCF2F2", "#1E4D59", "#277F8D", ("cyan", "light_blue", "light_green")),
    "navy": BoardPalette("#DFE6F1", "#182D52", "#233F67", ("light_blue", "gray", "cyan")),
    "black": BoardPalette("#E8E8ED", "#292B30", "#303238", ("gray", "light_blue", "light_yellow")),
    "white": BoardPalette("#FDF7ED", "#4E4133", "#8F651F", ("light_yellow", "gray", "light_pink")),
}
_THEME_COLORS = {
    "pottery": "orange", "music": "purple", "outdoors": "green", "coast": "teal",
    "movement": "red", "workspace": "blue", "books": "yellow",
}
_SYMBOLS = {
    "pottery": (
        '<path d="M28 64h88v30c0 29-19 46-44 46S28 123 28 94Z" fill="ACCENT"/>'
        '<path d="M115 72c38-10 44 37 7 43" fill="none" stroke="ACCENT" stroke-width="9"/>'
        '<ellipse cx="72" cy="65" rx="44" ry="10" fill="#DBA181"/>'
        '<path d="M52 113q13-26 23 0q13-30 22-13" fill="none" stroke="#F7DDB6" stroke-width="4"/>'
    ),
    "music": (
        '<path d="M82 113Q32 75 35 105T60 141Q84 142 94 125l35-79-13-5Z" fill="ACCENT"/>'
        '<circle cx="64" cy="115" r="12" fill="#F2CA9B"/>'
        '<path d="M72 114l49-69M76 116l49-68" stroke="#F7E0BD" stroke-width="2"/>'
        '<path d="M111 47l13-18 13 7-10 20Z" fill="#51384E"/>'
    ),
    "outdoors": (
        '<path d="M18 129 55 62l20 32 23-53 47 88Z" fill="ACCENT"/>'
        '<path d="m40 86 15-24 14 23-12-5Zm42-5 16-40 21 38-20-8Z" fill="#FAE3BE"/>'
        '<path d="M22 131q53-19 118 0" fill="none" stroke="#F8D8AC" stroke-width="5"/>'
    ),
    "movement": (
        '<path d="M34 103h93" stroke="ACCENT" stroke-width="12" stroke-linecap="round"/>'
        '<rect x="30" y="70" width="17" height="65" rx="6" fill="ACCENT"/>'
        '<rect x="53" y="78" width="14" height="49" rx="4" fill="#C67581"/>'
        '<rect x="93" y="78" width="14" height="49" rx="4" fill="#C67581"/>'
        '<rect x="115" y="70" width="17" height="65" rx="6" fill="ACCENT"/>'
    ),
    "workspace": (
        '<rect x="29" y="55" width="104" height="71" rx="8" fill="ACCENT"/>'
        '<path d="M15 124h132l-11 12H25Z" fill="#6A607C"/>'
        '<path d="m65 75-13 14 13 14m30-28 13 14-13 14M86 71l-12 36" '
        'fill="none" stroke="#F5DBC6" stroke-width="4" stroke-linecap="round"/>'
    ),
    "books": (
        '<path d="M80 76Q47 55 20 71v57q31-14 60 7q30-21 60-7V71q-27-16-60 5Z" fill="ACCENT"/>'
        '<path d="M80 77v56M35 83q20-5 32 5m-32 9q20-5 32 5m26-14q20-10 34-5" '
        'fill="none" stroke="#F8DBAC" stroke-width="3" stroke-linecap="round"/>'
    ),
    "growth": (
        '<path d="M68 118q7-45 35-77m-32 51Q50 65 42 62" fill="none" stroke="ACCENT" stroke-width="6"/>'
        '<path d="M72 90Q33 94 32 58q33 1 40 32Zm12-11q-4-34 33-45q1 28-33 45Z" fill="ACCENT"/>'
        '<path d="M49 110h62l-9 34H58Z" fill="#CD886D"/>'
    ),
}


def _theme(context: str) -> str:
    normalized = context.casefold()
    scores = [(len(set(re.findall(pattern, normalized))), theme) for pattern, theme in _MOTIFS]
    score, theme = max(scores, key=lambda item: item[0])
    return theme if score else "growth"


def design_preferences(context: str) -> dict[str, str]:
    palette = list(_PALETTE_REQUEST.finditer(context))
    outfit = list(_OUTFIT.finditer(context))
    return {
        "palette": (palette[-1][1] or palette[-1][2]).lower() if palette else "",
        "outfit": outfit[-1][0].lower() if outfit else "",
    }


def board_palette(context: str, preferred: str = "") -> BoardPalette:
    requested = preferred or design_preferences(context)["palette"]
    if requested in _PALETTES:
        return _PALETTES[requested]
    mood = re.search(r"\b(calm|peaceful|quiet|playful|bold|energetic|cozy|cosy)\b", context, re.I)
    if mood:
        return _PALETTES[{
            "calm": "teal", "peaceful": "teal", "quiet": "blue", "playful": "pink",
            "bold": "red", "energetic": "orange", "cozy": "orange", "cosy": "orange",
        }[mood[1].lower()]]
    return _PALETTES[_THEME_COLORS.get(_theme(context), "green")]


def _scene(palette: BoardPalette, symbol: str, theme: str, variant: int) -> str:
    accent = palette.accent
    if theme in ("outdoors", "coast", "movement"):
        landscape = (
            '<path d="M0 284Q270 338 900 263V600H0Z" fill="ACCENT"/>'
            '<path d="M0 404q264-78 475 19t425 15v162H0Z" fill="#E9CBA2"/>'
            '<path d="M16 377q140-31 278 7t278 4m-3-50q178-35 319-19" fill="none" stroke="#FAFAE6" stroke-width="9"/>'
            if theme == "coast" else
            '<path d="M0 371 229 151 385 307 585 118 900 392V600H0Z" fill="ACCENT"/>'
            '<path d="M0 410q263-115 454 8t446-4v186H0Z" fill="#81A478"/>'
            '<path d="M178 600q230-210 516-207-170 76-229 207Z" fill="#E8C89C"/>'
        )
        return f"""<rect width="900" height="600" fill="{palette.background}"/>
        <circle cx="{160 + 230 * variant}" cy="130" r="57" fill="#F4CD84"/>
        {landscape.replace("ACCENT", accent)}
        <g transform="translate(462 321) scale(1.53)">{symbol}</g>"""
    if theme == "music":
        return f"""<rect width="900" height="600" fill="{palette.ink}"/>
        <path d="M{145 + 90 * variant} 0h180l219 491H187Z" fill="{palette.accent}"/>
        <path d="M514 0h116l225 510H317Z" fill="{palette.background}" opacity=".35"/>
        <ellipse cx="451" cy="505" rx="380" ry="71" fill="#A86E70"/>
        <g transform="translate(248 35) scale(2.9)">{symbol}</g>"""
    if theme == "workspace":
        return f"""<rect width="900" height="600" fill="{palette.background}"/>
        <rect x="52" y="56" width="790" height="346" rx="20" fill="#F8E6B4"/>
        <path d="M60 371V271h88v-48h97v120h86V171h94v137h97v-74h110v92h84V201h116v174Z" fill="{accent}" opacity=".76"/>
        <path d="M440 56v345M54 276h791" stroke="{palette.ink}" stroke-width="9"/>
        <path d="M0 443h900v157H0Z" fill="{palette.ink}"/>
        <g transform="translate({290 + 55 * variant} 177) scale(2.3)">{symbol}</g>"""
    return f"""
    <rect width="900" height="600" fill="{palette.background}"/>
    <path d="M0 430Q260 346 900 399V600H0Z" fill="#E8AF8D"/>
    <rect x="59" y="67" width="329" height="304" rx="158" fill="#A17077"/>
    <rect x="72" y="79" width="303" height="278" rx="140" fill="#FAE4BA"/>
    <path d="M76 226q141-101 297 13v112H76Z" fill="#DCA29F"/>
    <path d="M76 269q129-91 297 7v75H76Z" fill="#AD9FB0"/>
    <path d="M224 81v274M76 224h294" stroke="#9F7074" stroke-width="9"/>
    <circle cx="282" cy="158" r="33" fill="#F9D388"/>
    <path d="M455 121q163-70 350 2M459 164q158-45 298-6" fill="none" stroke="#DAC3DD" stroke-width="3"/>
    <path d="M0 459l900-125v266H0Z" fill="#B97764"/>
    <path d="M0 471l900-124v253H0Z" fill="#D59876"/>
    <path d="M26 527q436-84 850-126m-814 172q461-98 814-134" fill="none" stroke="#BB7D68" stroke-width="4" opacity=".6"/>
    <ellipse cx="566" cy="481" rx="192" ry="42" fill="#9C655F" opacity=".34"/>
    <ellipse cx="560" cy="469" rx="178" ry="31" fill="#F1C39D"/>
    <g transform="translate({355 + 18 * variant} 158) scale(2.18)">{symbol}</g>
    <g transform="translate(699 261) scale(.92)" opacity=".7">{symbol}</g>
    <path d="m762 155 13 24 25 10-25 11-13 26-9-26-25-11 25-10Z" fill="{accent}" opacity=".6"/>
    <circle cx="811" cy="122" r="7" fill="#F4C97F"/>
    """


def _avatar(palette: BoardPalette, accent: str, symbol: str, garment: str, variant: int) -> str:
    outfit = (
        '<path d="M241 680l31-247 27-16 18 76h80l24-76 29 17 29 246Z" fill="ACCENT"/>'
        if garment == "apron" else
        '<path d="M140 676q13-175 102-224l71-41 46 63 45-63 73 42q82 41 104 223Z" fill="ACCENT"/>'
        '<path d="m313 411 46 63 45-63m-45 63v195" fill="none" stroke="#F9E9C9" stroke-width="8"/>'
    )
    hair = ("#3D3045", "#654638", "#30474C")[variant]
    return f"""
    <rect width="720" height="720" fill="{palette.background}"/>
    <circle cx="359" cy="338" r="270" fill="#F7DDC2"/>
    <path d="M89 508q92 72 211 85t323-81" fill="none" stroke="#D2AFCD" stroke-width="5" stroke-dasharray="9 12"/>
    <path d="m114 188 12 24 24 10-24 11-12 25-11-25-25-11 25-10Z" fill="#BF8DB7"/>
    <path d="m599 315 9 19 20 8-20 8-9 19-8-19-19-8 19-8Z" fill="#C396C6"/>
    <path d="M255 337q-32-57-17-119 25-86 111-93 92-9 135 72 27 57-11 139l-36 43-166 4Z" fill="{hair}"/>
    <path d="M314 334h91v78h-91Z" fill="#C98268"/>
    <path d="M140 676q13-175 102-224l71-41q44 44 91 0l73 42q82 41 104 223Z" fill="#FFF1D5"/>
    {outfit.replace("ACCENT", accent)}
    <path d="M302 552h115v87H302Z" fill="#FFF1D5" opacity=".19"/>
    <path d="M247 248q12-36 32-53 13 49 81 43t96-35q34 64-3 118-34 55-92 55-66 0-96-51-21-38-18-77Z" fill="#E9A788"/>
    <path d="M261 245q20-13 35-64 9 35 39 48 57 27 128-22-21-52-75-63-81-17-127 43Z" fill="{hair}"/>
    <path d="M302 272q13-13 27 0m65 0q13-13 27 0" fill="none" stroke="#4B3648" stroke-width="5" stroke-linecap="round"/>
    <path d="M348 321q14 15 31 0" fill="none" stroke="#8E4A51" stroke-width="5" stroke-linecap="round"/>
    <circle cx="285" cy="298" r="11" fill="#E48981" opacity=".64"/>
    <circle cx="442" cy="298" r="11" fill="#E48981" opacity=".64"/>
    <path d="M206 535q53 51 125 52m190-53q-47 51-122 53" fill="none" stroke="#E9A788" stroke-width="33" stroke-linecap="round"/>
    <circle cx="362" cy="572" r="66" fill="#FADEAC"/>
    <g transform="translate(305 506) scale(.72)">{symbol}</g>
    """


def generate_illustrations(context: str, kinds: tuple[str, ...], preferred: str = "") -> dict[str, bytes]:
    """Illustrate the goal theme and any explicit outfit color without another API call."""
    theme = _theme(context)
    palette = board_palette(context, preferred)
    outfit = _OUTFIT.search(context)
    color, garment = (outfit[2].lower(), outfit[3].lower()) if outfit else ("", "apron" if theme == "pottery" else "jacket")
    accent = _COLORS.get(color, palette.accent)
    variant = blake2s(context.casefold().encode(), digest_size=1).digest()[0] % 3
    motif = _SYMBOLS["outdoors" if theme == "coast" else theme]
    canvas = {
        "scene": (900, 600, lambda: _scene(palette, motif.replace("ACCENT", palette.accent), theme, variant)),
        "avatar": (720, 720, lambda: _avatar(palette, accent, motif.replace("ACCENT", accent), garment, variant)),
    }
    images = {}
    for kind in kinds:
        width, height, draw = canvas[kind]
        artwork = draw()
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">{artwork}</svg>'
        images[kind] = bytes(resvg_py.svg_to_bytes(svg_string=svg))
    return images
