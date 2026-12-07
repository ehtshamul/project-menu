"""Image preprocessing for OCR. Works on in-memory copies only; never writes to IMAGES_DIR."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps


@dataclass
class PreprocessResult:
    image: Image.Image
    notes: list[str] = field(default_factory=list)


def load_gray(path: Path | str) -> Image.Image:
    with Image.open(path) as img:
        oriented = ImageOps.exif_transpose(img)
        return oriented.convert("L")


def _deskew(gray: np.ndarray) -> tuple[np.ndarray, float]:
    import cv2

    inverted = cv2.bitwise_not(gray)
    coords = np.column_stack(np.where(inverted > 60))
    if len(coords) < 200:
        return gray, 0.0
    angle = cv2.minAreaRect(coords.astype(np.float32))[-1]
    angle = -(90 + angle) if angle < -45 else -angle
    if abs(angle) < 0.3 or abs(angle) > 15:
        return gray, 0.0
    height, width = gray.shape
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
    rotated = cv2.warpAffine(
        gray, matrix, (width, height), flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return rotated, angle


def _orient(image: Image.Image) -> tuple[Image.Image, int]:
    """Detect page orientation with Tesseract OSD on a thumbnail."""
    import pytesseract
    from pytesseract import Output

    from fpsc import config

    if config.tesseract_cmd():
        pytesseract.pytesseract.tesseract_cmd = config.tesseract_cmd()
    thumb = image.copy()
    thumb.thumbnail((800, 800))
    try:
        osd = pytesseract.image_to_osd(thumb, output_type=Output.DICT, config="--psm 0")
        rotate = int(osd.get("rotate", 0)) % 360
        if rotate in (90, 180, 270):
            return image.rotate(-rotate, expand=True), rotate
    except Exception:  # noqa: BLE001 - OSD often fails on sparse pages
        pass
    return image, 0


def preprocess(
    path: Path | str,
    *,
    target_width: int = 1800,
    max_width: int = 2200,
    min_width: int = 1500,
    denoise: bool = True,
    threshold: bool = False,
    deskew: bool = True,
    detect_orientation: bool = True,
) -> PreprocessResult:
    """Prepare a scan for OCR: orientation, grayscale, resize, deskew, denoise, threshold."""
    import cv2

    image = load_gray(path)
    notes: list[str] = []

    if image.width > max_width:
        factor = target_width / image.width
        image = image.resize(
            (int(image.width * factor), int(image.height * factor)), Image.LANCZOS
        )
        notes.append(f"downscaled x{factor:.2f}")
    elif image.width < min_width:
        factor = min_width / image.width
        image = image.resize(
            (int(image.width * factor), int(image.height * factor)), Image.LANCZOS
        )
        notes.append(f"upscaled x{factor:.2f}")

    # OSD is expensive; only run it when the page is landscape (possible 90° rotation).
    if detect_orientation and image.width > image.height:
        image, rotate = _orient(image)
        if rotate:
            notes.append(f"rotated {rotate}")

    array = np.array(image)
    if deskew:
        array, angle = _deskew(array)
        if angle:
            notes.append(f"deskewed {angle:.1f} deg")
    if denoise:
        if array.size <= 4_000_000:
            array = cv2.fastNlMeansDenoising(array, h=10)
            notes.append("denoised")
        else:
            array = cv2.medianBlur(array, 3)
            notes.append("median denoise")
    if threshold:
        array = cv2.adaptiveThreshold(
            array, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15
        )
        notes.append("adaptive threshold")
    return PreprocessResult(image=Image.fromarray(array), notes=notes)
