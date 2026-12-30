"""Render human-review pages for batches and single runs, and record decisions.

Read-only over retained artifacts: no inference or linking. A decision on a run is
a note beside its review page; it never changes the run or any canonical link.
"""

from __future__ import annotations

import html
import json
import os
from pathlib import Path
from urllib.parse import quote

_CELL = 900
_HEAD = 44
_WHITE, _GREY, _DARK = (255, 255, 255), (150, 150, 150), (25, 25, 25)
_PANELS = (
    ("Film frame", "frame", _WHITE), ("Registered silhouette", "silhouette", _WHITE),
    ("Preparation", "preparation", _WHITE), ("Style reference", "style_reference", _WHITE),
    ("Raw engraving", "raw", _WHITE), ("Finished on white", "result", _WHITE),
    ("Finished on grey", "result", _GREY), ("Finished on dark", "result", _DARK),
    ("Orange: drawn outside the film silhouette", "reconstruction", _WHITE),
)
_CONTACT = (("Film", "frame", _WHITE), ("Silhouette", "silhouette", _WHITE), ("Preparation", "preparation", _WHITE),
            ("Orange: outside silhouette", "reconstruction", _WHITE), ("Raw", "raw", _WHITE),
            ("On white", "result", _WHITE), ("On dark", "result", _DARK))
_CONTACT_ROWS = 6
_STAGED_CONTACT = (("Cut-out", "silhouette", _WHITE), ("Reconstruction", "preparation", _WHITE),
                   ("Clean reconstruction", "clean_reconstruction", _WHITE), ("Reference", "reference", _WHITE),
                   ("Raw engraving", "raw", _WHITE), ("Clean engraving", "clean_engraving", _WHITE),
                   ("On dark", "result", _DARK))
_RED, _ORANGE, _BLUE, _VIOLET = (220, 0, 0), (255, 140, 0), (0, 110, 255), (150, 60, 200)
_DECISIONS = ("needs_review", "accepted", "rejected")


def _reconstruction(preparation, mask):
    """Tint preparation pixels beyond the registered mask, which shares its canvas.

    This shows completion, but also any drift of the drawn outline.
    """
    from PIL import Image, ImageChops, ImageFilter

    with Image.open(preparation) as opened:
        grey = opened.convert("L")
    with Image.open(mask) as opened:
        visible = opened.convert("L").resize(grey.size).filter(ImageFilter.MaxFilter(9))
    drawn = grey.point(lambda value: 255 if value < 240 else 0)
    outside = ImageChops.multiply(drawn, ImageChops.invert(visible))
    tint = Image.composite(Image.new("RGB", grey.size, (255, 120, 0)), grey.convert("RGB"),
                           outside.point(lambda value: 150 if value else 0))
    return tint.convert("RGBA")


def _paint(image, areas):
    """Return *image* paled to a backdrop with each boolean area in its colour."""
    import numpy as np
    from PIL import Image

    pixels = 255 - (255 - np.asarray(image.convert("RGB"), dtype=np.uint16)) * 45 // 100
    for area, colour in areas:
        pixels[area] = colour
    return Image.fromarray(pixels.astype(np.uint8)).convert("RGBA")


def _removed(before, after):
    """Red: drawing that the cleanup turned white."""
    import numpy as np

    if before.size != after.size:
        return None
    old, new = (np.asarray(image.convert("L")).astype(int) for image in (before, after))
    return _paint(before, [((new - old > 8) & (new >= 250), _RED)])


def _engraving_cleanup(raw, clean, reference):
    """Red: ink removed. Orange: ink kept although it lies outside the Reference object."""
    import numpy as np
    from services.engraving_local_alpha import _TIGHT_MARGIN, _distance_to_object

    if raw.size != clean.size:
        return None
    ink = np.asarray(raw.convert("L")) < 200
    removed = ink & (np.asarray(clean.convert("L")) >= 250)
    outside, _ = _distance_to_object(reference, raw.size)
    return _paint(raw, [(ink & ~removed & (outside > _TIGHT_MARGIN * max(raw.size)), _ORANGE), (removed, _RED)])


def _mask_view(clean, mask):
    """Violet: transparent exterior. Blue: large blank areas kept as part of the object."""
    import numpy as np
    from scipy import ndimage

    if clean.size != mask.size:
        return None, 0
    inside = np.asarray(mask.convert("L")) > 127
    blank = inside & (np.asarray(clean.convert("L")) >= 242)
    reach = 0.012 * max(clean.size)
    core = ndimage.distance_transform_edt(blank) > reach
    _, count = ndimage.label(core)
    large = blank & (ndimage.distance_transform_edt(~core) <= reach) if count else blank & False
    return _paint(clean, [(~inside, _VIOLET), (large, _BLUE)]), count


