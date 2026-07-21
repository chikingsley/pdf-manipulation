from __future__ import annotations

import io
from pathlib import Path

import pytest
from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.ttLib import TTFont
from pdf_linux_engine.shaping import grapheme_clusters, shape_text, text_direction, wrap_text

LIBERATION_SANS = Path("/usr/share/fonts/liberation/LiberationSans-Regular.ttf")
LIBERATION_SERIF = Path("/usr/share/fonts/liberation/LiberationSerif-Regular.ttf")
NOTO_DEVANAGARI = next(
    (
        path
        for path in (
            Path("/home/simon/.local/share/fonts/NotoSansDevanagari.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"),
        )
        if path.is_file()
    ),
    Path("NotoSansDevanagari-unavailable.ttf"),
)


def _font_with_fi_ligature() -> bytes:
    font = TTFont(LIBERATION_SERIF)
    addOpenTypeFeaturesFromString(font, "feature liga { sub f i by fi; } liga;")
    output = io.BytesIO()
    font.save(output)
    return output.getvalue()


@pytest.mark.skipif(not LIBERATION_SANS.is_file(), reason="Liberation Sans is unavailable")
def test_harfbuzz_measures_kerning_ligatures_and_combining_clusters() -> None:
    font = LIBERATION_SANS.read_bytes()

    assert shape_text("AV", font, 12).width < shape_text("A", font, 12).width + shape_text("V", font, 12).width
    combining = shape_text("Cafe\u0301", font, 12)

    assert combining.cluster_count == 4
    assert combining.requires_complex_renderer is True
    assert grapheme_clusters("e\u0301") == ["e\u0301"]


@pytest.mark.skipif(not LIBERATION_SERIF.is_file(), reason="Liberation Serif is unavailable")
def test_harfbuzz_applies_an_explicit_ligature_feature() -> None:
    ligature = shape_text("office", _font_with_fi_ligature(), 12)

    assert ligature.glyph_count < len("office")
    assert ligature.requires_complex_renderer is True


def test_first_strong_character_controls_mixed_bidi_direction() -> None:
    assert text_direction("Project 2026 — مرحبا") == "ltr"
    assert text_direction("مرحبا — Project 2026") == "rtl"


@pytest.mark.skipif(not NOTO_DEVANAGARI.is_file(), reason="Noto Sans Devanagari is unavailable")
def test_wrapping_never_splits_an_indic_grapheme_cluster() -> None:
    font = NOTO_DEVANAGARI.read_bytes()
    text = "नमस्ते"
    width = shape_text("नम", font, 14).width

    lines = wrap_text(text, font, 14, width)

    assert "".join(lines) == text
    assert all(not line.endswith("्") for line in lines[:-1])
    vertical = shape_text(text, font, 14, direction="ttb")
    assert vertical.direction == "ttb"
    assert vertical.height > vertical.width
