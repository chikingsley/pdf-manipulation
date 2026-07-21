"""Inventory installed Python/JavaScript dependencies and shipped assets."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import shutil
import subprocess
import tomllib
from datetime import UTC, datetime
from importlib.metadata import Distribution, distributions
from pathlib import Path
from typing import Any

from license_expression import ExpressionError, get_spdx_licensing
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]
LICENSING = get_spdx_licensing()
LICENSE_FILE_RE = re.compile(r"^(?:copying|copyright|licen[cs]e|notice)(?:[._-].*)?$", re.IGNORECASE)
RAW_LICENSE_TEXT_LIMIT = 240
SCOPED_PACKAGE_PARTS = 2

COMMON_LICENSE_NAMES = {
    "3-Clause BSD License": "BSD-3-Clause",
    "Apache 2": "Apache-2.0",
    "Apache 2.0": "Apache-2.0",
    "Apache License 2.0": "Apache-2.0",
    "BSD 3-Clause": "BSD-3-Clause",
    "BSL": "BSL-1.0",
    "ISC License": "ISC",
    "MIT License": "MIT",
    "PSFL": "PSF-2.0",
    "The MIT License (MIT)": "MIT",
}

CLASSIFIER_LICENSES = {
    "Apache Software License": "Apache-2.0",
    "BSD License": "BSD-3-Clause",
    "GNU Affero General Public License v3": "AGPL-3.0-only",
    "GNU Affero General Public License v3 or later (AGPLv3+)": "AGPL-3.0-or-later",
    "GNU General Public License v2 or later (GPLv2+)": "GPL-2.0-or-later",
    "GNU General Public License v3 (GPLv3)": "GPL-3.0-only",
    "GNU General Public License v3 or later (GPLv3+)": "GPL-3.0-or-later",
    "GNU Lesser General Public License v2 or later (LGPLv2+)": "LGPL-2.1-or-later",
    "GNU Lesser General Public License v3 (LGPLv3)": "LGPL-3.0-only",
    "ISC License (ISCL)": "ISC",
    "MIT License": "MIT",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "Python Software Foundation License": "PSF-2.0",
}


def load_toml(path: Path) -> dict[str, Any]:
    with path.open("rb") as stream:
        return tomllib.load(stream)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def relative_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def normalize_expression(raw: str | None, classifiers: list[str] | None = None) -> tuple[str | None, str]:
    value = (raw or "").strip()
    if value and value.upper() not in {"UNKNOWN", "NONE"}:
        try:
            result = LICENSING.validate(value, strict=True)
            if not result.errors:
                return result.normalized_expression, "declared"
        except (AttributeError, ExpressionError):
            # Some legacy wheel metadata contains prose that the SPDX parser
            # tokenizes as a malformed WITH expression.
            pass
        if mapped := COMMON_LICENSE_NAMES.get(value):
            return mapped, "normalized-declared"
        if "Permission is hereby granted, free of charge" in value:
            return "MIT", "inferred-from-license-text"

    candidates = []
    for classifier in classifiers or []:
        suffix = classifier.removeprefix("License :: ").split(" :: ")[-1]
        if mapped := CLASSIFIER_LICENSES.get(suffix):
            candidates.append(mapped)
    unique = sorted(set(candidates))
    if len(unique) == 1:
        return unique[0], "classifier"
    return None, "unresolved"


def license_evidence(paths: list[Path]) -> list[dict[str, Any]]:
    evidence = []
    for path in sorted(set(paths)):
        if not path.is_file():
            continue
        evidence.append(
            {
                "path": relative_path(path),
                "sha256": sha256_file(path),
                "sizeBytes": path.stat().st_size,
            }
        )
    return evidence


def distribution_license_files(distribution: Distribution) -> list[Path]:
    result = []
    for entry in distribution.files or []:
        if any(part.lower() == "licenses" or LICENSE_FILE_RE.match(part) for part in entry.parts):
            path = Path(str(distribution.locate_file(entry)))
            if path.is_file():
                result.append(path)
    return result


def package_license_files(package_root: Path) -> list[Path]:
    return [path for path in package_root.iterdir() if path.is_file() and LICENSE_FILE_RE.match(path.name)]


def direct_python_dependencies() -> tuple[set[str], set[str], dict[str, list[str]]]:
    runtime: set[str] = set()
    development: set[str] = set()
    optional: dict[str, list[str]] = {}
    for path in sorted((ROOT / "packages").glob("*/pyproject.toml")):
        project = load_toml(path).get("project", {})
        for requirement in project.get("dependencies", []):
            runtime.add(canonicalize_name(Requirement(requirement).name))
        for extra, requirements in project.get("optional-dependencies", {}).items():
            for requirement in requirements:
                name = canonicalize_name(Requirement(requirement).name)
                optional.setdefault(name, []).append(extra)
    root_project = load_toml(ROOT / "pyproject.toml")
    for requirement in root_project.get("dependency-groups", {}).get("dev", []):
        development.add(canonicalize_name(Requirement(requirement).name))
    return runtime, development, optional


def project_python_names() -> set[str]:
    names = set()
    for path in sorted((ROOT / "packages").glob("*/pyproject.toml")):
        if name := load_toml(path).get("project", {}).get("name"):
            names.add(canonicalize_name(name))
    return names


def python_scope(
    name: str,
    *,
    project_names: set[str],
    direct_runtime: set[str],
    direct_development: set[str],
    direct_optional: dict[str, list[str]],
) -> str:
    if name in project_names:
        return "project"
    if name in direct_runtime:
        return "runtime-direct"
    if name in direct_development:
        return "development-direct"
    if name in direct_optional:
        return "optional-direct"
    return "transitive"


def python_component(
    distribution: Distribution,
    *,
    name: str,
    overrides: dict[str, Any],
    project_names: set[str],
    direct_runtime: set[str],
    direct_development: set[str],
    direct_optional: dict[str, list[str]],
) -> dict[str, Any]:
    metadata = distribution.metadata
    classifiers = [value for value in metadata.get_all("Classifier") or [] if value.startswith("License :: ")]
    raw_license = metadata.get("License-Expression") or metadata.get("License") or ""
    override = overrides.get(name)
    expression, license_source = (
        (override["license"], "override") if override else normalize_expression(raw_license, classifiers)
    )
    component: dict[str, Any] = {
        "name": metadata.get("Name") or name,
        "normalizedName": name,
        "version": distribution.version,
        "scope": python_scope(
            name,
            project_names=project_names,
            direct_runtime=direct_runtime,
            direct_development=direct_development,
            direct_optional=direct_optional,
        ),
        "license": expression,
        "licenseSource": license_source,
        "licenseEvidence": license_evidence(distribution_license_files(distribution)),
    }
    if raw_license:
        component["declaredLicense"] = raw_license if len(raw_license) <= RAW_LICENSE_TEXT_LIMIT else None
        component["declaredLicenseSha256"] = sha256_bytes(raw_license.encode())
    if classifiers:
        component["licenseClassifiers"] = classifiers
    if name in direct_optional:
        component["optionalProfiles"] = sorted(direct_optional[name])
    if override:
        component["override"] = {"evidence": override["evidence"], "reason": override["reason"]}
    return component


def inventory_python(overrides: dict[str, Any]) -> list[dict[str, Any]]:
    direct_runtime, direct_development, direct_optional = direct_python_dependencies()
    project_names = project_python_names()
    found: dict[tuple[str, str], dict[str, Any]] = {}
    for distribution in distributions():
        display_name = distribution.metadata.get("Name") or ""
        name = canonicalize_name(display_name)
        key = (name, distribution.version)
        if not name or key in found:
            continue
        found[key] = python_component(
            distribution,
            name=name,
            overrides=overrides,
            project_names=project_names,
            direct_runtime=direct_runtime,
            direct_development=direct_development,
            direct_optional=direct_optional,
        )
    return sorted(found.values(), key=lambda item: (item["normalizedName"], item["version"]))


def javascript_package_roots() -> list[Path]:
    store = ROOT / "node_modules" / ".bun"
    if not store.exists():
        return []
    roots = []
    for manifest in store.glob("*/node_modules/**/package.json"):
        parts = manifest.parts
        node_modules_index = max(index for index, part in enumerate(parts) if part == "node_modules")
        package_parts = parts[node_modules_index + 1 : -1]
        if len(package_parts) == 1 or (len(package_parts) == SCOPED_PACKAGE_PARTS and package_parts[0].startswith("@")):
            roots.append(manifest.parent)
    return sorted(set(roots))


def project_javascript_manifests() -> list[Path]:
    return [
        ROOT / "package.json",
        *sorted((ROOT / "apps").glob("*/package.json")),
        *sorted((ROOT / "packages").glob("*/package.json")),
    ]


def direct_javascript_dependencies() -> tuple[set[str], set[str]]:
    runtime: set[str] = set()
    development: set[str] = set()
    for path in project_javascript_manifests():
        if not path.exists():
            continue
        package = json.loads(path.read_text())
        runtime.update(package.get("dependencies", {}))
        development.update(package.get("devDependencies", {}))
    return runtime, development


def javascript_license_value(package: dict[str, Any]) -> str | None:
    value = package.get("license")
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return value.get("type")
    legacy = package.get("licenses")
    if isinstance(legacy, list):
        values = [item.get("type") if isinstance(item, dict) else item for item in legacy]
        return " OR ".join(item for item in values if isinstance(item, str)) or None
    return None


def inventory_javascript(overrides: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[tuple[str, str], Path]]:
    direct_runtime, direct_development = direct_javascript_dependencies()
    found: dict[tuple[str, str], dict[str, Any]] = {}
    package_roots: dict[tuple[str, str], Path] = {}
    for package_root in javascript_package_roots():
        package = json.loads((package_root / "package.json").read_text())
        name = package.get("name")
        version = package.get("version")
        if not name or not version:
            continue
        key = (name, version)
        if key in found:
            continue
        raw_license = javascript_license_value(package)
        override = overrides.get(name)
        if override:
            expression = override["license"]
            license_source = "override"
        else:
            expression, license_source = normalize_expression(raw_license)
        if name in direct_runtime:
            scope = "runtime-direct"
        elif name in direct_development:
            scope = "development-direct"
        else:
            scope = "transitive"
        component: dict[str, Any] = {
            "name": name,
            "version": version,
            "scope": scope,
            "license": expression,
            "licenseSource": license_source,
            "licenseEvidence": license_evidence(package_license_files(package_root)),
        }
        if raw_license:
            component["declaredLicense"] = raw_license
        if override:
            component["override"] = {"evidence": override["evidence"], "reason": override["reason"]}
        found[key] = component
        package_roots[key] = package_root
    return sorted(found.values(), key=lambda item: (item["name"], item["version"])), package_roots


def embedded_base64_asset(asset: dict[str, Any]) -> dict[str, Any]:
    source_path = ROOT / asset["path"]
    text = source_path.read_text()
    pattern = re.compile(rf"const\s+{re.escape(asset['symbol'])}\s*=\s*\"([^\"]+)\"", re.DOTALL)
    match = pattern.search(text)
    if not match:
        message = f"could not find {asset['symbol']} in {asset['path']}"
        raise ValueError(message)
    data = base64.b64decode(match.group(1), validate=True)
    return {
        **asset,
        "resolvedPath": asset["path"],
        "sha256": sha256_bytes(data),
        "sizeBytes": len(data),
    }


def npm_file_asset(asset: dict[str, Any], package_roots: dict[tuple[str, str], Path]) -> dict[str, Any]:
    package_root = package_roots.get((asset["package"], asset["package_version"]))
    if package_root is None:
        message = f"could not resolve {asset['package']}@{asset['package_version']}"
        raise ValueError(message)
    path = package_root / asset["path"]
    return {
        **asset,
        "resolvedPath": relative_path(path),
        "sha256": sha256_file(path),
        "sizeBytes": path.stat().st_size,
    }


def model_file_manifest(model_root: Path) -> tuple[list[dict[str, Any]], str]:
    files = [
        {
            "path": path.relative_to(model_root).as_posix(),
            "sha256": sha256_file(path),
            "sizeBytes": path.stat().st_size,
        }
        for path in sorted(model_root.rglob("*"))
        if path.is_file()
    ]
    manifest_bytes = "\n".join(f"{item['path']}\0{item['sha256']}" for item in files).encode()
    return files, sha256_bytes(manifest_bytes)


def inventory_legacy_paddlex_models() -> list[dict[str, Any]]:
    models_root = ROOT / ".cache" / "paddlex" / "official_models"
    if not models_root.exists():
        return []
    models = []
    for model_root in sorted(path for path in models_root.iterdir() if path.is_dir()):
        readme = model_root / "README.md"
        text = readme.read_text(errors="replace") if readme.exists() else ""
        match = re.search(r"^license:\s*([^\s]+)\s*$", text, re.MULTILINE | re.IGNORECASE)
        declared = match.group(1) if match else None
        expression = "Apache-2.0" if declared and declared.lower() == "apache-2.0" else declared
        files, manifest_hash = model_file_manifest(model_root)
        models.append(
            {
                "id": f"paddlex:{model_root.name}",
                "name": model_root.name,
                "kind": "local-model-cache",
                "distributed": False,
                "license": expression,
                "declaredLicense": declared,
                "path": relative_path(model_root),
                "manifestSha256": manifest_hash,
                "sizeBytes": sum(item["sizeBytes"] for item in files),
                "files": files,
            }
        )
    return models


def resolve_declared_asset(declaration: dict[str, Any], package_roots: dict[tuple[str, str], Path]) -> dict[str, Any]:
    if declaration["kind"] == "embedded-base64":
        return embedded_base64_asset(declaration)
    if declaration["kind"] == "npm-file":
        return npm_file_asset(declaration, package_roots)
    message = f"unknown asset kind {declaration['kind']}"
    raise ValueError(message)


def inventory_assets(
    config: dict[str, Any], package_roots: dict[tuple[str, str], Path]
) -> tuple[list[dict[str, Any]], list[str]]:
    assets = []
    errors = []
    for declaration in config.get("assets", []):
        try:
            asset = resolve_declared_asset(declaration, package_roots)
            if asset["sha256"] != asset["expected_sha256"]:
                errors.append(
                    f"asset {asset['id']} hash changed: expected {asset['expected_sha256']}, got {asset['sha256']}"
                )
            assets.append(asset)
        except (FileNotFoundError, KeyError, ValueError) as error:
            errors.append(f"asset {declaration.get('id', '<unknown>')}: {error}")
    assets.extend(inventory_legacy_paddlex_models())
    return assets, errors


def expression_violations(subject: str, expression: str | None, allowed: set[str], denied: set[str]) -> list[str]:
    if not expression:
        return [f"{subject}: missing or unresolved license"]
    validation = LICENSING.validate(expression, strict=True)
    if validation.errors:
        return [f"{subject}: invalid SPDX expression {expression!r}: {'; '.join(validation.errors)}"]
    parsed = LICENSING.parse(expression, validate=True)
    keys = set(LICENSING.license_keys(parsed))
    violations = [f"{subject}: explicitly denied license {key}" for key in sorted(keys & denied)]
    violations.extend(f"{subject}: license identifier {key} is not allowlisted" for key in sorted(keys - allowed))
    return violations


def git_state() -> dict[str, Any]:
    git = shutil.which("git")
    if git is None:
        message = "git is required to build the source provenance record"
        raise RuntimeError(message)
    commit = subprocess.run(
        [git, "rev-parse", "HEAD"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()
    status = subprocess.run([git, "status", "--porcelain"], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    return {"commit": commit, "dirty": bool(status)}


def build_report() -> dict[str, Any]:
    policy = load_toml(ROOT / "licenses" / "policy.toml")
    overrides = load_toml(ROOT / "licenses" / "overrides.toml")
    python_components = inventory_python(overrides.get("python", {}))
    javascript_components, package_roots = inventory_javascript(overrides.get("javascript", {}))
    assets, asset_errors = inventory_assets(load_toml(ROOT / "licenses" / "assets.toml"), package_roots)

    allowed = set(policy["allowed_license_ids"])
    denied = set(policy["denied_license_ids"])
    violations = list(asset_errors)
    for ecosystem, components in (("python", python_components), ("javascript", javascript_components)):
        for component in components:
            subject = f"{ecosystem}:{component['name']}@{component['version']}"
            violations.extend(expression_violations(subject, component["license"], allowed, denied))
    for asset in assets:
        violations.extend(expression_violations(f"asset:{asset['id']}", asset.get("license"), allowed, denied))

    return {
        "schemaVersion": 1,
        "generatedAt": datetime.now(UTC).isoformat(),
        "source": {
            **git_state(),
            "uvLockSha256": sha256_file(ROOT / "uv.lock"),
            "bunLockSha256": sha256_file(ROOT / "bun.lock"),
            "policySha256": sha256_file(ROOT / "licenses" / "policy.toml"),
            "overridesSha256": sha256_file(ROOT / "licenses" / "overrides.toml"),
            "assetsConfigSha256": sha256_file(ROOT / "licenses" / "assets.toml"),
        },
        "summary": {
            "pythonComponents": len(python_components),
            "javascriptComponents": len(javascript_components),
            "assets": len(assets),
            "distributedAssets": sum(bool(asset.get("distributed")) for asset in assets),
            "violations": len(violations),
        },
        "components": {"python": python_components, "javascript": javascript_components},
        "assets": assets,
        "violations": violations,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit nonzero when policy violations exist")
    parser.add_argument("--output", type=Path, help="write the complete JSON inventory to this path")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    report = build_report()
    if args.output:
        output = args.output if args.output.is_absolute() else ROOT / args.output
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    summary = report["summary"]
    print(
        "License inventory: "
        f"{summary['pythonComponents']} Python packages, "
        f"{summary['javascriptComponents']} JavaScript packages, "
        f"{summary['assets']} assets, {summary['violations']} violations."
    )
    for violation in report["violations"]:
        print(f"- {violation}")
    return 1 if args.check and report["violations"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
