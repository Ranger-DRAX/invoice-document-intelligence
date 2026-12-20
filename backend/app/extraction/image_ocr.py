"""Image preprocessing and Tesseract OCR extraction."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytesseract
from PIL import Image, ImageSequence

from app.config import Settings, get_settings
from app.exceptions import CorruptFileError, OcrFailed
from app.schemas.document_text import DocumentText, PageText


def _resolve_tesseract_cmd(settings: Settings) -> str:
    if settings.tesseract_cmd:
        cmd_path = Path(settings.tesseract_cmd)
        if cmd_path.exists():
            return str(cmd_path)
    found = shutil.which("tesseract")
    if found:
        return found
    for candidate in (
        Path.home() / "scoop" / "shims" / "tesseract.exe",
        Path("C:/Program Files/Tesseract-OCR/tesseract.exe"),
    ):
        if candidate.exists():
            return str(candidate)
    raise OcrFailed("Tesseract OCR binary not found on PATH or TESSERACT_CMD.")


def _auto_orient(gray: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    """Best-effort orientation correction using Tesseract OSD when confidence is high."""
    try:
        osd = pytesseract.image_to_osd(gray, output_type=pytesseract.Output.DICT)
        rotate = int(osd.get("rotate", 0) or 0)
        conf = float(osd.get("orientation_conf", 0.0) or 0.0)
        if conf < 1.5 or rotate == 0:
            return gray
        if rotate == 90:
            return cv2.rotate(gray, cv2.ROTATE_90_CLOCKWISE)
        if rotate == 180:
            return cv2.rotate(gray, cv2.ROTATE_180)
        if rotate == 270:
            return cv2.rotate(gray, cv2.ROTATE_90_COUNTERCLOCKWISE)
    except Exception:
        # OSD can fail on sparse/blurry pages; fall back to original orientation.
        return gray
    return gray


def _preprocess_gray(pil_img: Image.Image) -> tuple[np.ndarray[Any, Any], float, float]:
    """Convert PIL image to preprocessed grayscale and return blur/contrast metrics."""
    rgb = np.array(pil_img.convert("RGB"))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)

    blur_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    contrast_std = float(np.std(gray))

    h, w = gray.shape[:2]
    if min(h, w) < 1000:
        scale = 2.0
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)

    gray = _auto_orient(gray)

    # Mild contrast normalization preserves faint scans without destroying sharp text.
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    return enhanced, blur_var, contrast_std


def _reconstruct_lines(data: dict[str, list[Any]]) -> tuple[str, float]:
    lines: dict[tuple[int, int, int], list[str]] = {}
    confs: list[float] = []

    n = len(data.get("text", []))
    for i in range(n):
        word = str(data["text"][i]).strip()
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0

        if not word:
            continue
        if conf >= 0:
            confs.append(conf)
        key = (
            int(data["block_num"][i]),
            int(data["par_num"][i]),
            int(data["line_num"][i]),
        )
        lines.setdefault(key, []).append(word)

    text = "\n".join(" ".join(words) for words in lines.values())
    mean_conf = sum(confs) / len(confs) if confs else 0.0
    return text, round(mean_conf, 2)


def _run_tesseract_data(gray: np.ndarray[Any, Any]) -> tuple[str, float]:
    try:
        data = pytesseract.image_to_data(
            gray,
            output_type=pytesseract.Output.DICT,
            config="--psm 6",
        )
    except pytesseract.TesseractError as exc:
        raise OcrFailed(f"Tesseract OCR execution failed: {exc}") from exc
    return _reconstruct_lines(data)


def ocr_pil_image(
    pil_img: Image.Image, settings: Settings | None = None
) -> tuple[str, float, list[str]]:
    """Run OpenCV preprocessing + Tesseract OCR on a single PIL Image."""
    cfg = settings or get_settings()
    pytesseract.pytesseract.tesseract_cmd = _resolve_tesseract_cmd(cfg)

    processed, blur_var, contrast_std = _preprocess_gray(pil_img)
    text, mean_conf = _run_tesseract_data(processed)

    # Fallback rotation search for sharp images that OSD did not confidently orient.
    if mean_conf < 60.0 and blur_var >= 30.0:
        best_text, best_conf = text, mean_conf
        for rot_code in (
            cv2.ROTATE_90_CLOCKWISE,
            cv2.ROTATE_180,
            cv2.ROTATE_90_COUNTERCLOCKWISE,
        ):
            candidate = cv2.rotate(processed, rot_code)
            cand_text, cand_conf = _run_tesseract_data(candidate)
            if cand_conf > best_conf + 10.0 and len(cand_text.strip()) >= 5:
                best_text, best_conf = cand_text, cand_conf
        text, mean_conf = best_text, best_conf

    warnings: list[str] = []
    if mean_conf < 55.0 or (blur_var < 15.0 and contrast_std < 20.0) or not text.strip():
        warnings.append("low_ocr_quality")

    return text, mean_conf, warnings


def extract_image(path: Path, settings: Settings | None = None) -> DocumentText:
    """Extract text from PNG, JPEG, or multi-frame TIFF via OCR."""
    cfg = settings or get_settings()
    pages: list[PageText] = []
    warnings: list[str] = []

    try:
        with Image.open(path) as img:
            for idx, frame in enumerate(ImageSequence.Iterator(img), start=1):
                try:
                    frame.load()
                except Exception as exc:
                    raise CorruptFileError(
                        f"Corrupted or truncated image frame {idx} in '{path.name}': {exc}"
                    ) from exc

                text, conf, frame_warnings = ocr_pil_image(frame, settings=cfg)
                pages.append(
                    PageText(
                        page_no=idx,
                        text=text,
                        method="ocr",
                        ocr_confidence=conf,
                    )
                )
                for w in frame_warnings:
                    if w not in warnings:
                        warnings.append(w)
    except CorruptFileError:
        raise
    except OcrFailed:
        raise
    except Exception as exc:
        raise CorruptFileError(f"Failed to open image '{path.name}': {exc}") from exc

    if not pages:
        raise CorruptFileError(f"Image '{path.name}' contains no readable frames.")

    return DocumentText(source_type="image", pages=pages, sheets=[], warnings=warnings)
