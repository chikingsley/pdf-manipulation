from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from pdf_linux_engine.service import CONTRACT_VERSION, LinuxEngineService

VERAPDF_EVALUATION_PATH = (
    Path(__file__).parents[3] / "outputs/milestone-4/forms-security-standards/tooling/verapdf/installed/verapdf"
)


def _plain_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((72, 100), "Standards validation control", fontsize=18)
    source = document.tobytes()
    document.close()
    return source


def _request(document: dict[str, Any], profile: str = "pdfa-2b") -> dict[str, Any]:
    return {
        "capability": "standard.validate",
        "contractVersion": CONTRACT_VERSION,
        "documentId": document["id"],
        "expectedArtifacts": ["report"],
        "input": {"profile": profile},
        "quality": "reference",
        "requestId": f"standard-{profile}",
        "sourceSha256": document["sourceSha256"],
    }


def test_real_verapdf_validation_is_versioned_non_mutating_and_structured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not VERAPDF_EVALUATION_PATH.is_file():
        pytest.skip("The verified veraPDF evaluation CLI is not installed")
    monkeypatch.setenv("VERAPDF_PATH", str(VERAPDF_EVALUATION_PATH))
    service = LinuxEngineService()
    source = _plain_pdf()
    try:
        capabilities = service.capabilities()
        assert "standard.validate" in capabilities["capabilities"]
        validator = next(item for item in capabilities["engine"]["libraries"] if item["name"] == "veraPDF")
        assert validator["version"] == "1.30.2"

        document = service.create_document(source, "standards-control.pdf", document_id="standards-control")
        job = service.submit(_request(document))
        assert job["status"] == "succeeded", job.get("error")
        report = job["result"]["data"]["standardValidation"]
        assert report["compliant"] is False
        assert report["profile"] == "pdfa-2b"
        assert report["profileName"] == "PDF/A-2b validation profile"
        assert report["failedRules"] > 0
        assert report["failedChecks"] > 0
        assert report["failures"]
        assert report["sourceSha256"] == hashlib.sha256(source).hexdigest()
        assert report["validator"] == {"name": "veraPDF", "version": "1.30.2"}
        assert service.save_document(document["id"]) == source
        assert job["artifacts"][0]["kind"] == "report"
    finally:
        service.shutdown()


def test_service_does_not_advertise_validator_when_it_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("VERAPDF_PATH", raising=False)
    monkeypatch.setenv("PATH", "")
    service = LinuxEngineService()
    try:
        assert "standard.validate" not in service.capabilities()["capabilities"]
        assert all(item["name"] != "veraPDF" for item in service.capabilities()["engine"]["libraries"])
    finally:
        service.shutdown()


def test_verapdf_password_transport_is_refused_instead_of_leaking_a_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not VERAPDF_EVALUATION_PATH.is_file():
        pytest.skip("The verified veraPDF evaluation CLI is not installed")
    monkeypatch.setenv("VERAPDF_PATH", str(VERAPDF_EVALUATION_PATH))
    password = "standards-secret"  # noqa: S105 - deterministic encrypted-PDF fixture.
    document = pymupdf.open()
    document.new_page().insert_text((72, 100), "Encrypted standards control")
    source = document.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="standards-owner",
        user_pw=password,
    )
    document.close()
    service = LinuxEngineService()
    try:
        loaded = service.create_document(
            source,
            "encrypted-standards.pdf",
            document_id="encrypted-standards",
            password=password,
        )
        job = service.submit(_request(loaded))
        assert job["status"] == "failed"
        assert "accepts passwords only as process arguments" in job["error"]["message"]
        assert password not in str(job)
    finally:
        service.shutdown()
