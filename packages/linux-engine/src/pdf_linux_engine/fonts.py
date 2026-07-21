from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

import pymupdf
from fontTools.ttLib import TTFont

FallbackPolicy = Literal["compatible", "exact-only", "reject"]
FontSource = Literal["compatible-fallback", "embedded-subset", "exact-full-font"]

BASE14_ALIASES = {
    "Courier": "cour",
    "Courier-Bold": "cobo",
    "Courier-BoldOblique": "cobi",
    "Courier-Oblique": "coit",
    "Helvetica": "helv",
    "Helvetica-Bold": "hebo",
    "Helvetica-BoldOblique": "hebi",
    "Helvetica-Oblique": "heit",
    "Symbol": "symb",
    "Times-Bold": "tibo",
    "Times-BoldItalic": "tibi",
    "Times-Italic": "tiit",
    "Times-Roman": "tiro",
    "ZapfDingbats": "zadb",
}
DEFAULT_FONT_DIRECTORIES = (
    Path("/usr/share/fonts"),
    Path("/usr/local/share/fonts"),
    Path.home() / ".local/share/fonts",
)
PERMITTED_LICENSE_MARKERS = (
    "apache license",
    "ofl",
    "open font license",
    "ubuntu font licence",
    "ubuntu font license",
)
METRIC_TOLERANCE = 1e-6
MAX_BASE14_CODEPOINT = 255


@dataclass(frozen=True, slots=True)
class FontIdentity:
    family: str
    postscript_name: str
    style: str
    version: str


@dataclass(frozen=True, slots=True)
class ResolvedFont:
    buffer: bytes
    family: str
    insert_resource_name: str | None
    license_spdx: str | None
    path: Path | None
    reason: str
    sha256: str
    source: FontSource
    style: str
    version: str | None


@dataclass(frozen=True, slots=True)
class _PageFont:
    basefont: str
    buffer: bytes | None
    resource_name: str
    xref: int


def resolve_font(
    document: pymupdf.Document,
    page: pymupdf.Page,
    basefont: str,
    text: str,
    *,
    fallback_policy: FallbackPolicy,
) -> ResolvedFont:
    resources = _page_fonts(document, page, basefont)
    for resource in resources:
        if resource.buffer is None:
            continue
        missing = missing_characters(resource.buffer, text)
        if not missing:
            identity = font_identity(resource.buffer)
            return ResolvedFont(
                buffer=resource.buffer,
                family=identity.family or _family_from_basefont(basefont),
                insert_resource_name=resource.resource_name,
                license_spdx=None,
                path=None,
                reason="The existing embedded font covers every replacement character.",
                sha256=hashlib.sha256(resource.buffer).hexdigest(),
                source="embedded-subset",
                style=identity.style or _style_from_basefont(basefont),
                version=identity.version or None,
            )

    base14_name = basefont.rpartition("+")[2]
    alias = BASE14_ALIASES.get(base14_name)
    if alias is not None and all(ord(character) <= MAX_BASE14_CODEPOINT or character.isspace() for character in text):
        builtin = pymupdf.Font(fontname=alias)
        return ResolvedFont(
            buffer=bytes(builtin.buffer),
            family=_family_from_basefont(base14_name),
            insert_resource_name=alias,
            license_spdx=None,
            path=None,
            reason="The PDF Base-14 resource covers every replacement character.",
            sha256=hashlib.sha256(bytes(builtin.buffer)).hexdigest(),
            source="embedded-subset",
            style=_style_from_basefont(base14_name),
            version=None,
        )

    missing = sorted(
        {
            character
            for resource in resources
            if resource.buffer is not None
            for character in missing_characters(resource.buffer, text)
        }
    )
    if fallback_policy == "reject":
        raise ValueError(_missing_message(basefont, missing, "font fallback is disabled"))

    source_buffer = next((resource.buffer for resource in resources if resource.buffer is not None), None)
    source_identity = (
        font_identity(source_buffer)
        if source_buffer is not None
        else FontIdentity(
            family=_family_from_basefont(basefont),
            postscript_name=base14_name,
            style=_style_from_basefont(basefont),
            version="",
        )
    )
    exact = _find_exact_font(source_identity, source_buffer, text)
    if exact is not None:
        path, buffer, identity, license_spdx = exact
        return ResolvedFont(
            buffer=buffer,
            family=identity.family,
            insert_resource_name=None,
            license_spdx=license_spdx,
            path=path,
            reason=(
                "The embedded subset lacks replacement glyphs; an installed full font matches its family, style, "
                "version, and source glyph metrics."
            ),
            sha256=hashlib.sha256(buffer).hexdigest(),
            source="exact-full-font",
            style=identity.style,
            version=identity.version or None,
        )
    if fallback_policy == "exact-only":
        raise ValueError(_missing_message(basefont, missing, "no metrically exact full font is installed"))

    compatible = _find_compatible_font(source_identity, text)
    if compatible is None:
        raise ValueError(_missing_message(basefont, missing, "no permitted Liberation or Noto fallback covers them"))
    path, buffer, identity, license_spdx = compatible
    return ResolvedFont(
        buffer=buffer,
        family=identity.family,
        insert_resource_name=None,
        license_spdx=license_spdx,
        path=path,
        reason=(
            f"The embedded subset lacks replacement glyphs and no exact full font was found; {identity.family} "
            "was selected as an explicit compatible fallback."
        ),
        sha256=hashlib.sha256(buffer).hexdigest(),
        source="compatible-fallback",
        style=identity.style,
        version=identity.version or None,
    )


