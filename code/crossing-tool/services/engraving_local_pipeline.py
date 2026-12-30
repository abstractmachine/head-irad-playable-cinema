"""Orchestrator for the local (offline) engraving converter.

Runs the five logical stages — evidence, repair, engrave, postprocess,
validate — and writes a complete, inspectable run record.

Two guarantees this module is responsible for:

- **Inputs are never written to.** Everything is produced in a reserved
  generation attempt directory; registered source silhouettes are read-only.
- **One model per run.**  :class:`LocalEngravingModel` is constructed once by
  :func:`convert_batch` and passed to every object, so a batch never reloads
  the 20B transformer per item.
"""

from __future__ import annotations

import hashlib
import json
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from tool.project_access import project_operation

from services.engraving_local_config import CONFIG_SCHEMA_VERSION, canonical_mode, resolve_config
from services.engraving_local_paths import (
    LOCAL_ENGRAVING_SCHEMA_VERSION,
)

_HASH_CHUNK = 1 << 20


class EngravingRunError(RuntimeError):
    """Raised when a run cannot be completed."""


def _sha256(path: str | Path) -> str | None:
    path = Path(path)
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(_HASH_CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _environment() -> dict:
    from services.engraving_local_model import describe_device

    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "device": describe_device(),
    }


def _write_json(path: Path, payload: dict) -> None:
    from data.annotate import atomic_write_text

    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def style_reference(project, config):
    """Return the configured style image only when its bytes match the config."""
    from data.resource_locations import project_file

    style = config["engrave"].get("style_reference")
    if not style or not config["engrave"]["enabled"]:
        return None
    path = project_file(project, style["path"])
    actual = _sha256(path)
    if actual != style["sha256"]:
        raise ValueError(f"Style reference {style['path']} has SHA-256 {actual}, not the configured digest")
    return path


def retained_preparation(project, registry, instance_id, config):
    """Authenticate the reviewed preparation to engrave: a retained run's, or a supplied image."""
    from data import resource_locations as locations
    from services.resource_publication import read_generation_run

    supplied = (config["repair"].get("preparation_images") or {}).get(instance_id)
    if supplied:
        from PIL import Image

        path = locations.project_file(project, supplied["path"])
        if _sha256(path) != supplied["sha256"]:
            raise ValueError(f"Supplied preparation {supplied['path']} does not match its configured digest")
        with Image.open(path) as opened:
            if opened.format != "PNG" or opened.size != (config["evidence"]["working_size"],) * 2:
                raise ValueError("Supplied preparation must be a PNG on the square working canvas")
        return {"path": path, "source_sha256": None,
                "provenance": {key: supplied[key] for key in ("path", "sha256", "origin")}}
    number = (config["repair"].get("reuse_runs") or {}).get(instance_id)
    if number is None:
        return None
    binding = locations.registered_instance(project, registry, instance_id)
    row = next((run for run in binding.get("runs", [])
                if run["provider"] == "local" and run["number"] == number), None)
    if row is None:
        raise ValueError(f"No local run {number} for {instance_id}")
    if row["mode"] != canonical_mode(config):
        raise ValueError("Reused preparation belongs to a different evidence mode")
    _, payload, artifacts = read_generation_run(project, row)
    name = next((name for name in ("01-repair.png", "02-reconstruction.png") if name in artifacts), None)
    if name is None:
        raise ValueError(f"Local run {number} retains no preparation")
    record = json.loads(artifacts["provider-run.json"].read_text(encoding="utf-8"))
    original = next((stage for stage in record.get("stages", []) if stage["stage"] in ("repair", "reconstruct")), {})
    return {
        "path": artifacts[name], "source_sha256": payload["source"]["image_sha256"],
        "provenance": {"number": number, "run_sha256": row["run_sha256"],
                       "sha256": payload["artifacts"][name],
                       "prompt": original.get("prompt"), "settings": original.get("settings")},
    }


