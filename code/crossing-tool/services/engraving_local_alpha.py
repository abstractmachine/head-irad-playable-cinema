"""Deterministic exterior-alpha extraction for locally generated engravings.

Stage 4 of the local engraving pipeline.  Contains no model inference: given an
engraving rendered on a uniform near-white field, it removes *only* the
edge-connected near-white background, keeps enclosed white areas opaque, crops
to the surviving ink and adds transparent padding.

The algorithm is the one validated by the prior engraving review:

1. threshold ink at luminance ``< white_point``;
2. seal small contour gaps with a 5x5 maximum filter;
3. flood the near-white field inward from all four canvas edges;
4. turn only that edge-connected exterior transparent;
5. contract the temporary seal with a 5x5 minimum filter;
6. crop to surviving alpha and add proportional transparent padding;
7. remove exceptionally small detached alpha islands in file post-processing;
8. unmatte one visible pixel layer beside the exterior transparent background.

Step 3 is implemented with a connected-component labelling pass rather than a
per-edge-pixel flood fill; the two are equivalent but labelling is O(pixels)
instead of O(perimeter x fill).
"""

from __future__ import annotations

from pathlib import Path

DEFAULT_WHITE_POINT = 242
DEFAULT_PADDING_FRACTION = 0.03
DEFAULT_SEAL_SIZE = 5
DEFAULT_MAX_ISLAND_AREA = 16

# Minimum transparent padding in pixels, regardless of subject size.
_MIN_PAD_PX = 8


class AlphaExtractionError(RuntimeError):
    """Raised when an engraving contains no usable ink."""


def foreground_mask(
    image,
    *,
    white_point: int = DEFAULT_WHITE_POINT,
    seal_size: int = DEFAULT_SEAL_SIZE,
    interior=None,
):
    """Return a full-canvas ``L`` mask with only edge-connected near-white at zero.

    Parameters
    ----------
    image:
        A PIL image of the engraving on a uniform near-white background.
    white_point:
        Luminance below which a pixel counts as ink.
    seal_size:
        Kernel size for the temporary contour seal.  Must be odd.
    interior:
        Optional boolean array of pixels known to belong to the object.  They stay
        opaque, so white paper inside an open contour is not taken for background.

    Raises
    ------
    ValueError
        If *white_point* or *seal_size* is out of range.
    """
    import numpy as np
    from PIL import Image, ImageFilter
    from scipy import ndimage

    if not 1 <= int(white_point) <= 255:
        raise ValueError("white_point must be between 1 and 255")
    if int(seal_size) < 1 or int(seal_size) % 2 == 0:
        raise ValueError("seal_size must be a positive odd integer")

    rgb = image.convert("RGB")
    luminance = rgb.convert("L")
    ink = luminance.point(lambda value: 255 if value < white_point else 0)
    if interior is not None:
        ink = Image.fromarray(np.where(interior, 255, np.asarray(ink)).astype(np.uint8))

    # Temporarily thicken the contour so the exterior flood cannot leak through
    # single-pixel gaps into whites enclosed by the subject.
    sealed = ink.filter(ImageFilter.MaxFilter(seal_size)) if seal_size > 1 else ink

    background = np.asarray(sealed, dtype=np.uint8) == 0
    labels, count = ndimage.label(background)
    if count == 0:
        # Every pixel is ink; nothing to make transparent.
        alpha_arr = np.full(background.shape, 255, dtype=np.uint8)
    else:
        border_labels = set()
        border_labels.update(np.unique(labels[0, :]).tolist())
        border_labels.update(np.unique(labels[-1, :]).tolist())
        border_labels.update(np.unique(labels[:, 0]).tolist())
        border_labels.update(np.unique(labels[:, -1]).tolist())
        border_labels.discard(0)

        exterior = np.isin(labels, list(border_labels)) if border_labels else np.zeros_like(background)
        alpha_arr = np.where(exterior, 0, 255).astype(np.uint8)

    alpha = Image.fromarray(alpha_arr, mode="L")
    # Undo the temporary expansion of the contour barrier.
    if seal_size > 1:
        alpha = alpha.filter(ImageFilter.MinFilter(seal_size))
    return alpha


