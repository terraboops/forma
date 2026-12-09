"""Scan preprocessing: turn a photographed page into something detectable.

The third rung of the reliability ladder (DESIGN §10.1) failed badly the moment
it met a realistic scan rather than a clean rasterisation: slot detection went
from 34 blanks to 5, and every label came back as garbage ("SPS", "Ow", "OG Ow
AAS"). Three separate degradations were responsible, and each defeats a
different stage:

* **skew** - a 0.8 degree tilt moves a full-width rule ~7pt vertically from end
  to end, so it is never a long dark run within any single pixel row. Line
  detection simply stops working.
* **uneven illumination** - a lamp gradient means no single global threshold is
  right for the whole page; one side goes solid black, the other solid white.
* **speckle and JPEG ringing** - the noise Tesseract turns into stray letters.

So the order here is: flatten illumination, binarise with a threshold chosen
from the image itself, despeckle, then measure and correct skew. Only then is it
worth asking Tesseract or a line detector anything.

Deliberately dependency-light: numpy only, no OpenCV or SciPy.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def flatten_illumination(gray: np.ndarray, window: int = 65) -> np.ndarray:
    """Divide out a slowly-varying background so one threshold fits the page.

    The background is estimated with a coarse box blur over a grid, which is
    cheap and good enough for a lamp gradient. Text and rules are small relative
    to the window, so they survive.
    """
    h, w = gray.shape
    step = max(window // 2, 8)
    ys = list(range(0, h, step)) + [h]
    xs = list(range(0, w, step)) + [w]
    coarse = np.empty((len(ys) - 1, len(xs) - 1), dtype=np.float32)
    for i in range(len(ys) - 1):
        for j in range(len(xs) - 1):
            tile = gray[ys[i]:ys[i + 1], xs[j]:xs[j + 1]]
            # the page background is the bright end of each tile
            coarse[i, j] = np.percentile(tile, 80) if tile.size else 255.0
    # nearest-neighbour upsample back to full size
    yi = np.minimum((np.arange(h) // step), coarse.shape[0] - 1)
    xi = np.minimum((np.arange(w) // step), coarse.shape[1] - 1)
    background = coarse[yi][:, xi]
    background = np.maximum(background, 1.0)
    norm = (gray.astype(np.float32) / background) * 255.0
    return np.clip(norm, 0, 255).astype(np.uint8)


def otsu_threshold(gray: np.ndarray) -> int:
    """Pick the threshold from the image's own histogram."""
    hist = np.bincount(gray.ravel(), minlength=256).astype(np.float64)
    total = hist.sum()
    if total == 0:
        return 128
    omega = np.cumsum(hist) / total
    mu = np.cumsum(hist * np.arange(256)) / total
    mu_t = mu[-1]
    denom = omega * (1.0 - omega)
    with np.errstate(divide="ignore", invalid="ignore"):
        sigma_b = np.where(denom > 0, (mu_t * omega - mu) ** 2 / denom, 0.0)
    peak = sigma_b.max()
    if peak <= 0:
        return 128
    # On a cleanly bimodal page (a synthetic form, or a good scan) EVERY
    # threshold between the two modes scores identically, and argmax returns
    # the first of them - which is the ink level itself, so nothing came out as
    # ink at all. Take the middle of the winning plateau.
    winners = np.flatnonzero(sigma_b >= peak * (1 - 1e-9))
    return int(round(float(np.median(winners))))


def binarise(gray: np.ndarray) -> np.ndarray:
    """True where there is ink."""
    flat = flatten_illumination(gray)
    return flat < otsu_threshold(flat)


def despeckle(ink: np.ndarray) -> np.ndarray:
    """Drop isolated ink pixels - the speckle Tesseract reads as letters.

    A 3x3 neighbour count is enough: real strokes are at least two pixels wide
    at scanning resolution, isolated sensor noise is not.
    """
    p = np.pad(ink, 1, mode="constant", constant_values=False).astype(np.uint8)
    neighbours = (
        p[:-2, :-2] + p[:-2, 1:-1] + p[:-2, 2:]
        + p[1:-1, :-2] + p[1:-1, 2:]
        + p[2:, :-2] + p[2:, 1:-1] + p[2:, 2:]
    )
    return ink & (neighbours >= 2)