def missing_characters(font_buffer: bytes, text: str) -> list[str]:
    try:
        font = TTFont(io.BytesIO(font_buffer), lazy=True)
        cmap = font.getBestCmap() or {}
        return sorted({character for character in text if not character.isspace() and ord(character) not in cmap})
    except Exception as error:
        message = f"Could not inspect the embedded font: {error}"
        raise ValueError(message) from error


def font_identity(font_buffer: bytes) -> FontIdentity:
    font = TTFont(io.BytesIO(font_buffer), lazy=True)
    return FontIdentity(
        family=_name(font, 1),
        postscript_name=_name(font, 6),
        style=_name(font, 2),
        version=_name(font, 5),
    )


def _page_fonts(document: pymupdf.Document, page: pymupdf.Page, basefont: str) -> list[_PageFont]:
    normalized = basefont.rpartition("+")[2]
    matches: list[_PageFont] = []
    for entry in page.get_fonts(full=True):
        xref = int(entry[0])
        candidate = str(entry[3]).rpartition("+")[2]
        if candidate != normalized:
            continue
        extracted = document.extract_font(xref)
        raw_buffer = extracted[3]
        matches.append(
            _PageFont(
                basefont=str(entry[3]),
                buffer=bytes(raw_buffer) if raw_buffer else None,
                resource_name=str(entry[4]),
                xref=xref,
            )
        )
    return matches


def _find_exact_font(
    source_identity: FontIdentity,
    source_buffer: bytes | None,
    text: str,
) -> tuple[Path, bytes, FontIdentity, str | None] | None:
    for path in _font_candidates(source_identity.family, source_identity.style):
        candidate = _load_candidate(path)
        if candidate is None:
            continue
        buffer, identity, license_spdx = candidate
        if _normalize(identity.family) != _normalize(source_identity.family):
            continue
        if _normalize(identity.style) != _normalize(source_identity.style):
            continue
        if source_identity.version and identity.version != source_identity.version:
            continue
        if source_buffer is not None and not _metrics_match(source_buffer, buffer):
            continue
        if missing_characters(buffer, text):
            continue
        return path, buffer, identity, license_spdx
    return None


def _find_compatible_font(
    source_identity: FontIdentity,
    text: str,
) -> tuple[Path, bytes, FontIdentity, str | None] | None:
    family = source_identity.family.lower()
    if "mono" in family or "courier" in family:
        families = ("Liberation Mono", "Noto Sans Mono")
    elif "serif" in family or "times" in family:
        families = ("Liberation Serif", "Noto Serif")
    else:
        families = ("Liberation Sans", "Noto Sans")
    for fallback_family in families:
        for path in _font_candidates(fallback_family, source_identity.style):
            candidate = _load_candidate(path)
            if candidate is None:
                continue
            buffer, identity, license_spdx = candidate
            if _normalize(identity.family) != _normalize(fallback_family):
                continue
            if missing_characters(buffer, text):
                continue
            return path, buffer, identity, license_spdx
    return None


