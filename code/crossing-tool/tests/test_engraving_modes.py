"""Permanent mode-aware engraving prompt and filename contracts."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from services.engraving_paths import engraving_output_filename
from services.engraving_prompt import EngravingPromptError, load_engraving_prompt
from services.engraving_generate_openai import _expand_prompt

def _make_project(tmp: Path, *, with_isolated_prompt=True, with_frame_prompt=True) -> Path:
    """Minimal project with mode-specific prompt files and an OpenAI key."""
    project = tmp / "project"
    prompts_dir = project / "prompts" / "engravings"
    prompts_dir.mkdir(parents=True)
    if with_isolated_prompt:
        (prompts_dir / "engravings-isolated-2026-01-01-v1.txt").write_text(
            "Isolated engraving: $label ($field) motif=$motif",
            encoding="utf-8",
        )
    if with_frame_prompt:
        (prompts_dir / "engravings-frame-2026-01-01-v1.txt").write_text(
            "Frame engraving: $label from $filename_stem motif=$motif",
            encoding="utf-8",
        )
    key_dir = project / "preferences" / "keys"
    key_dir.mkdir(parents=True)
    (key_dir / "openai_api_key.txt").write_text("sk-test-fake", encoding="utf-8")
    return project


class TestLoadEngravingPromptModeAware(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_silhouette_mode_picks_silhouette_file(self):
        project = _make_project(self.tmp)
        name, text = load_engraving_prompt(str(project), mode="isolated")
        self.assertIn("isolated", name)
        self.assertIn("Isolated engraving", text)

    def test_full_mode_picks_full_file(self):
        project = _make_project(self.tmp)
        name, text = load_engraving_prompt(str(project), mode="frame")
        self.assertIn("frame", name)
        self.assertIn("Frame engraving", text)

    def test_silhouette_and_full_use_different_files(self):
        project = _make_project(self.tmp)
        sil_name, _ = load_engraving_prompt(str(project), mode="isolated")
        full_name, _ = load_engraving_prompt(str(project), mode="frame")
        self.assertNotEqual(sil_name, full_name)

    def test_fallback_to_last_file_when_no_mode_prefix(self):
        """When no mode-prefixed file exists, falls back to alphabetically last."""
        project = _make_project(self.tmp, with_isolated_prompt=False, with_frame_prompt=False)
        prompts_dir = project / "prompts" / "engravings"
        (prompts_dir / "engravings-2026-01-01-v1.txt").write_text("Generic prompt", encoding="utf-8")
        name, text = load_engraving_prompt(str(project), mode="isolated")
        self.assertEqual(text, "Generic prompt")

    def test_unknown_mode_raises_value_error(self):
        project = _make_project(self.tmp)
        with self.assertRaises(ValueError):
            load_engraving_prompt(str(project), mode="watercolor")

    def test_missing_prompts_dir_raises(self):
        project = self.tmp / "empty_project"
        project.mkdir()
        with self.assertRaises(EngravingPromptError):
            load_engraving_prompt(str(project), mode="isolated")

    def test_latest_version_selected_when_multiple(self):
        """Alphabetically last versioned file within a mode is selected."""
        project = _make_project(self.tmp)
        prompts_dir = project / "prompts" / "engravings"
        (prompts_dir / "engravings-isolated-2026-07-01-v2.txt").write_text(
            "Newer isolated prompt", encoding="utf-8"
        )
        name, text = load_engraving_prompt(str(project), mode="isolated")
        self.assertIn("v2", name)
        self.assertEqual(text, "Newer isolated prompt")


class TestEngravingOutputFilename(unittest.TestCase):
    def _make_json(self, tmp: Path) -> tuple[Path, dict]:
        label_dir = tmp / "horse"
        label_dir.mkdir(parents=True, exist_ok=True)
        meta = {
            "filename_stem": "Django (1966) {tmdb-11969}",
            "frame": 1275,
        }
        json_path = label_dir / "object_0007.json"
        json_path.write_text(json.dumps(meta), encoding="utf-8")
        return json_path, meta

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()




    def test_contains_mode_silhouette(self):
        json_path, meta = self._make_json(self.tmp)
        name = engraving_output_filename(json_path, meta, "isolated")
        self.assertTrue(name.endswith("-isolated.png"))

    def test_contains_mode_full(self):
        json_path, meta = self._make_json(self.tmp)
        name = engraving_output_filename(json_path, meta, "frame")
        self.assertTrue(name.endswith("-frame.png"))

    def test_silhouette_and_full_names_differ(self):
        json_path, meta = self._make_json(self.tmp)
        sil = engraving_output_filename(json_path, meta, "isolated")
        full = engraving_output_filename(json_path, meta, "frame")
        self.assertNotEqual(sil, full)


class TestExpandPromptMotif(unittest.TestCase):
    def test_motif_expanded(self):
        meta = {"label": "horse", "motif": "cowboy at dusk"}
        result = _expand_prompt("$label — motif: $motif", meta)
        self.assertEqual(result, "horse — motif: cowboy at dusk")

    def test_human_best_expanded(self):
        meta = {"label": "horse", "human_best": True}
        result = _expand_prompt("$label human_best=$human_best", meta)
        self.assertIn("True", result)

    def test_missing_motif_gives_empty(self):
        result = _expand_prompt("$label $motif", {"label": "horse"})
        self.assertEqual(result.strip(), "horse")