def apply_mask(image, alpha, *, padding_fraction: float = DEFAULT_PADDING_FRACTION):
    """Return an RGBA crop of *image* to its *alpha* mask, plus transparent padding.

    Raises :class:`AlphaExtractionError` when the mask is empty.
    """
    from PIL import Image

    if not 0.0 <= float(padding_fraction) <= 1.0:
        raise ValueError("padding_fraction must be between 0 and 1")
    rgb = image.convert("RGB")
    bbox = alpha.getbbox()
    if bbox is None:
        raise AlphaExtractionError("No engraving ink remained after alpha extraction")

    alpha = alpha.crop(bbox)
    pad = max(_MIN_PAD_PX, round(max(alpha.size) * padding_fraction))
    output = Image.new("RGBA", (alpha.width + 2 * pad, alpha.height + 2 * pad), (0, 0, 0, 0))
    subject = rgb.crop(bbox).convert("RGBA")
    subject.putalpha(alpha)
    output.alpha_composite(subject, (pad, pad))
    return output


def white_to_alpha(image, *, white_point: int = DEFAULT_WHITE_POINT,
                   padding_fraction: float = DEFAULT_PADDING_FRACTION,
                   seal_size: int = DEFAULT_SEAL_SIZE, interior=None):
    """Return an RGBA crop of *image* with only edge-connected near-white removed."""
    alpha = foreground_mask(image, white_point=white_point, seal_size=seal_size, interior=interior)
    return apply_mask(image, alpha, padding_fraction=padding_fraction)


def remove_alpha_islands(image, *, max_island_area: int = DEFAULT_MAX_ISLAND_AREA):
    """Return an RGBA copy and removed-pixel count, preserving all largest parts.

    Only alpha is cleared, using eight-neighbour connectivity. Zero disables
    cleanup; the area threshold is resolution-dependent, not a semantic rule.
    """
    import numpy as np
    from PIL import Image
    from scipy import ndimage

    if type(max_island_area) is not int or max_island_area < 0:
        raise ValueError("max_island_area must be a non-negative integer")
    if image.mode != "RGBA":
        raise ValueError("Alpha island cleanup requires an RGBA image")
    rgba = np.array(image)
    if max_island_area == 0:
        return image.copy(), 0
    labels, count = ndimage.label(rgba[..., 3] > 0, structure=np.ones((3, 3), dtype=bool))
    if count <= 1:
        return image.copy(), 0
    sizes = np.bincount(labels.ravel(), minlength=count + 1)
    # Protect the main object even when it is below the cutoff, including ties.
    eligible = (sizes <= max_island_area) & (sizes < sizes[1:].max())
    eligible[0] = False
    removed = eligible[labels]
    rgba[..., 3][removed] = 0
    return Image.fromarray(rgba), int(removed.sum())


def unmatte_exterior_boundary(image, *, enabled: bool = True):
    """Remove a white matte once at the exterior boundary, preserving interiors.

    Four-connected transparent exterior labels and eight-neighbour adjacency
    match the approved E3.2 operation. Colour channels are never forced to grey.
    """
    import numpy as np
    from PIL import Image
    from scipy import ndimage

    if type(enabled) is not bool:
        raise ValueError("boundary_unmatting must be a boolean")
    if image.mode != "RGBA":
        raise ValueError("Boundary unmatting requires an RGBA image")
    stats = {
        "enabled": enabled,
        "boundary_pixels": 0,
        "changed_pixels": 0,
        "removed_pixels": 0,
        "partial_alpha_pixels": 0,
    }
    if not enabled:
        return image.copy(), stats
    rgba = np.array(image)
    visible = rgba[..., 3] > 0
    labels, _ = ndimage.label(~visible)
    border = np.unique(np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1])))
    exterior = np.isin(labels, border[border != 0])
    padded = np.pad(exterior, 1)
    adjacent = np.zeros_like(visible)
    height, width = visible.shape
    for dy in range(3):
        for dx in range(3):
            if dx != 1 or dy != 1:
                adjacent |= padded[dy:dy + height, dx:dx + width]
    boundary = visible & adjacent
    rgb = rgba[..., :3].astype(np.uint32)
    alpha = rgba[..., 3].astype(np.uint32)
    # Quantize the white composite first so partial-alpha rounding stays exact.
    white = (rgb * alpha[..., None] + 255 * (255 - alpha[..., None]) + 127) // 255
    minimum = white.min(axis=2)
    coverage = 255 - minimum
    foreground = np.zeros_like(rgb)
    np.floor_divide(
        (white - minimum[..., None]) * 255 + coverage[..., None] // 2,
        coverage[..., None],
        out=foreground,
        where=coverage[..., None] > 0,
    )
    result = rgba.copy()
    result[..., :3][boundary] = foreground[boundary]
    result[..., 3][boundary] = coverage[boundary]
    stats.update(
        boundary_pixels=int(boundary.sum()),
        changed_pixels=int(np.any(result != rgba, axis=2).sum()),
        removed_pixels=int((boundary & (result[..., 3] == 0)).sum()),
        partial_alpha_pixels=int((boundary & (result[..., 3] > 0) & (result[..., 3] < 255)).sum()),
    )
    return Image.fromarray(result), stats


