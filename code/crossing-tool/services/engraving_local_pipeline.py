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
    is_complete,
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


@project_operation
def convert_one(project_path: str | Path, source_json: str | Path, *, config: dict | None=None, model=None, seed: int | None=None, force: bool=False, output_png: str | Path | None=None, registry=None, instance_id=None, approved: bool=False, publish_selected: bool=False, expected_revision: int=0, progress=None) -> dict:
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
    reservation = None
    from data.resource_storage import create_storage_directory
    from services.engraving_local_paths import _paths_for_dir
    reservation = store.reserve_generation_run(source['instance_id'], record['field'], record['label'], 'local', mode)
    work = store.registry.parent / '.resource-attempts' / reservation['token']
    paths = _paths_for_dir(work, source_json, record)
    if is_complete(paths) and (not force):
        existing = json.loads(paths['run_json'].read_text(encoding='utf-8'))
        existing['reused_cache'] = True
        if config['run'].get('publish', True) and (not (existing.get('publication') or {}).get('published')):
            from services.engraving_local_publish import publish_run
            existing['publication'] = publish_run(project_path, existing, config, registry=registry)
            _write_json(paths['run_json'], existing)
        return existing
    try:
        create_storage_directory(project_path, work, exclusive=True)
        evidence = assemble_evidence(source_json, config, resolved_source=source, project=project_path, workdir=work)
    except Exception:
        if reservation is not None:
            store.finish_generation_attempt(reservation, 'failed')
        raise
    paths['dir'].mkdir(parents=True, exist_ok=True)
    paths['evidence_dir'].mkdir(parents=True, exist_ok=True)
    owns_model = model is None
    if owns_model:
        try:
            report("Loading Qwen model")
            model = LocalEngravingModel(project_path, config)
        except Exception:
            if reservation is not None:
                store.finish_generation_attempt(reservation, 'failed')
            raise
    run: dict = {'schema_version': LOCAL_ENGRAVING_SCHEMA_VERSION, 'config_schema_version': CONFIG_SCHEMA_VERSION, 'status': 'running', 'created_at': _now(), 'seed': seed, 'generation_run': reservation, 'mode': mode, 'provenance_layout': 'mode-aware', 'provenance': evidence['provenance'], 'source_json': str(source_json), 'run_json': str(paths['run_json']), 'inputs': {'silhouette_png': evidence['silhouette_png'], 'silhouette_sha256': _sha256(evidence['silhouette_png']), 'source_frame': evidence['source_frame'], 'source_frame_sha256': _sha256(evidence['source_frame']) if evidence['source_frame'] else None, 'context_frames': evidence['context_frames']}, 'coordinate_transform': evidence['transform'], 'evidence_review': evidence['review'], 'environment': _environment(), 'config': config, 'stages': []}
    started = time.time()
    peak_vram = 0
    try:
        evidence['subject'].save(paths['evidence_subject'])
        evidence['mask'].save(paths['evidence_mask'])
        current = evidence['subject']
        if config['repair']['enabled']:
            report("Repair: starting")
            model.progress = (lambda message: report(f"Repair: {message}")) if progress else None
            repair = run_repair(model=model, evidence=evidence, config=config, project_path=project_path, seed=seed)
            repair['image'].save(paths['repair_png'])
            current = repair['image']
            peak_vram = max(peak_vram, repair['peak_vram_bytes'] or 0)
            run['stages'].append({'stage': 'repair', 'output': str(paths['repair_png']), 'output_sha256': _sha256(paths['repair_png']), 'output_size': list(repair['image'].size), 'seconds': repair['seconds'], 'peak_vram_bytes': repair['peak_vram_bytes'], 'reference_count': repair['reference_count'], 'references': repair['references'], 'settings': repair['settings'], 'prompt': repair['prompt']})
        if config['engrave']['enabled']:
            report("Engrave: starting")
            model.progress = (lambda message: report(f"Engrave: {message}")) if progress else None
            engrave = run_engrave(model=model, evidence=evidence, source_image=current, config=config, project_path=project_path, seed=seed)
            engrave['image'].save(paths['raw_engraving_png'])
            current = engrave['image']
            peak_vram = max(peak_vram, engrave['peak_vram_bytes'] or 0)
            run['stages'].append({'stage': 'engrave', 'output': str(paths['raw_engraving_png']), 'output_sha256': _sha256(paths['raw_engraving_png']), 'output_size': list(engrave['image'].size), 'seconds': engrave['seconds'], 'peak_vram_bytes': engrave['peak_vram_bytes'], 'settings': engrave['settings'], 'prompt': engrave['prompt']})
        else:
            current.save(paths['raw_engraving_png'])
        alpha_cfg = config['alpha']
        report("Alpha: processing exterior background")
        alpha_stats = postprocess_file(paths['raw_engraving_png'], paths['final_png'], **alpha_cfg)
        run['stages'].append({'stage': 'postprocess', 'output': str(paths['final_png']), 'output_sha256': _sha256(paths['final_png']), 'output_size': alpha_stats['size'], 'settings': dict(alpha_cfg), 'alpha': {k: v for k, v in alpha_stats.items() if k not in {'path', 'size'}}})
        from PIL import Image
        with Image.open(paths['final_png']) as opened:
            report("Validation: checking result")
            final_rgba = opened.convert('RGBA')
            verdict = validate_result(final_rgba, evidence, alpha_stats, config)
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
    generation = {'service': 'qwen-local', 'model': model_info['pipeline_repo'], 'model_version': model_info.get('model_version') or model_info['pipeline_repo'], 'seed': seed, 'prompt': json.dumps({stage['stage']: stage['prompt'] for stage in run['stages'] if 'prompt' in stage}, sort_keys=True), 'parameters': {'config': config, 'stages': [{key: stage[key] for key in ('stage', 'settings', 'alpha') if key in stage} for stage in run['stages']], 'model': model_info}, 'software': {'python': run['environment']['python']}, 'created': run['created_at']}
    source_info = {'image_sha256': run['inputs']['silhouette_sha256'], 'mask_association': 'silhouette-alpha', 'evidence': []}
    artifacts = {'result.png': paths['final_png'], 'input.png': Path(evidence['silhouette_png']), 'provider-run.json': paths['run_json'], 'subject.png': paths['evidence_subject'], 'mask.png': paths['evidence_mask']}
    for key in ('repair_png', 'raw_engraving_png'):
        if paths[key].is_file():
            artifacts[paths[key].name] = paths[key]
    if evidence['source_frame']:
        frame = Path(evidence['source_frame'])
        source_info['evidence'].append({'media_id': record['media_id'], 'frame': record['frame'], 'image_sha256': _sha256(frame)})
        artifacts['frame.png'] = frame
    report("Link: committing derived engraving" if publish_selected and run['status'] != 'rejected' else "Retaining unlinked run")
    run['registered_run'] = complete_registered_engraving_run(project_path, registry, reservation, generation, source_info, artifacts, approved=approved, publish_selected=publish_selected, expected_revision=expected_revision, review_state='rejected' if run['status'] == 'rejected' else 'needs_review')
    report("Complete")
    return run