def _report_departure(verdict, alpha_stats):
    """Ask for human review when the engraving is not the prepared object."""
    if (alpha_stats.get("clip_to_object") or {}).get("differs_from_preparation"):
        verdict.setdefault("evidence_review_reasons", []).append(
            "the engraving's shape differs from its preparation; compare them before use")


@project_operation
def convert_one(project_path: str | Path, source_json: str | Path, *, config: dict | None=None, model=None, seed: int | None=None, force: bool=False, output_png: str | Path | None=None, registry=None, instance_id=None, approved: bool=False, publish_selected: bool=False, expected_revision: int=0, progress=None, on_state=None, batch_context=None) -> dict:
    """Convert one silhouette into an isolated engraving and return the run record.

    When *model* is ``None`` a pipeline is loaded for this single conversion and
    released afterwards.  Batch callers should pass a shared model instead.
    """
    if not registry:
        raise ValueError('Canonical resource operation requires a registry')
    def report(message):
        if progress:
            progress(message)

    report("Evidence: resolving source silhouette and shot frame")
    from services.engraving_local_alpha import postprocess_file, white_to_alpha
    from services.engraving_local_evidence import assemble_evidence
    from services.engraving_local_model import LocalEngravingModel
    from services.engraving_local_stages import run_engrave, run_repair
    from services.engraving_local_validate import validate_result
    project_path = Path(project_path)
    source_json = Path(source_json)
    from services.resource_resolution import resolve_source_silhouette
    source = resolve_source_silhouette(project_path, source_json, registry=registry, instance_id=instance_id)
    source_json = source['metadata']
    from data.resource_storage import ResourceStore
    store = ResourceStore(project_path, registry, approved=approved)
    if source['layout'] != 'media-first-v1' or output_png is not None:
        raise ValueError('Registered conversion requires a canonical silhouette and run-owned output')
    config = config or resolve_config()
    seed = int(config['run']['seed'] if seed is None else seed)
    record = source['record']
    mode = canonical_mode(config)
    style = style_reference(project_path, config)
    preparation = retained_preparation(project_path, store.registry, source['instance_id'], config)
    if preparation and preparation['source_sha256'] and preparation['source_sha256'] != hashlib.sha256(source['image_bytes']).hexdigest():
        raise ValueError('Reused preparation was made from a different silhouette')
    reservation = None
    from data.resource_storage import create_storage_directory
    from services.engraving_local_paths import _paths_for_dir
    reservation = store.reserve_generation_run(source['instance_id'], record['field'], record['label'], 'local', mode)
    work = store.registry.parent / '.resource-attempts' / reservation['token']
    paths = _paths_for_dir(work, source_json, record)
    def checkpoint(stage, run=None):
        if on_state:
            on_state(stage, {"generation_run": reservation, "run_json": str(paths["run_json"]),
                             **(run or {})})

    try:
        checkpoint("evidence")
        create_storage_directory(project_path, work, exclusive=True)
        evidence = assemble_evidence(source_json, config, resolved_source=source, project=project_path, workdir=work)
        if style:
            retained_style = work / ('style-reference' + style.suffix.lower())
            retained_style.write_bytes(style.read_bytes())
            style = retained_style
    except Exception:
        if reservation is not None:
            store.finish_generation_attempt(reservation, 'failed')
        raise
    paths['dir'].mkdir(parents=True, exist_ok=True)
    paths['evidence_dir'].mkdir(parents=True, exist_ok=True)
    owns_model = model is None
    if owns_model:
        try:
            checkpoint("model")
            report("Loading Qwen model")
            model = LocalEngravingModel(project_path, config)
        except Exception:
            if reservation is not None:
                store.finish_generation_attempt(reservation, 'failed')
            raise
    run: dict = {'schema_version': LOCAL_ENGRAVING_SCHEMA_VERSION, 'config_schema_version': CONFIG_SCHEMA_VERSION, 'status': 'running', 'created_at': _now(), 'seed': seed, 'generation_run': reservation, 'mode': mode, 'provenance_layout': 'mode-aware', 'provenance': evidence['provenance'], 'source_json': str(source_json), 'run_json': str(paths['run_json']), 'inputs': {'silhouette_png': evidence['silhouette_png'], 'silhouette_sha256': _sha256(evidence['silhouette_png']), 'source_frame': evidence['source_frame'], 'source_frame_sha256': _sha256(evidence['source_frame']) if evidence['source_frame'] else None, 'context_frames': evidence['context_frames'], **({'frame_crop': evidence['frame_crop'], 'frame_crop_sha256': _sha256(evidence['frame_crop']['path'])} if evidence['frame_crop'] else {}), **({'style_reference': {**config['engrave']['style_reference'], 'artifact': style.name}} if style else {})}, 'coordinate_transform': evidence['transform'], 'evidence_review': evidence['review'], 'environment': _environment(), 'config': config, 'stages': []}
    started = time.time()
    peak_vram = 0
    if batch_context is not None:
        run["batch"] = batch_context
    try:
        checkpoint("evidence_ready", run)
        evidence['subject'].save(paths['evidence_subject'])
        evidence['mask'].save(paths['evidence_mask'])
        current = evidence['subject']
        if preparation:
            checkpoint("repair", run)
            origin = preparation['provenance']
            report(f"Repair: using reviewed preparation from {origin.get('path') or 'local run ' + str(origin['number'])}")
            paths['repair_png'].write_bytes(preparation['path'].read_bytes())
            from PIL import Image
            with Image.open(paths['repair_png']) as opened:
                current = opened.convert('RGB')
            run['stages'].append({'stage': 'repair', 'output': str(paths['repair_png']), 'output_sha256': _sha256(paths['repair_png']), 'output_size': list(current.size), 'reused_from': preparation['provenance']})
        elif config['repair']['enabled']:
            checkpoint("repair", run)
            report("Repair: starting")
            model.progress = (lambda message: report(f"Repair: {message}")) if progress else None
            repair = run_repair(model=model, evidence=evidence, config=config, project_path=project_path, seed=seed)
            repair['image'].save(paths['repair_png'])
            current = repair['image']
            peak_vram = max(peak_vram, repair['peak_vram_bytes'] or 0)
            run['stages'].append({'stage': 'repair', 'output': str(paths['repair_png']), 'output_sha256': _sha256(paths['repair_png']), 'output_size': list(repair['image'].size), 'seconds': repair['seconds'], 'peak_vram_bytes': repair['peak_vram_bytes'], 'reference_count': repair['reference_count'], 'references': repair['references'], 'ordered_inputs': repair['ordered_inputs'], 'settings': repair['settings'], 'prompt': repair['prompt']})
        if config['engrave']['enabled']:
            checkpoint("engrave", run)
            report("Engrave: starting")
            model.progress = (lambda message: report(f"Engrave: {message}")) if progress else None
            engrave = run_engrave(model=model, evidence=evidence, source_image=current, config=config, project_path=project_path, seed=seed, style_reference=style)
            engrave['image'].save(paths['raw_engraving_png'])
            if engrave['fitted_input']:
                engrave['fitted_input'].save(work / 'engraving-input.png')
            current = engrave['image']
            peak_vram = max(peak_vram, engrave['peak_vram_bytes'] or 0)
            run['stages'].append({'stage': 'engrave', 'output': str(paths['raw_engraving_png']), 'output_sha256': _sha256(paths['raw_engraving_png']), 'output_size': list(engrave['image'].size), 'seconds': engrave['seconds'], 'peak_vram_bytes': engrave['peak_vram_bytes'], 'ordered_inputs': engrave['ordered_inputs'], 'settings': engrave['settings'], 'prompt': engrave['prompt']})
        else:
            current.save(paths['raw_engraving_png'])
        alpha_cfg = config['alpha']
        checkpoint("postprocess", run)
        stage_started = time.monotonic()
        report("Alpha: processing exterior background")
        alpha_stats = postprocess_file(paths['raw_engraving_png'], paths['final_png'], **alpha_cfg, prepared_png=next((p for p in (work / 'engraving-input.png', paths['repair_png'], paths['evidence_subject']) if p.is_file()), None))
        run['stages'].append({'stage': 'postprocess', 'seconds': time.monotonic() - stage_started, 'output': str(paths['final_png']), 'output_sha256': _sha256(paths['final_png']), 'output_size': alpha_stats['size'], 'settings': dict(alpha_cfg), 'alpha': {k: v for k, v in alpha_stats.items() if k not in {'path', 'size'}}})
        from PIL import Image
        with Image.open(paths['final_png']) as opened:
            checkpoint("validate", run)
            stage_started = time.monotonic()
            report("Validation: checking result")
            final_rgba = opened.convert('RGBA')
            verdict = validate_result(final_rgba, evidence, alpha_stats, config)
            _report_departure(verdict, alpha_stats)
        run['stages'].append({'stage': 'validate', 'seconds': time.monotonic() - stage_started})
        run['validation'] = verdict
        run['status'] = verdict['status']
        import shutil
        shutil.copy2(paths['final_png'], paths['named_png'])
        run['outputs'] = {'repair_png': str(paths['repair_png']) if paths['repair_png'].is_file() else None, 'raw_engraving_png': str(paths['raw_engraving_png']), 'final_png': str(paths['final_png']), 'named_png': str(paths['named_png'])}
        if output_png:
            output_png = Path(output_png)
            output_png.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(paths['final_png'], output_png)
            run['outputs']['requested_png'] = str(output_png)
        run['publication'] = {'published': False, 'reason': 'publishing disabled'}
    except Exception as exc:
        if reservation is not None:
            store.finish_generation_attempt(reservation, 'failed')
        run['status'] = 'failed'
        run['error'] = f'{type(exc).__name__}: {exc}'
        run['total_seconds'] = time.time() - started
        run['peak_vram_bytes'] = peak_vram or None
        run['model'] = model.provenance() if model else None
        _write_json(paths['run_json'], run)
        if owns_model and model:
            model.release()
        raise EngravingRunError(f'{source_json}: {exc}') from exc
    run['total_seconds'] = time.time() - started
    run['peak_vram_bytes'] = peak_vram or None
    run['model'] = model.provenance()
    run['completed_at'] = _now()
    _write_json(paths['run_json'], run)
    if owns_model:
        model.release()
    model.progress = None
    from services.resource_publication import complete_registered_engraving_run
    model_info = run['model']
    generation = {'service': 'qwen-local', 'model': model_info['pipeline_repo'], 'model_version': model_info.get('model_version') or model_info['pipeline_repo'], 'seed': seed, 'prompt': json.dumps({stage['stage']: stage['prompt'] for stage in run['stages'] if 'prompt' in stage}, sort_keys=True), 'parameters': {'config': config, 'stages': [{key: stage[key] for key in ('stage', 'settings', 'alpha', 'ordered_inputs', 'reused_from') if key in stage} for stage in run['stages']], 'model': model_info}, 'software': {'python': run['environment']['python']}, 'created': run['created_at']}
    source_info = {'image_sha256': run['inputs']['silhouette_sha256'], 'mask_association': 'silhouette-alpha', 'evidence': []}
    artifacts = {'result.png': paths['final_png'], 'input.png': Path(evidence['silhouette_png']), 'provider-run.json': paths['run_json'], 'subject.png': paths['evidence_subject'], 'mask.png': paths['evidence_mask']}
    for key in ('repair_png', 'raw_engraving_png'):
        if paths[key].is_file():
            artifacts[paths[key].name] = paths[key]
    if evidence['source_frame']:
        frame = Path(evidence['source_frame'])
        source_info['evidence'].append({'media_id': record['media_id'], 'frame': record['frame'], 'image_sha256': _sha256(frame)})
        artifacts['frame.png'] = frame
    if (work / 'engraving-input.png').is_file():
        artifacts['engraving-input.png'] = work / 'engraving-input.png'
    if evidence['frame_crop']:
        artifacts['frame-crop.png'] = Path(evidence['frame_crop']['path'])
    if style:
        artifacts[style.name] = style
    report("Link: committing derived engraving" if publish_selected and run['status'] != 'rejected' else "Retaining unlinked run")
    checkpoint("retain", run)
    run['registered_run'] = complete_registered_engraving_run(project_path, registry, reservation, generation, source_info, artifacts, approved=approved, publish_selected=publish_selected, expected_revision=expected_revision, review_state='rejected' if run['status'] == 'rejected' else 'needs_review')
    checkpoint("complete", run)
    report("Complete")
    return run


