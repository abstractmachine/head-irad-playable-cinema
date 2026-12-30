"""Durable batch execution evidence, not a second resource registry.

Canonical identities, attempt ownership, recovery and artifact authentication
remain registry-owned. This manifest only freezes selection and records progress.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import shutil
import sqlite3
import time
from pathlib import Path
from uuid import uuid4

from data import resource_locations as locations
from data.resource_storage import ResourceStore, digest, registry_lock, relative_path
from services.engraving_local_config import canonical_mode, resolve_config
from services.engraving_local_pipeline import _now, _write_json
from tool.project_access import project_operation


FINISHED = ("generated", "needs_review", "rejected")
MAX_CONSECUTIVE_FAILURES = 3


def notify_batch(project, message, manifest_path):
    """Use the existing notifier, recording delivery without exposing credentials."""
    from services.notify import discord_notify

    path = Path(manifest_path)
    if not path.is_absolute():
        path = Path(project) / path
    relative = relative_path(project, path)
    if not relative.startswith("outputs/"):
        raise ValueError("Notification evidence must remain under project outputs/")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as owner:
        try:
            fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Discord notification not attempted: batch manifest is still executing")
            return False
        record = {"at": _now(), "delivered": False}
        try:
            record["delivered"] = bool(discord_notify(message, str(project)))
        except Exception as exc:
            # Credential-file and transport failures may contain a webhook URL.
            record["error_type"] = type(exc).__name__
        notification = path.with_name(path.stem + "-notification.json")
        _write_json(notification, record)
        if not record["delivered"]:
            print(f"Discord notification not delivered; see {notification}")
        return record["delivered"]


def preflight(project, config, *, require_cuda=True):
    """Check host CUDA, local model layout and storage without loading a model."""
    from services.engraving_local_config import validate_config
    from services.engraving_local_model import describe_device, validate_model

    report = {"at": _now(), "errors": [], "free_storage_bytes": shutil.disk_usage(project).free}
    try:
        validate_config(config)
        report["model_dir"] = str(validate_model(project, config))
    except (ValueError, RuntimeError) as exc:
        report["errors"].append(str(exc))
    try:
        report["device"] = describe_device()
        if require_cuda and not report["device"]["cuda_available"]:
            report["errors"].append("CUDA unavailable in this process; host/device permissions may differ")
    except (RuntimeError, OSError) as exc:
        report["errors"].append(f"CUDA probe failed: {type(exc).__name__}")
    if report["free_storage_bytes"] == 0:
        report["errors"].append("No free project storage")
    from services.engraving_local_pipeline import style_reference
    try:
        style_reference(project, config)
    except (ValueError, OSError) as exc:
        report["errors"].append(str(exc))
    report["ok"] = not report["errors"]
    return report


def read_selection(project, path):
    """Read an ordered selection file: one canonical ID per line, then free text."""
    path = Path(path)
    if not path.is_absolute() and not path.is_file():
        path = Path(project) / path
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    identities = [line.split()[0] for line in lines if line and not line.startswith("#")]
    if not identities:
        raise ValueError(f"Selection file names no instances: {path}")
    return identities


def selection_report(project, registry, identities, config):
    """Resolve sources, prompts and existing links of an exact selection without writing."""
    report = {"requested": len(identities), "eligible": 0, "already_linked": 0, "errors": []}
    if len(set(identities)) != len(identities):
        report["errors"].append("Selection contains duplicate identities")
    for identity in identities:
        try:
            source_commitment(project, registry, instance_id=identity, config=config)
            binding = locations.registered_instance(project, registry, identity)
        except (ValueError, KeyError, OSError, RuntimeError) as exc:
            report["errors"].append(f"{identity}: {type(exc).__name__}: {exc}")
            continue
        report["eligible"] += 1
        report["already_linked"] += any(row["kind"] == "engravings" and row["mode"] == canonical_mode(config)
                                        for row in binding["locations"])
    return report


def model_commitment(project, config):
    """Hash only the selected local model components, once per invocation."""
    from services.engraving_local_config import gguf_filename
    from services.engraving_local_model import validate_model

    directory = validate_model(project, config)
    selected = gguf_filename(config["model"]["transformer_backend"])
    paths = []
    for path in directory.rglob("*"):
        relative = path.relative_to(directory)
        if not path.is_file() or ".cache" in relative.parts:
            continue
        if relative.parts[0] == "transformer" and selected and path.suffix == ".safetensors":
            continue
        if path.suffix == ".gguf" and path.name != selected:
            continue
        paths.append(path)
    return {"directory": str(directory), "files": {
        str(path.relative_to(directory)): {"bytes": path.stat().st_size, "sha256": digest(path)}
        for path in sorted(paths)
    }}


def source_commitment(project, registry, source_path=None, instance_id=None, config=None):
    from services.engraving_local_evidence import assess_evidence
    from services.engraving_local_pipeline import retained_preparation
    from services.engraving_local_prompt import stage_prompt
    from services.resource_resolution import resolve_source_silhouette

    source = resolve_source_silhouette(project, source_path, registry=registry, instance_id=instance_id)
    record = source["record"]
    evidence = {"record": record, "review": assess_evidence(record, config)}
    preparation = retained_preparation(project, registry, record["instance_id"], config)
    prompts = {stage: stage_prompt(project, stage, evidence, config) for stage in ("repair", "engrave")
               if config[stage]["enabled"] and not (stage == "repair" and preparation)}
    result = {
        "instance_id": record["instance_id"], "source_json": str(source["metadata"]),
        "metadata_sha256": digest(source["metadata"]), "image": str(source["image"]),
        "image_sha256": digest(source["image"]), "revision": source["revision"], "prompts": prompts,
    }
    if preparation:
        result["preparation"] = preparation["provenance"]
    if config["evidence"]["use_source_frame"]:
        video = locations.project_file(project, Path(project) / "media/videos" / record["media_type"] / record["filename"])
        stat = video.stat()
        result["video"] = {"path": str(video), "bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns,
                           "frame": record["frame"]}
    return result


def _row(project, registry, reservation):
    with registry_lock(project, registry), sqlite3.connect(Path(registry).as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM generation_runs WHERE instance_id=? AND provider=? AND number=?",
                         (reservation["instance_id"], reservation["provider"], reservation["number"])).fetchone()
        if row is None or row["reservation"] != reservation["token"]:
            raise ValueError("Batch attempt ownership mismatch")
        return dict(row)


def _batch_context(manifest):
    return {f"{key}_sha256": hashlib.sha256(json.dumps(manifest[key], sort_keys=True).encode()).hexdigest()
            for key in ("model", "software")}


_ARTIFACTS = (("silhouette", "input.png"), ("frame", "frame.png"), ("frame_crop", "frame-crop.png"),
              ("preparation", "01-repair.png"), ("raw", "02-engraving-raw.png"), ("mask", "mask.png"),
              ("result", "result.png"))
_STAGED_ARTIFACTS = (
    ("silhouette", "01-cutout.png"), ("frame", "01-frame.png"), ("frame_crop", "frame-crop.png"),
    ("preparation", "02-reconstruction.png"), ("clean_reconstruction", "03-reconstruction-clean.png"),
    ("reference", "04-reference.png"), ("raw", "05-engraving-raw.png"), ("clean_engraving", "06-engraving-clean.png"),
    ("foreground_mask", "07-foreground-mask.png"), ("mask", "mask.png"), ("result", "08-engraving.png"))


def _authenticate(project, registry, item, manifest):
    from services.resource_publication import read_generation_run

    attempt = item["attempts"][-1]
    row = _row(project, registry, attempt["reservation"])
    path, payload, artifacts = read_generation_run(project, row)
    run = json.loads(artifacts["provider-run.json"].read_text())
    config, mode = manifest["config"], manifest["mode"]
    if run.get("batch") != _batch_context(manifest):
        raise ValueError("Completed batch model commitment mismatch")
    # JSON-normalize config tuples to their persisted representation.
    if run["config"] != json.loads(json.dumps(config)) or run["mode"] != mode:
        raise ValueError("Completed batch run config/mode mismatch")
    if payload["source_instance_id"] != item["instance_id"] or payload["source"]["image_sha256"] != item["input"]["image_sha256"]:
        raise ValueError("Completed batch run source mismatch")
    reused = next((stage["reused_from"] for stage in run["stages"] if "reused_from" in stage), None)
    if reused != item["input"].get("preparation"):
        raise ValueError("Completed batch run preparation mismatch")
    prompts = {stage["stage"]: stage["prompt"] for stage in run["stages"] if "prompt" in stage}
    if manifest.get("workflow") == "staged":
        prompts = {{"reconstruct": "repair"}.get(stage, stage): prompt for stage, prompt in prompts.items()}
    if prompts != item["input"]["prompts"]:
        raise ValueError("Completed batch run prompts mismatch")
    if attempt.get("inputs") and run["inputs"] != attempt["inputs"]:
        raise ValueError("Completed batch evidence mismatch")
    for stage in run["stages"]:
        for name, sha256 in stage.get("outputs", {}).items():
            if payload["artifacts"].get(name) != sha256:
                raise ValueError("Completed stage artifact differs from its run record")
        if "output_sha256" in stage:
            artifact = artifacts.get(Path(stage["output"]).name)
            if artifact is None and stage["stage"] == "postprocess":
                artifact = artifacts["result.png"]
            if artifact is None or digest(artifact) != stage["output_sha256"]:
                raise ValueError("Completed stage artifact differs from its run record")
    if item.get("run_sha256") and item["run_sha256"] != row["run_sha256"]:
        raise ValueError("Completed batch run commitment mismatch")
    names = _STAGED_ARTIFACTS if manifest.get("workflow") == "staged" else _ARTIFACTS
    item.update(status=run["status"], run_path=str(path), run_sha256=row["run_sha256"],
                validation=run["validation"], total_seconds=run["total_seconds"],
                stage_seconds={stage["stage"]: stage.get("seconds") for stage in run["stages"]},
                evidence_review=run["evidence_review"],
                **{key: str(artifacts[name]) if name in artifacts else None for key, name in (
                    *names, ("style_reference", next((name for name in artifacts if name.startswith("style-reference.")), None)))})
    attempt.update(status=run["status"], stage="complete", run_path=str(path))
    return run


def _run_staged(project, item, options):
    """Continue an object after the last stage any earlier attempt finished."""
    from services.engraving_local_workflow import NAMES, resumable_run, run_stages

    numbers = [attempt["reservation"]["number"] for attempt in item["attempts"] if "reservation" in attempt]
    prior = resumable_run(project, options["registry"], item["instance_id"], numbers)
    first, number = "extract", None
    if prior and prior["record"].get("batch") == options["batch_context"]:
        done = [stage["stage"] for stage in prior["record"]["stages"]]
        # A finished final stage whose run was not retained is cheap to repeat.
        first, number = NAMES[min(len(done), len(NAMES) - 1)], prior["number"]
        if options["progress"]:
            options["progress"](f"Continuing at {first}: {len(done)} finished stage(s) kept from attempt {number}")
    return run_stages(project, item["instance_id"], first=first, last=NAMES[-1], from_run=number, **options)


def _stop_reason(project, config, started, max_hours, min_free_gib, failures):
    """Return why no further item may start; the item in progress always finishes."""
    if max_hours is not None and time.time() - started >= max_hours * 3600:
        return "time limit reached"
    free = shutil.disk_usage(project).free
    if min_free_gib is not None and free < min_free_gib * (1 << 30):
        return f"free storage below {min_free_gib} GiB"
    if failures >= MAX_CONSECUTIVE_FAILURES:
        return f"{failures} consecutive item failures"
    if failures:
        report = preflight(project, config)
        if not report["ok"]:
            return "readiness lost: " + "; ".join(report["errors"])
    return None


def _save(path, manifest):
    manifest["updated_at"] = _now()
    _write_json(path, manifest)
    _write_json(path.with_name(path.stem + "-review.json"), {
        "manifest": str(path), "mode": manifest["mode"], "publish_selected": manifest["publish_selected"],
        "notice": "Automatic gates are not semantic/artistic acceptance. Use explicit link-run/review APIs after human review.",
        "workflow": manifest.get("workflow", "single-pass"),
        "items": [{key: item.get(key) for key in (
            "instance_id", "source_json", "status", "silhouette", "frame", "frame_crop", "preparation",
            "clean_reconstruction", "reference", "raw", "clean_engraving", "foreground_mask", "result", "mask", "style_reference", "run_path", "evidence_review",
            "validation", "stage_seconds", "human_decision", "attempts", "input",
        )} for item in manifest["items"]],
    })


@project_operation
def execute_batch(project_path, sources, *, config=None, force=False, on_result=None,
                  registry=None, approved=False, publish_selected=False, expected_revision=0,
                  progress=None, manifest_path=None, resume=False, max_hours=None, min_free_gib=None,
                  staged=False):
    from services.engraving_local_model import LocalEngravingModel
    from services.engraving_local_pipeline import convert_one
    from services.resource_publication import resume_registered_generation_run

    project = Path(project_path).resolve()
    store = ResourceStore(project, registry, approved=approved)
    registry = store.registry
    if resume and not manifest_path:
        raise ValueError("Resume requires an explicit batch manifest")
    if resume and force:
        raise ValueError("Resume cannot force new attempts for completed items")
    path = (Path(manifest_path) if manifest_path else
            project / "outputs/engravings/batches" / uuid4().hex / "manifest.json")
    if not path.is_absolute():
        path = project / path
    relative = relative_path(project, path)
    if not relative.startswith("outputs/") or path.suffix != ".json":
        raise ValueError("Batch manifest must be a JSON file under project outputs/")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as owner:
        try:
            fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("Batch manifest is already executing") from exc
        if resume:
            manifest = json.loads(path.read_text())
            if manifest["project"] != str(project) or manifest["registry"] != str(registry):
                raise ValueError("Batch project/registry mismatch")
            if config is not None and json.loads(json.dumps(config)) != manifest["config"]:
                raise ValueError("Resume configuration differs from the frozen batch")
            config = manifest["config"]
            if staged and manifest.get("workflow") != "staged":
                raise ValueError("This batch was not started as a staged batch")
            staged = manifest.get("workflow") == "staged"
            if publish_selected != manifest["publish_selected"] or expected_revision != manifest["expected_revision"]:
                raise ValueError("Resume publication policy differs from the frozen batch")
        else:
            if path.exists():
                raise ValueError("Batch manifest already exists; use --resume")
            config = config or resolve_config()
            if staged and not (config["repair"]["enabled"] and config["engrave"]["enabled"]):
                raise ValueError("A staged batch needs both Reconstruct and Engrave enabled")
            manifest = {
                "schema_version": 1, "project": str(project), "registry": str(registry),
                "created_at": _now(), "config": config, "mode": canonical_mode(config),
                "publish_selected": publish_selected, "expected_revision": expected_revision,
                "state": "pending", "elapsed_seconds": 0, "sessions": [],
                "items": [{"source_json": str(source), "status": "pending", "attempts": [],
                           "human_decision": "pending"} for source in sources],
                **({"workflow": "staged"} if staged else {}),
            }
        session = {"started_at": _now(), "state": "running",
                   "limits": {"max_hours": max_hours, "min_free_gib": min_free_gib}}
        session_started = time.time()
        manifest["sessions"].append(session)
        started = time.monotonic()
        model = None
        converted = reused = 0
        _save(path, manifest)
        if progress:
            progress(f"Batch manifest: {path}")
        try:
            session["stage"] = "input_authentication"
            for item in manifest["items"]:
                current = source_commitment(project, registry, item["source_json"],
                                             item.get("instance_id"), config)
                if "input" in item and current != item["input"]:
                    raise ValueError(f"Frozen input/prompts changed: {item['instance_id']}")
                item.update(instance_id=current["instance_id"], input=current, silhouette=current["image"])
                _save(path, manifest)
            identities = [item["instance_id"] for item in manifest["items"]]
            if len(set(identities)) != len(identities):
                raise ValueError("Batch selection contains duplicate canonical identities")
            manifest["state"] = "preflight"
            session["stage"] = "preflight"
            _save(path, manifest)
            session["preflight"] = preflight(project, config, require_cuda=any(
                item["status"] not in FINISHED for item in manifest["items"]))
            _save(path, manifest)
            if progress:
                progress("Preflight: " + json.dumps(session["preflight"]))
            if not session["preflight"]["ok"]:
                raise ValueError("Local batch preflight failed: " + "; ".join(session["preflight"]["errors"]))
            software = {name: digest(Path(__file__).with_name(name)) for name in (
                "engraving_local_batch.py", "engraving_local_pipeline.py", "engraving_local_model.py",
                "engraving_local_evidence.py", "engraving_local_stages.py", "engraving_local_prompt.py",
                "engraving_local_config.py", "engraving_local_alpha.py", "engraving_local_validate.py",
                "engraving_local_workflow.py",
            )}
            if "software" in manifest and manifest["software"] != software:
                raise ValueError("Frozen batch implementation changed")
            manifest["software"] = software
            session["stage"] = "model_authentication"
            _save(path, manifest)
            commitment = model_commitment(project, config)
            if "model" in manifest and manifest["model"] != commitment:
                raise ValueError("Frozen model components changed")
            manifest["model"] = commitment
            _save(path, manifest)
            for item in manifest["items"]:
                if item["status"] in FINISHED:
                    _authenticate(project, registry, item, manifest)
                    reused += 1
                elif item["attempts"] and "reservation" in item["attempts"][-1]:
                    attempt = item["attempts"][-1]
                    row = _row(project, registry, attempt["reservation"])
                    if row["state"] in ("prepared", "complete"):
                        if row["state"] == "prepared":
                            resume_registered_generation_run(project, registry, item["instance_id"],
                                                             "local", row["number"], approved=approved)
                        _authenticate(project, registry, item, manifest)
                        reused += 1
                    elif row["state"] == "reserved":
                        store.finish_generation_attempt(attempt["reservation"], "abandoned")
                        attempt["status"] = item["status"] = "interrupted"
                _save(path, manifest)
            pending = [item for item in manifest["items"] if item["status"] not in FINISHED]
            if pending:
                session["stage"] = "model_initialization"
                _save(path, manifest)
                model = LocalEngravingModel(project, config)
            manifest["state"] = "running"
            total = len(manifest["items"])
            failures = 0
            for index, item in enumerate(manifest["items"], 1):
                if item["status"] in FINISHED:
                    continue
                reason = _stop_reason(project, config, session_started, max_hours, min_free_gib, failures)
                if reason:
                    session["stop_reason"] = reason
                    if progress:
                        progress(f"Safe stop before item {index}/{total}: {reason}")
                    break
                attempt = {"started_at": _now(), "status": "running", "stage": "resolve"}
                attempt_started = time.monotonic()
                item["attempts"].append(attempt)
                item["status"] = "running"
                session["stage"] = "items"
                _save(path, manifest)

                def checkpoint(stage, run):
                    attempt.update(stage=stage, reservation=run["generation_run"],
                                   run_path=run["run_json"],
                                   stage_seconds={s["stage"]: s.get("seconds") for s in run.get("stages", [])})
                    if run.get("inputs"):
                        attempt["inputs"] = run["inputs"]
                    _save(path, manifest)

                run = error = None
                try:
                    if source_commitment(project, registry, instance_id=item["instance_id"], config=config) != item["input"]:
                        raise ValueError("Source/prompts changed after batch preflight")
                    options = {
                        "config": config, "model": model, "registry": registry, "approved": approved,
                        "publish_selected": publish_selected, "expected_revision": expected_revision,
                        "progress": progress, "on_state": checkpoint, "batch_context": _batch_context(manifest),
                    }
                    if staged:
                        run = _run_staged(project, item, options)
                    else:
                        run = convert_one(project, item["source_json"], instance_id=item["instance_id"], **options)
                    _authenticate(project, registry, item, manifest)
                    converted += 1
                    failures = 0
                except Exception as exc:
                    error = exc
                    failures += 1
                    attempt.update(status="failed", error=f"{type(exc).__name__}: {exc}")
                    item["status"] = "failed"
                except BaseException as exc:
                    attempt.update(status="interrupted", error=type(exc).__name__)
                    item["status"] = "interrupted"
                    raise
                finally:
                    attempt["finished_at"] = _now()
                    attempt["seconds"] = time.monotonic() - attempt_started
                    _save(path, manifest)
                if on_result:
                    on_result(index, total, item["source_json"], run, error)
            manifest["state"] = ("stopped" if session.get("stop_reason") else "partial" if any(
                item["status"] not in FINISHED for item in manifest["items"]) else "complete")
            session["state"] = manifest["state"]
        except BaseException as exc:
            session.update(state="interrupted" if not isinstance(exc, Exception) else "failed",
                           error=f"{type(exc).__name__}: {exc}")
            manifest["state"] = session["state"]
            for item in manifest["items"]:
                if item["status"] == "pending":
                    item["status"] = session["state"]
                    item["attempts"].append({"stage": session.get("stage"), "status": session["state"],
                                             "error": session["error"], "finished_at": _now()})
            raise
        finally:
            session.update(finished_at=_now(), seconds=time.monotonic() - started)
            manifest["elapsed_seconds"] += session["seconds"]
            _save(path, manifest)
            if model is not None:
                model.release()
        return {
            "total": len(manifest["items"]), "converted": converted, "reused": reused,
            **{state: sum(item["status"] == state for item in manifest["items"])
               for state in ("needs_review", "rejected", "failed", "interrupted", "generated", "pending")},
            "stop_reason": session.get("stop_reason"),
            "runs": manifest["items"], "manifest": str(path),
            "review": str(path.with_name(path.stem + "-review.json")),
            "total_seconds": manifest["elapsed_seconds"], "state": manifest["state"],
        }
