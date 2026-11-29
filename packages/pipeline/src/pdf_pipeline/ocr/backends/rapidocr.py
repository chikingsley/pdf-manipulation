from __future__ import annotations

import hashlib
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from pathlib import Path
from threading import Lock, local
from time import perf_counter
from typing import TYPE_CHECKING, Any, cast
from typing import Literal as TypingLiteral

from rapidocr import EngineType, LangRec, ModelType, RapidOCR
from rapidocr.inference_engine.base import InferSession
from rapidocr.utils.typings import OCRVersion

from pdf_pipeline.ocr.convert import rapidocr_result_to_page_record
from pdf_pipeline.ocr.schema import OcrEngineRecord, OcrModelRecord, OcrTimingRecord

if TYPE_CHECKING:
    from pdf_pipeline.ocr.schema import PageRecord

ENGLISH_LANGUAGES = {"en", "eng"}
PERSIAN_LANGUAGES = {"fa", "fas", "per"}
LATIN_LANGUAGES = {"fr", "fra"}
RapidOcrEngineName = TypingLiteral["onnxruntime", "openvino", "paddle", "mnn", "torch"]
DEFAULT_ENGINE: RapidOcrEngineName = "onnxruntime"
ENGINE_TYPES: dict[RapidOcrEngineName, EngineType] = {
    "onnxruntime": EngineType.ONNXRUNTIME,
    "openvino": EngineType.OPENVINO,
    "paddle": EngineType.PADDLE,
    "mnn": EngineType.MNN,
    "torch": EngineType.TORCH,
}
RUNTIME_PACKAGES: dict[RapidOcrEngineName, str] = {
    "onnxruntime": "onnxruntime",
    "openvino": "openvino",
    "paddle": "paddlepaddle-gpu",
    "mnn": "MNN",
    "torch": "torch",
}
_ENGINE_LOCAL = local()
_ENGINE_INITIALIZATION_LOCK = Lock()


def available() -> bool:
    try:
        package_version("rapidocr")
    except PackageNotFoundError:
        return False
    return True


def version() -> str:
    try:
        return package_version("rapidocr")
    except PackageNotFoundError:
        return "unavailable"


def clear_engine_cache() -> None:
    _ENGINE_LOCAL.instances = {}


def prepare_models(
    *,
    engines: tuple[RapidOcrEngineName, ...] = ("openvino",),
    languages: tuple[str, ...] = ("eng", "fas"),
) -> list[OcrEngineRecord]:
    records: list[OcrEngineRecord] = []
    recognition_languages = sorted({_recognition_language_for_code(language) for language in languages}, key=str)
    for engine in engines:
        for recognition_language in recognition_languages:
            ocr = _get_rapidocr(engine=engine, recognition_language=recognition_language)
            records.append(_engine_record(ocr, engine))
    return records


def profile_support(
    *,
    engine: RapidOcrEngineName,
    languages: tuple[str, ...],
) -> tuple[bool, str | None]:
    """Check the selected detector/recognizer route against RapidOCR's model manifest."""
    if len(languages) != 1:
        return False, "RapidOCR production profiles accept exactly one language per job"
    try:
        recognition_language = _recognition_language_for_code(languages[0])
    except ValueError as error:
        return False, str(error)
    required_routes = [
        ("PP-OCRv6", "det", "multi_PP-OCRv6_det_small"),
        (
            "PP-OCRv5" if recognition_language == "arabic" else "PP-OCRv6",
            "rec",
            "arabic_PP-OCRv5_rec_mobile" if recognition_language == "arabic" else "multi_PP-OCRv6_rec_small",
        ),
    ]
    model_manifest = cast("Any", InferSession.model_info)
    for ocr_version, task, model_key in required_routes:
        engine_models = model_manifest.get(engine, {})
        version_models = engine_models.get(ocr_version, {})
        model_dict = version_models.get(task)
        if model_dict is not None and model_key in model_dict:
            continue
        language_list = ",".join(languages)
        reason = (
            f"RapidOCR {version()} does not publish the selected {engine} model route "
            f"for languages={language_list}: {model_key}"
        )
        return False, reason
    return True, None


def recognize_page(
    *,
    input_file: Path,
    options: Any,  # noqa: ANN401
    source_pdf: Path,
    page_number: int,
    width: int,
    height: int,
    dpi: float,
) -> PageRecord:
    engine = _engine_name(options)
    recognition_language = _recognition_language(options)
    ocr = _get_rapidocr(engine=engine, recognition_language=recognition_language)
    started = perf_counter()
    result = ocr(input_file, return_word_box=True, use_cls=False)
    total_ms = (perf_counter() - started) * 1000
    elapsed = list(getattr(result, "elapse_list", []) or [])
    detection_ms = _elapsed_ms(elapsed, 0)
    recognition_ms = _elapsed_ms(elapsed, 2)
    record = rapidocr_result_to_page_record(
        result,
        source_image=source_pdf,
        page_number=page_number,
        width=width,
        height=height,
        dpi=dpi,
    )
    return record.model_copy(
        update={
            "engine": _engine_record(ocr, engine),
            "timing": OcrTimingRecord(
                detection_ms=detection_ms,
                load_and_mapping_ms=max(total_ms - detection_ms - recognition_ms, 0),
                recognition_ms=recognition_ms,
                total_ms=total_ms,
            ),
        }
    )


def orientation_engine(options: Any) -> Any:  # noqa: ANN401
    return _get_rapidocr(engine=_engine_name(options), recognition_language=_recognition_language(options))


