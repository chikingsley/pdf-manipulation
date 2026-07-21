from __future__ import annotations

import io
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pikepdf
import pymupdf
import pytest
from pdf_linux_engine.security import verify_signatures
from pdf_linux_engine.service import CONTRACT_VERSION, LinuxEngineService

USER_PASSWORD = "correct horse battery staple"  # noqa: S105 - deterministic encrypted-PDF fixture.
OWNER_PASSWORD = "owner-only-control"  # noqa: S105 - deterministic encrypted-PDF fixture.


def _encrypted_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((72, 100), "Encrypted control document", fontsize=18)
    output = document.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw=OWNER_PASSWORD,
        permissions=int(pymupdf.PDF_PERM_ACCESSIBILITY | pymupdf.PDF_PERM_ANNOTATE),
        user_pw=USER_PASSWORD,
    )
    document.close()
    return bytes(output)


def _owner_restricted_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((72, 100), "Owner-restricted control document", fontsize=18)
    output = document.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw=OWNER_PASSWORD,
        permissions=int(pymupdf.PDF_PERM_ACCESSIBILITY),
        user_pw="",
    )
    document.close()
    return bytes(output)


def _request(document: dict[str, Any]) -> dict[str, Any]:
    return {
        "capability": "metadata.update",
        "contractVersion": CONTRACT_VERSION,
        "documentId": document["id"],
        "expectedArtifacts": ["document"],
        "input": {"fields": {"title": "Encrypted and edited"}},
        "quality": "reference",
        "requestId": "encrypted-metadata",
        "sourceSha256": document["sourceSha256"],
    }


def _unlock_request(document: dict[str, Any]) -> dict[str, Any]:
    return {
        "capability": "document.unlock",
        "contractVersion": CONTRACT_VERSION,
        "documentId": document["id"],
        "expectedArtifacts": ["document"],
        "input": {},
        "quality": "reference",
        "requestId": "encrypted-unlock",
        "sourceSha256": document["sourceSha256"],
    }


