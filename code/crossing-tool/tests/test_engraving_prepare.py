"""Permanent engraving image and path helper contracts."""

import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from services.engraving_paths import (
    _safe_part, _safe_label, _project_rel, resolve_silhouette_png,
)

def _make_silhouette(label_dir: Path, index: int = 1, meta_overrides: dict | None = None) -> Path:
    """Write a minimal object PNG + JSON pair and return the JSON path."""
    label_dir.mkdir(parents=True, exist_ok=True)
    stem = f"object_{index:04d}"

    # Tiny 10×10 RGBA PNG
    png_path = label_dir / f"{stem}.png"
    img = Image.new("RGBA", (10, 10), (0, 0, 0, 128))
    img.save(png_path)

    meta = {
        "media_type": "movie",
        "filename": "Test Film (1934) {tmdb-000001}.mp4",
        "filename_stem": "Test Film (1934) {tmdb-000001}",
        "media_id": "tmdb_1",
        "shot_id": "tmdb_1@f000100-f000200",
        "frame": 150,
        "label": "horse",
        "field": "animals",
        "confidence": 0.90,
        "bbox": [10, 20, 30, 40],
        "mask_area": 1200,
        "frame_size": [1920, 1080],
        "source_frame": "/absolute/path/outside/project/frame.png",
        "png": f"{stem}.png",
    }
    if meta_overrides:
        meta.update(meta_overrides)

    json_path = label_dir / f"{stem}.json"
    json_path.write_text(json.dumps(meta), encoding="utf-8")
    return json_path


class TestSafeLabel(unittest.TestCase):
    def test_lowercase(self):
        self.assertEqual(_safe_label("Horse"), "horse")

    def test_spaces_to_underscores(self):
        self.assertEqual(_safe_label("fire tools"), "fire_tools")

    def test_underscores_preserved(self):
        self.assertEqual(_safe_label("fire_tools"), "fire_tools")

    def test_special_chars_replaced(self):
        result = _safe_label("hello/world")
        self.assertNotIn("/", result)

    def test_empty_returns_unknown(self):
        self.assertEqual(_safe_label(""), "unknown")

    def test_none_returns_unknown(self):
        self.assertEqual(_safe_label(None), "unknown")


class TestSafePart(unittest.TestCase):
    def test_normal_string_unchanged(self):
        self.assertEqual(_safe_part("horse"), "horse")

    def test_spaces_preserved(self):
        self.assertEqual(_safe_part("fire tools"), "fire tools")

    def test_slash_replaced(self):
        result = _safe_part("a/b")
        self.assertNotIn("/", result)

    def test_leading_trailing_stripped(self):
        self.assertEqual(_safe_part("  .horse.  "), "horse")

    def test_empty_returns_unknown(self):
        self.assertEqual(_safe_part(""), "unknown")

    def test_none_returns_unknown(self):
        self.assertEqual(_safe_part(None), "unknown")


class TestResolveSilhouettePng(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_resolves_from_meta_png(self):
        label_dir = self.tmp / "label"
        json_path = _make_silhouette(label_dir)
        meta = json.loads(json_path.read_text())
        png = resolve_silhouette_png(json_path, meta)
        self.assertTrue(png.exists())
        self.assertEqual(png.suffix, ".png")

    def test_falls_back_to_sibling(self):
        label_dir = self.tmp / "label"
        json_path = _make_silhouette(label_dir)
        meta = json.loads(json_path.read_text())
        del meta["png"]  # remove meta hint
        png = resolve_silhouette_png(json_path, meta)
        self.assertTrue(png.exists())

    def test_raises_when_missing(self):
        label_dir = self.tmp / "label"
        label_dir.mkdir(parents=True)
        json_path = label_dir / "object_0001.json"
        json_path.write_text("{}", encoding="utf-8")
        with self.assertRaises(FileNotFoundError):
            resolve_silhouette_png(json_path, {})


class TestProjectRel(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.project = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_absolute_inside_project(self):
        p = Path(self.project) / "data" / "foo.png"
        result = _project_rel(self.project, p)
        self.assertEqual(result, "data/foo.png")

    def test_absolute_outside_project(self):
        result = _project_rel(self.project, "/absolute/outside/file.png")
        self.assertEqual(result, "/absolute/outside/file.png")

    def test_none_returns_none(self):
        self.assertIsNone(_project_rel(self.project, None))

    def test_empty_returns_none(self):
        self.assertIsNone(_project_rel(self.project, ""))
