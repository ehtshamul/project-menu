"""Tesseract OCR with per-word confidence, SHA-256 caching and cache versioning."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from fpsc import config


@dataclass
class OCRResult:
    text: str
    confidence: float
    word_count: int
    settings_version: int
    source_hash: str
    preprocess_notes: list[str] | None = None


def file_sha256(path: Path | str, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(chunk_size), b""):
            digest.update(block)
    return digest.hexdigest()


def _cache_dir() -> Path:
    path = config.project_path("data", "ocr_cache")
    path.mkdir(parents=True, exist_ok=True)
    return path


def cache_path(source_hash: str, settings_version: int) -> Path:
    return _cache_dir() / f"{source_hash}_v{settings_version}.json"


def load_cached(source_hash: str, settings_version: int) -> OCRResult | None:
    path = cache_path(source_hash, settings_version)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return OCRResult(**data)
    except (json.JSONDecodeError, TypeError):
        return None


def save_cached(result: OCRResult) -> None:
    path = cache_path(result.source_hash, result.settings_version)
    path.write_text(json.dumps(asdict(result), ensure_ascii=False), encoding="utf-8")


def text_from_data(data: dict) -> str:
    lines: dict[tuple, list[str]] = {}
    for index, word in enumerate(data.get("text", [])):
        if not word or not word.strip():
            continue
        key = (data["block_num"][index], data["par_num"][index], data["line_num"][index])
        lines.setdefault(key, []).append(word.strip())
    return "\n".join(" ".join(words) for _, words in sorted(lines.items()))


def ocr_image(path: Path | str, *, lang: str | None = None, psm: int = 3,
              preprocess_image: bool = True, settings_version: int | None = None,
              source_hash: str | None = None) -> OCRResult:
    import pytesseract
    from pytesseract import Output

    from fpsc.ingest.preprocess import preprocess

    ocr_cfg = config.settings().get("ocr", {})
    if config.tesseract_cmd():
        pytesseract.pytesseract.tesseract_cmd = config.tesseract_cmd()
    language = lang or ocr_cfg.get("language", "eng")
    version = settings_version if settings_version is not None else int(ocr_cfg.get("settings_version", 1))

    if preprocess_image:
        prepared = preprocess(path)
        image, notes = prepared.image, prepared.notes
    else:
        from fpsc.ingest.preprocess import load_gray

        image, notes = load_gray(path), []

    data = pytesseract.image_to_data(
        image, lang=language, config=f"--psm {psm}", output_type=Output.DICT
    )
    text = text_from_data(data)
    confidences = [
        float(conf) for conf in data.get("conf", [])
        if str(conf).strip() not in ("", "-1") and float(conf) >= 0
    ]
    confidence = round(sum(confidences) / len(confidences), 1) if confidences else 0.0
    return OCRResult(
        text=text,
        confidence=confidence,
        word_count=len(confidences),
        settings_version=version,
        source_hash=source_hash or file_sha256(path),
        preprocess_notes=notes,
    )