def estimate_skew(ink: np.ndarray, limit: float = 3.0, step: float = 0.1) -> float:
    """Classic projection-profile deskew.

    Shear the ink by each candidate angle and score the horizontal projection:
    when the page is straight, every text line and every rule piles into a few
    rows, so the profile's variance peaks. Shearing (rather than true rotation)
    is exact enough at these angles and far cheaper.
    """
    if ink.sum() < 50:
        return 0.0          # nothing to measure; do not invent a rotation
    # work on a downsampled copy - skew is a global property
    sub = ink[::2, ::2]
    sh, sw = sub.shape
    rows = np.arange(sh)
    cols = np.arange(sw)
    # EVERY candidate angle must score against a profile of the SAME length.
    # Sizing the array per-angle let large shears win purely by acquiring more
    # zero padding (zeros inflate variance), so a perfectly straight page
    # measured as 3 degrees skewed - the maximum offered.
    max_shift = int(abs(np.tan(np.deg2rad(limit))) * (sw / 2.0)) + 2
    length = sh + 2 * max_shift + 2
    angles = np.arange(-limit, limit + step / 2, step)
    scores = np.empty(len(angles), dtype=np.float64)
    for i, angle in enumerate(angles):
        shift = np.tan(np.deg2rad(angle)) * (cols - sw / 2.0)
        profile = np.zeros(length, dtype=np.float64)
        for j in range(sw):
            col = sub[:, j]
            if not col.any():
                continue
            # Spread each pixel across the two bins it falls between. Rounding
            # the shift to whole pixels made whole ranges of angles produce
            # byte-identical profiles, so the score plateaued and the estimate
            # stuck to the sampling grid.
            dest = rows[col] + shift[j] + max_shift
            lo = np.floor(dest).astype(np.int64)
            frac = dest - lo
            np.add.at(profile, lo, 1.0 - frac)
            np.add.at(profile, lo + 1, frac)
        scores[i] = np.var(profile)
    # Shifts are rounded to whole pixels, so neighbouring angles routinely tie.
    # Among tied winners prefer the one closest to zero: rotating a page that
    # was already straight is a cost with no benefit.
    best = scores.max()
    tied = np.flatnonzero(scores >= best * (1 - 1e-6))
    i = int(tied[np.argmin(np.abs(angles[tied]))])
    if len(tied) > 1 or i in (0, len(angles) - 1):
        return float(angles[i])
    # Sub-step refinement: the true peak rarely lands exactly on a sampled
    # angle, and rounding to the grid left a consistent 0.1-0.2 degree
    # shortfall. Fit a parabola through the winner and its two neighbours.
    a, b, c = scores[i - 1], scores[i], scores[i + 1]
    denom = a - 2.0 * b + c
    if abs(denom) < 1e-12:
        return float(angles[i])
    delta = 0.5 * (a - c) / denom
    delta = float(np.clip(delta, -1.0, 1.0))
    return float(angles[i] + delta * step)


def rotate(img: np.ndarray, degrees: float, fill=False) -> np.ndarray:
    """Rotate about the centre with nearest-neighbour sampling."""
    if abs(degrees) < 1e-6:
        return img
    h, w = img.shape
    theta = np.deg2rad(degrees)
    cos, sin = np.cos(theta), np.sin(theta)
    cy, cx = h / 2.0, w / 2.0
    yy, xx = np.mgrid[0:h, 0:w]
    ys, xs = yy - cy, xx - cx
    src_y = (cos * ys + sin * xs + cy).round().astype(np.int32)
    src_x = (-sin * ys + cos * xs + cx).round().astype(np.int32)
    ok = (src_y >= 0) & (src_y < h) & (src_x >= 0) & (src_x < w)
    out = np.full_like(img, fill)
    out[ok] = img[src_y[ok], src_x[ok]]
    return out


