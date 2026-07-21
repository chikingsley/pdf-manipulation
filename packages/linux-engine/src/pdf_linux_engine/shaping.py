from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import uharfbuzz as hb

TextDirection = Literal["ltr", "rtl", "ttb"]

ZERO_WIDTH_JOINER = "\u200d"
VARIATION_SELECTOR_START = 0xFE00
VARIATION_SELECTOR_END = 0xFE0F
SUPPLEMENTARY_VARIATION_SELECTOR_START = 0xE0100
SUPPLEMENTARY_VARIATION_SELECTOR_END = 0xE01EF
WHITESPACE_PATTERN = re.compile(r"\s+", re.UNICODE)


@dataclass(frozen=True, slots=True)
class ShapeMetrics:
    cluster_count: int
    direction: TextDirection
    glyph_count: int
    height: float
    requires_complex_renderer: bool
    unsafe_break_clusters: tuple[int, ...]
    width: float


def text_direction(text: str) -> TextDirection:
    for character in text:
        bidi = unicodedata.bidirectional(character)
        if bidi in {"R", "AL"}:
            return "rtl"
        if bidi == "L":
            return "ltr"
    return "ltr"


def contains_rtl(text: str) -> bool:
    return any(unicodedata.bidirectional(character) in {"R", "AL"} for character in text)


def shape_text(
    text: str,
    font_buffer: bytes,
    font_size: float,
    *,
    direction: TextDirection | None = None,
    language: str | None = None,
    script: str | None = None,
) -> ShapeMetrics:
    face = hb.Face(font_buffer)
    font = hb.Font(face)
    font.scale = (face.upem, face.upem)
    buffer = hb.Buffer()
    buffer.add_str(text)
    buffer.guess_segment_properties()
    resolved_direction = direction or text_direction(text)
    buffer.direction = resolved_direction
    if language is not None:
        buffer.language = language
    if script is not None:
        buffer.script = script
    hb.shape(font, buffer, {"kern": True, "liga": True})
    infos = buffer.glyph_infos
    positions = buffer.glyph_positions
    scale = font_size / max(face.upem, 1)
    if resolved_direction == "ttb":
        height = abs(sum(position.y_advance for position in positions)) * scale
        width = max((abs(position.x_advance) * scale for position in positions), default=0.0)
    else:
        width = abs(sum(position.x_advance for position in positions)) * scale
        height = font_size
    unsafe = tuple(sorted({int(info.cluster) for info in infos if info.flags & hb.GlyphFlags.UNSAFE_TO_BREAK}))
    codepoint_count = len(text)
    requires_complex = (
        resolved_direction != "ltr"
        or len(infos) != codepoint_count
        or any(position.x_offset != 0 or position.y_offset != 0 or position.y_advance != 0 for position in positions)
        or any(unicodedata.combining(character) for character in text)
    )
    return ShapeMetrics(
        cluster_count=len({int(info.cluster) for info in infos}),
        direction=resolved_direction,
        glyph_count=len(infos),
        height=height,
        requires_complex_renderer=requires_complex,
        unsafe_break_clusters=unsafe,
        width=width,
    )


def wrap_text(
    text: str,
    font_buffer: bytes,
    font_size: float,
    width: float,
    *,
    direction: TextDirection | None = None,
    measure: Callable[[str], float] | None = None,
) -> list[str]:
    if width <= 0:
        raise ValueError("Text frame width must be positive")
    paragraphs = text.splitlines() or [""]
    lines: list[str] = []
    for paragraph in paragraphs:
        lines.extend(_wrap_paragraph(paragraph, font_buffer, font_size, width, direction=direction, measure=measure))
    return lines or [""]


def _wrap_paragraph(
    text: str,
    font_buffer: bytes,
    font_size: float,
    width: float,
    *,
    direction: TextDirection | None,
    measure: Callable[[str], float] | None,
) -> list[str]:
    normalized = WHITESPACE_PATTERN.sub(" ", text).strip()
    if not normalized:
        return [""]
    words = normalized.split(" ")
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = word if not current else f"{current} {word}"
        if _width(candidate, font_buffer, font_size, direction, measure) <= width:
            current = candidate
            continue
        if current:
            lines.append(current)
            current = ""
        if _width(word, font_buffer, font_size, direction, measure) <= width:
            current = word
            continue
        fragments = _split_long_token(word, font_buffer, font_size, width, direction, measure)
        lines.extend(fragments[:-1])
        current = fragments[-1]
    if current or not lines:
        lines.append(current)
    return lines


def _split_long_token(
    token: str,
    font_buffer: bytes,
    font_size: float,
    width: float,
    direction: TextDirection | None,
    measure: Callable[[str], float] | None,
) -> list[str]:
    clusters = grapheme_clusters(token)
    fragments: list[str] = []
    current = ""
    for cluster in clusters:
        candidate = current + cluster
        if current and _width(candidate, font_buffer, font_size, direction, measure) > width:
            fragments.append(current)
            current = cluster
        else:
            current = candidate
    if current:
        fragments.append(current)
    return fragments or [token]


def grapheme_clusters(text: str) -> list[str]:
    """Keep combining marks, variation selectors, and ZWJ sequences indivisible."""
    clusters: list[str] = []
    join_next = False
    for character in text:
        codepoint = ord(character)
        variation_selector = (
            VARIATION_SELECTOR_START <= codepoint <= VARIATION_SELECTOR_END
            or SUPPLEMENTARY_VARIATION_SELECTOR_START <= codepoint <= SUPPLEMENTARY_VARIATION_SELECTOR_END
        )
        if not clusters or (not join_next and not unicodedata.combining(character) and not variation_selector):
            clusters.append(character)
        else:
            clusters[-1] += character
        join_next = character == ZERO_WIDTH_JOINER
    return clusters


def _width(
    text: str,
    font_buffer: bytes,
    font_size: float,
    direction: TextDirection | None,
    measure: Callable[[str], float] | None,
) -> float:
    if measure is not None:
        return measure(text)
    return shape_text(text, font_buffer, font_size, direction=direction).width
