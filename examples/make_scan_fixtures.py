"""Turn a clean PDF into a realistic SCAN.

A clean rasterisation is not a scan and testing against one flatters OCR badly.
A real office scan carries, in roughly this order of nuisance:

  * skew        - the page never sits square on the glass (0.3-1.5 degrees)
  * uneven lux  - a brightness gradient from the lamp
  * sensor noise- gaussian speckle
  * blur        - imperfect focus
  * JPEG        - the scanner compresses, leaving ringing around every rule

Each of these attacks a different part of the pipeline: skew breaks horizontal
line detection, the gradient breaks a global threshold, and JPEG ringing is
exactly what Tesseract hallucinates characters out of.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pymupdf


def _to_gray(page, dpi: int) -> np.ndarray:
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width).copy()


def _rotate(img: np.ndarray, degrees: float) -> np.ndarray:
    """Nearest-neighbour rotation about the centre - no SciPy needed."""
    h, w = img.shape
    theta = np.deg2rad(degrees)
    cos, sin = np.cos(theta), np.sin(theta)
    cy, cx = h / 2.0, w / 2.0
    yy, xx = np.mgrid[0:h, 0:w]
    ys, xs = yy - cy, xx - cx
    src_y = (cos * ys + sin * xs + cy).round().astype(np.int32)
    src_x = (-sin * ys + cos * xs + cx).round().astype(np.int32)
    ok = (src_y >= 0) & (src_y < h) & (src_x >= 0) & (src_x < w)
    out = np.full_like(img, 255)
    out[ok] = img[src_y[ok], src_x[ok]]
    return out


def _blur3(img: np.ndarray) -> np.ndarray:
    f = img.astype(np.float32)
    acc = np.zeros_like(f)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            acc += np.roll(np.roll(f, dy, axis=0), dx, axis=1)
    return (acc / 9.0).astype(np.uint8)


def degrade(
    src_pdf: str | Path,
    out_pdf: str | Path,
    *,
    dpi: int = 200,
    skew_deg: float = 0.8,
    noise_sigma: float = 9.0,
    jpeg_quality: int = 55,
    seed: int = 7,
) -> Path:
    rng = np.random.default_rng(seed)
    src = pymupdf.open(str(src_pdf))
    out = pymupdf.open()
    for page in src:
        img = _to_gray(page, dpi).astype(np.float32)
        h, w = img.shape

        # lamp gradient: brighter on one side, never pure white anywhere
        gx = np.linspace(-14.0, 10.0, w)[None, :]
        gy = np.linspace(-8.0, 6.0, h)[:, None]
        img = np.clip(img + gx + gy + 6.0, 0, 255)

        img = _rotate(img.astype(np.uint8), skew_deg).astype(np.float32)
        img = np.clip(img + rng.normal(0.0, noise_sigma, img.shape), 0, 255)
        img = _blur3(img.astype(np.uint8))

        pix = pymupdf.Pixmap(pymupdf.csGRAY, w, h, img.tobytes(), False)
        jpeg = pix.tobytes("jpg", jpg_quality=jpeg_quality)
        new = out.new_page(width=page.rect.width, height=page.rect.height)
        new.insert_image(page.rect, stream=jpeg)
    out.save(str(out_pdf))
    out.close()
    src.close()
    return Path(out_pdf)


if __name__ == "__main__":
    import sys
    degrade(sys.argv[1], sys.argv[2])
    print(f"wrote {sys.argv[2]}")
