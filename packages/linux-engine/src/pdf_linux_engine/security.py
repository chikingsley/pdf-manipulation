from __future__ import annotations

import io
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pikepdf

SIGNATURE_HEADER_PATTERN = re.compile(r"^Signature #(\d+):$", re.MULTILINE)
VALID_SIGNATURE_MARKER = "Signature Validation: Signature is Valid."
TOTAL_DOCUMENT_MARKER = "Total document signed"
NOT_TOTAL_DOCUMENT_MARKER = "Not total document signed"


def pdf_has_encryption(source: bytes, password: str | None = None) -> bool:
    """Detect encryption even when the PDF opens with an empty user password."""
    try:
        with pikepdf.Pdf.open(io.BytesIO(source), password=password or "") as document:
            return bool(document.is_encrypted)
    except pikepdf.PasswordError:
        return True
    except pikepdf.PdfError as error:
        raise ValueError("Could not inspect PDF encryption") from error


def decrypt_pdf_bytes(source: bytes, password: str | None) -> bytes:
    """Return a password-free rewrite of an authenticated encrypted PDF."""
    try:
        with pikepdf.Pdf.open(io.BytesIO(source), password=password or "") as document:
            if not document.is_encrypted:
                raise ValueError("This PDF is not password protected")
            output = io.BytesIO()
            document.save(output, encryption=False)
    except pikepdf.PasswordError as error:
        raise ValueError("The PDF password was not accepted") from error
    return output.getvalue()


def verify_signatures(source: bytes) -> dict[str, Any]:
    """Cryptographically check embedded signatures without validating certificate trust."""
    executable = shutil.which("pdfsig")
    if executable is None:
        return {
            "available": False,
            "invalidSignatures": 0,
            "signatureCount": 0,
            "validSignatures": 0,
            "warning": "Poppler pdfsig is unavailable",
        }
    with tempfile.TemporaryDirectory(prefix="pdf-workbench-signature-") as directory:
        path = Path(directory) / "document.pdf"
        path.write_bytes(source)
        result = subprocess.run(  # noqa: S603 - executable is resolved and the document path is private.
            [executable, "-nocert", "-no-ocsp", str(path)],
            capture_output=True,
            check=False,
            text=True,
            timeout=60,
        )
    output = f"{result.stdout}\n{result.stderr}".strip()
    blocks = _signature_blocks(output)
    valid = sum(VALID_SIGNATURE_MARKER in block for block in blocks)
    return {
        "available": True,
        "exitCode": result.returncode,
        "invalidSignatures": len(blocks) - valid,
        "signatureCount": len(blocks),
        "signatures": [
            {
                "coversCurrentRevision": TOTAL_DOCUMENT_MARKER in block and NOT_TOTAL_DOCUMENT_MARKER not in block,
                "cryptographicallyValid": VALID_SIGNATURE_MARKER in block,
            }
            for block in blocks
        ],
        "validSignatures": valid,
    }


def require_signatures_preserved(before: bytes, after: bytes) -> dict[str, Any]:
    """Require every previously valid signature to remain valid after an incremental update."""
    original = verify_signatures(before)
    updated = verify_signatures(after)
    if not original["available"] or not updated["available"]:
        raise RuntimeError("Signature preservation requires Poppler pdfsig")
    expected = int(original["validSignatures"])
    if expected < 1:
        raise RuntimeError("No cryptographically valid source signature was available to preserve")
    if int(updated["signatureCount"]) != int(original["signatureCount"]):
        raise RuntimeError("Incremental update changed the number of signature records")
    if int(updated["validSignatures"]) != expected or int(updated["invalidSignatures"]) != 0:
        raise RuntimeError("Incremental update did not preserve every source signature")
    return {
        "existingSignatures": expected,
        "status": "preserved-original-revision",
        "verification": updated,
    }


def _signature_blocks(output: str) -> list[str]:
    matches = list(SIGNATURE_HEADER_PATTERN.finditer(output))
    return [
        output[match.start() : matches[index + 1].start() if index + 1 < len(matches) else len(output)]
        for index, match in enumerate(matches)
    ]
