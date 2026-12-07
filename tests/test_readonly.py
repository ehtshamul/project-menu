"""The study material folder must never be modified by the app."""

import hashlib
from pathlib import Path

import pytest

from fpsc import config
from fpsc.ingest import preprocess


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.skipif(not Path("D:/FPSC/Images-by-Topic").exists(), reason="study material not available")
def test_preprocess_never_modifies_source_image():
    root = Path(config.images_dir())
    files = sorted(root.rglob("*.jpg"), key=lambda p: p.stat().st_size)[:1]
    assert files
    target = files[0]
    before_hash, before_mtime = _sha(target), target.stat().st_mtime
    result = preprocess.preprocess(target)
    assert result.image is not None
    assert _sha(target) == before_hash
    assert target.stat().st_mtime == before_mtime
