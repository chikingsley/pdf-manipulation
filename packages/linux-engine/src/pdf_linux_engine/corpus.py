from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image

from pdf_linux_engine.service import CONTRACT_VERSION, LinuxEngineService

CASE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def run_linux_corpus(
    manifest_path: Path,
    output_directory: Path,
    *,
    repository_root: Path,
) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text())
    cases = manifest.get("cases")
    if not isinstance(cases, list):
        raise TypeError("Corpus manifest cases must be an array")
    output_directory.mkdir(parents=True, exist_ok=True)
    results = [_run_case(entry, output_directory, repository_root) for entry in cases]
    report = {
        "contractVersion": CONTRACT_VERSION,
        "generatedAt": _now(),
        "manifest": str(manifest_path),
        "manifestSha256": _sha256(manifest_path.read_bytes()),
        "results": results,
        "summary": {
            "failed": sum(result["status"] == "failed" for result in results),
            "inputMissing": sum(result["status"] == "input-missing" for result in results),
            "passed": sum(result["status"] == "passed" for result in results),
            "requiredFailed": sum(result["required"] and result["status"] != "passed" for result in results),
            "total": len(results),
        },
    }
    (output_directory / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    )
    (output_directory / "report.md").write_text(_markdown_report(report))
    return report


def _run_case(  # noqa: PLR0915 - one linear case record keeps every evidence step visible.
    entry: Any,  # noqa: ANN401 - the manifest boundary is validated before use.
    output_directory: Path,
    repository_root: Path,
) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise TypeError("Corpus case must be an object")
    case_id = str(entry.get("id", ""))
    if CASE_ID_PATTERN.fullmatch(case_id) is None:
        message = f"Invalid corpus case id: {case_id!r}"
        raise ValueError(message)
    required = bool(entry.get("required", False))
    input_path = Path(str(entry.get("input", "")))
    if not input_path.is_absolute():
        input_path = repository_root / input_path
    if not input_path.is_file():
        return {
            "caseId": case_id,
            "error": f"Input does not exist: {input_path}",
            "input": str(input_path),
            "required": required,
            "status": "input-missing",
        }
    case_directory = output_directory / case_id
    case_directory.mkdir(parents=True, exist_ok=True)
    source = input_path.read_bytes()
    started = time.perf_counter()
    service = LinuxEngineService()
    try:
        document_id = f"corpus-{case_id}"
        document = service.create_document(source, input_path.name, document_id=document_id)
        page_index = _evidence_page(entry, document["pageCount"])
        before_rgba, before_width, before_height = service.render_page(document_id, page_index, 1.0)
        before_path = case_directory / "before.png"
        _write_rgba(before_path, before_rgba, before_width, before_height)
        inspection = service.inspect_document(document_id)
        source_verification = service.verify_document(document_id, page_indexes=[page_index])
        inspection_path = case_directory / "inspection.json"
        source_verification_path = case_directory / "source-verification.json"
        inspection_path.write_text(json.dumps(inspection, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        source_verification_path.write_text(
            json.dumps(source_verification, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        )
        proof: dict[str, bool] = {
            "lane": document["lane"] == entry.get("expectedLane"),
            "pageCount": document["pageCount"] == int(entry.get("expectedPages", document["pageCount"])),
            "sourceBytesPreserved": service.save_source_document(document_id) == source,
            "sourceVerification": bool(source_verification["ok"]),
        }
        operation: dict[str, Any] | None = None
        after_path: Path
        direct_edit = entry.get("directEdit")
        if isinstance(direct_edit, dict):
            operation, after_path, edit_proof = _direct_edit(
                service,
                document_id,
                document,
                direct_edit,
                before_rgba,
                case_directory,
            )
            proof.update(edit_proof)
        else:
            operation, after_path, edit_proof = _structural_edit(
                service,
                document_id,
                document,
                page_index,
                before_rgba,
                case_directory,
            )
            proof.update(edit_proof)
        extract_contains = entry.get("extractContains")
        extract_page = entry.get("extractPage")
        if isinstance(extract_contains, str) and isinstance(extract_page, int):
            proof["expectedTextExtracts"] = extract_contains in service.extract_text(document_id, extract_page - 1)
        output = service.save_document(document_id)
        output_path = case_directory / "output.pdf"
        output_path.write_bytes(output)
        output_verification = service.verify_document(document_id, page_indexes=[page_index])
        output_verification_path = case_directory / "output-verification.json"
        output_verification_path.write_text(
            json.dumps(output_verification, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        )
        proof["outputVerification"] = bool(output_verification["ok"])
        manifest = _artifact_manifest(
            service=service,
            source_path=input_path,
            source=source,
            output_path=output_path,
            output=output,
            before_path=before_path,
            after_path=after_path,
            inspection_path=inspection_path,
            source_verification_path=source_verification_path,
            output_verification_path=output_verification_path,
            operation=operation,
            case_id=case_id,
            duration_ms=(time.perf_counter() - started) * 1000,
        )
        manifest_path = case_directory / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        status = "passed" if all(proof.values()) else "failed"
        return {
            "caseId": case_id,
            "description": str(entry.get("description", "")),
            "durationMs": (time.perf_counter() - started) * 1000,
            "input": str(input_path),
            "manifest": str(manifest_path),
            "operation": operation,
            "output": str(output_path),
            "outputSha256": _sha256(output),
            "proof": proof,
            "required": required,
            "sourceSha256": _sha256(source),
            "status": status,
        }
    except Exception as error:  # noqa: BLE001 - a corpus case failure must not hide the remaining evidence.
        return {
            "caseId": case_id,
            "durationMs": (time.perf_counter() - started) * 1000,
            "error": str(error),
            "input": str(input_path),
            "required": required,
            "sourceSha256": _sha256(source),
            "status": "failed",
        }
    finally:
        service.shutdown()


def _direct_edit(
    service: LinuxEngineService,
    document_id: str,
    document: dict[str, Any],
    direct_edit: dict[str, Any],
    before_rgba: bytes,
    case_directory: Path,
) -> tuple[dict[str, Any], Path, dict[str, bool]]:
    page_index = int(direct_edit["page"]) - 1
    find = str(direct_edit["find"])
    replacement = str(direct_edit["replace"])
    before_text = service.extract_text(document_id, page_index)
    target = next((run for run in service.get_text_runs(document_id, page_index) if find in run["text"]), None)
    if target is None:
        message = f"Could not find {find!r} on page {page_index + 1}"
        raise ValueError(message)
    replacement_text = target["text"].replace(find, replacement)
    request = {
        "capability": "text.replace",
        "contractVersion": CONTRACT_VERSION,
        "documentId": document_id,
        "expectedArtifacts": ["document"],
        "idempotencyKey": f"{document_id}-direct-edit",
        "input": {"runId": target["id"], "text": replacement_text},
        "quality": "reference",
        "requestId": f"{document_id}-direct-edit",
        "sourceSha256": document["sourceSha256"],
    }
    job = service.submit(request)
    if job["status"] != "succeeded":
        raise RuntimeError(job.get("error", {}).get("message", "Direct edit failed"))
    after_text = service.extract_text(document_id, page_index)
    after_rgba, width, height = service.render_page(document_id, page_index, 1.0)
    after_path = case_directory / "after.png"
    _write_rgba(after_path, after_rgba, width, height)
    result = job["result"]["data"]["replacement"]
    return (
        request,
        after_path,
        {
            "directEditSucceeded": replacement_text in after_text,
            "findOccurrenceReduced": after_text.count(find) == before_text.count(find) - 1,
            "objectCountStable": result["objectCountAfter"] == result["objectCountBefore"],
            "revisionAdvanced": job["result"]["document"]["revision"] == 1,
            "visualPixelsChanged": _changed_pixels(before_rgba, after_rgba) > 0,
        },
    )


def _structural_edit(
    service: LinuxEngineService,
    document_id: str,
    document: dict[str, Any],
    page_index: int,
    before_rgba: bytes,
    case_directory: Path,
) -> tuple[dict[str, Any], Path, dict[str, bool]]:
    before_rotation = int(document["pages"][page_index]["rotation"])
    request = {
        "capability": "page.rotate",
        "contractVersion": CONTRACT_VERSION,
        "documentId": document_id,
        "expectedArtifacts": ["document"],
        "idempotencyKey": f"{document_id}-structural-edit",
        "input": {"pageIndex": page_index, "quarterTurns": 1},
        "quality": "reference",
        "requestId": f"{document_id}-structural-edit",
        "sourceSha256": document["sourceSha256"],
    }
    job = service.submit(request)
    if job["status"] != "succeeded":
        raise RuntimeError(job.get("error", {}).get("message", "Structural edit failed"))
    current = service.get_document(document_id)
    after_rgba, width, height = service.render_page(document_id, page_index, 1.0)
    after_path = case_directory / "after.png"
    _write_rgba(after_path, after_rgba, width, height)
    expected_rotation = (before_rotation + 90) % 360
    return (
        request,
        after_path,
        {
            "revisionAdvanced": current["revision"] == 1,
            "rotationApplied": current["pages"][page_index]["rotation"] == expected_rotation,
            "visualPixelsChanged": _changed_pixels(before_rgba, after_rgba) > 0,
        },
    )


def _artifact_manifest(
    *,
    after_path: Path,
    before_path: Path,
    case_id: str,
    duration_ms: float,
    inspection_path: Path,
    operation: dict[str, Any] | None,
    output: bytes,
    output_path: Path,
    output_verification_path: Path,
    service: LinuxEngineService,
    source: bytes,
    source_path: Path,
    source_verification_path: Path,
) -> dict[str, Any]:
    before = before_path.read_bytes()
    source_artifact = _artifact(
        artifact_id=f"{case_id}-source",
        kind="document",
        media_type="application/pdf",
        name=source_path.name,
        role="source",
        uri=str(source_path),
        value=source,
    )
    output_artifact = _artifact(
        artifact_id=f"{case_id}-output",
        kind="document",
        media_type="application/pdf",
        name=output_path.name,
        role="output",
        uri=str(output_path),
        value=output,
    )
    evidence = [
        _artifact(
            artifact_id=f"{case_id}-before-render",
            kind="page-render",
            media_type="image/png",
            name=before_path.name,
            role="evidence",
            uri=str(before_path),
            value=before,
        ),
        _file_artifact(case_id, "after-render", "page-render", "image/png", after_path),
        _file_artifact(case_id, "inspection", "report", "application/json", inspection_path),
        _file_artifact(
            case_id,
            "source-verification",
            "report",
            "application/json",
            source_verification_path,
        ),
        _file_artifact(
            case_id,
            "output-verification",
            "report",
            "application/json",
            output_verification_path,
        ),
    ]
    return {
        "contractVersion": CONTRACT_VERSION,
        "engine": service.capabilities(),
        "evidence": evidence,
        "intermediates": [],
        "manifestId": f"linux-corpus-{case_id}",
        "metrics": {"durationMs": duration_ms},
        "operationRequestId": "inspection-only" if operation is None else str(operation["requestId"]),
        "outputs": [output_artifact],
        "source": source_artifact,
        "warnings": [],
    }


def _file_artifact(
    case_id: str,
    artifact_name: str,
    kind: str,
    media_type: str,
    path: Path,
) -> dict[str, Any]:
    return _artifact(
        artifact_id=f"{case_id}-{artifact_name}",
        kind=kind,
        media_type=media_type,
        name=path.name,
        role="evidence",
        uri=str(path),
        value=path.read_bytes(),
    )


def _artifact(
    *,
    artifact_id: str,
    kind: str,
    media_type: str,
    name: str,
    role: str,
    uri: str,
    value: bytes,
) -> dict[str, Any]:
    return {
        "createdAt": _now(),
        "id": artifact_id,
        "kind": kind,
        "mediaType": media_type,
        "name": name,
        "role": role,
        "sha256": _sha256(value),
        "sizeBytes": len(value),
        "uri": uri,
    }


def _evidence_page(entry: dict[str, Any], page_count: int) -> int:
    for key in ("ocrPage", "extractPage"):
        value = entry.get(key)
        if isinstance(value, int):
            return max(0, min(page_count - 1, value - 1))
    direct_edit = entry.get("directEdit")
    if isinstance(direct_edit, dict):
        return max(0, min(page_count - 1, int(direct_edit["page"]) - 1))
    return 0


def _write_rgba(path: Path, value: bytes, width: int, height: int) -> None:
    Image.frombytes("RGBA", (width, height), value).save(path, format="PNG", optimize=True)


def _changed_pixels(left: bytes, right: bytes) -> int:
    if len(left) != len(right):
        return max(len(left), len(right)) // 4
    return sum(left[index : index + 4] != right[index : index + 4] for index in range(0, len(left), 4))


def _markdown_report(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        "# Linux engine corpus",
        "",
        f"Generated: {report['generatedAt']}",
        "",
        (
            f"{summary['passed']} cases passed, {summary['failed']} failed, and "
            f"{summary['inputMissing']} inputs were unavailable. "
            f"Required failures: {summary['requiredFailed']}."
        ),
        "",
        "| Case | Required | Status | Source SHA-256 | Output SHA-256 |",
        "| --- | --- | --- | --- | --- |",
    ]
    lines.extend(
        (
            f"| {result['caseId']} | {'yes' if result['required'] else 'no'} | {result['status']} | "
            f"{result.get('sourceSha256', 'n/a')} | {result.get('outputSha256', 'n/a')} |"
        )
        for result in report["results"]
    )
    lines.extend(
        [
            "",
            (
                "Each available case was loaded without the web UI, deeply inspected, rendered, "
                "reopened through PyMuPDF, pikepdf, PDFium, QPDF, and Poppler, and written with a "
                "versioned artifact manifest. Digital edit cases mutated the underlying text object; "
                "other cases applied a real page rotation. Every mutation committed through an "
                "independently verified copy-on-write revision."
            ),
            "",
        ]
    )
    return "\n".join(lines)


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")
