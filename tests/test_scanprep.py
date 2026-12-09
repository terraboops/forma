"""Scan preprocessing, tested on synthetic degradations with known answers.

Each test injects one specific degradation and checks that the stage meant to
undo it does. That matters because these failures are silent: a wrong threshold
or an uncorrected tilt does not raise, it just quietly finds nothing.
"""
import numpy as np
import pytest

from forma import scanprep


def ruled_page(h=400, w=600, skew=0.0, gradient=False, noise=0.0, seed=1):
    """A white page with three dark horizontal rules."""
    img = np.full((h, w), 245, dtype=np.uint8)
    for y in (100, 200, 300):
        img[y:y + 2, 60:540] = 20
    if gradient:
        gx = np.linspace(-160, 20, w)[None, :]
        img = np.clip(img.astype(np.float32) + gx, 0, 255).astype(np.uint8)
    if skew:
        img = scanprep.rotate(img, skew, fill=255)
    if noise:
        rng = np.random.default_rng(seed)
        img = np.clip(img.astype(np.float32) + rng.normal(0, noise, img.shape),
                      0, 255).astype(np.uint8)
    return img


def test_otsu_picks_a_threshold_from_the_image_not_a_constant():
    """A hardcoded 128 was wrong for a real scan by nearly 50 levels."""
    img = ruled_page(gradient=True)
    assert scanprep.otsu_threshold(img) != 128
    flat = scanprep.flatten_illumination(img)
    ink = flat < scanprep.otsu_threshold(flat)
    assert ink.any()


def test_illumination_flattening_survives_a_lamp_gradient():
    """Without it, one side of the page thresholds to solid black."""
    img = ruled_page(gradient=True)
    naive = img < 128
    flat = scanprep.binarise(img)
    # the naive threshold drowns the page; the flattened one finds the rules
    assert naive.sum() > flat.sum() * 3
    rows_with_ink = np.flatnonzero(flat.sum(axis=1) > 300)
    assert len(rows_with_ink) >= 3


def test_despeckle_removes_isolated_noise_but_keeps_strokes():
    clean = ruled_page()
    ink = scanprep.binarise(clean)
    speckled = ink.copy()
    rng = np.random.default_rng(3)
    ys = rng.integers(0, ink.shape[0], 400)
    xs = rng.integers(0, ink.shape[1], 400)
    speckled[ys, xs] = True
    despeckled = scanprep.despeckle(speckled)
    assert despeckled.sum() < speckled.sum()
    # the rules themselves survive
    assert despeckled.sum() >= ink.sum() * 0.9


@pytest.mark.parametrize("angle", [-1.5, -1.2, -0.8, -0.5, 0.5, 0.8, 1.2, 1.5])
def test_skew_is_measured_to_within_a_twentieth_of_a_degree(angle):
    """A 0.8 degree tilt moves a full-width rule ~7pt end to end, which is what
    stopped line detection working on a real scan.

    The tolerance here is deliberately tight: whole-pixel accumulation left the
    estimate stuck on the 0.1 degree sampling grid (0.2 degrees of error), and
    only sub-pixel weighting brought it inside 0.05.
    """
    img = ruled_page(skew=angle, noise=4.0)
    ink = scanprep.despeckle(scanprep.binarise(img))
    assert abs(scanprep.estimate_skew(ink) - angle) <= 0.05


def test_a_straight_page_is_left_alone():
    ink = scanprep.despeckle(scanprep.binarise(ruled_page()))
    assert abs(scanprep.estimate_skew(ink)) <= 0.15


def test_prepare_straightens_the_rules():
    """After preparation the three rules should each sit in a couple of rows."""
    scan = scanprep.prepare(ruled_page(skew=1.0, gradient=True, noise=5.0), 0.36)
    rows = np.flatnonzero(scan.ink.sum(axis=1) > 300)
    assert len(rows) >= 3
    groups = np.split(rows, np.flatnonzero(np.diff(rows) > 5) + 1)
    assert len(groups) == 3
    for g in groups:
        assert len(g) <= 6          # a straightened rule is a thin band


def test_coordinates_map_back_onto_the_original_page():
    """Detection happens on the straightened image; the answer is drawn on the
    untouched scan, so the mapping back has to be the exact inverse."""
    scan = scanprep.prepare(ruled_page(skew=1.0), 0.5)
    h, w = scan.shape
    # the centre is the rotation pivot and must be unmoved
    cx, cy = scan.to_page(w / 2, h / 2)
    assert abs(cx - (w / 2) * 0.5) < 0.01
    assert abs(cy - (h / 2) * 0.5) < 0.01
    # an off-centre point moves, and by more the further out it is
    near = scan.to_page(w / 2 + 50, h / 2)
    far = scan.to_page(w / 2 + 400, h / 2)
    assert abs(far[1] - (h / 2) * 0.5) > abs(near[1] - (h / 2) * 0.5)


# ---------------------------------------------------------------------------
# Drawn squares - the checkbox as it exists on paper
# ---------------------------------------------------------------------------