def _get_rapidocr(*, engine: RapidOcrEngineName, recognition_language: str | None) -> Any:  # noqa: ANN401
    instances: dict[tuple[RapidOcrEngineName, str | None], Any] | None = getattr(_ENGINE_LOCAL, "instances", None)
    if instances is None:
        instances = {}
        _ENGINE_LOCAL.instances = instances
    key = (engine, recognition_language)
    if key not in instances:
        # RapidOCR/OpenVINO inference requests are not thread-safe. OCRmyPDF
        # executes pages concurrently, so each worker thread owns an engine.
        # Serializing construction also prevents first-run model download races.
        with _ENGINE_INITIALIZATION_LOCK:
            instances[key] = _create_rapidocr(engine=engine, recognition_language=recognition_language)
    return instances[key]


def _create_rapidocr(*, engine: RapidOcrEngineName, recognition_language: str | None) -> Any:  # noqa: ANN401
    language = "fas" if recognition_language == "arabic" else ("fra" if recognition_language == "latin" else "eng")
    supported, reason = profile_support(engine=engine, languages=(language,))
    if not supported:
        raise ValueError(reason)
    engine_type = ENGINE_TYPES[engine]
    params: dict[str, Any] = {
        "Det.engine_type": engine_type,
        "Det.model_type": ModelType.SMALL,
        "Det.ocr_version": OCRVersion.PPOCRV6,
        "Global.return_word_box": True,
        "Global.use_cls": False,
        "Global.log_level": "warning",
        "Rec.engine_type": engine_type,
        "Rec.model_type": ModelType.SMALL,
        "Rec.ocr_version": OCRVersion.PPOCRV6,
    }
    if recognition_language == "arabic":
        params.update(
            {
                "Rec.lang_type": LangRec.ARABIC,
                "Rec.model_type": ModelType.MOBILE,
                "Rec.ocr_version": OCRVersion.PPOCRV5,
            }
        )
    elif recognition_language == "latin":
        params["Rec.lang_type"] = "fr"
    if engine == "paddle":
        params["EngineConfig.paddle.use_cuda"] = True
    elif engine == "torch":
        params["EngineConfig.torch.use_cuda"] = True
    return RapidOCR(params=params)


def _engine_name(options: Any) -> RapidOcrEngineName:  # noqa: ANN401
    value = str(getattr(options, "rapidocr_engine", DEFAULT_ENGINE)).lower()
    if value not in ENGINE_TYPES:
        message = f"Unsupported RapidOCR engine: {value}"
        raise ValueError(message)
    return cast("RapidOcrEngineName", value)


def _recognition_language(options: Any) -> str | None:  # noqa: ANN401
    languages = [str(language).lower() for language in list(getattr(options, "languages", []) or [])]
    if languages == []:
        return None
    if len(languages) != 1:
        raise ValueError("RapidOCR production profiles accept exactly one language per job")
    return _recognition_language_for_code(languages[0])


def _recognition_language_for_code(language: str) -> str | None:
    normalized = language.lower()
    if normalized in ENGLISH_LANGUAGES:
        return None
    if normalized in PERSIAN_LANGUAGES:
        return "arabic"
    if normalized in LATIN_LANGUAGES:
        return "latin"
    message = f"RapidOCR language {language!r} does not have a corpus-backed production profile"
    raise ValueError(message)


def _elapsed_ms(values: list[object], index: int) -> float:
    if index >= len(values):
        return 0
    value = values[index]
    if not isinstance(value, int | float):
        return 0
    return max(float(value) * 1000, 0)


def _engine_record(ocr: Any, engine: RapidOcrEngineName) -> OcrEngineRecord:  # noqa: ANN401
    detector = _model_record(ocr.cfg.Det, "text-detection", engine)
    recognizer = _model_record(ocr.cfg.Rec, "text-recognition", engine)
    return OcrEngineRecord(
        runtime=engine,
        runtime_version=package_version(RUNTIME_PACKAGES[engine]),
        version=version(),
        models=[detector, recognizer],
    )


def _model_record(
    config: Any,  # noqa: ANN401
    role: TypingLiteral["text-detection", "text-recognition"],
    engine: RapidOcrEngineName,
) -> OcrModelRecord:
    task = "det" if role == "text-detection" else "rec"
    root = Path(config.model_root_dir)
    version_name = str(config.ocr_version.value)
    model_type = str(config.model_type.value)
    lang_type = config.lang_type
    language = str(lang_type.value if isinstance(lang_type, LangRec) else lang_type)
    if version_name == "PP-OCRv6":
        stem = f"PP-OCRv6_{task}_{model_type}"
    else:
        stem = f"{language}_{version_name}_{task}_{model_type}"
    suffix = {
        "mnn": ".mnn",
        "onnxruntime": ".onnx",
        "openvino": ".onnx",
        "paddle": "",
        "torch": ".pth",
    }[engine]
    model_path = root / f"{stem}{suffix}"
    if not model_path.exists():
        message = f"RapidOCR model provenance artifact is missing: {model_path}"
        raise FileNotFoundError(message)
    return OcrModelRecord(
        name=model_path.name,
        role=role,
        sha256=_artifact_sha256(model_path),
        version=f"{version_name} {model_type}",
    )


def _artifact_sha256(path: Path) -> str:
    if path.is_file():
        return hashlib.sha256(path.read_bytes()).hexdigest()
    digest = hashlib.sha256()
    files = sorted(candidate for candidate in path.rglob("*") if candidate.is_file())
    if files == []:
        message = f"RapidOCR model provenance directory is empty: {path}"
        raise FileNotFoundError(message)
    for candidate in files:
        relative = candidate.relative_to(path).as_posix().encode()
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        value = candidate.read_bytes()
        digest.update(len(value).to_bytes(8, "big"))
        digest.update(value)
    return digest.hexdigest()
