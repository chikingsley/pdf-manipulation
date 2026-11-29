from __future__ import annotations

from importlib.metadata import requires

from bidi.algorithm import get_display
from pdf_pipeline.ocr.constants import LANGUAGE_MAP, SUPPORTED_LANGUAGES


def test_persian_aliases_map_to_fa_and_only_corpus_backed_profiles_are_advertised() -> None:
    assert LANGUAGE_MAP["fa"] == "fa"
    assert LANGUAGE_MAP["fas"] == "fa"
    assert LANGUAGE_MAP["per"] == "fa"
    assert "fa" in SUPPORTED_LANGUAGES
    assert "fr" in SUPPORTED_LANGUAGES
    assert {"en", "eng", "fa", "fas", "per", "fr", "fra"} == SUPPORTED_LANGUAGES


def test_arabic_script_runtime_dependency_is_declared_and_importable() -> None:
    project_requirements = requires("pdf-pipeline") or []

    assert any(requirement.startswith("python-bidi") for requirement in project_requirements)
    assert get_display("همکاری")
