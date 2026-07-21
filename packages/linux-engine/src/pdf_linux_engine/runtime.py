from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
from importlib import import_module
from importlib.metadata import PackageNotFoundError, distribution
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Any

ACTIVE_OCR_MODELS = {
    "PP-OCRv6_det_small.onnx": ("text-detection", "PP-OCRv6 small"),
    "PP-OCRv6_rec_small.onnx": ("text-recognition", "PP-OCRv6 small"),
    "arabic_PP-OCRv5_rec_mobile.onnx": ("text-recognition", "PP-OCRv5 Arabic mobile"),
}


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def detect_acceleration() -> list[dict[str, Any]]:
    acceleration: list[dict[str, Any]] = [
        {
            "available": True,
            "device": _cpu_name(),
            "kind": "cpu",
            "version": platform.release(),
        }
    ]
    providers = _onnx_providers()
    openvino_version = _package_version("openvino")
    if openvino_version != "unavailable":
        acceleration.append(
            {
                "available": True,
                "device": "OpenVINO CPU inference",
                "kind": "openvino",
                "version": openvino_version,
            }
        )
    gpu = _nvidia_gpu()
    if gpu is not None:
        acceleration.append(
            {
                "available": "CUDAExecutionProvider" in providers,
                "device": gpu["name"],
                "kind": "cuda",
                "version": f"driver {gpu['driver']}",
            }
        )
        if "TensorrtExecutionProvider" in providers:
            acceleration.append(
                {
                    "available": True,
                    "device": gpu["name"],
                    "kind": "tensorrt",
                    "version": _package_version("onnxruntime"),
                }
            )
    return acceleration


def build_runtime_cache_manifest(directory: Path | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    artifacts = _runtime_artifacts()
    canonical = json.dumps(artifacts, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    manifest = {"artifacts": artifacts, "manifestSha256": _sha256(canonical)}
    if directory is not None:
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / "runtime-manifest.json"
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        temporary.replace(target)
    models = [
        {
            "name": artifact["name"],
            "role": ACTIVE_OCR_MODELS[artifact["name"]][0],
            "runtime": "openvino",
            "sha256": artifact["sha256"],
            "version": ACTIVE_OCR_MODELS[artifact["name"]][1],
        }
        for artifact in artifacts
        if artifact["name"] in ACTIVE_OCR_MODELS
    ]
    return manifest, models


def _runtime_artifacts() -> list[dict[str, Any]]:
    artifacts: list[dict[str, Any]] = []
    for package, role, suffixes in (("pypdfium2", "engine", (".so", ".dll", ".dylib")),):
        try:
            package_distribution = distribution(package)
        except PackageNotFoundError:
            continue
        for relative in package_distribution.files or []:
            relative_name = str(relative)
            if not relative_name.endswith(suffixes):
                continue
            path = Path(str(package_distribution.locate_file(relative)))
            if not path.is_file():
                continue
            value = path.read_bytes()
            artifacts.append(
                {
                    "name": Path(relative_name).name,
                    "role": role,
                    "sha256": _sha256(value),
                    "sizeBytes": len(value),
                    "version": package_distribution.version,
                }
            )
    try:
        rapidocr = import_module("rapidocr")
        model_directory = Path(rapidocr.__file__).resolve().parent / "models"
        rapidocr_version = _package_version("rapidocr")
        for path in sorted(model_directory.glob("*.onnx")):
            value = path.read_bytes()
            artifacts.append(
                {
                    "name": path.name,
                    "role": "model",
                    "sha256": _sha256(value),
                    "sizeBytes": len(value),
                    "version": rapidocr_version,
                }
            )
    except (AttributeError, ImportError):
        pass
    return sorted(artifacts, key=lambda item: (item["role"], item["name"]))


def _cpu_name() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.partition(":")[2].strip()
    except OSError:
        pass
    return platform.processor() or f"{platform.machine()} CPU ({os.cpu_count() or 1} logical cores)"


def _onnx_providers() -> set[str]:
    try:
        onnxruntime = import_module("onnxruntime")
    except ImportError:
        return set()
    return set(onnxruntime.get_available_providers())


def _nvidia_gpu() -> dict[str, str] | None:
    executable = shutil.which("nvidia-smi")
    if executable is None:
        return None
    try:
        result = subprocess.run(  # noqa: S603 - executable is resolved locally and every argument is fixed.
            [
                executable,
                "--query-gpu=name,driver_version,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            check=False,
            text=True,
            timeout=5,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0 or not result.stdout.strip():
        return None
    name, driver, memory = (part.strip() for part in result.stdout.splitlines()[0].split(",", maxsplit=2))
    return {"driver": driver, "memoryMiB": memory, "name": name}


def _package_version(name: str) -> str:
    try:
        return package_version(name)
    except PackageNotFoundError:
        return "unavailable"


def _model_role(name: str) -> str:
    lowered = name.lower()
    if "_det_" in lowered:
        return "text-detection"
    if "_rec_" in lowered:
        return "text-recognition"
    if "_cls_" in lowered:
        return "text-orientation"
    return "ocr"
