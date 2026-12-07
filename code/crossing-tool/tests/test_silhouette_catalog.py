"""Mask quality, deduplication and PNG extraction regression tests.

Registered discovery/publication coverage lives in test_resource_storage.py.
"""

import unittest

import numpy as np
from PIL import Image

import services.silhouette as silhouette
import services.silhouette_catalog as silhouette_catalog
from services.silhouette_catalog import (
    _safe_label,
    _passes_quality_filters,
    _touches_border,
    _masks_iou,
    _deduplicate_masks,
    extract_object_png,
)






# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_mask_dict(height=100, width=100, area_fraction=0.1, x=20, y=20, w=30, h=30):
    """Return a minimal SAM-style mask dict with a filled rectangular segmentation."""
    seg = np.zeros((height, width), dtype=bool)
    seg[y:y + h, x:x + w] = True
    area = int(seg.sum())
    return {
        "segmentation": seg,
        "area": area,
        "bbox": [x, y, w, h],
    }




# ---------------------------------------------------------------------------
# Shared-constant dedup (accidental duplication with services.silhouette)
# ---------------------------------------------------------------------------

class TestSharedThresholdConstants(unittest.TestCase):
    """_BORDER_CHECK_PX / _MAX_ASPECT_RATIO are imported from services.silhouette
    instead of being redefined here (they were identical, accidental
    duplicates). _MIN_MASK_AREA_FRACTION / _MAX_MASK_AREA_FRACTION remain
    intentionally different (documented as "slightly looser" for the catalog
    pipeline) and are NOT deduped.
    """

    def test_border_check_px_is_shared(self):
        self.assertIs(silhouette_catalog._BORDER_CHECK_PX, silhouette._BORDER_CHECK_PX)

    def test_max_aspect_ratio_is_shared(self):
        self.assertIs(silhouette_catalog._MAX_ASPECT_RATIO, silhouette._MAX_ASPECT_RATIO)

    def test_area_fraction_thresholds_intentionally_differ(self):
        # Catalog pipeline is deliberately looser/tighter than the polygon
        # pipeline in services.silhouette -- must not be merged.
        self.assertNotEqual(
            silhouette_catalog._MIN_MASK_AREA_FRACTION,
            silhouette._MIN_MASK_AREA_FRACTION,
        )
        self.assertNotEqual(
            silhouette_catalog._MAX_MASK_AREA_FRACTION,
            silhouette._MAX_MASK_AREA_FRACTION,
        )

    def test_no_redundant_clip_confidence_floor_constant(self):
        # Regression: this module used to define its own _CLIP_CONFIDENCE_FLOOR
        # (== 0.20) which happened to match services.silhouette._CLIP_SCORE_FLOOR
        # by coincidence -- the mask filter used one, the error message the
        # other, so they could silently drift apart. Now only _CLIP_SCORE_FLOOR
        # (imported from services.silhouette) is used for both.
        self.assertFalse(hasattr(silhouette_catalog, "_CLIP_CONFIDENCE_FLOOR"))


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------

class TestSafeLabel(unittest.TestCase):
    def test_lowercase(self):
        self.assertEqual(_safe_label("Horse"), "horse")

    def test_spaces_to_underscores(self):
        self.assertEqual(_safe_label("wild horse"), "wild_horse")

    def test_special_chars_replaced(self):
        self.assertEqual(_safe_label("horse!"), "horse_")

    def test_already_safe(self):
        self.assertEqual(_safe_label("cowboy"), "cowboy")








# ---------------------------------------------------------------------------
# Quality filters
# ---------------------------------------------------------------------------

class TestPassesQualityFilters(unittest.TestCase):
    def test_normal_mask_passes(self):
        m = {"area": 1000, "bbox": [10, 10, 50, 50]}
        frame_area = 100 * 100
        ok, reason = _passes_quality_filters(m, frame_area)
        self.assertTrue(ok)
        self.assertEqual(reason, "ok")

    def test_too_small(self):
        m = {"area": 1, "bbox": [0, 0, 1, 1]}
        ok, reason = _passes_quality_filters(m, 100 * 100)
        self.assertFalse(ok)
        self.assertIn("small", reason)

    def test_too_large(self):
        m = {"area": 9000, "bbox": [0, 0, 100, 90]}
        ok, reason = _passes_quality_filters(m, 100 * 100)
        self.assertFalse(ok)
        self.assertIn("large", reason)

    def test_extreme_aspect_ratio(self):
        m = {"area": 500, "bbox": [0, 0, 200, 10]}
        ok, reason = _passes_quality_filters(m, 200 * 100)
        self.assertFalse(ok)
        self.assertIn("aspect", reason)


class TestTouchesBorder(unittest.TestCase):
    def _mask(self, seg: np.ndarray) -> dict:
        return {"segmentation": seg}

    def test_contained_mask_does_not_touch(self):
        seg = np.zeros((100, 100), dtype=bool)
        seg[10:20, 10:20] = True
        self.assertFalse(_touches_border(self._mask(seg), 100, 100))

    def test_top_border(self):
        seg = np.zeros((100, 100), dtype=bool)
        seg[0, 50] = True
        self.assertTrue(_touches_border(self._mask(seg), 100, 100))

    def test_bottom_border(self):
        seg = np.zeros((100, 100), dtype=bool)
        seg[99, 50] = True
        self.assertTrue(_touches_border(self._mask(seg), 100, 100))

    def test_left_border(self):
        seg = np.zeros((100, 100), dtype=bool)
        seg[50, 0] = True
        self.assertTrue(_touches_border(self._mask(seg), 100, 100))

    def test_right_border(self):
        seg = np.zeros((100, 100), dtype=bool)
        seg[50, 99] = True
        self.assertTrue(_touches_border(self._mask(seg), 100, 100))

    def test_none_segmentation_returns_true(self):
        self.assertTrue(_touches_border({"segmentation": None}, 100, 100))


