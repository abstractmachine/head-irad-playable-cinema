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


def test_recipe_options_are_validated_and_absent_from_defaults():
    digest = "a" * 64
    for overrides in (
        {"engrave": {"output_size": 1000}},
        {"engrave": {"style_reference": {"path": "/tmp/style.png", "sha256": digest}}},
        {"engrave": {"style_reference": {"path": "../style.png", "sha256": digest}}},
        {"engrave": {"style_reference": {"path": "style.png"}}},
        {"evidence": {"frame_crop_padding": [0.1, 0.1]}},
        {"evidence": {"canvas_margin_fraction": 0.5}},
        {"engrave": {"fit_margin_fraction": True}},
        {"engrave": {"shadow_lift": {"floor": 70}}},
        {"alpha": {"ink_levels": [225, 20]}},
        {"alpha": {"clip_to_object": 1}},
        {"subjects": {"boot": "text"}},
        {"repair": {"reuse_runs": {"id": 0}}},
        {"repair": {"enabled": False, "reuse_runs": {"id": 1}}},
        {"repair": {"preparation_images": {"id": {"path": "/tmp/a.png", "sha256": digest, "origin": "x"}}}},
        {"repair": {"preparation_images": {"id": {"path": "a.png", "sha256": digest}}}},
        {"repair": {"reuse_runs": {"id": 1}, "preparation_images": {
            "id": {"path": "a.png", "sha256": digest, "origin": "x"}}}},
    ):
        with unittest.TestCase().assertRaises(EngravingConfigError):
            resolve_config(overrides=overrides)
    assert not {"style_reference", "output_size", "prompt_template"} & set(DEFAULT_CONFIG["engrave"])


def test_subject_notes_precedence_and_missing_variables(tmp_path):
    from services.engraving_local_prompt import EngravingPromptError, stage_prompt
    config = resolve_config(overrides={
        "engrave": {"prompt_template": "$label: $lines $wear"},
        "subjects": {"*": {"lines": "any", "wear": "w"}, "Bird": {"lines": "feathers"}, "id-1": {"wear": "own"}},
    })
    record = _make_record(instance_id="id-1")
    assert stage_prompt(tmp_path, "engrave", {"record": record}, config)["prompt"] == "bird: feathers own"
    record["label"] = "saddle"
    record["instance_id"] = "id-2"
    assert stage_prompt(tmp_path, "engrave", {"record": record}, config)["prompt"] == "saddle: any w"
    del config["subjects"]["*"]
    with unittest.TestCase().assertRaises(EngravingPromptError):
        stage_prompt(tmp_path, "engrave", {"record": record}, config)


def test_canvas_margin_leaves_room_and_default_is_unchanged(tmp_path):
    from services.engraving_local_evidence import build_working_images
    source = tmp_path / "silhouette.png"
    Image.new("RGBA", (100, 200), (10, 10, 10, 255)).save(source)
    options = {"working_size": 1000, "background_level": 248, "crop_padding_fraction": 0.12}
    assert build_working_images(source, **options)["mask"].getbbox() == (250, 0, 750, 1000)
    working = build_working_images(source, **options, canvas_margin_fraction=0.1)
    assert working["mask"].getbbox() == (300, 100, 700, 900)
    assert working["transform"]["paste_offset"] == [300, 100]


def test_engraving_input_is_refitted_ignoring_specks():
    from services.engraving_local_stages import _fit_object
    image = Image.new("RGB", (1000, 1000), (250, 250, 250))
    image.paste((0, 0, 0), (300, 100, 500, 500))
    image.putpixel((990, 990), (0, 0, 0))
    fitted = _fit_object(image, 0.125)
    assert fitted.size == image.size
    assert fitted.convert("L").point(lambda v: 255 if v < 128 else 0).getbbox() == (300, 100, 700, 900)


def test_engraving_input_drops_canvas_edge_line_and_lifts_shadows():
    from services.engraving_local_stages import _fit_object, _lift_shadows
    image = Image.new("RGB", (1000, 1000), "white")
    image.paste((0, 0, 0), (300, 100, 500, 500))
    image.paste((0, 0, 0), (1, 0, 3, 1000))
    fitted = _fit_object(image, 0.125)
    assert fitted.convert("L").point(lambda v: 255 if v < 128 else 0).getbbox() == (300, 100, 700, 900)
    lifted = _lift_shadows(fitted, floor=70, gamma=0.7)
    assert lifted.getpixel((500, 500)) == (70, 70, 70) and lifted.getpixel((5, 5)) == (255, 255, 255)


def test_grey_backdrop_is_cleared_but_white_paper_is_untouched():
    from services.engraving_local_stages import _clear_backdrop, _fit_object
    mask = Image.new("L", (400, 400), 0)
    mask.paste(255, (180, 120, 220, 280))
    studio = Image.new("RGB", (400, 400), (200, 200, 200))
    studio.paste((30, 30, 30), (180, 100, 220, 300))
    cleared = _clear_backdrop(studio, mask)
    assert cleared.getpixel((20, 20)) == cleared.getpixel((300, 200)) == (255, 255, 255)
    assert cleared.getpixel((200, 105)) == cleared.getpixel((200, 295)) == (30, 30, 30)
    assert _fit_object(cleared, 0).convert("L").point(lambda v: 255 if v < 128 else 0).getbbox()[3] >= 390
    paper = Image.new("RGB", (400, 400), "white")
    assert _clear_backdrop(paper, mask) is paper


