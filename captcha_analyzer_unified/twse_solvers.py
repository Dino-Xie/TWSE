# -*- coding: utf-8 -*-
"""Shared TWSE CAPTCHA solvers.

TWSE BSR captchas are white glyphs on a dark, noisy background.  The generic
ddddocr baseline often improves substantially if we invert the image first,
turning it into the more common dark-text-on-light-background OCR shape.
"""
from __future__ import annotations

import io
import re

from PIL import Image, ImageOps
import ddddocr

TWSE_LEN = 5
TWSE_ALNUM_RE = re.compile(r"[^0-9A-Za-z]")


def normalize_twse_text(text: str) -> str:
    """Normalize OCR text to TWSE's 5-char uppercase alnum convention."""
    return TWSE_ALNUM_RE.sub("", (text or "").strip()).upper()


def invert_image_bytes(image_bytes: bytes) -> bytes:
    """Invert a dark-background CAPTCHA into light-background PNG bytes."""
    img = Image.open(io.BytesIO(image_bytes)).convert("L")
    img = ImageOps.invert(img)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


class DdddOcrSolver:
    """Small solve(bytes)->str wrapper around ddddocr."""

    def __init__(self, *, beta: bool = False, invert: bool = False):
        self.ocr = ddddocr.DdddOcr(beta=beta, show_ad=False)
        self.invert = invert

    def solve(self, image_bytes: bytes) -> str:
        data = invert_image_bytes(image_bytes) if self.invert else image_bytes
        return normalize_twse_text(self.ocr.classification(data))


class TwseInvertedSolver(DdddOcrSolver):
    """TWSE-tuned baseline: invert first, then use ddddocr default model."""

    def __init__(self):
        super().__init__(beta=False, invert=True)


def make_twse_solver(name: str = "invert"):
    """Factory used by demos and online examples."""
    key = (name or "invert").strip().lower()
    if key in {"baseline", "base", "ddddocr"}:
        return DdddOcrSolver(beta=False, invert=False)
    if key == "beta":
        return DdddOcrSolver(beta=True, invert=False)
    if key in {"invert", "inverted", "twse"}:
        return TwseInvertedSolver()
    if key in {"beta_invert", "beta_inverted"}:
        return DdddOcrSolver(beta=True, invert=True)
    raise ValueError(f"unknown solver {name!r}; use baseline, beta, invert, or beta_invert")