@project_operation
def reprocess_one(
    project_path, source_json=None, *, instance_id=None, mode=None, config=None,
    registry=None, approved=False, publish_selected=False, expected_revision=None, progress=None,
    run_number=None,
):
    """Finish a retained raw engraving without model access.

    The linked local run is used unless *run_number* names an exact retained run
    of *instance_id*. An explicit run is never linked here; use link-run after review.
    """
    import copy
    from PIL import Image
    from data import resource_locations as locations
    from data.resource_storage import ResourceStore, create_storage_directory
    from services.engraving_local_alpha import postprocess_file
    from services.engraving_local_validate import validate_result
    from services.resource_publication import read_generation_run, complete_registered_engraving_run
    from services.resource_resolution import resolve_engraving

    def report(message):
        if progress:
            progress(message)

    project = Path(project_path).resolve()
    store = ResourceStore(project, registry, approved=approved)
    config = config or resolve_config()
    if run_number is not None and (source_json is not None or publish_selected or expected_revision is not None):
        raise ValueError("Reprocessing an explicit run requires --instance-id and never links its result")
    if source_json is not None:
        target = locations.project_file(project, source_json)
        metadata = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(metadata, dict) or not metadata.get("source_instance_id") or not metadata.get("mode"):
            raise ValueError("Reprocessing source must be a canonical engraving JSON")
        if mode is not None and mode != metadata["mode"]:
            raise ValueError("Requested mode differs from the source engraving")
        instance_id, mode = metadata["source_instance_id"], metadata["mode"]
    with store.transaction():
        if run_number is None:
            current = resolve_engraving(project, instance_id, mode or "frame", registry=registry)
        else:
            from services.resource_resolution import resolve_silhouette
            current = {**resolve_silhouette(project, instance_id, registry=registry), "revision": 0}
        if source_json is not None and target != current["metadata"]:
            raise ValueError("Reprocessing target is not the exact committed engraving")
        if expected_revision is not None and expected_revision != current["revision"]:
            raise ValueError("Reprocessing link revision conflict")
        expected_revision = current["revision"]
        selected = ({"provider": "local", "number": run_number} if run_number is not None
                    else current["record"].get("published_run") or {})
        if selected.get("provider") != "local":
            raise ValueError("Reprocessing requires a linked local engraving run")
        binding = locations.registered_instance(project, registry, current["instance_id"])
        row = next((run for run in binding.get("runs", [])
                    if run["provider"] == "local" and run["number"] == selected["number"]), None)
        if run_number is not None:
            if row is None or (mode is not None and mode != row["mode"]):
                raise ValueError(f"No local run {run_number} for {instance_id} in the requested mode")
            selected["sha256"] = row["run_sha256"]
        elif row is None or row["run_sha256"] != selected.get("sha256") or row["mode"] != current["record"]["mode"]:
            raise ValueError("Linked local run commitment is missing or inconsistent")
        report("Resolving retained raw engraving")
        run_path, payload, artifacts = read_generation_run(project, row)
        raw = artifacts.get("02-engraving-raw.png")
        if "05-engraving-raw.png" in artifacts:
            raise ValueError("This is a staged run; use 'engraving clean-engraving --from-run N --through transparency'")
        if raw is None:
            raise ValueError("Retained raw engraving 02-engraving-raw.png is unavailable; no inference fallback")
        mask = artifacts.get("mask.png") or artifacts.get("evidence-mask.png")
        if mask is None:
            raise ValueError("Retained evidence mask is unavailable for final validation")
        if "provider-run.json" not in artifacts:
            raise ValueError("Retained local provider record is unavailable for final validation")
        provider_run = json.loads(artifacts["provider-run.json"].read_text(encoding="utf-8"))
        reservation = store.reserve_generation_run(
            current["instance_id"], current["record"]["field"], current["record"]["label"],
            "local", row["mode"],
        )
    work = store.registry.parent / ".resource-attempts" / reservation["token"]
    started = time.monotonic()
    try:
        create_storage_directory(project, work, exclusive=True)
        final = work / "result.png"
        report("Alpha: reprocessing retained raw engraving")
        alpha_stats = postprocess_file(raw, final, **config["alpha"], prepared_png=next((
            artifacts[name] for name in ("engraving-input.png", "01-repair.png", "subject.png") if name in artifacts), None))
        with Image.open(mask) as opened:
            evidence_mask = opened.convert("L")
        evidence = {"mask": evidence_mask, "review": provider_run.get("evidence_review", {})}
        report("Validation: checking result")
        with Image.open(final) as opened:
            verdict = validate_result(opened.convert("RGBA"), evidence, alpha_stats, config)
        _report_departure(verdict, alpha_stats)
        processing = {
            "operation": "alpha-reprocess", "created_at": _now(),
            "source_run": {**selected, "path": str(run_path.relative_to(project))},
            "raw_sha256": payload["artifacts"]["02-engraving-raw.png"],
            "alpha_config": copy.deepcopy(config["alpha"]),
            "validation_config": copy.deepcopy(config["validate"]),
            "alpha": {key: value for key, value in alpha_stats.items() if key not in {"path", "size"}},
            "validation": verdict, "seconds": time.monotonic() - started,
        }
        generation = copy.deepcopy(payload["generation"])
        generation["parameters"]["reprocessing"] = processing
        run = {
            "status": verdict["status"], "generation_run": reservation, "mode": reservation["mode"],
            "run_json": str(work / "provider-run.json"), "outputs": {"final_png": str(final)},
            "validation": verdict, "evidence_review": evidence["review"], "reprocessing": processing,
            "total_seconds": processing["seconds"],
        }
        _write_json(Path(run["run_json"]), run)
    except Exception:
        store.finish_generation_attempt(reservation, "failed")
        raise
    # Keep every original artifact under the old immutable run; preserve copies
    # of raw/evidence in this run so later reprocessing still starts from raw.
    retained = {name: path for name, path in artifacts.items() if name not in {"result.png", "provider-run.json"}}
    retained.update({"result.png": final, "provider-run.json": Path(run["run_json"])})
    report("Link: replacing derived engraving" if publish_selected and verdict["status"] != "rejected" else "Retaining unlinked run")
    run["registered_run"] = complete_registered_engraving_run(
        project, registry, reservation, generation, payload["source"], retained, approved=approved,
        publish_selected=publish_selected and verdict["status"] != "rejected",
        expected_revision=expected_revision, review_state=verdict["status"],
    )
    run["outputs"]["final_png"] = str(run["registered_run"]["run"].parent / "result.png")
    run["run_json"] = str(run["registered_run"]["run"].parent / "provider-run.json")
    report("Complete")
    return run


@project_operation
def convert_batch(
    project_path: str | Path,
    sources: list[str | Path],
    *,
    config: dict | None = None,
    force: bool = False,
    on_result=None,
    registry=None,
    approved: bool = False,
    publish_selected: bool = False,
    expected_revision: int = 0,
    progress=None,
    manifest_path=None,
    resume=False,
    max_hours=None,
    min_free_gib=None,
    staged=False,
) -> dict:
    """Execute a fixed, durable selection; resume never discovers new sources."""
    from services.engraving_local_batch import execute_batch

    return execute_batch(
        project_path, sources, config=config, force=force, on_result=on_result,
        registry=registry, approved=approved, publish_selected=publish_selected,
        expected_revision=expected_revision, progress=progress,
        manifest_path=manifest_path, resume=resume,
        max_hours=max_hours, min_free_gib=min_free_gib, staged=staged,
    )
