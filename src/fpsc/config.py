"""Central configuration loading: .env secrets, settings.yaml, and JSON configs."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"

load_dotenv(PROJECT_ROOT / ".env")


@lru_cache(maxsize=1)
def settings() -> dict:
    with open(CONFIG_DIR / "settings.yaml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _load_json(name: str) -> dict:
    with open(CONFIG_DIR / name, encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=1)
def syllabus() -> dict:
    return _load_json("syllabus.json")


@lru_cache(maxsize=1)
def blueprint() -> dict:
    return _load_json("blueprint.json")


def topic_map() -> dict | None:
    path = CONFIG_DIR / "topic_map.json"
    if not path.exists():
        return None
    return _load_json("topic_map.json")


def project_path(*parts: str) -> Path:
    return PROJECT_ROOT.joinpath(*parts)


def data_path(key: str) -> Path:
    """Resolve a data subdirectory from settings (e.g. 'db_path')."""
    raw = settings()["paths"][key]
    path = PROJECT_ROOT / raw
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def images_dir() -> Path:
    raw = os.environ.get("IMAGES_DIR", "").strip()
    if not raw:
        raise RuntimeError("IMAGES_DIR is not set. Add it to .env (see .env.example).")
    path = Path(raw)
    if not path.is_dir():
        raise RuntimeError(f"IMAGES_DIR does not exist or is not a directory: {path}")
    return path


def groq_api_key() -> str:
    return os.environ.get("GROQ_API_KEY", "").strip()


def search_config() -> tuple[str, str]:
    return (
        os.environ.get("SEARCH_PROVIDER", "tavily").strip().lower(),
        os.environ.get("SEARCH_API_KEY", "").strip(),
    )


def tesseract_cmd() -> str:
    return os.environ.get("TESSERACT_CMD", "").strip()
