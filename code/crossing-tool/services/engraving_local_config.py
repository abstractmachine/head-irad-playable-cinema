"""Configuration for the local (offline) engraving converter.

The converter replaces the OpenAI image pipeline with a fully local
Qwen-Image-Edit stack.  Every tunable lives here as a plain dict so a run
record can embed the exact resolved configuration verbatim.

Layering, lowest priority first:

1. :data:`DEFAULT_CONFIG`
2. a JSON config file passed via ``--config``
3. explicit keyword overrides from the CLI

``resolve_config`` performs the merge and validates the result.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

CONFIG_SCHEMA_VERSION = "1"

# Local directory name under <project>/models/ — matches the existing
# services/models.py convention of one directory per model.
MODEL_DIR_NAME = "Qwen-Image-Edit-2511"

# Upstream sources, recorded in every run record for provenance.
MODEL_SOURCES = {
    "pipeline_repo": "Qwen/Qwen-Image-Edit-2511",
    "pipeline_license": "apache-2.0",
    "transformer_gguf_repo": "unsloth/Qwen-Image-Edit-2511-GGUF",
    "transformer_gguf_license": "apache-2.0",
    "gguf_filenames": {
        "q8": "qwen-image-edit-2511-Q8_0.gguf",
        "q6": "qwen-image-edit-2511-Q6_K.gguf",
        "q5": "qwen-image-edit-2511-Q5_K_M.gguf",
        "q4": "qwen-image-edit-2511-Q4_K_M.gguf",
    },
}

# Backends for the 20B transformer, ordered by decreasing VRAM footprint.
TRANSFORMER_BACKENDS = ("bf16", "q8", "q6", "q5", "q4")

DEFAULT_CONFIG: dict = {
    "schema_version": CONFIG_SCHEMA_VERSION,
    "model": {
        "dir_name": MODEL_DIR_NAME,
        # Quantisation backend for the transformer.  "q8" keeps the whole
        # transformer resident on a 32 GB card with room for the text encoder.
        "transformer_backend": "q8",
        # Stage components onto the GPU one at a time.  Required on a 32 GB
        # card: a Q8 transformer (~21.8 GB) plus the bf16 Qwen2.5-VL text
        # encoder (~15 GB) does not fit resident simultaneously.
        "cpu_offload": True,
        # Reuse encoded prompt embeddings across a batch.  The repair and
        # engrave prompts are near-identical between objects, so this removes
        # most text-encoder work from a batch run.
        "cache_prompt_embeds": True,
    },
    "evidence": {
        # Longest edge of the square working canvas handed to the model.
        "working_size": 1024,
        # Include the exact source frame as a second reference image.
        "use_source_frame": True,
        # Maximum number of auxiliary context frames (0-2).  These may clarify
        # topology and construction; they may not donate ornament or damage.
        "max_context_frames": 1,
        # Optional exact frame numbers, selected after inspecting Extract.
        "context_frame_numbers": None,
        # Near-white value used for the working background.
        "background_level": 248,
        # Pad the silhouette crop by this fraction so the model has room to
        # complete occluded structure beyond the mask boundary.
        "crop_padding_fraction": 0.12,
    },
    "repair": {
        "enabled": True,
        "num_inference_steps": 40,
        # Above the model card's default of 4.0: measured on the benchmark bird,
        # a higher value holds source-specific detail (banded tail, plumage
        # tone, rear three-quarter pose) that 4.0 smoothed into a generic
        # example of the subject.
        "true_cfg_scale": 7.0,
        "guidance_scale": 1.0,
        "negative_prompt": (
            "scenery, background, ground plane, cast shadow, perch, stand, base, "
            "mount, pedestal, support, caption, lettering, text, label, border, "
            "frame, signature, watermark, checkerboard, second object, duplicate, "
            "extra limbs, extra parts, collage, cropped"
        ),
    },
    "engrave": {
        "enabled": True,
        "num_inference_steps": 40,
        "true_cfg_scale": 4.0,
        "guidance_scale": 1.0,
        "negative_prompt": (
            "photograph, colour, color, greyscale photo, painterly wash, airbrush, "
            "soft shading, blur, gradient background, uniform halftone screen, "
            "hairline-only texture, cast shadow, scenery, ground plane, perch, stand, "
            "base, mount, pedestal, support, caption, lettering, text, border, "
            "signature, watermark, checkerboard"
        ),
        # Binary threshold applied to produce the strict black/white engraving.
        # ``None`` keeps the model's continuous tone, which preserves hatching
        # better than a hard threshold; alpha extraction handles the background.
        "binary_threshold": None,
    },
    "alpha": {
        "white_point": 242,
        "padding_fraction": 0.03,
        "seal_size": 5,
        "max_island_area": 16,
        "boundary_unmatting": True,
    },
    "validate": {
        # Fraction of the final crop that must be ink for the result to read as
        # an engraving rather than a near-empty page.
        "min_ink_fraction": 0.02,
        "max_ink_fraction": 0.85,
        # Simulated print check: longest edge in millimetres at 300 DPI.
        "print_min_mm": 35.0,
        "print_max_mm": 80.0,
        "print_dpi": 300,
        # Minimum surviving ink fraction after downscaling to print size.
        "min_print_ink_fraction": 0.01,
        # Largest allowed count of disconnected ink components before the
        # result is flagged as fragmented / non-isolated.
        "max_ink_components": 12,
        # Evidence signals that force a manual-review flag.
        "review_on_occlusion": ("heavy",),
        "review_on_completeness": ("cropped", "partial"),
        "review_on_fragment_count": 3,
    },
    "run": {
        "seed": 42,
        # Never overwrite an existing completed run unless forced.
        "force": False,
        # Keep intermediate stage PNGs for inspection.
        "keep_intermediates": True,
        # Publish the final engraving as a canonical Illustration.  A run whose
        # automatic gates rejected it is never published regardless.
        "publish": True,
    },
}


class EngravingConfigError(ValueError):
    """Raised when a supplied configuration is structurally invalid."""


def _deep_merge(base: dict, overlay: dict) -> dict:
    """Return *base* recursively updated with *overlay* (neither is mutated)."""
    result = copy.deepcopy(base)
    for key, value in (overlay or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def load_config_file(config_path: str | Path) -> dict:
    """Read a JSON config overlay from disk."""
    config_path = Path(config_path)
    if not config_path.is_file():
        raise EngravingConfigError(f"Config file not found: {config_path}")
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise EngravingConfigError(f"Config file is not valid JSON: {config_path}\n  {exc}") from exc
    if not isinstance(data, dict):
        raise EngravingConfigError(f"Config file must contain a JSON object: {config_path}")
    return data


def resolve_config(
    config_path: str | Path | None = None,
    overrides: dict | None = None,
) -> dict:
    """Return the fully merged, validated configuration dict."""
    config = copy.deepcopy(DEFAULT_CONFIG)
    if config_path:
        config = _deep_merge(config, load_config_file(config_path))
    if overrides:
        config = _deep_merge(config, overrides)
    validate_config(config)
    return config


def validate_config(config: dict) -> None:
    """Raise :class:`EngravingConfigError` if *config* is structurally invalid."""
    backend = config.get("model", {}).get("transformer_backend")
    if backend not in TRANSFORMER_BACKENDS:
        raise EngravingConfigError(
            f"Unknown transformer_backend {backend!r}. "
            f"Valid backends: {', '.join(TRANSFORMER_BACKENDS)}"
        )

    working_size = config.get("evidence", {}).get("working_size")
    if not isinstance(working_size, int) or working_size < 256:
        raise EngravingConfigError("evidence.working_size must be an integer >= 256")
    if working_size % 16:
        raise EngravingConfigError("evidence.working_size must be a multiple of 16")

    context_frames = config.get("evidence", {}).get("max_context_frames")
    if not isinstance(context_frames, int) or not 0 <= context_frames <= 2:
        raise EngravingConfigError("evidence.max_context_frames must be 0, 1 or 2")
    selected = config.get('evidence', {}).get('context_frame_numbers')
    if selected is not None and (
        not isinstance(selected, list) or len(selected) > context_frames
        or any(type(frame) is not int or frame < 0 for frame in selected)
        or len(set(selected)) != len(selected)
    ):
        raise EngravingConfigError('evidence.context_frame_numbers must be unique non-negative frame numbers within max_context_frames')

    alpha = config.get("alpha", {})
    if not 1 <= int(alpha.get("white_point", 0)) <= 255:
        raise EngravingConfigError("alpha.white_point must be between 1 and 255")
    if not 0.0 <= float(alpha.get("padding_fraction", -1)) <= 1.0:
        raise EngravingConfigError("alpha.padding_fraction must be between 0 and 1")
    max_island_area = alpha.get("max_island_area")
    if type(max_island_area) is not int or max_island_area < 0:
        raise EngravingConfigError("alpha.max_island_area must be a non-negative integer")
    if type(alpha.get("boundary_unmatting")) is not bool:
        raise EngravingConfigError("alpha.boundary_unmatting must be a boolean")

    if not (config.get("repair", {}).get("enabled") or config.get("engrave", {}).get("enabled")):
        raise EngravingConfigError("At least one of repair.enabled or engrave.enabled must be true")
    for stage in ("repair", "engrave"):
        template = config.get(stage, {}).get("prompt_template")
        if template is not None and (not isinstance(template, str) or not template.strip()):
            raise EngravingConfigError(f"{stage}.prompt_template must be a non-empty string")
    _validate_recipe_options(config)


def _validate_recipe_options(config: dict) -> None:
    """Validate optional recipe keys; none is present in :data:`DEFAULT_CONFIG`."""
    size = config.get("engrave", {}).get("output_size")
    if size is not None and (type(size) is not int or size < 256 or size % 16):
        raise EngravingConfigError("engrave.output_size must be an integer >= 256 and a multiple of 16")

    fit = config.get("engrave", {}).get("fit_margin_fraction")
    if fit is not None and (isinstance(fit, bool) or not isinstance(fit, (int, float)) or not 0 <= fit <= 0.4):
        raise EngravingConfigError("engrave.fit_margin_fraction must be between 0 and 0.4")

    lift = config.get("engrave", {}).get("shadow_lift")
    if lift is not None and (not isinstance(lift, dict) or set(lift) != {"floor", "gamma"}
                             or type(lift["floor"]) is not int or not 0 <= lift["floor"] <= 200
                             or isinstance(lift["gamma"], bool) or not isinstance(lift["gamma"], (int, float))
                             or not 0.3 <= lift["gamma"] <= 1):
        raise EngravingConfigError("engrave.shadow_lift needs an integer floor (0-200) and a gamma (0.3-1)")

    alpha = config.get("alpha", {})
    levels = alpha.get("ink_levels")
    if levels is not None and (not isinstance(levels, (list, tuple)) or len(levels) != 2
                               or any(type(v) is not int for v in levels) or not 0 <= levels[0] < levels[1] <= 255):
        raise EngravingConfigError("alpha.ink_levels must be two increasing integers between 0 and 255")
    if type(alpha.get("clip_to_object", False)) is not bool:
        raise EngravingConfigError("alpha.clip_to_object must be a boolean")

    style = config.get("engrave", {}).get("style_reference")
    if style is not None:
        path = style.get("path") if isinstance(style, dict) else None
        sha = style.get("sha256") if isinstance(style, dict) else None
        if (not isinstance(path, str) or not path.strip() or Path(path).is_absolute()
                or ".." in Path(path).parts):
            raise EngravingConfigError("engrave.style_reference.path must be a project-relative path")
        if not isinstance(sha, str) or len(sha) != 64 or set(sha) - set("0123456789abcdef"):
            raise EngravingConfigError("engrave.style_reference.sha256 must be a lowercase SHA-256 digest")

    padding = config.get("evidence", {}).get("frame_crop_padding")
    if padding is not None and (
        not isinstance(padding, (list, tuple)) or len(padding) != 4
        or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 10 for v in padding)
    ):
        raise EngravingConfigError("evidence.frame_crop_padding must be four fractions: left, top, right, bottom")

    margin = config.get("evidence", {}).get("canvas_margin_fraction")
    if margin is not None and (isinstance(margin, bool) or not isinstance(margin, (int, float))
                               or not 0 <= margin <= 0.4):
        raise EngravingConfigError("evidence.canvas_margin_fraction must be between 0 and 0.4")

    subjects = config.get("subjects")
    if subjects is not None and (not isinstance(subjects, dict) or any(
        not isinstance(notes, dict) or any(not key.isidentifier() or not isinstance(text, str)
                                           for key, text in notes.items())
        for notes in subjects.values()
    )):
        raise EngravingConfigError("subjects must map '*', a label or an instance ID to named text notes")

    reuse = config.get("repair", {}).get("reuse_runs")
    if reuse is not None:
        if not isinstance(reuse, dict) or any(type(n) is not int or n < 1 for n in reuse.values()):
            raise EngravingConfigError("repair.reuse_runs must map instance IDs to local run numbers")
        if reuse and not config.get("repair", {}).get("enabled"):
            raise EngravingConfigError("repair.reuse_runs requires repair.enabled")

    supplied = config.get("repair", {}).get("preparation_images")
    if supplied is not None:
        if not isinstance(supplied, dict) or not config.get("repair", {}).get("enabled"):
            raise EngravingConfigError("repair.preparation_images must map instance IDs to images, with repair enabled")
        for identity, image in supplied.items():
            path = image.get("path") if isinstance(image, dict) else None
            sha = image.get("sha256") if isinstance(image, dict) else None
            if (not isinstance(path, str) or not path.strip() or Path(path).is_absolute() or ".." in Path(path).parts
                    or not isinstance(sha, str) or len(sha) != 64 or set(sha) - set("0123456789abcdef")
                    or not isinstance(image.get("origin"), str) or not image["origin"].strip()):
                raise EngravingConfigError(
                    "repair.preparation_images entries need a project-relative path, sha256 and origin text")
            if identity in (reuse or {}):
                raise EngravingConfigError("Use either reuse_runs or preparation_images for one instance, not both")


def model_dir(project_path: str | Path, config: dict | None = None) -> Path:
    """Return ``<project>/models/<dir_name>`` for the resolved config."""
    name = (config or DEFAULT_CONFIG)["model"]["dir_name"]
    return Path(project_path) / "models" / name


def gguf_filename(backend: str) -> str | None:
    """Return the GGUF filename for a quantised *backend*, or ``None`` for bf16."""
    return MODEL_SOURCES["gguf_filenames"].get(backend)


def canonical_mode(config: dict | None) -> str:
    """Return the canonical engraving mode a run's evidence corresponds to.

    The provider pipeline's two modes describe *what evidence the model saw*:
    ``isolated`` is the silhouette alone, ``frame`` adds the source frame as a
    second reference.  ``use_source_frame`` means the same thing, so local runs
    reuse that axis instead of inventing a backend-named pseudo-mode.
    """
    evidence = (config or {}).get("evidence") or {}
    return "frame" if evidence.get("use_source_frame") else "isolated"