def neutral_ink(image, levels):
    """Return neutral grey with *levels* stretched to black and white.

    A linear stretch, not a threshold: line edges keep their anti-aliasing.
    """
    black, white = levels
    table = [max(0, min(255, round((value - black) * 255 / (white - black)))) for value in range(256)]
    return image.convert("L").point(table).convert("RGB")


# Measured on 51 retained engravings: outline drift puts under 0.6% of the ink
# beyond the wide margin, cast shadows 4-10%, and a replaced object over 30%.
_WIDE_MARGIN, _TIGHT_MARGIN = 0.015, 0.004
_MIN_EXTRANEOUS, _MAX_EXTRANEOUS = 0.02, 0.15
_INTERIOR_DEPTH = 0.008


def _border(values):
    import numpy as np

    return np.concatenate((values[0], values[-1], values[:, 0], values[:, -1]))


def _ink_on_clean_paper(image, white_point):
    """Return the ink mask, or None when the paper is too dark to tell from pale ink."""
    import numpy as np

    ink = np.asarray(image.convert("L")) < white_point
    return ink if _border(ink).mean() <= 0.1 else None


def _distance_to_object(prepared, size):
    """Return each pixel's distance outside, and depth inside, the prepared object."""
    import numpy as np
    from PIL import Image
    from scipy import ndimage

    drawn = np.asarray(prepared.convert("L").resize(size, Image.Resampling.LANCZOS)) < 235
    labels, _ = ndimage.label(drawn, structure=np.ones((3, 3), dtype=bool))
    sizes = np.bincount(labels.ravel())
    sizes[0] = 0
    solid = (sizes > 16)[labels]
    return ndimage.distance_transform_edt(~solid), ndimage.distance_transform_edt(solid)


def propose_reference_mask(mask, reference):
    """Suggest a tighter mask, for review only; the reference can omit real parts.

    Use the largest connected, moderately dark region in the Reference as a
    loose guide, preserving enclosed light regions.  This heuristic can retain
    shadows or remove disconnected features and must never be auto-accepted.
    """
    import numpy as np
    from PIL import Image
    from scipy import ndimage

    prior = np.asarray(reference.convert('L').resize(mask.size, Image.Resampling.LANCZOS)) < 220
    if _border(prior).mean() > 0.1 or not prior.any():
        return None
    labels, count = ndimage.label(prior, structure=np.ones((3, 3), dtype=bool))
    if not count:
        return None
    sizes = np.bincount(labels.ravel())
    sizes[0] = 0
    solid = ndimage.binary_fill_holes(labels == sizes.argmax())
    within = ndimage.distance_transform_edt(~solid) <= 0.0075 * max(mask.size)
    candidate = (np.asarray(mask.convert('L')) > 127) & within
    return Image.fromarray(np.where(candidate, 255, 0).astype(np.uint8))


def clip_extraneous_ink(image, prepared):
    """White out ground shadow drawn outside the object the model was given.

    *prepared* is the exact engraving input, so detached parts and openings that
    exist there are kept. Only the area around large extraneous drawing is trimmed.
    When too much ink lies outside, the drawing is a different shape: it is left
    unchanged and reported for review. Also returns the object's safe interior.
    """
    import numpy as np
    from PIL import Image
    from scipy import ndimage

    rgb = np.array(image.convert("RGB"))
    ink = np.asarray(image.convert("L")) < 200
    distance, depth = _distance_to_object(prepared, image.size)
    longest = max(image.size)
    extraneous = ink & (distance > _WIDE_MARGIN * longest)
    fraction = float(extraneous.sum() / max(1, ink.sum()))
    stats = {"extraneous_ink_fraction": round(fraction, 4), "clipped": False, "differs_from_preparation": False}
    interior = depth > _INTERIOR_DEPTH * longest
    if _border(depth > 0).mean() > 0.1:
        interior = None  # The preparation has a backdrop, so its extent is not the object's.
    if not depth.any() or fraction > _MAX_EXTRANEOUS:
        stats["differs_from_preparation"] = True
        interior = None
    elif fraction >= _MIN_EXTRANEOUS:
        # Separate hatch lines form one shadow; slight outline drift elsewhere does not.
        groups, _ = ndimage.label(ndimage.distance_transform_edt(~extraneous) <= 0.006 * longest)
        amounts = np.bincount(groups[extraneous], minlength=groups.max() + 1)
        # Ground shadow lies low; larger drawing higher up is the object itself.
        object_rows = np.nonzero((depth > 0).any(axis=1))[0]
        ground = object_rows[0] + 0.65 * (object_rows[-1] - object_rows[0])
        centres = np.bincount(groups[extraneous], weights=np.nonzero(extraneous)[0],
                              minlength=len(amounts)) / np.maximum(amounts, 1)
        shadow = extraneous & ((amounts >= 0.01 * ink.sum()) & (centres > ground))[groups]
        if not shadow.any():
            return Image.fromarray(rgb), stats, interior
        nearby = ndimage.distance_transform_edt(~shadow) <= 2 * _WIDE_MARGIN * longest
        rgb[nearby & (distance > _TIGHT_MARGIN * longest)] = 255
        stats["clipped"] = True
    return Image.fromarray(rgb), stats, interior


