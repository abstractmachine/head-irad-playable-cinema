"""Repair and engrave stages for the local engraving converter.

Stage 2 (``repair``) reconstructs one coherent isolated object from the
silhouette plus its supporting frames.  Stage 3 (``engrave``) restyles that
object as catalogue linework.  Both run on the same
:class:`~services.engraving_local_model.LocalEngravingModel`, but they are
driven by independent prompts and independent sampling settings so either can
be tuned or skipped without touching the other.
"""

from __future__ import annotations

from pathlib import Path

from services.engraving_local_prompt import stage_prompt


def _flatten_to_background(image, level: int):
    """Composite any transparency onto a uniform near-white field."""
    from PIL import Image

    if "A" not in image.getbands():
        return image.convert("RGB")
    background = Image.new("RGB", image.size, (level, level, level))
    background.paste(image.convert("RGBA"), mask=image.convert("RGBA").split()[3])
    return background


def _load_reference(path: str | Path, level: int):
    from PIL import Image

    with Image.open(path) as opened:
        return _flatten_to_background(opened, level)


def _clear_backdrop(image, mask):
    """White out a grey studio backdrop: smooth, joined to the canvas edge and outside the film mask."""
    import numpy as np
    from PIL import Image, ImageFilter
    from scipy import ndimage

    grey = np.asarray(image.convert("L"))
    border = np.concatenate((grey[0], grey[-1], grey[:, 0], grey[:, -1]))
    if mask is None or (border < 235).mean() <= 0.3:
        return image
    smooth = np.asarray(image.convert("L").filter(ImageFilter.GaussianBlur(1)), dtype=float)
    slope = np.hypot(ndimage.sobel(smooth, 0), ndimage.sobel(smooth, 1)) / 8
    subject = ndimage.binary_dilation(np.asarray(mask.convert("L").resize(image.size)) > 127, iterations=3)
    labels, _ = ndimage.label((slope < 2) & ~subject)
    edge = np.unique(np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1])))
    drawn = ndimage.binary_opening(~np.isin(labels, edge[edge > 0]), iterations=2) | subject
    parts, _ = ndimage.label(ndimage.binary_dilation(drawn, iterations=2))
    attached = np.unique(parts[subject])
    pixels = np.array(image)
    pixels[~np.isin(parts, attached[attached > 0])] = 255
    return Image.fromarray(pixels)


def _clear_canvas_edges(image):
    """White out hairlines the model sometimes draws along the canvas edge.

    Returns the image and a mask of the remaining drawn object.
    """
    import numpy as np
    from PIL import Image
    from scipy import ndimage

    labels, _ = ndimage.label(np.asarray(image.convert("L")) < 235, structure=np.ones((3, 3), dtype=bool))
    sizes = np.bincount(labels.ravel())
    sizes[0] = 0
    band = max(2, round(0.01 * max(image.size)))
    pixels = np.array(image)
    for number, box in enumerate(ndimage.find_objects(labels), 1):
        rows, columns = box
        if (rows.stop <= band or columns.stop <= band
                or rows.start >= image.height - band or columns.start >= image.width - band):
            sizes[number] = 0
            pixels[box][labels[box] == number] = 255
    return Image.fromarray(pixels), (sizes > 16)[labels]


def clean_reconstruction(image, mask):
    """Clear a grey studio backdrop and canvas-edge hairlines; nothing else is removed.

    A projected shadow on white paper is not detected and stays in the image.
    """
    return _clear_canvas_edges(_clear_backdrop(image, mask))[0]


def make_reference(image, *, fit_margin_fraction=None, shadow_lift=None):
    """Fit and lighten a clean reconstruction as configured, preserving its geometry."""
    if fit_margin_fraction is not None:
        image = _fit_object(image, fit_margin_fraction)
    return _lift_shadows(image, **shadow_lift) if shadow_lift else image


def _fit_object(image, margin: float):
    """Crop to the drawn object plus *margin* and scale it back to the same square canvas.

    Line scale follows object scale, so room left for repair must not carry over.
    """
    import numpy as np
    from PIL import Image

    image, drawn = _clear_canvas_edges(image)
    ys, xs = np.nonzero(drawn)
    if not len(xs):
        raise ValueError("Prepared image contains no object to engrave")
    left, top, right, bottom = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    side = round(max(right - left, bottom - top) * (1 + 2 * margin))
    canvas = Image.new("RGB", (side, side), "white")
    canvas.paste(image, (round((side - left - right) / 2), round((side - top - bottom) / 2)))
    return canvas.resize(image.size, Image.Resampling.LANCZOS)


def _lift_shadows(image, *, floor: int, gamma: float):
    """Raise dark tones, leaving white at white, so shade reads as spaced lines rather than black."""
    table = [round(floor + (255 - floor) * (value / 255) ** gamma) for value in range(256)]
    return image.convert("L").point(table).convert("RGB")


def _ordered_inputs(entries) -> list[dict]:
    """Record the exact images passed to the model, in Picture order."""
    import hashlib

    return [{"picture": index, "role": role, "artifact": artifact, "size": list(image.size),
             "rgb_sha256": hashlib.sha256(image.convert("RGB").tobytes()).hexdigest()}
            for index, (role, artifact, image) in enumerate(entries, 1)]


