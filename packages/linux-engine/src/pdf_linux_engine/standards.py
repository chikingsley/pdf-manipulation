from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

VERAPDF_PROFILES = {
    "pdfa-1b": "1b",
    "pdfa-2b": "2b",
    "pdfa-2u": "2u",
    "pdfa-3b": "3b",
    "pdfa-3u": "3u",
    "pdfa-4": "4",
    "pdfua-1": "ua1",
    "pdfua-2": "ua2",
}


def resolve_verapdf() -> Path | None:
    """Resolve an explicitly configured or PATH-installed veraPDF CLI."""
    configured = os.environ.get("VERAPDF_PATH", "").strip()
    if configured:
        path = Path(configured).expanduser().resolve()
        if not path.is_file():
            message = f"VERAPDF_PATH does not identify a file: {path}"
            raise RuntimeError(message)
        return path
    executable = shutil.which("verapdf")
    return None if executable is None else Path(executable).resolve()


def verapdf_version(executable: Path) -> str:
    result = subprocess.run(  # noqa: S603 - path is operator configured or resolved from PATH.
        [str(executable), "--version"],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    first_line = result.stdout.splitlines()[0] if result.stdout.splitlines() else ""
    return first_line.removeprefix("veraPDF ").strip() or "unknown"


def validate_standard(source: bytes, profile: str, *, executable: Path) -> dict[str, Any]:
    """Validate one PDF with veraPDF and return a stable, UI-safe report."""
    flavour = VERAPDF_PROFILES.get(profile)
    if flavour is None:
        choices = ", ".join(sorted(VERAPDF_PROFILES))
        message = f"Unknown standards profile {profile!r}; choose one of {choices}"
        raise ValueError(message)
    with tempfile.TemporaryDirectory(prefix="pdf-workbench-verapdf-") as directory:
        path = Path(directory) / "document.pdf"
        path.write_bytes(source)
        result = subprocess.run(  # noqa: S603 - path is operator configured or resolved from PATH.
            [
                str(executable),
                "--flavour",
                flavour,
                "--format",
                "json",
                "--maxfailuresdisplayed",
                "5",
                str(path),
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
        )
    try:
        payload = json.loads(result.stdout)
        report = payload["report"]
        job = report["jobs"][0]
        validation = job["validationResult"][0]
        details = validation["details"]
    except (IndexError, KeyError, TypeError, json.JSONDecodeError) as error:
        message = result.stderr.strip() or result.stdout.strip() or "veraPDF returned an unreadable validation report"
        raise RuntimeError(message) from error
    if validation.get("jobEndStatus") != "normal":
        message = result.stderr.strip() or str(validation.get("statement") or "veraPDF validation failed")
        raise RuntimeError(message)

    failures = []
    for rule in details.get("ruleSummaries", []):
        examples = [
            {
                "context": str(check.get("context", "")),
                "message": str(check.get("errorMessage", "")),
            }
            for check in rule.get("checks", [])
        ]
        failures.append(
            {
                "clause": str(rule.get("clause", "")),
                "description": str(rule.get("description", "")),
                "examples": examples,
                "failedChecks": int(rule.get("failedChecks", 0)),
                "specification": str(rule.get("specification", "")),
                "testNumber": int(rule.get("testNumber", 0)),
            }
        )
    release_details = report.get("buildInformation", {}).get("releaseDetails", [])
    core = next((item for item in release_details if item.get("id") == "core"), {})
    return {
        "compliant": bool(validation.get("compliant", False)),
        "durationMs": float(job.get("processingTime", {}).get("difference", 0)),
        "failedChecks": int(details.get("failedChecks", 0)),
        "failedRules": int(details.get("failedRules", 0)),
        "failures": failures,
        "passedChecks": int(details.get("passedChecks", 0)),
        "passedRules": int(details.get("passedRules", 0)),
        "profile": profile,
        "profileName": str(validation.get("profileName", "")),
        "sourceSha256": hashlib.sha256(source).hexdigest(),
        "statement": str(validation.get("statement", "")),
        "validator": {"name": "veraPDF", "version": str(core.get("version") or verapdf_version(executable))},
    }
