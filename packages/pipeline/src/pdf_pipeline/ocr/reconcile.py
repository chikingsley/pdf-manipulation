from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import httpx

from pdf_pipeline.ocr.constants import DEFAULT_RECONCILE_MODEL, DEFAULT_SUPERWHISPER_URL
from pdf_pipeline.ocr.rebuild import load_page_records
from pdf_pipeline.ocr.schema import PageRecord, ReconcileResponse

SYSTEM_PROMPT = """You correct OCR word text using sidecar document parses.

Rules:
- Keep every word_id and bbox unchanged.
- Only propose corrections for words where the OCR text is clearly wrong.
- Return JSON only with shape {"page_number": int, "corrections": [{"word_id": str, "text": str, "reason": str}]}.
- Preserve the source language/script and leave uncertain words absent from corrections.
"""


def extract_json(text: str) -> dict[str, Any]:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        decoder = json.JSONDecoder()
        for index, character in enumerate(text):
            if character != "{":
                continue
            try:
                payload, _ = decoder.raw_decode(text[index:])
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                return payload
        message = "reconcile response must contain a JSON object"
        raise ValueError(message) from None
    if isinstance(payload, dict):
        return payload
    message = "reconcile response must be a JSON object"
    raise ValueError(message)


def page_prompt(record: PageRecord, sidecars: list[Path]) -> str:
    ocr_lines = []
    for line in record.lines:
        words = " ".join(f"{word.id}={word.text}" for word in line.words)
        ocr_lines.append(f"{line.id}: {words}")
    sidecar_parts = [f"## {sidecar.name}\n\n{_sidecar_page_section(sidecar, record.page_number)}" for sidecar in sidecars]
    return "\n\n".join(
        [
            f"Page: {record.page_number}",
            "OCR word stream:",
            "\n".join(ocr_lines),
            "Sidecar parses:",
            "\n\n---\n\n".join(sidecar_parts),
        ]
    )


def _sidecar_page_section(sidecar: Path, page_number: int) -> str:
    """Return only the sidecar text for the requested page (bounded fallback)."""
    text = sidecar.read_text(encoding="utf-8")
    start_marker = f"<!-- page {page_number} -->"
    next_marker = f"<!-- page {page_number + 1} -->"
    start = text.find(start_marker)
    if start == -1:
        return text[:20000]
    end = text.find(next_marker, start)
    section = text[start:end] if end != -1 else text[start:]
    return section[:20000]


def call_superwhisper(
    *,
    base_url: str,
    api_key: str,
    model: str,
    record: PageRecord,
    sidecars: list[Path],
    timeout: float,
) -> ReconcileResponse:
    headers = {"Authorization": f"Bearer {api_key}"}
    prompt = page_prompt(record, sidecars)
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "maxOutputTokens": 4096,
    }
    url = base_url.rstrip("/") + "/v1/text"
    attempts = 3
    for attempt in range(attempts):
        try:
            with httpx.Client(headers=headers, timeout=httpx.Timeout(timeout, connect=15.0)) as client:
                response = client.post(url, json=body)
            if response.status_code < 500:
                break
        except (httpx.HTTPError, httpx.TimeoutException) as error:
            if attempt == attempts - 1:
                raise error
            time.sleep(2.0 * (attempt + 1))
            continue
        time.sleep(2.0 * (attempt + 1))
    response.raise_for_status()
    payload = response.json()
    text = str(payload.get("text", ""))
    return ReconcileResponse.model_validate(extract_json(text))


def changed_correction_map(record: PageRecord, reconcile: ReconcileResponse) -> dict[str, str]:
    original_text = {word.id: word.text for word in record.words}
    return {
        item.word_id: item.text
        for item in reconcile.corrections
        if item.word_id in original_text and item.text != original_text[item.word_id]
    }


