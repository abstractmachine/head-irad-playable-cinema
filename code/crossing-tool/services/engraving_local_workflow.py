"""Staged local engraving: run any stage from a retained earlier result.

Every invocation retains a new immutable, unlinked run through the ordinary
generation-run service. Earlier stages are carried forward as authenticated
copies, so each run is complete evidence of its own inputs. Within an attempt,
each finished stage is journaled at once; an interrupted object continues from
there instead of repeating inference.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import time
from pathlib import Path

from tool.project_access import project_operation

STAGES = {
    "extract": "Extract",
    "reconstruct": "Reconstruct",
    "clean-reconstruction": "Clean Reconstruction",
    "reference": "Reference",
    "engrave": "Engrave",
    "clean-engraving": "Clean Engraving",
    "segment": "Segment",
    "transparency": "Create Transparency",
}
NAMES = tuple(STAGES)
OUTPUT = {
    "extract": "01-cutout.png",
    "reconstruct": "02-reconstruction.png",
    "clean-reconstruction": "03-reconstruction-clean.png",
    "reference": "04-reference.png",
    "engrave": "05-engraving-raw.png",
    "clean-engraving": "06-engraving-clean.png",
    "segment": "07-foreground-mask.png",
    "transparency": "08-engraving.png",
}
FRAME, GUIDE = "01-frame.png", "06-outline-guide.png"
MODEL_STAGES = ("reconstruct", "engrave")
SUPPLIED_STAGES = ("reconstruct", "clean-reconstruction", "reference", "clean-engraving", "segment")
_PREVIOUS = {stage: NAMES[index - 1] for index, stage in enumerate(NAMES) if index}
_NEEDS = {
    "reconstruct": ("extract",), "clean-reconstruction": ("reconstruct",),
    "reference": ("clean-reconstruction",), "engrave": ("reference",),
    "clean-engraving": ("engrave", "reference"), "segment": ("clean-engraving",),
    "transparency": ("clean-engraving", "segment"),
}
_LEGACY = {
    "extract": {"01-cutout.png": "input.png", FRAME: "frame.png", "frame-crop.png": "frame-crop.png",
                "subject.png": "subject.png", "mask.png": "mask.png"},
    "reconstruct": {"02-reconstruction.png": "01-repair.png"},
    "reference": {"04-reference.png": "engraving-input.png"},
    "engrave": {"05-engraving-raw.png": "02-engraving-raw.png", "style-reference.png": "style-reference.png"},
    "transparency": {"08-engraving.png": "result.png"},
}
_LEGACY_NOTES = {
    "clean-reconstruction": "Older runs cleaned the reconstruction only while making the engraving input.",
    "reference": "The engraving input of an older run; its cleaning and tone steps ran together.",
    "clean-engraving": "Older runs cleaned the engraving only while making the final image.",
    "segment": "Older runs saved no mask.",
}


def _digest(path):
    from data.resource_storage import digest

    return digest(path)


def _legacy_stages(payload, record, artifacts, number):
    """Describe an older run in stage terms, without claiming stages it never recorded."""
    parameters = payload["generation"].get("parameters") or {}
    recorded = {row["stage"]: row for row in record.get("stages") or parameters.get("stages") or []}
    model = record.get("model") or parameters.get("model")
    source = {"extract": {}, "reconstruct": recorded.get("repair"), "engrave": recorded.get("engrave"),
              "reference": recorded.get("engrave"), "transparency": {} if "engrave" in recorded else None}
    stages = []
    for stage, title in STAGES.items():
        files = {new: artifacts[old] for new, old in _LEGACY.get(stage, {}).items() if old in artifacts}
        row = source.get(stage)
        if row is None or OUTPUT[stage] not in files:
            stages.append({"stage": stage, "title": title, "status": "not retained",
                           "note": "This older run engraved its reconstruction directly." if stage == "reference" and row
                           else _LEGACY_NOTES[stage] if stage in _LEGACY_NOTES and stage != "reference"
                           else "This run did not include this stage."})
            continue
        reused = row.get("reused_from") if stage == "reconstruct" else None
        entry = {"stage": stage, "title": title, "status": "older run", "made_in_run": number,
                 "outputs": {new: payload["artifacts"][path.name] for new, path in files.items()},
                 "original_artifacts": {new: path.name for new, path in files.items()}}
        if stage in _LEGACY_NOTES:
            entry["note"] = _LEGACY_NOTES[stage]
        if stage in MODEL_STAGES:
            entry.update({key: row[key] for key in ("seconds", "settings", "prompt", "ordered_inputs") if key in row})
            if reused:
                entry["reused_from"] = reused
            elif model:
                entry["model"] = model
        stages.append((entry, files))
    return ([row[0] if isinstance(row, tuple) else row for row in stages],
            {name: path for row in stages if isinstance(row, tuple) for name, path in row[1].items()})


@project_operation
def load_run(project, instance_id, number, *, registry=None):
    """Authenticate a retained run, or the finished stages of a failed attempt.

    Returns its run row, record, stage records and files under the stage names.
    """
    from data import resource_locations as locations
    from data.resource_storage import registry_lock
    from services.resource_publication import read_generation_run

    project = Path(project).resolve()
    locations.registered_instance(project, registry, instance_id)
    with registry_lock(project, registry), sqlite3.connect(Path(registry).as_uri() + "?mode=ro", uri=True) as database:
        database.row_factory = sqlite3.Row
        row = database.execute("SELECT * FROM generation_runs WHERE instance_id=? AND provider='local' AND number=?",
                               (instance_id, number)).fetchone()
    if row is None:
        raise ValueError(f"No local run {number} for {instance_id}")
    row = dict(row)
    if row["state"] in ("failed", "abandoned"):
        folder = Path(registry).parent / ".resource-attempts" / (row["reservation"] or "missing")
        journal = folder / "run.json"
        record = json.loads(journal.read_text(encoding="utf-8")) if journal.is_file() else {}
        if record.get("workflow") != "staged" or not record.get("stages"):
            raise ValueError(f"Local run {number} failed before finishing a reusable stage")
        files = {name: folder / name for stage in record["stages"] for name in stage.get("outputs", {})}
        commitment = {"number": number, "attempt": row["state"]}
        source_sha256, payload = record["inputs"]["cutout_sha256"], None
    elif row["state"] == "complete":
        path, payload, artifacts = read_generation_run(project, row)
        if "provider-run.json" not in artifacts:
            raise ValueError(f"Local run {number} retains no stage record")
        folder = path.parent
        record = json.loads(artifacts["provider-run.json"].read_text(encoding="utf-8"))
        commitment = {"number": number, "run_sha256": row["run_sha256"]}
        source_sha256 = payload["source"]["image_sha256"]
        if record.get("workflow") == "staged":
            files = {name: artifacts[name] for stage in record["stages"] for name in stage.get("outputs", {})}
        else:
            record["stages"], files = _legacy_stages(payload, record, artifacts, number)
    else:
        raise ValueError(f"Local run {number} is {row['state']}; it may still be running")
    for stage in record["stages"]:
        for name, sha256 in stage.get("outputs", {}).items():
            # Complete runs were just authenticated; only a failed attempt still needs hashing.
            actual = (payload["artifacts"][files[name].name] if payload
                      else _digest(files[name]) if files[name].is_file() else None)
            if actual != sha256:
                raise ValueError(f"Local run {number}: {files[name].name} differs from its stage record")
    return {"number": number, "row": row, "record": record, "folder": folder, "files": files,
            "commitment": commitment, "source_sha256": source_sha256,
            "legacy": record.get("workflow") != "staged", "payload": payload}


def resumable_run(project, registry, instance_id, numbers):
    """Return the newest of *numbers* with reusable finished stages, or None."""
    for number in reversed(numbers):
        try:
            return load_run(project, instance_id, number, registry=registry)
        except (ValueError, KeyError, OSError):
            continue
    return None


def _supplied(path, note, size, mask):
    """Load an operator-edited stage image and its provenance."""
    from PIL import Image

    path = Path(path).resolve()
    if not note or not note.strip():
        raise ValueError("A supplied image needs a note saying how it was made")
    with Image.open(path) as opened:
        if opened.format != "PNG" or opened.size != size:
            raise ValueError(f"The supplied image must be a PNG of {size[0]}x{size[1]} pixels, like the image it follows")
        if mask:
            image = opened.convert("L")
        else:
            rgba = opened.convert("RGBA")
            image = Image.new("RGB", opened.size, "white")
            image.paste(rgba, mask=rgba.getchannel("A"))
    return image, {"path": str(path), "sha256": _digest(path), "note": note.strip()}


def _configuration(instance_id, config, overrides, prior):
    from services.engraving_local_config import _deep_merge, resolve_config

    if config is None and prior:
        config = json.loads(json.dumps(prior["record"].get("config") or prior["payload"]["generation"]["parameters"]["config"]))
        # Asking for a stage again must run it, not repeat an earlier substitution.
        for key in ("preparation_images", "reuse_runs"):
            (config["repair"].get(key) or {}).pop(instance_id, None)
            if not config["repair"].get(key):
                config["repair"].pop(key, None)
    return resolve_config(None, _deep_merge(config or {}, overrides or {}))


def _generation(run, seed):
    """Describe the inference behind a run; say so plainly when there was none."""
    model = next((stage["model"] for stage in reversed(run["stages"]) if stage.get("model")), None)
    prompts = {stage["stage"]: stage["prompt"] for stage in run["stages"] if "prompt" in stage}
    name = model["pipeline_repo"] if model else "none (no inference)"
    return {
        "service": "qwen-local" if model else "crossing-local", "model": name,
        "model_version": (model or {}).get("model_version") or name, "seed": seed,
        "prompt": json.dumps(prompts, sort_keys=True) if prompts else "none (no inference)",
        "parameters": {"workflow": "staged", "config": run["config"], "model": model, "stages": [
            {key: stage[key] for key in ("stage", "status", "settings", "ordered_inputs", "supplied",
                                         "carried_from", "reused_from") if key in stage} for stage in run["stages"]]},
        "software": {"python": run["environment"]["python"]}, "created": run["created_at"],
    }


class _Attempt:
    """One reserved run: stage files, their records and the journal."""

    def __init__(self, work, run, evidence, config, project, seed, model, style, report, registry=None):
        self.work, self.run, self.evidence, self.config = work, run, evidence, config
        self.project, self.seed, self.model, self.style, self.report = project, seed, model, style, report
        self.registry = registry

    def image(self, stage):
        from PIL import Image

        with Image.open(self.work / OUTPUT[stage]) as opened:
            return opened.convert("L" if stage == "segment" else "RGB")

    def record(self, stage, outputs, inputs=(), **details):
        self.run["stages"].append({
            "stage": stage, "title": STAGES[stage], "status": "ran", "made_in_run": self.run["generation_run"]["number"],
            "inputs": {name: _digest(self.work / name) for name in inputs if (self.work / name).is_file()},
            "outputs": {name: _digest(self.work / name) for name in outputs}, **details})

    def save(self, stage, image, inputs, **details):
        image.save(self.work / OUTPUT[stage])
        self.record(stage, [OUTPUT[stage]], inputs, **details)

    def extract(self):
        for old, new in (("input.png", OUTPUT["extract"]), ("frame.png", FRAME)):
            if (self.work / old).is_file():
                (self.work / old).rename(self.work / new)
        self.evidence["silhouette_png"] = str(self.work / OUTPUT["extract"])
        if self.evidence["source_frame"]:
            self.evidence["source_frame"] = str(self.work / FRAME)
        self.evidence["subject"].save(self.work / "subject.png")
        self.evidence["mask"].save(self.work / "mask.png")
        names = [name for name in (*_LEGACY["extract"],) if (self.work / name).is_file()]
        # Context is supplementary evidence; only same-shot frames may be sent
        # to reconstruction, and only up to the explicitly configured limit.
        from services.engraving_frame_evidence import retain_frame_evidence, select_context_crops
        try:
            context = (retain_frame_evidence(self.project, self.evidence['record'], self.work, self.registry,
                                             self.config['evidence'].get('frame_crop_padding'))
                       if self.evidence.get('source_frame') else
                       [{'unavailable': 'Frame context disabled; no source frame was retained'}])
        except (ValueError, FileNotFoundError, OSError, KeyError) as exc:
            context = [{'unavailable': f'{type(exc).__name__}: {exc}'}]
        available = select_context_crops(context, self.config['evidence']['max_context_frames'],
                                         self.config['evidence'].get('context_frame_numbers'))
        self.evidence['context_frames'] = [str(self.work / name) for name in available]
        for row in context:
            row['selected_at_extract'] = row.get('relation') == 'same' and row.get('crop_artifact') in available
        (self.work / '01-frame-evidence.json').write_text(json.dumps(context, indent=2) + '\n', encoding='utf-8')
        names += ['01-frame-evidence.json', *dict.fromkeys(row['artifact'] for row in context if row.get('artifact'))]
        names += list(dict.fromkeys(row['crop_artifact'] for row in context if row.get('crop_artifact')))
        self.record("extract", names, settings=self.config["evidence"], transform=self.evidence["transform"],
                    **({"frame_crop": {key: self.evidence["frame_crop"][key] for key in ("box", "padding")}}
                       if self.evidence["frame_crop"] else {}))

    def _inference(self, stage, result, inputs):
        details = {key: result[key] for key in ("seconds", "peak_vram_bytes", "ordered_inputs", "settings", "prompt")}
        self.save(stage, result["image"], inputs, model=self.model.provenance(), **details)

    def reconstruct(self):
        from services.engraving_local_stages import run_repair

        self._inference("reconstruct", run_repair(
            model=self.model, evidence=self.evidence, config=self.config, project_path=self.project, seed=self.seed),
            ("subject.png", "frame-crop.png" if self.evidence["frame_crop"] else FRAME,
             *(Path(frame).name for frame in self.evidence.get('context_frames', []))))

    def clean_reconstruction(self):
        from services.engraving_local_stages import clean_reconstruction

        before = self.image("reconstruct")
        after = clean_reconstruction(before, self.evidence["mask"])
        self.save("clean-reconstruction", after, (OUTPUT["reconstruct"], "mask.png"),
                  settings={"operations": ["grey studio backdrop", "canvas-edge hairlines"]},
                  changed_pixels=_changed(before, after),
                  note="Projected shadows are not detected here; look for them and supply an edited image if needed.")

    def reference(self):
        from services.engraving_local_stages import make_reference

        before = self.image("clean-reconstruction")
        settings = {key: self.config["engrave"].get(key) for key in ("fit_margin_fraction", "shadow_lift")}
        after = make_reference(before, **settings)
        self.save("reference", after, (OUTPUT["clean-reconstruction"],), settings=settings,
                  changed_pixels=_changed(before, after), dark_fraction=[_dark(before), _dark(after)])

    def engrave(self):
        from services.engraving_local_stages import run_engrave

        inputs = [OUTPUT["reference"]]
        if self.style:
            retained = self.work / ("style-reference" + self.style.suffix.lower())
            retained.write_bytes(self.style.read_bytes())
            inputs.append(retained.name)
        self._inference("engrave", run_engrave(
            model=self.model, evidence=self.evidence, source_image=self.image("reference"), config=self.config,
            project_path=self.project, seed=self.seed, style_reference=self.work / inputs[1] if self.style else None,
            prepared_artifact=OUTPUT["reference"]), inputs)
        if self.style:
            stage = self.run["stages"][-1]
            stage["outputs"][inputs[1]] = stage["inputs"][inputs[1]]

    def clean_engraving(self):
        from services.engraving_local_alpha import clean_engraving

        before = self.image("engrave")
        settings = {key: self.config["alpha"].get(key) for key in ("ink_levels", "clip_to_object")}
        after, report, guide = clean_engraving(before, self.image("reference"),
                                               white_point=self.config["alpha"]["white_point"], **settings)
        self.save("clean-engraving", after, (OUTPUT["engrave"], OUTPUT["reference"]), settings=settings,
                  changed_pixels=_changed(before, after), cleanup=report)
        self.guide(guide)

    def guide(self, interior):
        """Keep the known object area that stops Segment leaking through pale outlines."""
        import numpy as np
        from PIL import Image

        if interior is not None:
            Image.fromarray(np.where(interior, 255, 0).astype(np.uint8)).save(self.work / GUIDE)
            self.run["stages"][-1]["outputs"][GUIDE] = _digest(self.work / GUIDE)

    def segment(self):
        import numpy as np
        from PIL import Image
        from services.engraving_local_alpha import foreground_mask, remove_alpha_islands, propose_reference_mask

        settings = {key: self.config["alpha"][key] for key in ("white_point", "seal_size", "max_island_area")}
        image, interior = self.image("clean-engraving"), None
        if (self.work / GUIDE).is_file():
            with Image.open(self.work / GUIDE) as opened:
                interior = np.asarray(opened.convert("L")) > 127
        rgba = image.convert("RGBA")
        rgba.putalpha(foreground_mask(image, white_point=settings["white_point"], seal_size=settings["seal_size"],
                                      interior=interior))
        rgba, removed = remove_alpha_islands(rgba, max_island_area=settings["max_island_area"])
        self.save("segment", rgba.getchannel("A"), (OUTPUT["clean-engraving"], GUIDE), settings=settings,
                  removed_island_pixels=removed,
                  note="White areas enclosed by the drawing stay part of the object, including real openings.")
        if (self.work / OUTPUT['reference']).is_file():
            proposal = propose_reference_mask(rgba.getchannel('A'), self.image('reference'))
            if proposal is not None:
                name = '07-foreground-proposal.png'
                proposal.save(self.work / name)
                self.run['stages'][-1]['outputs'][name] = _digest(self.work / name)
                self.run['stages'][-1]['inputs'][OUTPUT['reference']] = _digest(self.work / OUTPUT['reference'])
                self.run['stages'][-1]['note'] += (' A tighter reference-guided mask is retained as a proposal only; '
                    'it may remove real parts or retain shadows. Inspect it before supplying it as a mask.')

    def transparency(self):
        from services.engraving_local_alpha import alpha_report, apply_mask, unmatte_exterior_boundary
        from services.engraving_local_pipeline import _report_departure
        from services.engraving_local_validate import validate_result

        settings = {key: self.config["alpha"][key] for key in ("padding_fraction", "boundary_unmatting")}
        result = apply_mask(self.image("clean-engraving"), self.image("segment"),
                            padding_fraction=settings["padding_fraction"])
        result, boundary = unmatte_exterior_boundary(result, enabled=settings["boundary_unmatting"])
        alpha = {**alpha_report(result), "boundary_unmatting": boundary}
        self.save("transparency", result, (OUTPUT["clean-engraving"], OUTPUT["segment"]), settings=settings, alpha=alpha)
        verdict = validate_result(result, self.evidence, alpha, self.config)
        cleanup = next((stage.get("cleanup") for stage in self.run["stages"] if stage["stage"] == "clean-engraving"), None)
        _report_departure(verdict, cleanup or {})
        self.run.update(validation=verdict, status=verdict["status"])

    def supply(self, stage, image, supplied):
        self.save(stage, image, (OUTPUT[_PREVIOUS[stage]],), supplied=supplied)
        self.run["stages"][-1]["status"] = "supplied"
        if stage == "clean-engraving" and self.config["alpha"].get("clip_to_object"):
            from services.engraving_local_alpha import clip_extraneous_ink

            self.guide(clip_extraneous_ink(image, self.image("reference"))[2])

    def reuse(self, preparation):
        """Use the reconstruction a recipe names instead of making a new one."""
        from PIL import Image

        with Image.open(preparation["path"]) as opened:
            image = opened.convert("RGB")
        self.save("reconstruct", image, (), reused_from=preparation["provenance"])
        self.run["stages"][-1]["status"] = "supplied"


def _changed(before, after):
    import numpy as np

    if before.size != after.size:
        return None
    return int((np.asarray(before.convert("L")) != np.asarray(after.convert("L"))).sum())


def _dark(image):
    import numpy as np

    return round(float((np.asarray(image.convert("L")) < 64).mean()), 4)


def _carry(attempt, prior, first):
    """Copy authenticated earlier stages into this attempt."""
    for stage in prior["record"]["stages"]:
        if NAMES.index(stage["stage"]) >= NAMES.index(first):
            break
        carried = {**stage}
        if stage.get("outputs"):
            for name, sha256 in stage["outputs"].items():
                shutil.copyfile(prior["files"][name], attempt.work / name)
                if _digest(attempt.work / name) != sha256:
                    raise ValueError(f"Copy of {name} differs from run {prior['number']}")
            carried["carried_from"] = prior["commitment"]
        attempt.run["stages"].append(carried)


def _check_range(first, last, prior, image, config, preparation):
    if first not in NAMES or last not in NAMES or NAMES.index(last) < NAMES.index(first):
        raise ValueError(f"Stages run forward, in this order: {', '.join(NAMES)}")
    selected = NAMES[NAMES.index(first):NAMES.index(last) + 1]
    if (first == "extract") == bool(prior):
        raise ValueError("Extract starts from the source object; every later stage needs an earlier run")
    if image and first not in SUPPLIED_STAGES:
        raise ValueError(f"An edited image can replace only: {', '.join(SUPPLIED_STAGES)}")
    for key, stage in (("repair", "reconstruct"), ("engrave", "engrave")):
        if stage in selected and not config[key]["enabled"]:
            raise ValueError(f"The recipe disables {STAGES[stage]}; choose an earlier last stage instead")
    if prior:
        done = {stage["stage"] for stage in prior["record"]["stages"] if stage.get("outputs")}
        # An edited image replaces the drawing it follows, except where later stages still compare with it.
        needed = {"extract", *(_NEEDS[first] if not image or first in ("clean-engraving", "segment") else ())}
        # Later stages may need results from before the first one.
        for stage in selected[1:]:
            needed |= {name for name in _NEEDS[stage] if name not in selected}
        missing = [name for name in NAMES if name in needed - done]
        if missing:
            raise ValueError(f"Local run {prior['number']} keeps no {STAGES[missing[0]]} result; start at '{missing[0]}'")
        if "mask.png" not in prior["files"] or "subject.png" not in prior["files"]:
            raise ValueError(f"Local run {prior['number']} keeps no working images; start at 'extract'")
    inference = [stage for stage in selected if stage in MODEL_STAGES
                 and not (stage == first and image) and not (stage == "reconstruct" and preparation)]
    return selected, inference


def _evidence(source, config, prior, work, project):
    from PIL import Image
    from services.engraving_local_evidence import assemble_evidence, assess_evidence
    from services.engraving_frame_evidence import select_context_crops

    if not prior:
        return assemble_evidence(source["metadata"], config, resolved_source=source, project=project, workdir=work)
    images = {}
    for name in ("subject", "mask"):
        with Image.open(work / f"{name}.png") as opened:
            images[name] = opened.convert("L" if name == "mask" else "RGB")
    crop, frame = work / "frame-crop.png", work / FRAME
    context_file = work / '01-frame-evidence.json'
    context = json.loads(context_file.read_text(encoding='utf-8')) if context_file.is_file() else []
    names = select_context_crops(context, config['evidence']['max_context_frames'],
                                 config['evidence'].get('context_frame_numbers'))
    return {**images, "record": source["record"], "review": assess_evidence(source["record"], config),
            "silhouette_png": str(work / OUTPUT["extract"]), "source_frame": str(frame) if frame.is_file() else None,
            "frame_crop": {"path": str(crop)} if crop.is_file() else None,
            "context_frames": [str(work / name) for name in names]}


@project_operation
def run_stages(project_path, instance_id, *, first="extract", last=None, from_run=None, config=None, overrides=None,
               image=None, note=None, model=None, registry=None, approved=False, publish_selected=False,
               expected_revision=0, progress=None, on_state=None, batch_context=None):
    """Run *first* through *last* and retain them, with earlier stages, as a new run.

    Without *config*, a run continues with the recipe recorded in *from_run*.
    *image* replaces the first stage with an operator-edited file.
    """
    from data.resource_storage import ResourceStore, create_storage_directory
    from services.engraving_local_config import canonical_mode
    from services.engraving_local_model import LocalEngravingModel
    from services.engraving_local_pipeline import (
        EngravingRunError, _environment, _now, _write_json, retained_preparation, style_reference)
    from services.resource_publication import complete_registered_engraving_run
    from services.resource_resolution import resolve_source_silhouette
    import hashlib

    project, last = Path(project_path).resolve(), last or first
    report = progress or (lambda message: None)
    store = ResourceStore(project, registry, approved=approved)
    source = resolve_source_silhouette(project, registry=store.registry, instance_id=instance_id)
    cutout_sha256 = hashlib.sha256(source["image_bytes"]).hexdigest()
    prior = load_run(project, instance_id, from_run, registry=store.registry) if from_run is not None else None
    if prior and prior["source_sha256"] != cutout_sha256:
        raise ValueError(f"Local run {from_run} was made from a different silhouette")
    config = _configuration(instance_id, config, overrides, prior)
    mode = canonical_mode(config)
    if prior and prior["row"]["mode"] != mode:
        raise ValueError(f"Local run {from_run} used different source evidence; start at 'extract'")
    reconstructs = first in ("extract", "reconstruct") and NAMES.index(last) >= NAMES.index("reconstruct")
    preparation = (retained_preparation(project, store.registry, instance_id, config)
                   if reconstructs and not image else None)
    if preparation and preparation["source_sha256"] not in (None, cutout_sha256):
        raise ValueError("Reused preparation was made from a different silhouette")
    selected, inference = _check_range(first, last, prior, image, config, preparation)
    style = style_reference(project, config) if "engrave" in inference else None
    supplied = None
    if image:
        from PIL import Image

        size = (config["evidence"]["working_size"],) * 2
        for stage in NAMES[:NAMES.index(first)]:
            if stage != "extract" and OUTPUT[stage] in prior["files"]:
                with Image.open(prior["files"][OUTPUT[stage]]) as opened:
                    size = opened.size
        supplied = _supplied(image, note, size, first == "segment")
    seed = config["run"]["seed"]
    owns_model = model is None and bool(inference)
    if owns_model:
        model = LocalEngravingModel(project, config)

    reservation = store.reserve_generation_run(instance_id, source["record"]["field"], source["record"]["label"],
                                               "local", mode)
    work = store.registry.parent / ".resource-attempts" / reservation["token"]
    journal, started = work / "run.json", time.time()
    run = {
        "workflow": "staged", "workflow_version": 1, "status": "running", "created_at": _now(), "seed": seed,
        "generation_run": reservation, "mode": mode, "source_json": str(source["metadata"]), "run_json": str(journal),
        "requested_stages": list(selected), "from_run": prior["commitment"] if prior else None,
        "inputs": {"cutout_sha256": cutout_sha256}, "environment": _environment(), "config": config, "stages": [],
        **({"batch": batch_context} if batch_context is not None else {}),
    }

    def checkpoint(stage):
        _write_json(journal, run)
        if on_state:
            on_state(stage, run)

    current = first
    try:
        create_storage_directory(project, work, exclusive=True)
        attempt = _Attempt(work, run, None, config, project, seed, model, style, report, store.registry)
        if prior:
            _carry(attempt, prior, first)
        attempt.evidence = _evidence(source, config, prior, work, project)
        run["evidence_review"] = attempt.evidence["review"]
        for current in selected:
            checkpoint(current)
            began = time.monotonic()
            if model:
                model.progress = (lambda message, title=STAGES[current]: report(f"{title}: {message}")) if progress else None
            if supplied and current == first:
                report(f"{STAGES[current]}: using the supplied image")
                attempt.supply(current, *supplied)
            elif current == "reconstruct" and preparation:
                report(f"{STAGES[current]}: using the reviewed image named by the recipe")
                attempt.reuse(preparation)
            else:
                report(f"{STAGES[current]}: running")
                getattr(attempt, current.replace("-", "_"))()
            run["stages"][-1].setdefault("seconds", time.monotonic() - began)
            _write_json(journal, run)
        if "transparency" not in selected:
            run["status"] = "partial"
        run.update(completed_through=last, total_seconds=time.time() - started, completed_at=_now(),
                   peak_vram_bytes=max((stage.get("peak_vram_bytes") or 0 for stage in run["stages"]
                                        if stage.get("made_in_run") == reservation["number"]), default=0) or None)
        checkpoint("retain")
    except BaseException as exc:
        run.update(status="failed", error=f"{type(exc).__name__}: {exc}", failed_stage=current)
        if work.is_dir():
            _write_json(journal, run)
        # A batch resolves its own interruption on resume; a lone command has no later owner.
        if isinstance(exc, Exception) or batch_context is None:
            store.finish_generation_attempt(reservation, "failed" if isinstance(exc, Exception) else "abandoned")
        if not isinstance(exc, Exception):
            raise
        kept = [stage for stage in run["stages"] if stage.get("outputs")]
        hint = (f". Finished stages are kept; continue with --from-run {reservation['number']}" if kept else "")
        raise EngravingRunError(f"{STAGES[current]} failed for {instance_id}: {exc}{hint}") from exc
    finally:
        if model:
            model.progress = None
        if owns_model:
            model.release()

    record = source["record"]
    artifacts = {name: work / name for stage in run["stages"] for name in stage.get("outputs", {})}
    artifacts["provider-run.json"] = journal
    frame = artifacts.get(FRAME)
    source_info = {"image_sha256": cutout_sha256, "mask_association": "silhouette-alpha", "evidence": [
        {"media_id": record["media_id"], "frame": record["frame"], "image_sha256": _digest(frame)}] if frame else []}
    linking = publish_selected and run["status"] == "needs_review"
    run["registered_run"] = complete_registered_engraving_run(
        project, store.registry, reservation, _generation(run, seed), source_info, artifacts, approved=approved,
        publish_selected=linking, expected_revision=expected_revision,
        review_state="rejected" if run["status"] == "rejected" else "needs_review")
    folder = Path(run["registered_run"]["run"]).parent
    run["outputs"] = {stage["stage"]: str(folder / OUTPUT[stage["stage"]]) for stage in run["stages"] if stage.get("outputs")}
    if on_state:
        on_state("complete", run)
    report("Complete")
    return run