def run_repair(
    *,
    model,
    evidence: dict,
    config: dict,
    project_path: str | Path,
    seed: int,
) -> dict:
    """Reconstruct one coherent isolated object from the assembled evidence.

    The silhouette is always the first reference image; the exact extraction
    frame and up to two same-shot context views follow, in that order of
    authority.
    """
    repair_cfg = config["repair"]
    level = int(config["evidence"]["background_level"])

    entries = [("object authority: registered silhouette", "subject.png", evidence["subject"])]
    crop = evidence.get("frame_crop")
    if crop:
        entries.append(("object authority: source frame crop", "frame-crop.png", _load_reference(crop["path"], level)))
    elif evidence.get("source_frame"):
        entries.append(("object authority: source frame", Path(evidence["source_frame"]).name, _load_reference(evidence["source_frame"], level)))
    for frame in evidence.get("context_frames", []):
        entries.append(("same-shot context", Path(frame).name, _load_reference(frame, level)))
    images = [image for _, _, image in entries]

    prompt = stage_prompt(project_path, "repair", evidence, config)
    if evidence.get('context_frames'):
        first = len(entries) - len(evidence['context_frames']) + 1
        last = len(entries)
        pictures = f'Picture {first}' if first == last else f'Pictures {first}–{last}'
        prompt['prompt'] += (
            f'\n\n{pictures} show other moments in the same shot. Compare them with '
            'the source only to clarify parts of the same object that are visible there. '
            'They may show other objects or occlusions; do not add those. '
            'The cut-out remains the authority for the object identity and visible parts.'
        )
    working = int(config["evidence"]["working_size"])
    result = model.edit(
        images=images,
        prompt=prompt["prompt"],
        negative_prompt=repair_cfg["negative_prompt"],
        num_inference_steps=repair_cfg["num_inference_steps"],
        true_cfg_scale=repair_cfg["true_cfg_scale"],
        guidance_scale=repair_cfg["guidance_scale"],
        seed=seed,
        height=working,
        width=working,
    )

    return {
        "stage": "repair",
        "image": result["image"],
        "seconds": result["seconds"],
        "peak_vram_bytes": result["peak_vram_bytes"],
        "reference_count": len(images),
        "ordered_inputs": _ordered_inputs(entries),
        "references": {
            "silhouette": evidence.get("silhouette_png"),
            "source_frame": evidence.get("source_frame"),
            "context_frames": list(evidence.get("context_frames", [])),
        },
        "settings": {
            "num_inference_steps": repair_cfg["num_inference_steps"],
            "true_cfg_scale": repair_cfg["true_cfg_scale"],
            "guidance_scale": repair_cfg["guidance_scale"],
            "negative_prompt": repair_cfg["negative_prompt"],
            "seed": seed,
        },
        "prompt": prompt,
    }


def run_engrave(
    *,
    model,
    evidence: dict,
    source_image,
    config: dict,
    project_path: str | Path,
    seed: int,
    style_reference: str | Path | None = None,
    prepared_artifact: str | None = None,
) -> dict:
    """Restyle *source_image* as a catalogue engraving on uniform near-white.

    *style_reference* is always the second image: it supplies line technique,
    while the prepared object keeps sole authority over shape and parts.
    *prepared_artifact* names an already prepared Reference, which is used unchanged.
    """
    engrave_cfg = config["engrave"]
    level = int(config["evidence"]["background_level"])

    prompt = stage_prompt(project_path, "engrave", evidence, config)
    flattened = _flatten_to_background(source_image, level)
    artifact = prepared_artifact or ("01-repair.png" if config["repair"]["enabled"] else "subject.png")
    fitted = None
    fit, lift = engrave_cfg.get("fit_margin_fraction"), engrave_cfg.get("shadow_lift")
    if prepared_artifact is None and (fit is not None or lift):
        if fit is not None:
            flattened = _clear_backdrop(flattened, evidence.get("mask") if config["repair"]["enabled"] else None)
        flattened = fitted = make_reference(flattened, fit_margin_fraction=fit, shadow_lift=lift)
        artifact = "engraving-input.png"
    entries = [("object authority: prepared object", artifact, flattened)]
    if style_reference:
        entries.append(("style reference: line technique only", Path(style_reference).name,
                        _load_reference(style_reference, level)))
    size = engrave_cfg.get("output_size")
    result = model.edit(
        images=[image for _, _, image in entries],
        prompt=prompt["prompt"],
        negative_prompt=engrave_cfg["negative_prompt"],
        num_inference_steps=engrave_cfg["num_inference_steps"],
        true_cfg_scale=engrave_cfg["true_cfg_scale"],
        guidance_scale=engrave_cfg["guidance_scale"],
        seed=seed,
        height=size or flattened.height,
        width=size or flattened.width,
    )

    image = result["image"]
    threshold = engrave_cfg.get("binary_threshold")
    if threshold is not None:
        grey = image.convert("L")
        image = grey.point(lambda p: 0 if p < int(threshold) else 255).convert("RGB")

    return {
        "stage": "engrave",
        "image": image,
        "fitted_input": fitted,
        "ordered_inputs": _ordered_inputs(entries),
        "seconds": result["seconds"],
        "peak_vram_bytes": result["peak_vram_bytes"],
        "settings": {
            "num_inference_steps": engrave_cfg["num_inference_steps"],
            "true_cfg_scale": engrave_cfg["true_cfg_scale"],
            "guidance_scale": engrave_cfg["guidance_scale"],
            "negative_prompt": engrave_cfg["negative_prompt"],
            "binary_threshold": threshold,
            "seed": seed,
        },
        "prompt": prompt,
    }