def _staged_panels(files):
    """Return ``stage -> [(label, image or None, background)]`` for the retained *files*."""
    from PIL import Image

    def load(name):
        if name not in files:
            return None
        with Image.open(files[name]) as opened:
            return opened.convert("RGBA")

    cutout, frame, crop, film_mask = (load(name) for name in ("01-cutout.png", "01-frame.png", "frame-crop.png", "mask.png"))
    reconstruction, clean, reference, raw, engraving, mask, result = (load(name) for name in (
        "02-reconstruction.png", "03-reconstruction-clean.png", "04-reference.png", "05-engraving-raw.png",
        "06-engraving-clean.png", "07-foreground-mask.png", "08-engraving.png"))
    style = load(next((name for name in files if name.startswith("style-reference.")), ""))
    marked, blanks = _mask_view(engraving, mask) if engraving and mask else (None, 0)
    proposal = load('07-foreground-proposal.png')
    proposed_view, _ = _mask_view(engraving, proposal) if engraving and proposal else (None, 0)
    context = []
    if '01-frame-evidence.json' in files:
        rows = json.loads(files['01-frame-evidence.json'].read_text(encoding='utf-8'))
        for row in rows:
            if row.get('artifact') in files:
                label = f"{row['relation']} shot, {row['kind']}, frame {row['frame']}"
                context.append((label, load(row['artifact']), _WHITE))
                if row.get('crop_artifact') in files:
                    context.append((label + ' — crop using source box; check object movement',
                                    load(row['crop_artifact']), _WHITE))
    return {
        "extract": [("Film cut-out", cutout, _WHITE), ("Film frame" + (" crop (model input)" if crop else ""), crop or frame, _WHITE), *context],
        "reconstruct": [("Reconstruction", reconstruction, _WHITE),
                        ("Orange: outside the film cut-out (completion, drift or shadow)", _reconstruction(
                            files["02-reconstruction.png"], files["mask.png"]) if reconstruction and film_mask else None, _WHITE)],
        "clean-reconstruction": [("Clean reconstruction", clean, _WHITE), ("Red: removed by this cleanup",
                                 _removed(reconstruction, clean) if reconstruction and clean else None, _WHITE)],
        "reference": [("Reference (input to Engrave)", reference, _WHITE)],
        "engrave": [("Raw engraving", raw, _WHITE), ("Style Reference (line technique only)", style, _WHITE)],
        "clean-engraving": [("Clean engraving", engraving, _WHITE), ("Red: removed. Orange: kept outside the object",
                            _engraving_cleanup(raw, engraving, reference) if raw and engraving and reference else None, _WHITE)],
        "segment": [("Foreground mask used", mask, _GREY),
                    (f"Violet: transparent. Blue: {blanks} large blank area(s) kept", marked, _WHITE),
                    ("Reference-guided proposal, not applied", proposal, _GREY),
                    ("Proposal: violet would become transparent; inspect for lost parts", proposed_view, _WHITE)],
        "transparency": [("Final on white", result, _WHITE), ("Final on dark", result, _DARK)],
    }