def _signed_pdf(tmp_path: Path) -> bytes:
    certutil = shutil.which("certutil")
    pdfsig = shutil.which("pdfsig")
    if certutil is None or pdfsig is None:
        pytest.skip("certutil and pdfsig are required for the cryptographic signature regression")
    unsigned = tmp_path / "unsigned.pdf"
    signed = tmp_path / "signed.pdf"
    database = tmp_path / "nss"
    database.mkdir()
    noise = tmp_path / "noise.bin"
    noise.write_bytes(os.urandom(256))
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((72, 100), "Cryptographic signature control", fontsize=18)
    document.save(unsigned)
    document.close()
    subprocess.run(  # noqa: S603 - executable is resolved and every path is pytest-private.
        [certutil, "-N", "-d", f"sql:{database}", "--empty-password"],
        check=True,
        capture_output=True,
    )
    subprocess.run(  # noqa: S603 - executable is resolved and certificate data is a test fixture.
        [
            certutil,
            "-S",
            "-x",
            "-d",
            f"sql:{database}",
            "-n",
            "PDF Workbench Test",
            "-s",
            "CN=PDF Workbench Test",
            "-t",
            "u,u,u",
            "-m",
            "4242",
            "-v",
            "12",
            "-Z",
            "SHA256",
            "--keyUsage",
            "digitalSignature",
            "-z",
            str(noise),
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(  # noqa: S603 - executable is resolved and every path is pytest-private.
        [
            pdfsig,
            "-nssdir",
            str(database),
            "-add-signature",
            "-nick",
            "PDF Workbench Test",
            "-reason",
            "Regression fixture",
            str(unsigned),
            str(signed),
        ],
        check=True,
        capture_output=True,
    )
    return signed.read_bytes()


def test_password_is_required_then_encryption_is_preserved_after_mutation() -> None:
    source = _encrypted_pdf()
    service = LinuxEngineService()
    try:
        with pytest.raises(ValueError, match="password protected"):
            service.create_document(source, "encrypted.pdf", document_id="missing-password")
        with pytest.raises(ValueError, match="correct document password"):
            service.create_document(
                source,
                "encrypted.pdf",
                document_id="wrong-password",
                password="wrong",  # noqa: S106 - negative authentication fixture.
            )

        loaded = service.create_document(
            source,
            "encrypted.pdf",
            document_id="encrypted-control",
            password=USER_PASSWORD,
        )
        inspection = service.inspect_document("encrypted-control")
        assert inspection["document"]["authentication"] == "user"
        assert inspection["document"]["encrypted"] is True
        assert inspection["document"]["needsPassword"] is False

        job = service.submit(_request(loaded))
        assert job["status"] == "succeeded", job.get("error")
        verification = job["result"]["data"]["verification"]
        assert verification["ok"] is True
        assert verification["skippedChecks"] == [
            {
                "name": "poppler-reopen-extract",
                "reason": "Poppler only accepts PDF passwords on the process command line",
            }
        ]
        assert {check["name"] for check in verification["checks"]} == {
            "pdfium-reopen-render",
            "pikepdf-reopen",
            "pymupdf-reopen",
            "qpdf-syntax",
        }

        output = service.save_document("encrypted-control")
        with pytest.raises(pikepdf.PasswordError):
            pikepdf.Pdf.open(io.BytesIO(output))
        with pikepdf.Pdf.open(io.BytesIO(output), password=USER_PASSWORD) as reopened:
            assert reopened.is_encrypted is True
            assert str(reopened.docinfo["/Title"]) == "Encrypted and edited"
    finally:
        service.shutdown()


def test_authenticated_pdf_can_be_rewritten_without_encryption() -> None:
    source = _encrypted_pdf()
    service = LinuxEngineService()
    try:
        loaded = service.create_document(
            source,
            "encrypted.pdf",
            document_id="unlock-control",
            password=USER_PASSWORD,
        )

        job = service.submit(_unlock_request(loaded))

        assert job["status"] == "succeeded", job.get("error")
        assert job["result"]["data"]["encryptionRemoved"] is True
        assert USER_PASSWORD not in str(job)
        inspection = service.inspect_document("unlock-control")
        assert inspection["document"]["authentication"] == "none"
        assert inspection["document"]["encrypted"] is False
        output = service.save_document("unlock-control")
        with pikepdf.Pdf.open(io.BytesIO(output)) as reopened:
            assert reopened.is_encrypted is False
            assert len(reopened.pages) == 1
        with pymupdf.open(stream=output, filetype="pdf") as reopened:
            assert "Encrypted control document" in reopened[0].get_text()
    finally:
        service.shutdown()


def test_owner_restricted_pdf_unlocks_without_asking_for_a_password() -> None:
    service = LinuxEngineService()
    try:
        loaded = service.create_document(
            _owner_restricted_pdf(),
            "owner-restricted.pdf",
            document_id="owner-restricted-control",
        )
        inspection = service.inspect_document("owner-restricted-control")
        assert inspection["document"]["encrypted"] is True
        assert inspection["document"]["needsPassword"] is False

        job = service.submit(_unlock_request(loaded))

        assert job["status"] == "succeeded", job.get("error")
        output = service.save_document("owner-restricted-control")
        with pikepdf.Pdf.open(io.BytesIO(output)) as reopened:
            assert reopened.is_encrypted is False
            assert len(reopened.pages) == 1
    finally:
        service.shutdown()


def test_password_protected_sessions_are_memory_only(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    first = LinuxEngineService(state_dir=state_dir)
    first.create_document(
        _encrypted_pdf(),
        "encrypted.pdf",
        document_id="ephemeral-encrypted",
        password=USER_PASSWORD,
    )
    first.shutdown()

    restored = LinuxEngineService(state_dir=state_dir)
    try:
        with pytest.raises(KeyError, match="Unknown document"):
            restored.get_document("ephemeral-encrypted")
        state_bytes = b"".join(path.read_bytes() for path in state_dir.rglob("*") if path.is_file())
        assert USER_PASSWORD.encode() not in state_bytes
        assert OWNER_PASSWORD.encode() not in state_bytes
    finally:
        restored.shutdown()


def test_signed_mutations_default_to_reject_and_preserve_requires_incremental_proof(tmp_path: Path) -> None:
    source = _signed_pdf(tmp_path)
    service = LinuxEngineService()
    try:
        loaded = service.create_document(source, "signed.pdf", document_id="signed-control")
        inspection = service.inspect_document("signed-control")
        assert inspection["document"]["signatureCount"] == 1
        assert inspection["signatures"][0]["cryptographicStatus"] == "not-verified"

        with pytest.raises(ValueError, match="choose preserve"):
            service.submit(_request(loaded))
        assert service.save_document("signed-control") == source

        preserve_request = _request(loaded)
        preserve_request["requestId"] = "signed-preserve"
        preserve_request["signaturePolicy"] = "preserve"
        preserved = service.submit(preserve_request)
        assert preserved["status"] == "succeeded", preserved.get("error")
        effect = preserved["result"]["data"]["signatureEffect"]
        assert effect["status"] == "preserved-original-revision"
        assert effect["verification"]["validSignatures"] == 1
        assert effect["verification"]["signatures"] == [
            {"coversCurrentRevision": False, "cryptographicallyValid": True}
        ]
        output = service.save_document("signed-control")
        assert output.startswith(source)
        assert verify_signatures(output)["validSignatures"] == 1
        assert any(warning["code"] == "signatures_preserved_for_original_revision" for warning in preserved["warnings"])
    finally:
        service.shutdown()


def test_signed_full_rewrite_requires_explicit_invalidation(tmp_path: Path) -> None:
    source = _signed_pdf(tmp_path)
    service = LinuxEngineService()
    try:
        loaded = service.create_document(source, "signed.pdf", document_id="signed-rewrite")
        preserve = {
            **_request(loaded),
            "capability": "page.rotate",
            "input": {"pageIndex": 0, "quarterTurns": 1},
            "requestId": "signed-rotate-preserve",
            "signaturePolicy": "preserve",
        }
        with pytest.raises(ValueError, match="requires a full rewrite"):
            service.submit(preserve)

        invalidate = {**preserve, "requestId": "signed-rotate-invalidate", "signaturePolicy": "invalidate"}
        rewritten = service.submit(invalidate)
        assert rewritten["status"] == "succeeded", rewritten.get("error")
        assert rewritten["result"]["data"]["signatureEffect"] == {
            "existingSignatures": 1,
            "status": "invalidated",
            "verification": "not-valid-for-current-revision",
        }
        assert verify_signatures(service.save_document("signed-rewrite"))["validSignatures"] == 0
        assert any(warning["code"] == "signatures_invalidated" for warning in rewritten["warnings"])
    finally:
        service.shutdown()