def clean_engraving(image, prepared=None, *, white_point: int = DEFAULT_WHITE_POINT,
                    ink_levels=None, clip_to_object: bool = False):
    """Return *image* cleaned as configured, a report, and the outline guide for masking.

    The guide marks pixels known to belong to the object, or is None.
    """
    source, report, interior = image.convert("RGB"), {}, None
    if clip_to_object and prepared is not None:
        source, report["clip_to_object"], interior = clip_extraneous_ink(source, prepared)
    if ink_levels:
        # Find pale outlines before the stretch whitens them, unless the paper itself is tinted.
        pale = _ink_on_clean_paper(source, white_point)
        if pale is not None:
            interior = pale if interior is None else interior | pale
        source = neutral_ink(source, ink_levels)
        report["ink_levels"] = list(ink_levels)
    return source, report, interior


def alpha_report(image) -> dict:
    """Return validation facts about an RGBA engraving's alpha channel."""
    import numpy as np

    if image.mode != "RGBA":
        return {
            "mode": image.mode,
            "has_alpha": False,
            "corners_transparent": False,
            "alpha_extrema": None,
            "transparent_fraction": 0.0,
            "opaque_fraction": 0.0,
            "partial_fraction": 0.0,
        }

    alpha = np.asarray(image.getchannel("A"), dtype=np.uint8)
    total = int(alpha.size)
    transparent = int((alpha == 0).sum())
    opaque = int((alpha == 255).sum())
    corners = [
        int(alpha[0, 0]),
        int(alpha[0, -1]),
        int(alpha[-1, 0]),
        int(alpha[-1, -1]),
    ]
    return {
        "mode": image.mode,
        "has_alpha": True,
        "corners_transparent": all(value == 0 for value in corners),
        "alpha_extrema": [int(alpha.min()), int(alpha.max())],
        "transparent_fraction": transparent / total,
        "opaque_fraction": opaque / total,
        "partial_fraction": (total - transparent - opaque) / total,
    }


def postprocess_file(
    src_png: str | Path,
    dest_png: str | Path,
    *,
    white_point: int = DEFAULT_WHITE_POINT,
    padding_fraction: float = DEFAULT_PADDING_FRACTION,
    seal_size: int = DEFAULT_SEAL_SIZE,
    max_island_area: int = DEFAULT_MAX_ISLAND_AREA,
    boundary_unmatting: bool = True,
    ink_levels=None,
    clip_to_object: bool = False,
    prepared_png: str | Path | None = None,
) -> dict:
    """Extract alpha, clean islands, then unmatte the exterior boundary once.

    Optional *ink_levels* and *clip_to_object* act on a copy first; the raw file
    is never changed.
    """
    from PIL import Image

    dest_png = Path(dest_png)
    prepared = None
    if clip_to_object and prepared_png:
        with Image.open(prepared_png) as opened:
            prepared = opened.convert("RGB")
    with Image.open(src_png) as opened:
        source, ink_report, interior = clean_engraving(
            opened, prepared, white_point=white_point, ink_levels=ink_levels, clip_to_object=clip_to_object)
    result = white_to_alpha(source, white_point=white_point, padding_fraction=padding_fraction,
                            seal_size=seal_size, interior=interior)
    result, removed_pixels = remove_alpha_islands(result, max_island_area=max_island_area)
    result, boundary_stats = unmatte_exterior_boundary(result, enabled=boundary_unmatting)
    dest_png.parent.mkdir(parents=True, exist_ok=True)
    result.save(dest_png)

    report = alpha_report(result)
    report["path"] = str(dest_png)
    report["size"] = [result.width, result.height]
    report["island_cleanup"] = {
        "max_component_area": max_island_area,
        "removed_pixels": removed_pixels,
    }
    report["boundary_unmatting"] = boundary_stats
    report.update(ink_report)
    return report
