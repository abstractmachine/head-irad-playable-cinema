"""Independent canonical-mode and preserved Book-reference contracts.

Registered publication/lifecycle coverage lives in test_resource_storage.py.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from services.engraving_lifecycle import book_references
from services.engraving_local_publish import canonical_mode



def _png(path: Path, size=(32, 32)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", size, (10, 10, 10, 255)).save(path)






def _book(project: Path, slug: str, layers: list[dict]) -> Path:
    book_dir = project / "outputs" / "books" / slug
    book_dir.mkdir(parents=True, exist_ok=True)
    (book_dir / "layers.json").write_text(json.dumps(layers), encoding="utf-8")
    return book_dir




class TestCanonicalMode(unittest.TestCase):
    def test_source_frame_maps_to_frame_mode(self):
        self.assertEqual(canonical_mode({"evidence": {"use_source_frame": True}}), "frame")

    def test_no_source_frame_maps_to_isolated_mode(self):
        self.assertEqual(canonical_mode({"evidence": {"use_source_frame": False}}), "isolated")

    def test_backend_is_never_a_mode(self):
        for config in ({"evidence": {"use_source_frame": True}}, {"evidence": {}}):
            self.assertIn(canonical_mode(config), ("isolated", "frame"))








class TestBookCompatibility(unittest.TestCase):
    def test_self_contained_book_copies_are_not_external(self):
        with TemporaryDirectory() as tmp:
            project = Path(tmp)
            book_dir = _book(project, "west", [
                {"id": "img_1", "type": "Image", "source": "illustrations/silhouettes/a.png"},
            ])
            _png(book_dir / "illustrations" / "silhouettes" / "a.png")
            refs = book_references(project)
            self.assertEqual(len(refs["self_contained"]), 1)
            self.assertEqual(refs["external_references"], [])
            self.assertEqual(refs["missing_references"], [])

    def test_absolute_book_reference_is_detected_as_external(self):
        with TemporaryDirectory() as tmp:
            project = Path(tmp)
            png = project / "source.png"
            _png(png)
            _book(project, "fragile", [
                {"id": "img_1", "type": "Image", "output_png": str(png)},
            ])
            refs = book_references(project)
            self.assertEqual(len(refs["external_references"]), 1)
            self.assertEqual(refs["external_references"][0]["key"], "output_png")














if __name__ == "__main__":
    unittest.main()