# ---------------------------------------------------------------------------
# IoU and deduplication
# ---------------------------------------------------------------------------

class TestMasksIou(unittest.TestCase):
    def test_identical_masks(self):
        seg = np.zeros((10, 10), dtype=bool)
        seg[2:5, 2:5] = True
        self.assertAlmostEqual(_masks_iou(seg, seg), 1.0)

    def test_no_overlap(self):
        a = np.zeros((10, 10), dtype=bool)
        b = np.zeros((10, 10), dtype=bool)
        a[0:3, 0:3] = True
        b[7:10, 7:10] = True
        self.assertAlmostEqual(_masks_iou(a, b), 0.0)

    def test_partial_overlap(self):
        a = np.zeros((10, 10), dtype=bool)
        b = np.zeros((10, 10), dtype=bool)
        a[0:4, 0:4] = True   # 16 pixels
        b[2:6, 2:6] = True   # 16 pixels, overlap 2×2=4
        iou = _masks_iou(a, b)
        # intersection = 4, union = 16 + 16 - 4 = 28
        self.assertAlmostEqual(iou, 4 / 28, places=4)

    def test_empty_masks(self):
        a = np.zeros((10, 10), dtype=bool)
        b = np.zeros((10, 10), dtype=bool)
        self.assertEqual(_masks_iou(a, b), 0.0)


class TestDeduplicateMasks(unittest.TestCase):
    def _pair(self, y0, y1, score=0.9):
        seg = np.zeros((100, 100), dtype=bool)
        seg[y0:y1, 10:40] = True
        return ({"segmentation": seg, "area": int(seg.sum()), "bbox": [10, y0, 30, y1 - y0]}, score)

    def test_identical_masks_deduped(self):
        pair = self._pair(10, 40)
        result = _deduplicate_masks([pair, pair])
        self.assertEqual(len(result), 1)

    def test_non_overlapping_masks_both_kept(self):
        a = self._pair(10, 30, score=0.9)
        b = self._pair(60, 80, score=0.8)
        result = _deduplicate_masks([a, b])
        self.assertEqual(len(result), 2)

    def test_order_preserved_highest_score_first(self):
        high = self._pair(10, 40, score=0.9)
        low  = self._pair(10, 40, score=0.5)  # same region, lower score
        # Input must be sorted by score desc (caller contract)
        result = _deduplicate_masks([high, low])
        self.assertEqual(len(result), 1)
        self.assertAlmostEqual(result[0][1], 0.9)


# ---------------------------------------------------------------------------
# PNG extraction
# ---------------------------------------------------------------------------

class TestExtractObjectPng(unittest.TestCase):
    def _rgb_image(self, w=100, h=100):
        arr = np.random.randint(0, 256, (h, w, 3), dtype=np.uint8)
        return Image.fromarray(arr, mode="RGB")

    def _mask_dict(self, h=100, w=100, y1=20, y2=40, x1=20, x2=50):
        seg = np.zeros((h, w), dtype=bool)
        seg[y1:y2, x1:x2] = True
        return {"segmentation": seg, "bbox": [x1, y1, x2 - x1, y2 - y1], "area": int(seg.sum())}

    def test_returns_rgba(self):
        img = self._rgb_image()
        mask = self._mask_dict()
        result = extract_object_png(img, mask)
        self.assertIsNotNone(result)
        self.assertEqual(result.mode, "RGBA")

    def test_output_size_approximately_mask_bbox(self):
        img = self._rgb_image()
        mask = self._mask_dict(y1=20, y2=40, x1=20, x2=50)
        result = extract_object_png(img, mask, pad_px=0)
        # Should be (x2-x1) × (y2-y1)
        self.assertEqual(result.size, (30, 20))

    def test_transparency_outside_mask(self):
        img = self._rgb_image()
        mask = self._mask_dict(y1=20, y2=40, x1=20, x2=50)
        result = extract_object_png(img, mask, pad_px=0)
        arr = np.array(result)
        # All pixels inside mask should have alpha = 255
        self.assertTrue((arr[:, :, 3] == 255).all())

    def test_empty_mask_returns_none(self):
        img = self._rgb_image()
        seg = np.zeros((100, 100), dtype=bool)
        mask = {"segmentation": seg, "bbox": [0, 0, 0, 0], "area": 0}
        result = extract_object_png(img, mask)
        self.assertIsNone(result)

    def test_padding_increases_output_size(self):
        img = self._rgb_image()
        mask = self._mask_dict(y1=30, y2=50, x1=30, x2=60)
        r_nopad = extract_object_png(img, mask, pad_px=0)
        r_pad   = extract_object_png(img, mask, pad_px=4)
        # padded version should be larger
        w0, h0 = r_nopad.size
        w1, h1 = r_pad.size
        self.assertGreater(w1, w0)
        self.assertGreater(h1, h0)


# ---------------------------------------------------------------------------
# scan_catalog
# ---------------------------------------------------------------------------



# ---------------------------------------------------------------------------
# audit_catalog
# ---------------------------------------------------------------------------



# ---------------------------------------------------------------------------
# clear_catalog
# ---------------------------------------------------------------------------



if __name__ == "__main__":
    unittest.main()
