"""Tests for the local (offline) engraving converter.

Covers the deterministic layers only — config resolution, evidence assembly,
path derivation, prompt construction, alpha extraction and the acceptance
gates.  Nothing here loads the 20B model; the stages that call it are exercised
through a stub.

Mirrors the ``unittest.TestCase`` style of the sibling engraving tests.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from services.engraving_local_alpha import (
    AlphaExtractionError,
    alpha_report,
    postprocess_file,
    remove_alpha_islands,
    unmatte_exterior_boundary,
    white_to_alpha,
)
from services.engraving_local_config import (
    DEFAULT_CONFIG,
    EngravingConfigError,
    resolve_config,
    validate_config,
)
from services.engraving_local_evidence import (
    EvidenceError,
    assemble_evidence,
    assess_evidence,
    binary_mask,
    build_working_images,
    load_silhouette_record,
    resolve_silhouette_png,
)
from services.engraving_local_paths import (
    is_complete,
    output_filename,
)
from services.engraving_local_prompt import (
    EngravingPromptError,
    build_context,
    build_prompt,
    expand,
    load_template,
)
from services.engraving_local_validate import (
    STATUS_NEEDS_REVIEW,
    STATUS_REJECTED,
    check_isolation,
    validate_result,
)


def _make_record(**overrides) -> dict:
    record = {
        "schema_version": "1",
        "media_type": "movie",
        "filename": "Companeros (1970) {tmdb-61044}.mp4",
        "filename_stem": "Companeros (1970) {tmdb-61044}",
        "media_id": "tmdb_61044",
        "shot_id": "tmdb_61044@f078383-f078476",
        "frame": 78453,
        "label": "bird",
        "field": "animals",
        "bbox": [424, 14, 495, 769],
        "mask_area": 248197,
        "frame_size": [1920, 816],
        "png": "object_0002.png",
        "touches_frame": False,
        "edge_touch": [],
        "fragment_count": 1,
        "completeness": "complete",
        "occlusion": "none",
    }
    record.update(overrides)
    return record


def _make_silhouette(path: Path, size=(200, 300)) -> None:
    """Write an RGBA silhouette with a solid opaque blob on transparency."""
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((40, 60, 160, 240), fill=(70, 60, 55, 255))
    image.save(path)


def _make_engraving(size=(200, 200), enclosed_white=True) -> Image.Image:
    """Ink ring on near-white, optionally enclosing a white interior."""
    image = Image.new("RGB", size, (250, 250, 250))
    draw = ImageDraw.Draw(image)
    draw.ellipse((40, 40, 160, 160), outline=(10, 10, 10), width=6)
    if not enclosed_white:
        draw.ellipse((46, 46, 154, 154), fill=(10, 10, 10))
    return image


class TestConfig(unittest.TestCase):
    def test_default_config_is_valid(self):
        validate_config(DEFAULT_CONFIG)

    def test_resolve_applies_overrides(self):
        config = resolve_config(None, {"model": {"transformer_backend": "q4"}})
        self.assertEqual(config["model"]["transformer_backend"], "q4")
        # Untouched siblings survive the deep merge.
        self.assertEqual(
            config["evidence"]["working_size"], DEFAULT_CONFIG["evidence"]["working_size"]
        )

    def test_resolve_does_not_mutate_defaults(self):
        resolve_config(None, {"run": {"seed": 999}})
        self.assertEqual(DEFAULT_CONFIG["run"]["seed"], 42)

    def test_unknown_backend_rejected(self):
        with self.assertRaises(EngravingConfigError):
            resolve_config(None, {"model": {"transformer_backend": "int3"}})

    def test_working_size_must_be_multiple_of_16(self):
        with self.assertRaises(EngravingConfigError):
            resolve_config(None, {"evidence": {"working_size": 1000}})

    def test_both_stages_disabled_rejected(self):
        with self.assertRaises(EngravingConfigError):
            resolve_config(None, {"repair": {"enabled": False}, "engrave": {"enabled": False}})

    def test_config_file_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.json"
            path.write_text(json.dumps({"run": {"seed": 7}}), encoding="utf-8")
            self.assertEqual(resolve_config(path)["run"]["seed"], 7)

    def test_missing_config_file_raises(self):
        with self.assertRaises(EngravingConfigError):
            resolve_config("/nonexistent/config.json")

    def test_island_area_must_be_non_negative_integer(self):
        for value in (-1, 1.5, True, "16", None):
            with self.subTest(value=value), self.assertRaises(EngravingConfigError):
                resolve_config(overrides={"alpha": {"max_island_area": value}})

    def test_boundary_unmatting_requires_boolean(self):
        for value in (0, 1, "false", None):
            with self.subTest(value=value), self.assertRaises(EngravingConfigError):
                resolve_config(overrides={"alpha": {"boundary_unmatting": value}})


class TestAlpha(unittest.TestCase):
    def test_unmatting_changes_only_one_exterior_layer(self):
        rgba = np.zeros((14, 14, 4), dtype=np.uint8)
        rgba[2:12, 2:12] = (255, 255, 255, 255)
        rgba[5, 5] = (60, 70, 80, 0)  # Enclosed opening, not exterior.
        rgba[2, 4] = (120, 135, 150, 255)
        rgba[7, 2] = (120, 135, 150, 96)
        rgba[2, 7] = (0, 0, 0, 255)
        rgba[1, 1] = (0, 0, 0, 96)  # Fine diagonal attachment.
        rgba[0, 12] = (10, 20, 30, 64)
        cleaned, removed = remove_alpha_islands(Image.fromarray(rgba))
        self.assertEqual(removed, 1)
        np.testing.assert_array_equal(np.asarray(cleaned)[0, 12], (10, 20, 30, 0))
        rgba = np.array(cleaned)
        result, stats = unmatte_exterior_boundary(Image.fromarray(rgba))
        actual = np.asarray(result)
        np.testing.assert_array_equal(actual[3:11, 3:11], rgba[3:11, 3:11])
        np.testing.assert_array_equal(actual[rgba[..., 3] == 0], rgba[rgba[..., 3] == 0])
        np.testing.assert_array_equal(actual[2, 7], rgba[2, 7])
        np.testing.assert_array_equal(actual[1, 1], rgba[1, 1])
        np.testing.assert_array_equal(actual[2, 4], (0, 28, 57, 135))
        np.testing.assert_array_equal(actual[7, 2], (0, 30, 55, 51))
        self.assertEqual(stats["changed_pixels"], 35)
        self.assertEqual(stats["removed_pixels"], 33)
        self.assertEqual(stats["partial_alpha_pixels"], 3)

    def test_unmatting_preserves_white_composite_with_partial_alpha_and_colour(self):
        # All alpha levels and channel values, with differing RGB nuances.
        rgba = np.zeros((258, 514, 4), dtype=np.uint8)
        values = np.arange(256, dtype=np.uint16)
        for alpha in range(256):
            rgba[alpha + 1, 1:513:2, :3] = np.stack((
                values, (values + 17) % 256, (values * 3) % 256,
            ), axis=1)
            rgba[alpha + 1, 1:513:2, 3] = alpha
        rgba[1:257, 513, 3] = np.arange(256, dtype=np.uint8)
        image = Image.fromarray(rgba)
        result, stats = unmatte_exterior_boundary(image)
        white = Image.new("RGBA", image.size, "white")
        np.testing.assert_array_equal(np.asarray(result)[:, 513], rgba[:, 513])
        np.testing.assert_array_equal(
            np.asarray(Image.alpha_composite(white, result)),
            np.asarray(Image.alpha_composite(white, image)),
        )
        self.assertGreater(stats["changed_pixels"], 0)
        self.assertGreater(stats["partial_alpha_pixels"], 0)

    def test_disabled_and_inapplicable_unmatting_are_exact(self):
        for image, enabled in (
            (Image.new("RGBA", (4, 4), (120, 135, 150, 96)), True),
            (Image.new("RGBA", (4, 4), (10, 20, 30, 0)), True),
            (Image.fromarray(np.array([
                [(0, 0, 0, 0), (120, 135, 150, 96)],
                [(0, 0, 0, 0), (255, 255, 255, 255)],
            ], dtype=np.uint8)), False),
        ):
            with self.subTest(enabled=enabled, pixel=image.getpixel((0, 0))):
                result, stats = unmatte_exterior_boundary(image, enabled=enabled)
                self.assertEqual(result.tobytes(), image.tobytes())
                self.assertEqual(stats["changed_pixels"], 0)

    def test_invalid_boundary_unmatting_rejected(self):
        with self.assertRaises(ValueError):
            unmatte_exterior_boundary(Image.new("RGB", (4, 4)))
        with self.assertRaises(ValueError):
            unmatte_exterior_boundary(Image.new("RGBA", (4, 4)), enabled="false")

    def test_combined_finishing_and_independent_disabling(self):
        image = Image.new("RGB", (20, 20), "white")
        ImageDraw.Draw(image).rectangle((5, 5, 14, 14), outline="black")
        for xy in ((1, 1), (3, 3), (4, 4)):
            image.putpixel(xy, (0, 0, 0))
        image.putpixel((6, 5), (120, 135, 150))
        with tempfile.TemporaryDirectory() as tmp:
            src, dest = Path(tmp) / "raw.png", Path(tmp) / "final.png"
            image.save(src)
            baseline = white_to_alpha(image, seal_size=1)
            for islands in (0, 16):
                for unmatting in (False, True):
                    with self.subTest(islands=islands, unmatting=unmatting):
                        report = postprocess_file(
                            src, dest, seal_size=1, max_island_area=islands,
                            boundary_unmatting=unmatting,
                        )
                        with Image.open(dest) as result:
                            self.assertEqual(result.getpixel((8, 8))[3], 0 if islands else 255)
                            self.assertEqual(result.getpixel((10, 10)), (0, 0, 0, 255))
                            self.assertEqual(result.getpixel((15, 15)), (255, 255, 255, 255))
                            self.assertEqual(result.getpixel((13, 12)), (
                                (0, 28, 57, 135) if unmatting else (120, 135, 150, 255)
                            ))
                            if not islands and not unmatting:
                                self.assertEqual(result.tobytes(), baseline.tobytes())
                        self.assertEqual(report["island_cleanup"]["removed_pixels"], int(bool(islands)))
                        self.assertEqual(report["boundary_unmatting"]["changed_pixels"], int(unmatting))
                        self.assertEqual(report["boundary_unmatting"]["boundary_pixels"], (
                            (38 if islands else 39) if unmatting else 0
                        ))

    def test_island_cleanup_preserves_retained_rgba_and_diagonal_attachments(self):
        rgba = np.zeros((40, 50, 4), dtype=np.uint8)
        rgba[..., :3] = np.arange(50, dtype=np.uint8)[None, :, None]
        rgba[2:12, 2:12] = (255, 255, 255, 255)
        rgba[4:8, 4:8] = (45, 45, 45, 255)
        rgba[12:14, 12:14] = (0, 0, 0, 96)  # Diagonal attachment.
        rgba[20:25, 2:7] = (125, 125, 125, 128)
        rgba[30:34, 30:34] = (10, 10, 10, 255)
        rgba[18, 30] = (255, 255, 255, 64)
        result, removed = remove_alpha_islands(Image.fromarray(rgba))
        expected = rgba.copy()
        expected[30:34, 30:34, 3] = 0
        expected[18, 30, 3] = 0
        self.assertEqual(removed, 17)
        np.testing.assert_array_equal(np.asarray(result), expected)
        # A smaller configured cutoff leaves the 16-pixel island untouched.
        _, removed = remove_alpha_islands(Image.fromarray(rgba), max_island_area=1)
        self.assertEqual(removed, 1)

    def test_single_component_and_empty_alpha_are_unchanged(self):
        for alpha in (0, 96, 255):
            with self.subTest(alpha=alpha):
                image = Image.new("RGBA", (3, 3), (255, 255, 255, alpha))
                result, removed = remove_alpha_islands(image)
                self.assertEqual(removed, 0)
                self.assertEqual(result.tobytes(), image.tobytes())

    def test_small_main_and_equally_large_parts_are_preserved(self):
        rgba = np.zeros((12, 12, 4), dtype=np.uint8)
        rgba[1:3, 1:3] = (255, 255, 255, 255)
        rgba[8:10, 8:10] = (0, 0, 0, 128)
        rgba[5, 5] = (60, 60, 60, 255)
        result, removed = remove_alpha_islands(Image.fromarray(rgba))
        self.assertEqual(removed, 1)
        expected = rgba.copy()
        expected[5, 5, 3] = 0
        np.testing.assert_array_equal(np.asarray(result), expected)

    def test_disabled_island_cleanup_is_exact(self):
        rgba = np.zeros((12, 12, 4), dtype=np.uint8)
        rgba[1:5, 1:5] = (255, 255, 255, 255)
        rgba[8, 8] = (35, 35, 35, 64)
        result, removed = remove_alpha_islands(Image.fromarray(rgba), max_island_area=0)
        self.assertEqual(removed, 0)
        np.testing.assert_array_equal(np.asarray(result), rgba)

    def test_invalid_island_cleanup_rejected(self):
        image = Image.new("RGBA", (4, 4))
        for value in (-1, 1.5, True, "16"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                remove_alpha_islands(image, max_island_area=value)

    def test_enclosed_white_stays_opaque(self):
        result = white_to_alpha(_make_engraving())
        alpha = np.asarray(result.getchannel("A"))
        # Centre of the ring is enclosed white and must survive as opaque.
        self.assertEqual(int(alpha[alpha.shape[0] // 2, alpha.shape[1] // 2]), 255)

    def test_corners_are_transparent(self):
        result = white_to_alpha(_make_engraving())
        report = alpha_report(result)
        self.assertTrue(report["corners_transparent"])
        self.assertEqual(report["alpha_extrema"], [0, 255])

    def test_padding_is_added(self):
        padded = white_to_alpha(_make_engraving(), padding_fraction=0.10)
        tight = white_to_alpha(_make_engraving(), padding_fraction=0.0)
        self.assertGreater(padded.width, tight.width)

    def test_blank_page_raises(self):
        blank = Image.new("RGB", (64, 64), (255, 255, 255))
        with self.assertRaises(AlphaExtractionError):
            white_to_alpha(blank)

    def test_invalid_parameters_rejected(self):
        image = _make_engraving()
        with self.assertRaises(ValueError):
            white_to_alpha(image, white_point=0)
        with self.assertRaises(ValueError):
            white_to_alpha(image, padding_fraction=2.0)
        with self.assertRaises(ValueError):
            white_to_alpha(image, seal_size=4)

    def test_postprocess_file_writes_rgba(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "raw.png"
            dest = Path(tmp) / "nested" / "out.png"
            _make_engraving().save(src)
            report = postprocess_file(src, dest)
            self.assertTrue(dest.is_file())
            self.assertTrue(report["has_alpha"])
            self.assertEqual(report["island_cleanup"], {
                "max_component_area": 16, "removed_pixels": 0,
            })
            with Image.open(dest) as opened:
                self.assertEqual(opened.mode, "RGBA")




class TestPrompt(unittest.TestCase):
    def test_builtin_templates_load(self):
        for stage in ("repair", "engrave"):
            name, text = load_template("/nonexistent-project", stage)
            self.assertTrue(name.startswith("<built-in"))
            self.assertTrue(text)

    def test_unknown_stage_raises(self):
        with self.assertRaises(EngravingPromptError):
            load_template("/x", "sharpen")

    def test_project_override_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "prompts" / "engravings-local"
            directory.mkdir(parents=True)
            (directory / "repair-2026-01-v1.txt").write_text("older", encoding="utf-8")
            (directory / "repair-2026-02-v2.txt").write_text("NEWEST $label", encoding="utf-8")
            name, text = load_template(tmp, "repair")
            self.assertEqual(name, "repair-2026-02-v2.txt")
            self.assertEqual(text, "NEWEST $label")

    def test_expand_fills_and_preserves_unknown(self):
        self.assertEqual(expand("a $label b $nope", {"label": "horse"}), "a horse b $nope")

    def test_missing_variables_become_empty(self):
        self.assertEqual(expand("[$description]", {}), "[]")

    def test_context_uses_record_fields(self):
        evidence = {"record": _make_record(), "review": {"ambiguous": False}}
        context = build_context(evidence)
        self.assertEqual(context["label"], "bird")
        self.assertEqual(context["field"], "animals")
        self.assertEqual(context["movie"], "Companeros (1970) {tmdb-61044}")

    def test_prompt_mentions_label(self):
        evidence = {"record": _make_record(), "review": {"ambiguous": False}}
        result = build_prompt("/nonexistent-project", "repair", evidence)
        self.assertIn("bird", result["prompt"])
        self.assertEqual(result["stage"], "repair")

    def test_negative_prompt_blocks_invented_support(self):
        # The model reproduced the documented "invented perch" failure without
        # these terms; they must stay in the shipped defaults.
        for stage in ("repair", "engrave"):
            negative = DEFAULT_CONFIG[stage]["negative_prompt"]
            self.assertIn("perch", negative)
            self.assertIn("support", negative)
            self.assertIn("cast shadow", negative)


class TestEvidence(unittest.TestCase):
    def test_binary_mask_is_two_valued(self):
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "s.png"
            _make_silhouette(png)
            with Image.open(png) as opened:
                mask = binary_mask(opened.convert("RGBA"))
            self.assertEqual(sorted(set(np.asarray(mask).ravel().tolist())), [0, 255])

    def test_mask_requires_alpha(self):
        with self.assertRaises(EvidenceError):
            binary_mask(Image.new("RGB", (8, 8), (0, 0, 0)))

    def test_working_images_are_square_and_record_transform(self):
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "s.png"
            _make_silhouette(png)
            working = build_working_images(
                png, working_size=256, background_level=248, crop_padding_fraction=0.1
            )
            self.assertEqual(working["subject"].size, (256, 256))
            self.assertEqual(working["mask"].size, (256, 256))
            transform = working["transform"]
            self.assertEqual(transform["source_size"], [200, 300])
            self.assertEqual(transform["working_size"], [256, 256])
            self.assertIn("scale", transform)
            self.assertIn("paste_offset", transform)

    def test_empty_mask_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "empty.png"
            Image.new("RGBA", (32, 32), (0, 0, 0, 0)).save(png)
            with self.assertRaises(EvidenceError):
                build_working_images(
                    png, working_size=64, background_level=248, crop_padding_fraction=0.0
                )

    def test_clean_record_is_not_ambiguous(self):
        review = assess_evidence(_make_record(), DEFAULT_CONFIG)
        self.assertFalse(review["ambiguous"])
        self.assertEqual(review["reasons"], [])

    def test_heavy_occlusion_flags_review(self):
        review = assess_evidence(_make_record(occlusion="heavy"), DEFAULT_CONFIG)
        self.assertTrue(review["ambiguous"])
        self.assertTrue(any("occlusion" in r for r in review["reasons"]))

    def test_cropped_completeness_flags_review(self):
        review = assess_evidence(_make_record(completeness="cropped"), DEFAULT_CONFIG)
        self.assertTrue(review["ambiguous"])

    def test_fragmented_mask_flags_review(self):
        review = assess_evidence(_make_record(fragment_count=5), DEFAULT_CONFIG)
        self.assertTrue(review["ambiguous"])
        self.assertTrue(any("fragment" in r for r in review["reasons"]))

    def test_frame_edge_touch_flags_review(self):
        record = _make_record(touches_frame=True, edge_touch=["left"])
        review = assess_evidence(record, DEFAULT_CONFIG)
        self.assertTrue(review["ambiguous"])
        self.assertTrue(any("edge" in r for r in review["reasons"]))

    def test_assemble_reads_sibling_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "object_0002.json"
            record = _make_record()
            source.write_text(json.dumps(record), encoding="utf-8")
            _make_silhouette(Path(tmp) / "object_0002.png")

            config = resolve_config(None, {"evidence": {"working_size": 256}})
            evidence = assemble_evidence(source, config)
            self.assertEqual(evidence["subject"].size, (256, 256))
            self.assertIsNone(evidence["source_frame"])
            self.assertEqual(evidence["provenance"]["label"], "bird")

    def test_missing_png_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "object_0002.json"
            source.write_text(json.dumps(_make_record()), encoding="utf-8")
            with self.assertRaises(EvidenceError):
                resolve_silhouette_png(source, _make_record())

    def test_invalid_record_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "bad.json"
            source.write_text("{not json", encoding="utf-8")
            with self.assertRaises(EvidenceError):
                load_silhouette_record(source)


class TestValidation(unittest.TestCase):
    def _evidence(self):
        mask = Image.new("L", (256, 256), 0)
        ImageDraw.Draw(mask).ellipse((60, 60, 196, 196), fill=255)
        return {"mask": mask, "review": {"ambiguous": False, "reasons": []}}

    def test_good_result_needs_review_never_accepted(self):
        rgba = white_to_alpha(_make_engraving(enclosed_white=False))
        verdict = validate_result(rgba, self._evidence(), alpha_report(rgba), DEFAULT_CONFIG)
        self.assertEqual(verdict["status"], STATUS_NEEDS_REVIEW)
        self.assertTrue(verdict["manual_review_required"])
        self.assertNotIn("accepted", verdict["status"])

    def test_sparse_ink_is_rejected(self):
        image = Image.new("RGB", (400, 400), (250, 250, 250))
        ImageDraw.Draw(image).rectangle((198, 198, 202, 202), fill=(0, 0, 0))
        rgba = white_to_alpha(image)
        config = resolve_config(None, {"validate": {"min_ink_fraction": 0.90}})
        verdict = validate_result(rgba, self._evidence(), alpha_report(rgba), config)
        self.assertEqual(verdict["status"], STATUS_REJECTED)
        self.assertTrue(verdict["automatic_failures"])

    def test_scattered_debris_fails_isolation(self):
        image = Image.new("RGB", (400, 400), (250, 250, 250))
        draw = ImageDraw.Draw(image)
        for x in range(0, 400, 45):
            for y in range(0, 400, 45):
                draw.ellipse((x + 6, y + 6, x + 26, y + 26), fill=(0, 0, 0))
        rgba = white_to_alpha(image)
        gate = check_isolation(rgba, DEFAULT_CONFIG)
        self.assertFalse(gate["passed"])
        self.assertGreater(gate["component_count"], DEFAULT_CONFIG["validate"]["max_ink_components"])

    def test_evidence_reasons_are_carried_into_verdict(self):
        evidence = self._evidence()
        evidence["review"] = {"ambiguous": True, "reasons": ["source object is cropped"]}
        rgba = white_to_alpha(_make_engraving(enclosed_white=False))
        verdict = validate_result(rgba, evidence, alpha_report(rgba), DEFAULT_CONFIG)
        self.assertEqual(verdict["evidence_review_reasons"], ["source object is cropped"])

    def test_manual_gates_are_reported(self):
        rgba = white_to_alpha(_make_engraving(enclosed_white=False))
        verdict = validate_result(rgba, self._evidence(), alpha_report(rgba), DEFAULT_CONFIG)
        self.assertIn("exact_part_count_and_connectivity", verdict["manual_gates"])
        self.assertIn("no_unsupported_additions", verdict["manual_gates"])


def test_run_local_preparation_template_preserves_evidence_and_engraving(tmp_path):
    from unittest.mock import Mock
    from services.engraving_local_stages import run_repair, run_engrave

    directory = tmp_path / "prompts" / "engravings-local"
    directory.mkdir(parents=True)
    (directory / "repair-existing.txt").write_text("Existing repair $label")
    (directory / "engrave-existing.txt").write_text("Existing engraving $label")
    frame = tmp_path / "frame.png"
    Image.new("RGB", (256, 256), "white").save(frame)
    subject = Image.new("RGB", (256, 256), "white")
    evidence = {"subject": subject, "source_frame": frame, "context_frames": [],
                "record": _make_record(), "review": {"ambiguous": False}}
    config = resolve_config(overrides={"repair": {"prompt_template": "Prepare particular $label"}})
    model = Mock()
    model.edit.return_value = {"image": subject, "seconds": 1, "peak_vram_bytes": 0}
    repair = run_repair(model=model, evidence=evidence, config=config, project_path=tmp_path, seed=42)
    assert repair["prompt"]["prompt"] == "Prepare particular bird"
    assert repair["prompt"]["template_source"] == "<config repair.prompt_template>"
    assert repair["reference_count"] == 2
    assert model.edit.call_args.kwargs["images"][0] is subject
    for key in ("negative_prompt", "num_inference_steps", "true_cfg_scale", "guidance_scale"):
        assert model.edit.call_args.kwargs[key] == DEFAULT_CONFIG["repair"][key]
    engraving = run_engrave(model=model, evidence=evidence, source_image=subject,
                           config=config, project_path=tmp_path, seed=42)
    assert engraving["prompt"]["prompt"] == "Existing engraving bird"
    assert (directory / "repair-existing.txt").read_text() == "Existing repair $label"
    assert build_prompt(tmp_path, "repair", evidence)["prompt"] == "Existing repair bird"


def test_preparation_template_rejects_invalid_overrides():
    for template in ("", " ", 12, []):
        with unittest.TestCase().assertRaises(EngravingConfigError):
            resolve_config(overrides={"repair": {"prompt_template": template}})


def test_model_reports_real_step_callbacks_without_changing_generation_arguments(monkeypatch):
    import sys
    from contextlib import nullcontext
    from types import SimpleNamespace
    from services.engraving_local_model import LocalEngravingModel

    calls = []
    def pipe(**kwargs):
        calls.append(kwargs)
        callback = kwargs["callback_on_step_end"]
        state = {"latents": object()}
        for index in range(kwargs["num_inference_steps"]):
            assert callback(None, index, 0, state) is state
        return SimpleNamespace(images=["fixture image"])

    torch = SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda: False),
        Generator=lambda **kwargs: SimpleNamespace(manual_seed=lambda seed: seed),
        inference_mode=nullcontext,
    )
    monkeypatch.setitem(sys.modules, "torch", torch)
    model = LocalEngravingModel.__new__(LocalEngravingModel)
    model._pipe = pipe
    messages = []
    model.progress = messages.append
    result = model.edit(images=["reference"], prompt="unchanged", negative_prompt="unchanged negative",
                        num_inference_steps=2, true_cfg_scale=7, guidance_scale=1,
                        seed=42, height=1024, width=1024)
    assert messages == ["Steps 0/2", "Steps 1/2", "Steps 2/2"]
    assert calls[0]["prompt"] == "unchanged"
    assert calls[0]["true_cfg_scale"] == 7 and calls[0]["generator"] == 42
    assert result["image"] == "fixture image"


if __name__ == "__main__":
    unittest.main()