def _font_candidates(family: str, style: str) -> list[Path]:
    candidates: list[Path] = []
    pattern = family if not style else f"{family}:style={style}"
    fontconfig = shutil.which("fc-match")
    if fontconfig is not None:
        try:
            result = subprocess.run(  # noqa: S603 - resolved executable with a data-only Fontconfig pattern.
                [fontconfig, "--format", "%{file}\\n", pattern],
                capture_output=True,
                check=False,
                text=True,
                timeout=5,
            )
            candidates.extend(Path(line) for line in result.stdout.splitlines() if line)
        except subprocess.TimeoutExpired:
            pass
    configured = [
        Path(value).expanduser() for value in os.environ.get("PDF_WORKBENCH_FONT_DIRS", "").split(":") if value
    ]
    normalized_family = _normalize(family)
    normalized_style = _normalize(style or "regular")
    for directory in (*configured, *DEFAULT_FONT_DIRECTORIES):
        if not directory.is_dir():
            continue
        for path in directory.rglob("*"):
            if path.suffix.lower() not in {".otf", ".ttf"}:
                continue
            stem = _normalize(path.stem)
            if normalized_family in stem and (normalized_style in stem or normalized_style == "regular"):
                candidates.append(path)
    unique: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved not in seen and resolved.is_file():
            unique.append(resolved)
            seen.add(resolved)
    return unique


def _load_candidate(path: Path) -> tuple[bytes, FontIdentity, str | None] | None:
    try:
        buffer = path.read_bytes()
        font = TTFont(io.BytesIO(buffer), lazy=True)
        license_text = " ".join((_name(font, 13), _name(font, 14))).lower()
        if not any(marker in license_text for marker in PERMITTED_LICENSE_MARKERS):
            return None
        identity = FontIdentity(
            family=_name(font, 1),
            postscript_name=_name(font, 6),
            style=_name(font, 2),
            version=_name(font, 5),
        )
        return buffer, identity, _license_spdx(license_text)
    except Exception:  # noqa: BLE001 - malformed font candidates are skipped in favor of the next installed font.
        return None


def _metrics_match(source_buffer: bytes, candidate_buffer: bytes) -> bool:
    source = TTFont(io.BytesIO(source_buffer), lazy=True)
    candidate = TTFont(io.BytesIO(candidate_buffer), lazy=True)
    source_cmap = source.getBestCmap() or {}
    candidate_cmap = candidate.getBestCmap() or {}
    source_units = max(int(cast("Any", source["head"]).unitsPerEm), 1)
    candidate_units = max(int(cast("Any", candidate["head"]).unitsPerEm), 1)
    compared = 0
    for codepoint, source_glyph in source_cmap.items():
        candidate_glyph = candidate_cmap.get(codepoint)
        if candidate_glyph is None:
            return False
        source_advance = source["hmtx"][source_glyph][0] / source_units
        candidate_advance = candidate["hmtx"][candidate_glyph][0] / candidate_units
        if abs(source_advance - candidate_advance) > METRIC_TOLERANCE:
            return False
        compared += 1
    return compared > 0


def _name(font: TTFont, name_id: int) -> str:
    for record in font["name"].names:
        if record.nameID != name_id:
            continue
        try:
            value = record.toUnicode().strip()
        except Exception:  # noqa: BLE001, S112 - corrupt localized name records must not hide valid records.
            continue
        if value:
            return value
    return ""


def _family_from_basefont(basefont: str) -> str:
    value = basefont.rpartition("+")[2]
    for suffix in ("-BoldItalic", "-BoldOblique", "-Italic", "-Oblique", "-Bold", "-Regular", "-Roman"):
        if value.endswith(suffix):
            value = value[: -len(suffix)]
            break
    return value.replace("-", " ")


def _style_from_basefont(basefont: str) -> str:
    lowered = basefont.lower()
    bold = "bold" in lowered
    italic = "italic" in lowered or "oblique" in lowered
    if bold and italic:
        return "Bold Italic"
    if bold:
        return "Bold"
    if italic:
        return "Italic"
    return "Regular"


def _normalize(value: str) -> str:
    return "".join(character for character in value.lower() if character.isalnum())


def _license_spdx(license_text: str) -> str | None:
    if "open font license" in license_text or "ofl" in license_text:
        return "OFL-1.1"
    if "apache license" in license_text:
        return "Apache-2.0"
    if "ubuntu font" in license_text:
        return "Ubuntu-font-1.0"
    return None


def _missing_message(basefont: str, missing: list[str], reason: str) -> str:
    suffix = f" Missing characters: {missing!r}." if missing else ""
    return f"Font {basefont!r} cannot render the replacement because {reason}.{suffix}"