def apply_correction_response(
    record: PageRecord,
    response: ReconcileResponse,
    *,
    reject_unknown_words: bool = False,
) -> tuple[PageRecord, int]:
    if response.page_number != record.page_number:
        message = f"Corrections for page {response.page_number} cannot be applied to page {record.page_number}"
        raise ValueError(message)
    word_ids = {word.id for word in record.words}
    response_ids = [correction.word_id for correction in response.corrections]
    duplicates = sorted({word_id for word_id in response_ids if response_ids.count(word_id) > 1})
    if duplicates:
        message = f"Corrections repeat word IDs: {duplicates}"
        raise ValueError(message)
    unknown = sorted(set(response_ids) - word_ids)
    if unknown and reject_unknown_words:
        message = f"Corrections reference unknown word IDs: {unknown}"
        raise ValueError(message)
    correction_map = changed_correction_map(record, response)
    corrected_lines = [
        line.model_copy(
            update={
                "words": [
                    word.model_copy(update={"corrected_text": correction_map[word.id]})
                    if word.id in correction_map
                    else word
                    for word in line.words
                ]
            }
        )
        for line in record.lines
    ]
    return record.model_copy(update={"lines": corrected_lines}), len(correction_map)


def apply_local_corrections(
    *,
    words_jsonl: Path,
    corrections_json: Path,
    output_jsonl: Path,
) -> tuple[int, int]:
    records = load_page_records(words_jsonl)
    payload = json.loads(corrections_json.read_text(encoding="utf-8"))
    values = payload if isinstance(payload, list) else [payload]
    responses = [ReconcileResponse.model_validate(value) for value in values]
    response_pages = [response.page_number for response in responses]
    if len(response_pages) != len(set(response_pages)):
        raise ValueError("Local corrections contain a page more than once")
    by_page = {response.page_number: response for response in responses}
    unknown_pages = sorted(set(by_page) - {record.page_number for record in records})
    if unknown_pages:
        message = f"Local corrections reference unknown pages: {unknown_pages}"
        raise ValueError(message)
    corrections_total = 0
    corrected_records: list[PageRecord] = []
    for record in records:
        response = by_page.get(record.page_number)
        if response is None:
            corrected_records.append(record)
            continue
        corrected, count = apply_correction_response(record, response, reject_unknown_words=True)
        corrected_records.append(corrected)
        corrections_total += count
    _write_page_records(output_jsonl, corrected_records)
    return len(corrected_records), corrections_total


def _write_page_records(output_jsonl: Path, records: list[PageRecord]) -> None:
    output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with output_jsonl.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(record.model_dump_json() + "\n")


def reconcile_words(
    *,
    words_jsonl: Path,
    sidecars: list[Path],
    output_jsonl: Path,
    base_url: str = DEFAULT_SUPERWHISPER_URL,
    model: str = DEFAULT_RECONCILE_MODEL,
    timeout: float = 600.0,
    api_key: str | None = None,
) -> tuple[int, int]:
    token = api_key or os.environ.get("PEACOCKERY_VOICE_LAB_API_KEY") or os.environ.get("SUPERWHISPER_API_KEY")
    if token is None or token.strip() == "":
        raise SystemExit("PEACOCKERY_VOICE_LAB_API_KEY is required")
    records = load_page_records(words_jsonl)
    corrections_total = 0
    skipped_pages: list[int] = []
    corrected_records: list[PageRecord] = []
    for record in records:
        try:
            reconcile = call_superwhisper(
                base_url=base_url,
                api_key=token,
                model=model,
                record=record,
                sidecars=sidecars,
                timeout=timeout,
            )
            corrected, count = apply_correction_response(record, reconcile)
        except Exception as error:  # noqa: BLE001 - per-page resilience
            print(f"  ! page {record.page_number} reconcile failed: {error}")
            skipped_pages.append(record.page_number)
            corrected, count = record, 0
        corrections_total += count
        corrected_records.append(corrected)
        if len(corrected_records) % 10 == 0 or len(corrected_records) == len(records):
            print(f"  reconciled {len(corrected_records)}/{len(records)} pages")
    _write_page_records(output_jsonl, corrected_records)
    if skipped_pages:
        print(f"skipped (kept original OCR text): {skipped_pages}")
    return len(corrected_records), corrections_total