def test_pale_outline_survives_ink_levels(tmp_path):
    from services.engraving_local_alpha import postprocess_file
    raw = Image.new("RGB", (200, 200), "white")
    raw.paste((232, 232, 232), (50, 50, 150, 150))
    raw.paste((0, 0, 0), (90, 90, 110, 110))
    raw.save(tmp_path / "raw.png")
    postprocess_file(tmp_path / "raw.png", tmp_path / "out.png", ink_levels=[20, 225], boundary_unmatting=False)
    with Image.open(tmp_path / "out.png") as result:
        assert result.getbbox()[2] - result.getbbox()[0] == 100


def _shadow_case():
    from PIL import ImageDraw
    prepared = Image.new("RGB", (500, 500), "white")
    draw = ImageDraw.Draw(prepared)
    draw.rectangle((100, 100, 400, 300), fill="black")
    draw.rectangle((150, 180, 200, 230), fill="white")
    draw.rectangle((440, 100, 460, 120), fill="black")
    return prepared, prepared.resize((1000, 1000), Image.Resampling.NEAREST)


def test_clip_removes_cast_shadow_but_keeps_parts_openings_and_drift():
    from PIL import ImageDraw
    from services.engraving_local_alpha import clip_extraneous_ink
    prepared, raw = _shadow_case()
    unchanged, stats, _ = clip_extraneous_ink(raw, prepared)
    assert not stats["clipped"] and unchanged.tobytes() == raw.tobytes()
    shadowed = raw.copy()
    ImageDraw.Draw(shadowed).rectangle((500, 602, 990, 660), fill=(40, 40, 30))
    result, stats, interior = clip_extraneous_ink(shadowed, prepared)
    assert stats["clipped"] and not stats["differs_from_preparation"]
    assert result.getpixel((700, 640)) == result.getpixel((950, 612)) == (255, 255, 255)
    for point in ((900, 220), (300, 300), (400, 400), (350, 420)):
        assert result.getpixel(point) == raw.getpixel(point)
    taller = raw.copy()
    ImageDraw.Draw(taller).rectangle((200, 170, 800, 200), fill="black")
    result, stats, _ = clip_extraneous_ink(taller, prepared)
    assert not stats["clipped"] and result.tobytes() == taller.tobytes()


def test_clip_reports_a_different_object_without_cutting_it():
    from PIL import ImageDraw
    from services.engraving_local_alpha import clip_extraneous_ink
    prepared, raw = _shadow_case()
    ImageDraw.Draw(raw).rectangle((100, 700, 900, 980), fill="black")
    result, stats, interior = clip_extraneous_ink(raw, prepared)
    assert stats["differs_from_preparation"] and not stats["clipped"] and result.tobytes() == raw.tobytes()
    assert interior is None


def test_pale_object_with_open_contour_stays_opaque_but_openings_from_outside_do_not(tmp_path):
    from PIL import ImageDraw
    from services.engraving_local_alpha import postprocess_file
    prepared = Image.new("RGB", (400, 400), "white")
    draw = ImageDraw.Draw(prepared)
    draw.rectangle((100, 100, 300, 300), fill=(180, 180, 180))
    draw.rectangle((180, 200, 220, 300), fill="white")
    prepared.save(tmp_path / "prepared.png")
    raw = Image.new("RGB", (400, 400), "white")
    draw = ImageDraw.Draw(raw)
    for y in range(100, 300, 20):
        draw.line((100, y, 300, y), fill="black", width=2)
    draw.rectangle((180, 200, 220, 300), fill="white")
    raw.save(tmp_path / "raw.png")
    options = {"prepared_png": tmp_path / "prepared.png", "max_island_area": 0}
    for guided, opaque in ((False, 0), (True, 255)):
        postprocess_file(tmp_path / "raw.png", tmp_path / "out.png", clip_to_object=guided, **options)
        with Image.open(tmp_path / "out.png") as result:
            left, top = (result.width - 201) // 2, (result.height - result.getbbox()[3] + result.getbbox()[1]) // 2
            assert result.getpixel((left + 50, top + 50))[3] == opaque
            assert result.getpixel((left + 100, top + 180))[3] == 0


def test_ink_levels_are_neutral_keep_antialiasing_and_leave_raw_unchanged(tmp_path):
    from services.engraving_local_alpha import postprocess_file
    raw = Image.new("RGB", (120, 120), (252, 252, 238))
    raw.paste((30, 32, 20), (30, 30, 90, 90))
    raw.paste((130, 135, 110), (30, 30, 90, 31))
    raw.save(tmp_path / "raw.png")
    before = (tmp_path / "raw.png").read_bytes()
    report = postprocess_file(tmp_path / "raw.png", tmp_path / "out.png", ink_levels=[20, 225])
    with Image.open(tmp_path / "out.png") as result:
        pixels = {pixel[:3] for _, pixel in result.getcolors(1 << 16) if pixel[3]}
    assert all(red == green == blue for red, green, blue in pixels)
    assert report["ink_levels"] == [20, 225] and (tmp_path / "raw.png").read_bytes() == before


def test_frame_crop_follows_bbox_and_clamps_to_frame(tmp_path):
    from services.engraving_local_evidence import crop_frame
    frame = tmp_path / "frame.png"
    Image.new("RGB", (1920, 800), "white").save(frame)
    crop = crop_frame(frame, [511, 249, 246, 293], [0.3072, 0.3754, 0.3072, 0.2048], tmp_path / "crop.png")
    assert crop["box"] == [421, 139, 847, 602]
    assert crop_frame(frame, [0, 700, 100, 100], [1, 0, 0, 1], tmp_path / "edge.png")["box"] == [0, 700, 100, 800]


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