@project_operation
def reprocess_one(
    project_path, source_json=None, *, instance_id=None, mode=None, config=None,
    registry=None, approved=False, publish_selected=False, expected_revision=None, progress=None,
):
    """Finish the linked local run's retained raw engraving without model access."""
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
    if source_json is not None:
        target = locations.project_file(project, source_json)
        metadata = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(metadata, dict) or not metadata.get("source_instance_id") or not metadata.get("mode"):
            raise ValueError("Reprocessing source must be a canonical engraving JSON")
        if mode is not None and mode != metadata["mode"]:
            raise ValueError("Requested mode differs from the source engraving")
        instance_id, mode = metadata["source_instance_id"], metadata["mode"]
    with store.transaction():
        current = resolve_engraving(project, instance_id, mode or "frame", registry=registry)
        if source_json is not None and target != current["metadata"]:
            raise ValueError("Reprocessing target is not the exact committed engraving")
        if expected_revision is not None and expected_revision != current["revision"]:
            raise ValueError("Reprocessing link revision conflict")
        expected_revision = current["revision"]
        selected = current["record"].get("published_run") or {}
        if selected.get("provider") != "local":
            raise ValueError("Reprocessing requires a linked local engraving run")
        binding = locations.registered_instance(project, registry, current["instance_id"])
        row = next((run for run in binding.get("runs", [])
                    if run["provider"] == "local" and run["number"] == selected["number"]), None)
        if row is None or row["run_sha256"] != selected.get("sha256") or row["mode"] != current["record"]["mode"]:
            raise ValueError("Linked local run commitment is missing or inconsistent")
        report("Resolving retained raw engraving")
        run_path, payload, artifacts = read_generation_run(project, row)
        raw = artifacts.get("02-engraving-raw.png")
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
            "local", current["record"]["mode"],
        )
    work = store.registry.parent / ".resource-attempts" / reservation["token"]
    started = time.monotonic()
    try:
        create_storage_directory(project, work, exclusive=True)
        final = work / "result.png"
        report("Alpha: reprocessing retained raw engraving")
        alpha_stats = postprocess_file(raw, final, **config["alpha"])
        with Image.open(mask) as opened:
            evidence_mask = opened.convert("L")
        evidence = {"mask": evidence_mask, "review": provider_run.get("evidence_review", {})}
        report("Validation: checking result")
        with Image.open(final) as opened:
            verdict = validate_result(opened.convert("RGBA"), evidence, alpha_stats, config)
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
) -> dict:
    """Convert many silhouettes with one shared model instance.

    *on_result* is called as ``on_result(index, total, source, run, error)``
    after each item so callers can report progress without this module owning
    any presentation.
    """
    from services.engraving_local_model import LocalEngravingModel

    project_path = Path(project_path)
    config = config or resolve_config()
    total = len(sources)
    from data.resource_storage import ResourceStore
    ResourceStore(project_path, registry, approved=approved)
    from services.resource_resolution import resolve_source_silhouette
    for source_path in sources:
        resolve_source_silhouette(project_path, source_path, registry=registry)

    summary = {
        "total": total,
        "converted": 0,
        "reused": 0,
        "rejected": 0,
        "needs_review": 0,
        "failed": 0,
        "runs": [],
        "started_at": _now(),
    }

    if progress:
        progress("Loading Qwen model")
    model = LocalEngravingModel(project_path, config)
    try:
        for index, source in enumerate(sources, start=1):
            if progress:
                progress(f"Item {index}/{total}: {Path(source).parent.name}")
            error = None
            run = None
            try:
                run = convert_one(
                    project_path,
                    source,
                    config=config,
                    model=model,
                    force=force,
                    registry=registry,
                    approved=approved,
                    publish_selected=publish_selected,
                    expected_revision=expected_revision,
                    progress=progress,
                )
                if run.get("reused_cache"):
                    summary["reused"] += 1
                else:
                    summary["converted"] += 1
                status = run.get("status")
                if status in summary:
                    summary[status] += 1
                summary["runs"].append(
                    {
                        "source_json": str(source),
                        "status": status,
                        "run_json": run.get("run_json"),
                        "reused_cache": bool(run.get("reused_cache")),
                    }
                )
            except Exception as exc:
                error = exc
                summary["failed"] += 1
                summary["runs"].append(
                    {"source_json": str(source), "status": "failed", "error": str(exc)}
                )
            if on_result:
                on_result(index, total, source, run, error)
    finally:
        model.release()

    summary["completed_at"] = _now()
    return summary