def _staged_sheet(files, facts, target, font):
    """Write every stage of one run on a single sheet."""
    import textwrap

    from PIL import Image, ImageDraw

    cells = [cell for panels in _staged_panels(files).values() for cell in panels]
    columns, size = 4, 700
    rows = -(-(len(cells) + 1) // columns)
    sheet = Image.new("RGB", (size * columns, (size + _HEAD) * rows), _WHITE)
    draw = ImageDraw.Draw(sheet)
    for position, (label, image, background) in enumerate(cells):
        x, y = position % columns * size, position // columns * (size + _HEAD)
        draw.text((x + 10, y + 8), label if image else f"{label}: not kept", fill="black", font=font)
        if image:
            sheet.paste(_tile(image, background, size), (x, y + _HEAD))
    x, y = len(cells) % columns * size, len(cells) // columns * (size + _HEAD)
    text = "\n".join(part for line in facts for part in textwrap.wrap(line, 60))
    draw.multiline_text((x + 20, y + _HEAD), text, fill="black", font=font, spacing=8)
    sheet.save(target)


def _review_folder(project, instance_id, number):
    return Path(project) / "outputs/engravings/reviews" / instance_id.replace("#", "-") / f"run-{number:03d}"


def recorded_decisions(project, instance_id, number):
    """Return the human decisions recorded for one retained run, oldest first."""
    path = _review_folder(project, instance_id, number) / "decisions.json"
    return json.loads(path.read_text(encoding="utf-8"))["decisions"] if path.is_file() else []


def record_decision(project, loaded, instance_id, state, note=None):
    """Append an explicit human decision on a completed run; earlier ones are kept."""
    from services.engraving_local_pipeline import _now, _write_json

    if state not in _DECISIONS:
        raise ValueError(f"Decision must be one of: {', '.join(_DECISIONS)}")
    if loaded["row"]["state"] != "complete":
        raise ValueError("Only a completed run can receive a decision")
    number = loaded["number"]
    path = _review_folder(project, instance_id, number) / "decisions.json"
    decisions = [*recorded_decisions(project, instance_id, number), {
        "at": _now(), "state": state, "note": note, "run_sha256": loaded["row"]["run_sha256"],
        "completed_through": loaded["record"].get("completed_through")}]
    _write_json(path, {"instance_id": instance_id, "provider": "local", "number": number,
                       "notice": "A decision on this retained run only. It does not link or change anything.",
                       "decisions": decisions})
    return path


def _stage_status(stage, number):
    if stage["status"] == "not retained":
        return "Not kept"
    text = {"ran": "Ran", "supplied": "Supplied image, not generated", "older run": "From an older run"}[stage["status"]]
    if stage.get("reused_from"):
        text = "Reused reviewed image, not generated"
    made = stage.get("made_in_run")
    return text + (f" in run {made}" if made not in (None, number) else "")


def _stage_details(stage):
    lines = [stage["note"]] if stage.get("note") else []
    if stage.get('ordered_inputs'):
        lines.append('Model inputs: ' + '; '.join(f"Picture {row['picture']}: {row['role']} ({row['artifact']})" for row in stage['ordered_inputs']))
    for key, label in (("supplied", "Supplied"), ("reused_from", "Reused")):
        if stage.get(key):
            lines.append(f"{label}: " + ", ".join(f"{name}={stage[key][name]}" for name in ("path", "number", "note", "origin", "sha256")
                                                   if stage[key].get(name) is not None))
    if stage.get("changed_pixels") == 0:
        lines.append("This step changed nothing.")
    elif stage.get("changed_pixels"):
        lines.append(f"Changed pixels: {stage['changed_pixels']}")
    if stage.get("dark_fraction"):
        lines.append("Dark share of the canvas, before and after: {:.1%}, {:.1%}".format(*stage["dark_fraction"]))
    clipped = (stage.get("cleanup") or {}).get("clip_to_object")
    if clipped:
        lines.append(f"Ink outside the Reference object: {clipped['extraneous_ink_fraction']:.1%}. " + (
            "Too much to be a shadow: nothing was removed; compare the shapes." if clipped["differs_from_preparation"]
            else "The low outside part was removed as projected shadow." if clipped["clipped"] else "Nothing was removed."))
    if stage.get("seconds"):
        lines.append(f"Time: {stage['seconds']:.1f} s")
    if stage.get("settings"):
        lines.append("Settings: " + json.dumps(stage["settings"]))
    return lines


def render_run_review(project, loaded, instance_id):
    """Write the stage-by-stage page of one run and return its path."""

    project, number = Path(project), loaded["number"]
    page = _review_folder(project, instance_id, number) / "index.html"
    page.parent.mkdir(parents=True, exist_ok=True)
    record, panels, sections = loaded["record"], _staged_panels(loaded["files"]), []
    sources = {("extract", 0): "01-cutout.png", ("extract", 1): "frame-crop.png" if "frame-crop.png" in loaded["files"] else "01-frame.png",
               ("engrave", 1): next((name for name in loaded["files"] if name.startswith("style-reference.")), "")}
    from services.engraving_local_workflow import OUTPUT
    for position, stage in enumerate(record["stages"], 1):
        name, figures = stage["stage"], []
        for index, (label, image, background) in enumerate(panels[name]):
            if image is None:
                continue
            original = loaded["files"].get(sources.get((name, index), OUTPUT[name] if index == 0 or name == "transparency" else ""))
            if original:
                link = quote(os.path.relpath(original, page.parent))
            else:
                link = f"{position:02d}-{name}-check-{index:02d}.png"
                image.save(page.parent / link)
            figures.append(f'<figure><a href="{link}"><img loading="lazy" style="background:rgb{background}" src="{link}"></a>'
                           f"<figcaption>{html.escape(label)}</figcaption></figure>")
        lines = _stage_details(stage)
        if name == 'extract' and '01-frame-evidence.json' in loaded['files']:
            rows = json.loads(loaded['files']['01-frame-evidence.json'].read_text(encoding='utf-8'))
            lines += [f"Context unavailable: {row.get('relation', 'source')} {row.get('kind', '')}: {row['unavailable']}"
                      for row in rows if row.get('unavailable')]
            lines.append('Adjacent frames are review only. Same-shot crops reuse the source bounding box and may miss a moving object. See Reconstruct for actual model inputs.')
        details = "<br>".join(html.escape(line) for line in lines)
        prompt = (stage.get("prompt") or {}).get("prompt")
        prompt = f"<details><summary>Prompt</summary><pre>{html.escape(prompt)}</pre></details>" if prompt else ""
        sections.append(f"<h2>{position}. {stage['title']}</h2><p><b>{html.escape(_stage_status(stage, number))}</b><br>{details}</p>"
                        f"{prompt}<div>{''.join(figures)}</div>")
    decisions = recorded_decisions(project, instance_id, number)
    verdict = record.get("validation") or {}
    checks = [*(f"Automatic check failed: {text}" for text in verdict.get("automatic_failures", [])),
              *dict.fromkeys([*verdict.get("evidence_review_reasons", []), *(record.get("evidence_review") or {}).get("reasons", [])])]
    history = "".join(f"<li>{html.escape(row['at'])}: <b>{row['state']}</b> {html.escape(row['note'] or '')}</li>" for row in decisions)
    page.write_text(
        "<!doctype html><meta charset=utf-8><title>Engraving stages</title>"
        "<style>body{font:16px sans-serif;margin:2em}div{display:flex;flex-wrap:wrap;gap:1em}figure{margin:0;width:46%}"
        "img{width:100%;border:1px solid #ccc}pre{white-space:pre-wrap}</style>"
        f"<h1>{html.escape(instance_id)}, local run {number}</h1>"
        f"<p>Status: {html.escape(str(record.get('status')))}. Automatic status is not artistic approval, and nothing is linked by this page.</p>"
        f"<ul>{''.join(f'<li>{html.escape(text)}</li>' for text in checks)}</ul>{''.join(sections)}"
        "<h2>9. Review</h2><p>Compare shape, view and parts with the film. Orange may be a completed part, a drifted outline or a "
        "projected shadow; shading inside the object should stay. Blue areas may be highlights or real openings: only you can tell.</p>"
        f"<ul>{history or '<li>No decision recorded.</li>'}</ul>\n", encoding="utf-8")
    return page


def _image(item, key):
    from PIL import Image

    if key == "reconstruction":
        if not (item.get("preparation") and item.get("mask")):
            return None
        return _reconstruction(item["preparation"], item["mask"])
    if key == "frame" and item.get("frame_crop"):
        key = "frame_crop"
    if not item.get(key):
        return None
    with Image.open(item[key]) as opened:
        return opened.convert("RGBA")


def _tile(image, background, size=_CELL):
    from PIL import Image

    room = size - 20
    ratio = min(room / image.width, room / image.height)
    image = image.resize((max(1, round(image.width * ratio)), max(1, round(image.height * ratio))),
                         Image.Resampling.LANCZOS)
    tile = Image.new("RGB", (size, size), background)
    tile.paste(image, ((size - image.width) // 2, (size - image.height) // 2), image)
    return tile


def _facts(item):
    record = (item.get("input") or {}).get("source_json") or ""
    attempts = item.get("attempts") or [{}]
    number = (attempts[-1].get("reservation") or {}).get("number")
    lines = [f"{Path(record).parent.parent.name}   {item.get('instance_id')}", f"Local run: {number}",
             f"Automatic status: {item['status']} (not artistic approval)",
             f"Human decision: {item.get('human_decision', 'pending')}"]
    if item.get("completed_stages"):
        lines.append("Stages kept so far: " + ", ".join(item["completed_stages"]))
    lines += [f"Gate failed: {text}" for text in (item.get("validation") or {}).get("automatic_failures", [])]
    reasons = [*(item.get("evidence_review") or {}).get("reasons", []),
               *(item.get("validation") or {}).get("evidence_review_reasons", [])]
    lines += [f"Check: {text}" for text in dict.fromkeys(reasons)]
    return lines


def _item_sheet(item, target, font):
    import textwrap

    from PIL import Image, ImageDraw

    columns = 5
    sheet = Image.new("RGB", (_CELL * columns, (_CELL + _HEAD) * 2), _WHITE)
    draw = ImageDraw.Draw(sheet)
    for position in range(len(_PANELS) + 1):
        x, y = position % columns * _CELL, position // columns * (_CELL + _HEAD)
        if position < len(_PANELS):
            label, key, background = _PANELS[position]
            if key == "frame" and item.get("frame_crop"):
                label = "Film frame crop (model input)"
            image = _image(item, key)
            draw.text((x + 10, y + 8), label if image else f"{label}: none", fill="black", font=font)
            if image:
                sheet.paste(_tile(image, background), (x, y + _HEAD))
            continue
        lines = _facts(item) + [
            "Check: shape, view and parts against the film; completed parts plausible;",
            "wear kept, lost or invented; openings inside the outline stay opaque white."]
        text = "\n".join(part for line in lines for part in textwrap.wrap(line, 66))
        draw.multiline_text((x + 20, y + _HEAD + 20), text, fill="black", font=font, spacing=10)
    sheet.save(target)


def _contact_page(rows, target, font):
    from PIL import Image, ImageDraw

    size, left = 380, 60
    contact = _STAGED_CONTACT if rows[0][1].get("reference") else _CONTACT
    page = Image.new("RGB", (left + size * len(contact), (size + _HEAD) * len(rows)), _WHITE)
    draw = ImageDraw.Draw(page)
    for line, (index, item) in enumerate(rows):
        y = line * (size + _HEAD)
        draw.text((8, y + _HEAD), f"{index:02d}", fill="black", font=font)
        for column, (label, key, background) in enumerate(contact):
            image = _image(item, key)
            draw.text((left + column * size + 6, y + 8), label if image else f"{label}: none", fill="black", font=font)
            if image:
                page.paste(_tile(image, background, size), (left + column * size, y + _HEAD))
    page.save(target)


def render_review(manifest_path) -> list[Path]:
    """Write one sheet per finished item, contact pages and, last, an HTML index."""
    from PIL import ImageFont

    path = Path(manifest_path)
    manifest = json.loads(path.read_text(encoding="utf-8"))
    font, small = ImageFont.load_default(size=24), ImageFont.load_default(size=20)
    written, sections = [], []
    staged = manifest.get("workflow") == "staged"
    for item in manifest["items"]:
        number = ((item.get("attempts") or [{}])[-1].get("reservation") or {}).get("number")
        decided = recorded_decisions(manifest["project"], item["instance_id"], number) if number and item.get("instance_id") else []
        if decided:
            item["human_decision"] = " ".join(filter(None, (decided[-1]["state"], decided[-1]["note"])))
        if staged and not item.get("result"):
            item["completed_stages"] = list((item.get("attempts") or [{}])[-1].get("stage_seconds") or [])
    ready = [(index, item) for index, item in enumerate(manifest["items"], 1) if item.get("result")]
    for index, item in enumerate(manifest["items"], 1):
        body = "<br>".join(html.escape(line) for line in _facts(item))
        if item.get("result"):
            target = path.with_name(f"{path.stem}-review-{index:02d}.png")
            if staged:
                folder = Path(item["run_path"]).parent
                _staged_sheet({entry.name: entry for entry in folder.glob("*.png")}, _facts(item), target, font)
            else:
                _item_sheet(item, target, font)
            written.append(target)
            links = " · ".join(
                f'<a href="{quote(os.path.relpath(item[key], path.parent))}">{key}</a>'
                for key in ("silhouette", "preparation", "clean_reconstruction", "reference", "raw",
                            "clean_engraving", "foreground_mask", "result") if item.get(key))
            body += f'<br>{links}<br><a href="{target.name}"><img loading="lazy" src="{target.name}"></a>'
        else:
            error = (item.get("attempts") or [{}])[-1].get("error")
            body += f"<br>{html.escape(error)}" if error else ""
        sections.append(f"<h2>{index:02d}</h2><p>{body}</p>")
    contacts = []
    for start in range(0, len(ready), _CONTACT_ROWS):
        target = path.with_name(f"{path.stem}-contact-{start // _CONTACT_ROWS + 1:02d}.png")
        _contact_page(ready[start:start + _CONTACT_ROWS], target, small)
        contacts.append(target)
    pages = "".join(f'<a href="{page.name}"><img loading="lazy" src="{page.name}"></a>' for page in contacts)
    index_page = path.with_name(f"{path.stem}-index.html")
    index_page.write_text(
        "<!doctype html><meta charset=utf-8><title>Engraving review</title>"
        "<style>body{font:16px sans-serif;margin:2em}img{max-width:100%;border:1px solid #ccc}</style>"
        f"<h1>Engraving review: {len(ready)} of {len(manifest['items'])} finished ({html.escape(manifest['state'])})</h1>"
        "<p>Unreviewed. Automatic status is not artistic approval, and nothing here is linked by this page.</p>"
        f"<h2>Contact sheets</h2>{pages}{''.join(sections)}\n", encoding="utf-8")
    return [*written, *contacts, index_page]