@dataclass
class ScanImage:
    """A cleaned, deskewed view of one scanned page, plus the maps back."""

    ink: np.ndarray          # deskewed boolean ink mask
    gray: np.ndarray         # deskewed cleaned greyscale (what OCR should read)
    faint: np.ndarray        # thin horizontal rules a global threshold drops
    skew: float              # degrees that were removed
    scale: float             # PDF points per pixel
    # thin VERTICAL lines a global threshold drops - cell dividers
    faint_v: np.ndarray | None = None
    # horizontal rules too faint to see pixel by pixel, found along their length
    faint_long: np.ndarray | None = None

    @property
    def shape(self) -> tuple[int, int]:
        return self.ink.shape

    def from_page(self, x_pt: float, y_pt: float) -> tuple[float, float]:
        """Original page points -> straightened page points.

        The inverse of `to_page`. Needed because a form's IDENTITY has to live in
        straightened space: two scans of one sheet at +0.8 and -0.6 degrees put
        the same blank in visibly different page coordinates, so geometry
        recorded in page space is not invariant and the form fails to
        re-identify.
        """
        h, w = self.ink.shape
        cy, cx = h / 2.0, w / 2.0
        px, py = x_pt / self.scale, y_pt / self.scale
        theta = np.deg2rad(self.skew)
        cos, sin = np.cos(theta), np.sin(theta)
        dy, dx = py - cy, px - cx
        sy = cos * dy + sin * dx + cy
        sx = -sin * dy + cos * dx + cx
        return sx * self.scale, sy * self.scale

    def to_page(self, x: float, y: float) -> tuple[float, float]:
        """Deskewed pixel coordinates -> original page points.

        Detection happens on the straightened image, but the answer has to be
        drawn onto the untouched scan, so every coordinate has to be rotated
        back by the same angle it was corrected by.
        """
        h, w = self.ink.shape
        cy, cx = h / 2.0, w / 2.0
        theta = np.deg2rad(-self.skew)
        cos, sin = np.cos(theta), np.sin(theta)
        dy, dx = y - cy, x - cx
        oy = cos * dy + sin * dx + cy
        ox = -sin * dy + cos * dx + cx
        return ox * self.scale, oy * self.scale


def hairlines(gray: np.ndarray, margin: int = 25, reach: int = 5) -> np.ndarray:
    """Thin horizontal rules that a global threshold throws away.

    Found on the BC co-operative director-change form, whose table rows are
    drawn as 0.25-point strokes. At 300 dpi that is one pixel, and after a
    realistic scan it arrives around grey 120 on a grey 165 background -
    plainly visible, and plainly above an Otsu threshold chosen for the bold
    black text at grey 32. Twelve real blanks on one form were invisible for
    that reason alone.

    The discriminator is local and directional: a rule is darker than the
    paper a few pixels ABOVE and BELOW it. That is true of a hairline at any
    absolute grey level, and it costs nothing on a page that has none.
    """
    g = gray.astype(np.int16)
    above = np.roll(g, reach, axis=0)
    below = np.roll(g, -reach, axis=0)
    # the lighter of the two neighbours: a rule sitting just under a line of
    # text still has clear paper below it
    paper = np.maximum(above, below)
    faint = (paper - g) > margin
    faint[:reach] = False
    faint[-reach:] = False
    # A RULE is thin. Without this, the darker edge of every line of body
    # text qualifies, and the mask stops being about rules at all: it added
    # 73 phantom blanks and bridged real ones into each other.
    thick = faint.copy()
    for shift in range(1, 4):
        thick &= np.roll(faint, shift, axis=0) | np.roll(faint, -shift, axis=0)
    deep = thick
    for shift in range(4, 7):
        deep = deep & (np.roll(faint, shift, axis=0) | np.roll(faint, -shift, axis=0))
    return faint & ~deep


def vhairlines(gray: np.ndarray, margin: int = 25, reach: int = 5) -> np.ndarray:
    """Thin VERTICAL lines that a global threshold throws away.

    `hairlines` looked only one way. It finds a pixel darker than the paper
    above and below it - a faint horizontal rule - and nothing looked for one
    darker than the paper to its LEFT and RIGHT. So the faint dividers that cut
    a row into cells were invisible to the scan reader: the BC Registries
    forms divide Mailing address | Province | Country | Postal code with grey
    hairlines that a 200 dpi scan leaves at column contrast 55-64 over paper
    at 0.3, plainly visible and plainly above Otsu - and the row arrived as
    ONE 554-point blank. The measured definition of a faint line is the same
    in either direction, so it is the same function on the transposed image.
    """
    return hairlines(gray.T, margin=margin, reach=reach).T