def _square(ink, x, y, side, thickness=1, filled=False):
    ink[y:y + thickness, x:x + side] = True
    ink[y + side - thickness:y + side, x:x + side] = True
    ink[y:y + side, x:x + thickness] = True
    ink[y:y + side, x + side - thickness:x + side] = True
    if filled:
        ink[y + side // 3:y + 2 * side // 3, x + side // 3:x + 2 * side // 3] = True
    return ink


def test_a_drawn_square_is_found_where_no_glyph_exists():
    """In a vector PDF a tick box is a Wingdings glyph that can be read out of
    the text layer. A scan has no text layer and no glyph - and OCR reads an
    empty square as "O", "0", "[]" or nothing - so the box has to be found by
    its shape."""
    ink = np.zeros((300, 400), bool)
    _square(ink, 40, 50, 30)
    boxes = scanprep.find_boxes(ink, scale=72.0 / 200)
    assert len(boxes) == 1
    x0, y0, x1, y1 = boxes[0]
    assert abs(x0 - 40) <= 2 and abs(y0 - 50) <= 2
    assert abs((x1 - x0) - 30) <= 3


def test_a_thick_border_is_one_box_not_four():
    """A scan renders a hairline border two to four pixels thick, and every
    row of it is a candidate top edge."""
    ink = np.zeros((300, 400), bool)
    _square(ink, 40, 50, 32, thickness=4)
    assert len(scanprep.find_boxes(ink, scale=72.0 / 200)) == 1


def test_letters_are_not_mistaken_for_tick_boxes():
    """The size floor is stated in POINTS, and it is what keeps "o" and "D"
    out: body text is about 5pt tall, a tick box 8pt and up."""
    ink = np.zeros((300, 400), bool)
    _square(ink, 40, 50, 13)          # ~4.7pt at 200 dpi: a letter
    assert scanprep.find_boxes(ink, scale=72.0 / 200) == []


def test_size_is_read_in_points_so_resolution_does_not_matter():
    """The same form at 150 and 300 dpi has the same tick box. A pixel
    constant tuned at one resolution silently stops working at the other."""
    for dpi in (150, 200, 300):
        side = int(10 * dpi / 72)      # a 10pt box
        ink = np.zeros((side * 6, side * 8), bool)
        _square(ink, side, side, side, thickness=max(1, dpi // 150))
        assert len(scanprep.find_boxes(ink, scale=72.0 / dpi)) == 1, dpi


def test_a_box_with_a_tick_in_it_is_not_an_empty_blank():
    ink = np.zeros((300, 400), bool)
    _square(ink, 40, 50, 30)
    _square(ink, 140, 50, 30, filled=True)
    boxes = sorted(scanprep.find_boxes(ink, scale=72.0 / 200))
    assert [scanprep.box_is_empty(ink, b) for b in boxes] == [True, False]


def test_the_interior_inset_scales_with_the_box():
    """A fixed 2px inset leaves a 4px border inside the "interior", so every
    empty box on a real scan read as already ticked."""
    ink = np.zeros((300, 400), bool)
    _square(ink, 40, 50, 36, thickness=4)
    box = scanprep.find_boxes(ink, scale=72.0 / 200)[0]
    assert scanprep.box_is_empty(ink, box)


def test_a_six_point_tick_box_is_still_a_tick_box():
    """The City of Castlegar's grants-in-aid form draws its tick boxes 6.2
    points wide. The floor was 7, so on a 300 dpi scan of that real form four
    of the author's own boxes were invisible - and a box nobody finds is a
    question nobody is asked."""
    import numpy as np

    from forma.scanprep import find_boxes

    scale = 72.0 / 300.0                      # points per pixel at 300 dpi
    side = int(round(6.2 / scale))            # ~26 px
    ink = np.zeros((200, 200), dtype=bool)
    x0, y0 = 40, 60
    ink[y0, x0:x0 + side] = True              # top
    ink[y0 + side, x0:x0 + side] = True       # bottom
    ink[y0:y0 + side, x0] = True              # left
    ink[y0:y0 + side, x0 + side] = True       # right

    boxes = find_boxes(ink, scale=scale)
    assert boxes, "a 6.2pt box on a real municipal form must be found"
    bx0, by0, bx1, by1 = boxes[0]
    assert abs(bx0 - x0) <= 2 and abs(by0 - y0) <= 2


def test_a_quarter_point_rule_survives_a_scan():
    """The BC co-operative director-change form draws its table rows as
    0.25-point strokes. At 300 dpi that is one pixel, and after a realistic
    scan it arrives near grey 120 on grey 165 paper - plainly visible, and
    plainly above an Otsu threshold chosen for the bold black text at grey
    32. Twelve of that form's eighteen blanks were invisible for that reason
    alone; it now scores 18 of 18."""
    import numpy as np

    from forma.scanprep import binarise, hairlines

    page = np.full((300, 800), 165, dtype=np.uint8)   # scanned paper
    page[40:58, 30:400] = 32                          # a line of bold text
    page[150, 30:700] = 122                           # the 0.25pt rule

    assert not binarise(page)[150, 400], "a global threshold drops the rule"
    faint = hairlines(page)
    assert faint[150, 30:700].all(), "the hairline pass must find it"
    # and it must not simply mark the text block as one long rule
    assert faint[46, 30:400].sum() < 40
