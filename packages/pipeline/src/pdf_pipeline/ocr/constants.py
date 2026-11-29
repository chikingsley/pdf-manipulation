from __future__ import annotations

DEFAULT_OCR_VERSION = "PP-OCRv6"
DEFAULT_DEVICE = "cpu"
DEFAULT_RECONCILE_MODEL = "anthropic-claude-sonnet-5"
DEFAULT_SUPERWHISPER_URL = "https://voice-lab.peacockery.studio"

LANGUAGE_MAP = {
    "ara": "ar",
    "chi_sim": "ch",
    "chi_tra": "chinese_cht",
    "deu": "german",
    "eng": "en",
    "fa": "fa",
    "fas": "fa",
    "fra": "fr",
    "hin": "hi",
    "ita": "it",
    "jpn": "japan",
    "kor": "korean",
    "per": "fa",
    "por": "pt",
    "rus": "ru",
    "spa": "es",
    "tha": "th",
    "tur": "tr",
    "vie": "vi",
}

# Advertise only corpus-backed production profiles. RapidOCR has additional
# recognizers, but each enters this set only after its model/runtime combination
# passes the shared accuracy, geometry, and preservation corpus.
SUPPORTED_LANGUAGES = frozenset({"en", "eng", "fa", "fas", "per", "fr", "fra"})