def hairlines_along(gray: np.ndarray, scale: float, span_pt: float = 20.0,
                    margin: int = 4) -> np.ndarray:
    """Horizontal rules below the per-pixel noise, found along their length.

    BC's employment-standards variance form bounds its address table with
    pale grey rules that a 150 dpi scan leaves 9-10 grey levels below paper
    at 243, under sensor noise with a spread of 14. Pixel by pixel they are
    invisible - `hairlines` finds nothing even with its margin cut to 8 - and
    thirteen fields that the clean read of the same printed page finds all
    vanished. A rule is coherent along its length and noise is not, so the
    image is averaged over `span_pt` horizontally first, which shrinks the
    noise by the square root of the pixels averaged, and the same measured
    hairline test is then applied. Measured on that form: every floor of the
    table found at both 150 and 200 dpi, flat across 20-30 pt windows; margin
    4, because at 6 the thickness test stops seeing in-cell captions as thick.
    """
    w = max(int(span_pt / max(scale, 1e-6)), 3)
    g = gray.astype(np.float32)
    c = np.cumsum(np.pad(g, ((0, 0), (w // 2 + 1, w // 2)), mode="edge"), axis=1)
    smooth = (c[:, w:] - c[:, :-w])[:, :g.shape[1]] / w
    # Paper on BOTH sides. `hairlines` compares against the lighter of the two
    # neighbours, so that a rule sitting right under a caption still counts;
    # but once a page is averaged along the row, every line of text becomes a
    # continuous dark band whose EDGE has paper on one side, and the first
    # version of this detector found 293 phantom rules on the 300 dpi scan
    # reference and took its precision from 0.715 to 0.541. A faint rule has
    # paper above and below it; a text band's edge does not.
    sm = smooth.astype(np.int16)
    reach = 5
    paper = np.minimum(np.roll(sm, reach, axis=0), np.roll(sm, -reach, axis=0))
    faint = (paper - sm) > margin
    faint[:reach] = False
    faint[-reach:] = False
    thick = faint.copy()
    for shift in range(1, 4):
        thick &= np.roll(faint, shift, axis=0) | np.roll(faint, -shift, axis=0)
    deep = thick
    for shift in range(4, 7):
        deep = deep & (np.roll(faint, shift, axis=0) | np.roll(faint, -shift, axis=0))
    return faint & ~deep


def prepare(gray: np.ndarray, scale: float) -> ScanImage:
    ink = despeckle(binarise(gray))
    skew = estimate_skew(ink)
    return ScanImage(
        ink=rotate(ink, -skew, fill=False),
        gray=rotate(np.where(ink, 0, 255).astype(np.uint8), -skew, fill=255),
        faint=rotate(despeckle(hairlines(gray)), -skew, fill=False),
        skew=skew,
        scale=scale,
        faint_v=rotate(despeckle(vhairlines(gray)), -skew, fill=False),
        faint_long=rotate(despeckle(hairlines_along(gray, scale)), -skew,
                          fill=False),
    )


# ---------------------------------------------------------------------------
# Drawn squares: the checkbox as it exists on paper
# ---------------------------------------------------------------------------

def _runs(row: np.ndarray, min_len: int, max_len: int) -> list[tuple[int, int]]:
    """Contiguous True runs in a 1-D mask, within a length band."""
    idx = np.flatnonzero(np.diff(np.concatenate(([False], row, [False]))))
    out = []
    for start, end in zip(idx[0::2], idx[1::2]):
        if min_len <= end - start <= max_len:
            out.append((int(start), int(end)))
    return out


def find_boxes(
    ink: np.ndarray,
    *,
    scale: float = 1.0,
    # 5pt, not 7: the City of Castlegar's grants-in-aid form draws its tick
    # boxes 6.2 points wide, and a floor above that made four of the real
    # boxes on a real form invisible to the scan rung.
    min_side_pt: float = 6.0,
    max_side_pt: float = 18.0,
    squareness: float = 0.3,
    coverage: float = 0.75,
) -> list[tuple[int, int, int, int]]:
    """Find empty drawn squares - tick boxes - in a binary ink mask.

    In a vector PDF a checkbox is a Wingdings glyph sitting in the text layer,
    so it can simply be read. A scan has no text layer and no glyph: the box is
    four short strokes of ink, and nothing in the OCR output mentions it. OCR
    does not help either - Tesseract reads an empty square as "O", "0", "[]" or
    nothing at all, depending on the scan.

    So look for the shape instead. A candidate is a short horizontal run of ink
    (the top edge) with a second run of similar width and position below it (the
    bottom edge), at a distance that makes the pair roughly square, and with ink
    present down both sides. Returns (x0, y0, x1, y1) in pixel coordinates.
    """
    if ink.size == 0:
        return []
    # Size is stated in POINTS, not pixels: the same form scanned at 150 and
    # 300 dpi has the same tick box, and a pixel constant tuned at one
    # resolution silently stops working at the other. (It also does the
    # discriminating work - a lower-case letter is about 5pt tall, so the
    # floor is what keeps "o" and "D" out.)
    min_side = max(int(min_side_pt / max(scale, 1e-6)), 4)
    max_side = max(int(max_side_pt / max(scale, 1e-6)), min_side + 1)
    h, w = ink.shape
    tops: dict[int, list[tuple[int, int]]] = {}
    for y in range(h):
        runs = _runs(ink[y], min_side, max_side)
        if runs:
            tops[y] = runs

    found: list[tuple[int, int, int, int]] = []
    centres: list[tuple[float, float]] = []
    for y, runs in tops.items():
        for x0, x1 in runs:
            width = x1 - x0
            lo = max(int(width * (1 - squareness)), min_side)
            hi = int(width * (1 + squareness)) + 1
            for dy in range(lo, hi + 1):
                y1 = y + dy
                if y1 >= h or y1 not in tops:
                    continue
                match = next(
                    ((a, b) for a, b in tops[y1]
                     if abs(a - x0) <= 2 and abs(b - x1) <= 2), None)
                if match is None:
                    continue
                # both sides have to be drawn too, or this is two unrelated
                # rules (a table row above a table row).
                left = ink[y:y1 + 1, max(x0 - 1, 0):x0 + 2].any(axis=1)
                right = ink[y:y1 + 1, max(x1 - 2, 0):min(x1 + 1, w)].any(axis=1)
                if left.mean() < coverage or right.mean() < coverage:
                    continue
                # A border two or three pixels thick produces a detection per
                # row of it; they are one box. Merge by centre distance rather
                # than by a grid key, which splits whenever a box straddles a
                # cell boundary.
                if not _isolated(ink, x0, y, x1, y1):
                    continue
                cx, cy = (x0 + x1) / 2.0, (y + y1) / 2.0
                side = max(x1 - x0, y1 - y)
                if any(abs(cx - ox) < side * 0.5 and abs(cy - oy) < side * 0.5
                       for ox, oy in centres):
                    break
                centres.append((cx, cy))
                found.append((x0, y, x1, y1))
                break
    return found


def _isolated(ink: np.ndarray, x0: int, y0: int, x1: int, y1: int,
              *, margin: int = 4, tolerance: float = 0.35) -> bool:
    """Is this square standing on its own, or is it a cell in a table?

    A tick box has white paper all around its outline. A table cell's edges
    are pieces of rules that continue past the corner - and on a scan those
    rules arrive in short fragments, so the run-length filter alone does not
    tell the two apart. This is what stopped the CRA T1235 directors table
    reporting eighteen of its cells as tick boxes.
    """
    h, w = ink.shape
    # A box can touch the page edge, and its far edge then arrives as an
    # EXCLUSIVE bound equal to the image size: reading column x1 raised
    # IndexError and took down the whole scan read of the BC amalgamation form
    # at 265 dpi. The edges are clamped into the image.
    x0, x1 = min(max(x0, 0), w - 1), min(max(x1, 0), w - 1)
    y0, y1 = min(max(y0, 0), h - 1), min(max(y1, 0), h - 1)
    checks = [
        ink[y0, max(x0 - margin, 0):x0],            # left of the top edge
        ink[y0, x1 + 1:min(x1 + 1 + margin, w)],    # right of it
        ink[y1, max(x0 - margin, 0):x0],
        ink[y1, x1 + 1:min(x1 + 1 + margin, w)],
        ink[max(y0 - margin, 0):y0, x0],            # above the left edge
        ink[y1 + 1:min(y1 + 1 + margin, h), x0],    # below it
        ink[max(y0 - margin, 0):y0, x1],
        ink[y1 + 1:min(y1 + 1 + margin, h), x1],
    ]
    filled = sum(1 for c in checks if c.size and c.mean() > 0.5)
    return filled <= len(checks) * tolerance


def box_is_empty(ink: np.ndarray, box: tuple[int, int, int, int],
                 *, threshold: float = 0.10) -> bool:
    """Is there ink INSIDE the square, beyond its own border?

    The inset has to scale with the box: a scan renders a hairline border two
    to four pixels thick, and a fixed 2px inset leaves that border inside the
    "interior", so every empty box reads as ticked.
    """
    x0, y0, x1, y1 = box
    inset = max(2, round(max(x1 - x0, y1 - y0) * 0.18))
    inner = ink[y0 + inset:y1 - inset, x0 + inset:x1 - inset]
    if inner.size == 0:
        return True
    return float(inner.mean()) < threshold
