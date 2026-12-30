import shutil
import json
import builtins
import sqlite3
import threading
import inspect
from argparse import Namespace
import os
from pathlib import Path
import subprocess
import sys
import asyncio
from unittest.mock import Mock
from importlib import import_module

import pytest

from tool import project_access as access


@pytest.fixture(autouse=True)
def isolated_preferences(tmp_path, monkeypatch):
    from tool import prefs

    monkeypatch.setattr(prefs, "_USER_FILE", tmp_path / "user-prefs.json")
    monkeypatch.delenv("CROSSING_PROJECT", raising=False)


def _closed(project):
    access.enroll(project, approved=True)
    with access.maintenance(project, "fixture", approved=True):
        pass


def test_legacy_admission_is_nested_and_read_only(tmp_path):
    with access.operation(tmp_path):
        with access.operation(tmp_path):
            assert list(tmp_path.iterdir()) == []
    assert access.status(tmp_path)["state"] == "legacy"


@pytest.mark.parametrize("name,arguments", [
    ("load_book", ("fixture",)),
    ("save_book", ("fixture", {})),
    ("list_books", ()),
    ("create_book", ("fixture",)),
    ("delete_book", ("fixture",)),
    ("import_pdf", ("fixture", "unused.pdf")),
])
def test_book_operations_refuse_before_io(tmp_path, name, arguments):
    from data import book

    _closed(tmp_path)
    with pytest.raises(access.MaintenanceClosed):
        getattr(book, name)(str(tmp_path), *arguments)
    assert not (tmp_path / "outputs").exists()


@pytest.mark.parametrize("module,names", [
    ("data.metadata", "set_metadata prune_metadata save_json_metadata upsert_json_record migrate_csv_to_json check_metadata_sync"),
    ("data.shotlist", "list_shotlists write_shotlist annotate_shot annotate_scene"),
    ("data.annotate", "find_latest_prompt load_system_prompt load_user_prompt load_label_list_fields write_annotation_aggregate reindex_annotations_for_merge reindex_annotations_for_split remove_file_annotations"),
    ("services.illustration_index", "invalidate_index rebuild_all query_facets query_field_counts query_shot_type_counts query_page resolve_record_destination query_untyped_records"),
    ("data.resource_locations", "project_file registered_instance current_location resolve_annotation annotation_context_token annotation_commitment annotation_artifacts"),
    ("generators.composition", "build_tableau"),
    ("generators.flipbook", "load_flipbook_data generate_flipbook_for_movie generate_flipbook_for_all_movies"),
    ("generators.mosaic", "mosaic_from_search_results build_shots_results build_scenes_results results_to_mosaic_items mosaic_pdf_from_shots mosaic_pdf_from_scenes mosaic_video_from_search_results export_frames_from_search_results"),
    ("generators.palette", "generate_palette_pdf_for_movie generate_palette_pdf_for_all_movies"),
    ("services.engraving_generate", "validate_models generate_engraving generate_openai_engraving"),
    ("services.engraving_generate_openai", "generate_engraving_openai"),
    ("services.engraving_local_pipeline", "convert_one"),
])
def test_direct_io_boundaries_refuse_before_validation(tmp_path, module, names):
    _closed(tmp_path)
    for name in names.split():
        function = getattr(import_module(module), name)
        arguments = {
            name: tmp_path if name in ("project", "project_path") else None
            for name, parameter in inspect.signature(function).parameters.items()
            if parameter.default is inspect.Parameter.empty
            and parameter.kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
        }
        with pytest.raises(access.MaintenanceClosed):
            function(**arguments)


def test_enrollment_and_persistent_inspection_ownership(tmp_path):
    assert access.enroll(tmp_path, approved=True)["state"] == "open"
    with access.operation(tmp_path):
        pass
    with access.maintenance(tmp_path, "fixture", approved=True) as owner:
        assert owner.inspect()["state"] == "maintenance"
        with pytest.raises(access.IncompleteCoverage):
            owner.require_resource_mutation()
        with pytest.raises(access.MaintenanceClosed):
            with access.operation(tmp_path):
                pytest.fail("closed project admitted")
    assert access.status(tmp_path)["state"] == "maintenance"
    with pytest.raises(access.MaintenanceError):
        owner.inspect()
    assert access.status(tmp_path)["state"] == "maintenance"


def test_lazy_enumeration_created_before_closure_cannot_start(tmp_path):
    from data.resource_locations import annotation_files

    pending = annotation_files(tmp_path, "movie")
    _closed(tmp_path)
    with pytest.raises(access.MaintenanceClosed):
        next(pending)


def test_lazy_iteration_holds_lease_until_closed(tmp_path):
    @access.project_iterator
    def rows(project):
        yield "first"
        yield "second"

    access.enroll(tmp_path, approved=True)
    iterator = rows(tmp_path)
    assert next(iterator) == "first"
    errors = []

    def request():
        try:
            with access.maintenance(tmp_path, "fixture", approved=True):
                errors.append("exclusive")
        except access.MaintenanceBusy:
            errors.append("busy")

    worker = threading.Thread(target=request)
    worker.start()
    worker.join(5)
    assert not worker.is_alive()
    assert errors == ["busy"]
    with pytest.raises(access.MaintenanceClosed):
        with access.operation(tmp_path):
            pytest.fail("paused iterator leaked authorization to its caller")
    iterator.close()
    with access.maintenance(tmp_path, "fixture", approved=True):
        pass


def test_saved_context_cannot_outlive_its_operation(tmp_path):
    from contextvars import copy_context

    access.enroll(tmp_path, approved=True)
    with access.operation(tmp_path):
        saved = copy_context()
    with access.maintenance(tmp_path, "fixture", approved=True):
        pass

    def read():
        with access.operation(tmp_path):
            pytest.fail("expired copied context authorized a new operation")

    with pytest.raises(access.MaintenanceClosed):
        saved.run(read)


def test_missing_enrolled_state_does_not_become_legacy(tmp_path):
    access.enroll(tmp_path, approved=True)
    (tmp_path / access.CONTROL / "state.json").unlink()
    with pytest.raises(access.MaintenanceError):
        with access.operation(tmp_path):
            pytest.fail("missing state admitted")


def test_original_io_exception_is_preserved(tmp_path):
    with pytest.raises(PermissionError, match="fixture"):
        with access.operation(tmp_path):
            raise PermissionError("fixture")


def test_removed_control_and_anchor_remain_enrolled(tmp_path):
    access.enroll(tmp_path, approved=True)
    shutil.rmtree(tmp_path / access.CONTROL)
    (tmp_path / access.ANCHOR).unlink()
    with pytest.raises(access.MaintenanceError, match="missing"):
        access.status(tmp_path)


def test_failed_request_write_still_closes_admission(tmp_path, monkeypatch):
    access.enroll(tmp_path, approved=True)
    original = access._write

    def fail_request(descriptor, name, value):
        if name == "request.json":
            raise OSError("fixture interrupted write")
        return original(descriptor, name, value)

    monkeypatch.setattr(access, "_write", fail_request)
    with pytest.raises(OSError, match="fixture"):
        with access.maintenance(tmp_path, "fixture", approved=True):
            pytest.fail("failed request entered")
    with pytest.raises(access.MaintenanceError):
        with access.operation(tmp_path):
            pytest.fail("failed request reopened")


def test_closed_preferences_refuse_parser_reads(tmp_path):
    from tool import prefs
    import cli

    prefs.set("path", str(tmp_path))
    _closed(tmp_path)
    with pytest.raises(access.MaintenanceClosed):
        cli.build_parser()


def test_cli_refuses_before_dispatch(tmp_path, monkeypatch):
    from tool import prefs
    import cli

    prefs.set("path", str(tmp_path))
    _closed(tmp_path)
    parser = Mock(wraps=cli.build_parser)
    monkeypatch.setattr(cli, "build_parser", parser)
    monkeypatch.setattr(sys, "argv", ["crossing", "tool", "version"])
    with pytest.raises(SystemExit, match="Project access refused"):
        cli.main()
    parser.assert_called_once_with(read_preferences=False)


@pytest.mark.parametrize("configured", [False, True])
@pytest.mark.parametrize("existing_version", [False, True])
def test_cli_path_closed_target_preserves_preferences_and_files(tmp_path, monkeypatch, configured, existing_version):
    import cli
    from tool import prefs

    target = tmp_path / "target"
    target.mkdir()
    if configured:
        current = tmp_path / "current"
        current.mkdir()
        prefs.set("path", str(current))
    if existing_version:
        (target / "preferences").mkdir()
        (target / "preferences" / "version.txt").write_text("existing\n")
    _closed(target)
    before = {path.relative_to(tmp_path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    version_read = Mock(side_effect=AssertionError("closed target version read"))
    version_write = Mock(side_effect=AssertionError("closed target version write"))
    monkeypatch.setattr(cli, "_get_data_version", version_read)
    monkeypatch.setattr(cli, "_set_data_version", version_write)
    monkeypatch.setattr(sys, "argv", ["crossing", "tool", "path", str(target)])
    with pytest.raises(SystemExit, match="Project access refused"):
        cli.main()
    assert {path.relative_to(tmp_path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()} == before
    version_read.assert_not_called()
    version_write.assert_not_called()


@pytest.mark.parametrize("version", [None, "existing"])
def test_cli_path_open_target_is_initialized_normally(tmp_path, monkeypatch, version):
    import cli
    from tool import prefs

    target = tmp_path / "target"
    target.mkdir()
    if version:
        (target / "preferences").mkdir()
        (target / "preferences" / "version.txt").write_text(version + "\n")
    monkeypatch.setattr(sys, "argv", ["crossing", "tool", "path", str(target / ".")])
    cli.main()
    assert prefs.get("path") == str(target)
    assert (target / "preferences" / "version.txt").read_text() == (version or cli._TOOL_VERSION) + "\n"
    assert access.status(target)["state"] == "open"
    assert access.canonical_registry(target) == target / access.CANONICAL_REGISTRY
    assert not (target / "data/silhouettes/catalog").exists()
    assert not (target / "data/engravings/catalog").exists()
    with access.maintenance(target, "fixture", approved=True) as owner:
        assert owner.inspect()["state"] == "maintenance"


@pytest.mark.parametrize("kind", ["missing", "file"])
def test_cli_path_invalid_target_preserves_selection(tmp_path, monkeypatch, kind):
    import cli
    from tool import prefs

    target = tmp_path / "target"
    if kind == "file":
        target.write_text("not a directory")
    monkeypatch.setattr(sys, "argv", ["crossing", "tool", "path", str(target)])
    with pytest.raises(SystemExit, match="Project access refused"):
        cli.main()
    assert prefs.get("path") is None
    assert not prefs._USER_FILE.exists()


def test_cli_path_target_lease_spans_preference_update_and_version_io(tmp_path, monkeypatch):
    import cli
    from tool import prefs

    target = tmp_path / "target"
    target.mkdir()
    access.enroll(target, approved=True)
    original_set = prefs.set
    original_read = cli._get_data_version
    outcomes = []

    def request():
        try:
            with access.maintenance(target, "fixture", approved=True):
                outcomes.append("exclusive")
        except access.MaintenanceBusy:
            outcomes.append("busy")
        except BaseException as error:
            outcomes.append(error)

    def update(key, value):
        worker = threading.Thread(target=request)
        worker.start()
        worker.join(5)
        assert not worker.is_alive()
        assert outcomes == ["busy"]
        original_set(key, value)

    def read(project):
        assert access.status(project)["state"] == "maintenance-requested"
        with access.operation(project):
            return original_read(project)

    monkeypatch.setattr(prefs, "set", update)
    monkeypatch.setattr(cli, "_get_data_version", read)
    monkeypatch.setattr(sys, "argv", ["crossing", "tool", "path", str(target)])
    cli.main()
    assert (target / "preferences" / "version.txt").read_text() == cli._TOOL_VERSION + "\n"
    with pytest.raises(SystemExit, match="Project access refused"):
        cli.main()
    with access.maintenance(target, "fixture", approved=True):
        pass


@pytest.fixture
def canonical_control(tmp_path):
    access.enroll(tmp_path, approved=True)
    return tmp_path


@pytest.fixture
def canonical_project(canonical_control):
    return canonical_control


@pytest.mark.parametrize("publication_pending", [False, True])
def test_explicit_registry_recovery_rolls_back_sqlite_without_resuming_publication(
    tmp_path, monkeypatch, capsys, publication_pending,
):
    import cli
    from data.resource_storage import RegistryRollbackRequired, ResourceStore, registry_lock
    from tool import prefs

    access.enroll(tmp_path, approved=True)
    registry = access.canonical_registry(tmp_path)
    with ResourceStore(tmp_path, registry, approved=True).transaction() as db:
        db.execute("CREATE TABLE rollback_fixture(payload)")
        db.executemany("INSERT INTO rollback_fixture VALUES(zeroblob(4096))", [()] * 120)
        if publication_pending:
            db.execute("INSERT INTO publication_operations VALUES('pending',NULL,'annotation-collection','','installing','{}')")

    subprocess.run([sys.executable, "-c", """
import os
import sqlite3
import sys
db = sqlite3.connect(sys.argv[1])
db.execute('PRAGMA cache_size=5')
db.execute('UPDATE rollback_fixture SET payload=randomblob(4096)')
os._exit(0)
""", str(registry)], check=True, timeout=10)
    journal = registry.with_name(registry.name + "-journal")
    assert journal.is_file()
    with pytest.raises(RegistryRollbackRequired, match="crossing tool recover-registry"):
        access.canonical_registry(tmp_path)
    from mcp_server import mcp_server as server
    from services.corpus_stats import get_live_project_columns

    monkeypatch.setenv("CROSSING_PROJECT", str(tmp_path))
    for media in ("movie", "gameplay"):
        for action in (server.list_silhouette_candidates, server.summarize_silhouette_catalog,
                       server.rank_silhouette_candidates):
            error = json.loads(action("hat", media_type=media))["error"]
            assert error["code"] == "ILLUSTRATION_INDEX_NOT_READY"
            assert error["details"]["physical_record_count"] is None
            assert "recover-registry" in error["message"]
        stats = json.loads(server.get_archive_stats(media))
        assert stats["silhouette_physical_index_records"] is None
        assert stats["annotated_shots"] is None
        assert "recover-registry" in stats["silhouette_index_error"]
        packet = server.get_silhouette_reference_packet(
            "tmdb_1", "tmdb_1@f000010-f000020", 12, "hat", "objects", media_type=media,
        )
        assert len(packet) == 1
        error = json.loads(packet[0])["error"]
        assert error["code"] == "ILLUSTRATION_INDEX_NOT_READY"
        assert "recover-registry" in error["message"]
    columns = {column.id: column for column in get_live_project_columns(str(tmp_path))}
    assert columns["silhouettes"].count is None
    assert "recover-registry" in columns["silhouettes"].message
    with pytest.raises(ValueError, match="approval required"):
        access.recover_registry(tmp_path)
    assert journal.is_file()

    parser = cli.build_parser(read_preferences=False)
    args = parser.parse_args(["tool", "recover-registry", "--approved-resource-edit"])
    monkeypatch.setattr(prefs, "get", lambda key, default=None: str(tmp_path) if key == "path" else default)
    if publication_pending:
        with pytest.raises(SystemExit, match="Explicit publication recovery required"):
            args.func(args)
    else:
        args.func(args)
        assert "SQLite registry rollback completed." in capsys.readouterr().out
        args.func(args)
        assert "No SQLite registry rollback needed." in capsys.readouterr().out
    assert not journal.exists()
    with registry_lock(tmp_path, registry, exclusive=True), ResourceStore(tmp_path, registry, approved=True).transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM rollback_fixture WHERE payload=zeroblob(4096)").fetchone()[0] == 120
        if publication_pending:
            assert db.execute("SELECT state FROM publication_operations WHERE operation_id='pending'").fetchone()[0] == "installing"


def _forbid_migration_imports(monkeypatch):
    original = builtins.__import__
    forbidden = {
        "services.resource_integration", "services.resource_graph", "services.resource_rename",
        "services.resource_migration", "services.migration_authorization", "services.migration_interface",
    }

    def guarded(name, globals=None, locals=None, fromlist=(), level=0):
        requested = {name, *(name + "." + item for item in fromlist or ())}
        assert requested.isdisjoint(forbidden), f"Historical import: {requested & forbidden}"
        return original(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", guarded)




def test_canonical_admission_needs_no_historical_evidence(canonical_project, monkeypatch):
    from data import resource_storage

    _forbid_migration_imports(monkeypatch)
    read = Mock(wraps=access._read)
    digest = Mock(side_effect=AssertionError("Admission authenticated resource bytes"))
    monkeypatch.setattr(access, "_read", read)
    monkeypatch.setattr(resource_storage, "digest", digest)
    with access.operation(canonical_project):
        assert access.canonical_registry(canonical_project) == canonical_project / access.CANONICAL_REGISTRY
    with access.session(canonical_project):
        assert access.status(canonical_project)["state"] == "open"
    assert {call.args[1] for call in read.call_args_list} == {
        access.ANCHOR, "state.json", access.CANONICAL_CONTEXT,
    }
    digest.assert_not_called()


@pytest.mark.parametrize("damage", [
    "missing-context", "context-project", "registry-path", "layout", "registry-inode",
    "registry-project", "storage-schema", "registry-replacement", "missing-registry", "symlink",
])
def test_canonical_binding_failures_are_rejected(canonical_project, damage):
    registry = canonical_project / access.CANONICAL_REGISTRY
    with access._root(canonical_project) as (_path, root), access._control(root) as control:
        context = access._read(control, access.CANONICAL_CONTEXT)
        if damage == "missing-context":
            (canonical_project / access.CONTROL / access.CANONICAL_CONTEXT).unlink()
        elif damage in ("context-project", "registry-path", "layout", "registry-inode"):
            key, value = {
                "context-project": ("project", str(canonical_project / "different")),
                "registry-path": ("registry", "data/indexes/different.sqlite3"),
                "layout": ("layout", "legacy-v1"),
                "registry-inode": ("registry_inode", context["registry_inode"] + 1),
            }[damage]
            access._write(control, access.CANONICAL_CONTEXT, {**context, key: value})
    if damage in ("registry-project", "storage-schema"):
        with sqlite3.connect(registry) as database:
            database.execute("UPDATE meta SET value=? WHERE key=?", (
                str(canonical_project / "different") if damage == "registry-project" else "0",
                "project" if damage == "registry-project" else "storage_schema_version",
            ))
    elif damage in ("registry-replacement", "symlink"):
        previous = registry.with_name("previous.sqlite3")
        registry.rename(previous)
        if damage == "symlink":
            registry.symlink_to(previous)
        else:
            shutil.copyfile(previous, registry)
    elif damage == "missing-registry":
        registry.unlink()
    with pytest.raises((access.MaintenanceError, ValueError, FileNotFoundError)):
        access.canonical_registry(canonical_project)


def test_canonical_nested_operations_reuse_one_lease(canonical_project, monkeypatch):
    state = Mock(wraps=access._state)
    monkeypatch.setattr(access, "_state", state)
    with access.operation(canonical_project):
        lease = access._held.get()
        with access.operation(canonical_project):
            access.canonical_registry(canonical_project)
            assert access._held.get() == lease
    assert state.call_count == 2
    assert access._held.get() == ()


def test_canonical_project_substitution_is_rejected(canonical_project):
    with access.operation(canonical_project):
        previous = canonical_project.with_name(canonical_project.name + "-previous")
        canonical_project.rename(previous)
        shutil.copytree(previous, canonical_project)
        with pytest.raises(access.MaintenanceError, match="identity|substituted"):
            with access.operation(canonical_project):
                pytest.fail("substituted canonical project reused a lease")












def _process_fixture(root, pid, arguments, cwd, parent=1):
    directory = root / str(pid)
    directory.mkdir(parents=True)
    fields = ["S", str(parent), *["0"] * 17, str(pid * 10)]
    (directory / "stat").write_text(f"{pid} (fixture) " + " ".join(fields))
    (directory / "cmdline").write_bytes(b"\0".join(argument.encode() for argument in arguments) + b"\0")
    (directory / "cwd").symlink_to(cwd, target_is_directory=True)
    return directory
















































@pytest.fixture(params=["entrypoint", "script"])
def launcher_form(request):
    return request.param




def _uv_controller_fixture(root, project, launcher_form):
    arguments = ["migration", "start", "--project", str(project)]
    command = ["crossing"] if launcher_form == "entrypoint" else ["python", "cli.py"]
    target = "/fixture/bin/crossing" if launcher_form == "entrypoint" else "cli.py"
    parent = _process_fixture(root, 123, ["uv", "run", *command, *arguments], project)
    path = parent / "stat"
    path.write_text(path.read_text().rsplit(" ", 1)[0] + " 1")
    controller = _process_fixture(root, os.getpid(), ["python3", target, *arguments],
                                  project, parent=123)
    return parent, controller




























@pytest.mark.parametrize("media_type", ["movie", "gameplay"])
def test_direct_eager_owners_refuse_closed_project(tmp_path, media_type):
    from data.metadata import get_metadata, load_json_metadata
    from data.shotlist import read_shotlist
    from services.illustration_index import load_index, rebuild_index

    _closed(tmp_path)
    operations = [
        lambda: get_metadata(tmp_path, media_type=media_type),
        lambda: load_json_metadata(project_path=tmp_path, media_type=media_type),
        lambda: read_shotlist(tmp_path, "film.mp4", media_type),
        lambda: load_index(tmp_path, "silhouettes", media_type),
        lambda: rebuild_index(tmp_path, "silhouettes", media_type),
    ]
    for operation in operations:
        with pytest.raises(access.MaintenanceClosed):
            operation()


def test_mcp_reused_request_context_is_refused(tmp_path, monkeypatch):
    from mcp_server import mcp_server as server

    monkeypatch.setenv("CROSSING_PROJECT", str(tmp_path))
    assert json.loads(server.list_movies())["ok"] is True
    _closed(tmp_path)
    result = json.loads(server.list_movies())
    assert result["ok"] is False
    assert result["error"] == "Project access refused"


def test_mcp_request_pins_admitted_project(tmp_path, monkeypatch):
    from data import metadata
    from mcp_server import mcp_server as server

    other = tmp_path / "other"
    other.mkdir()
    _closed(other)
    monkeypatch.setenv("CROSSING_PROJECT", str(tmp_path))
    original = server._ctx
    visited = []

    def switch_selection():
        monkeypatch.setenv("CROSSING_PROJECT", str(other))
        return original()

    def get_metadata(project, **kwargs):
        visited.append(project)
        return []

    monkeypatch.setattr(server, "_ctx", switch_selection)
    monkeypatch.setattr(metadata, "get_metadata", get_metadata)
    assert json.loads(server.list_movies())["ok"] is True
    assert visited == [str(tmp_path)]
    assert server._resolve_project_path() == str(other)


def test_mcp_inflight_request_holds_lease_until_response(tmp_path, monkeypatch):
    from data import metadata
    from mcp_server import mcp_server as server

    monkeypatch.setenv("CROSSING_PROJECT", str(tmp_path))
    access.enroll(tmp_path, approved=True)
    started, finish = threading.Event(), threading.Event()
    results = []

    def get_metadata(*args, **kwargs):
        started.set()
        assert finish.wait(5)
        return []

    monkeypatch.setattr(metadata, "get_metadata", get_metadata)
    worker = threading.Thread(target=lambda: results.append(server.list_movies()))
    worker.start()
    try:
        assert started.wait(5)
        with pytest.raises(access.MaintenanceBusy):
            with access.maintenance(tmp_path, "fixture", approved=True):
                pytest.fail("active MCP request did not drain")
    finally:
        finish.set()
        worker.join(5)
    assert not worker.is_alive()
    assert json.loads(results[0])["ok"] is True
    assert json.loads(server.list_movies())["ok"] is False


def test_session_does_not_authorize_new_callbacks(tmp_path):
    access.enroll(tmp_path, approved=True)
    with access.session(tmp_path):
        with pytest.raises(access.MaintenanceBusy):
            with access.maintenance(tmp_path, "fixture", approved=True):
                pytest.fail("live session did not drain")
        with pytest.raises(access.MaintenanceClosed):
            with access.operation(tmp_path):
                pytest.fail("new callback reused session authorization")
    with access.maintenance(tmp_path, "fixture", approved=True) as owner:
        assert owner.inspect()["state"] == "maintenance"


@pytest.fixture(scope="module")
def app():
    from PyQt5.QtWidgets import QApplication

    application = QApplication.instance() or QApplication([])
    yield application


def test_real_window_blocks_before_browser_and_drains_on_destroy(tmp_path, monkeypatch, app):
    from PyQt5.QtCore import QCoreApplication, QEvent
    from PyQt5.QtWidgets import QWidget
    from tool import prefs
    from visualizers.window_visualizer import WindowVisualizer

    store = {"path": str(tmp_path)}
    monkeypatch.setattr(prefs, "get", lambda key, default=None: store.get(key, default))
    monkeypatch.setattr(prefs, "set", lambda key, value: store.__setitem__(key, value))
    built = []

    class FixtureWindow(WindowVisualizer):
        def create_browser(self):
            built.append(True)
            return QWidget()

        def create_inspector(self):
            return QWidget()

    access.enroll(tmp_path, approved=True)
    window = FixtureWindow()
    with pytest.raises(access.MaintenanceBusy):
        with access.maintenance(tmp_path, "fixture", approved=True):
            pytest.fail("live window did not drain")
    with pytest.raises(access.MaintenanceClosed):
        FixtureWindow()
    assert built == [True]
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    with access.maintenance(tmp_path, "fixture", approved=True):
        pass


def test_project_workers_refuse_before_service_work(tmp_path, monkeypatch, app):
    from services import backup_mirror, corpus_stats
    from visualizers.project_visualizer import _BackupWorker, _ProjectColumnsWorker

    backup = Mock(side_effect=AssertionError("backup must not run"))
    columns = Mock(side_effect=AssertionError("cached data must not be read"))
    monkeypatch.setattr(backup_mirror, "prepare_mirror", backup)
    monkeypatch.setattr(corpus_stats, "get_live_project_columns", columns)
    monkeypatch.setattr(corpus_stats, "get_cached_project_columns", columns)
    _closed(tmp_path)
    worker = _BackupWorker(tmp_path, "unused-fixture-destination")
    worker.run()
    assert "maintenance" in worker.error
    column_worker = _ProjectColumnsWorker(tmp_path)
    errors = []
    column_worker.tier_failed.connect(lambda *args: errors.append(args))
    column_worker.run()
    assert len(errors) == 2
    backup.assert_not_called()
    columns.assert_not_called()


def test_mosaic_workers_refuse_before_job_body(tmp_path, monkeypatch, app):
    from visualizers.mosaic_visualizer import SearchWorker, VocabularyWorker, ShotTypeWorker, ShotTypeFacetWorker

    workers = [
        SearchWorker("fixture", None, None, None, False, str(tmp_path)),
        VocabularyWorker("objects", None, str(tmp_path)),
        ShotTypeWorker(str(tmp_path), "movie"),
        ShotTypeFacetWorker(str(tmp_path), "movie", "wide", purpose="fields"),
    ]
    _closed(tmp_path)
    for worker in workers:
        body = Mock(side_effect=AssertionError("closed job ran"))
        monkeypatch.setattr(worker, "_run_admitted", body)
        errors = []
        worker.error.connect(errors.append)
        worker.run()
        assert len(errors) == 1 and "maintenance" in errors[0]
        body.assert_not_called()


@pytest.mark.parametrize("module,name", [
    ("book_visualizer", "BookVisualizerWindow"),
    ("cloud_visualizer", "CloudVisualizer"),
    ("flipbook_visualizer", "FlipbookVisualizerWindow"),
    ("illustration_visualizer", "IllustrationWindow"),
    ("catalog_visualizer", "CatalogVisualizer"),
    ("mosaic_visualizer", "MosaicVisualizer"),
    ("palette_visualizer", "PaletteVisualizerWindow"),
    ("segmentation_visualizer", "SAMExplorer"),
    ("shot_visualizer", "ShotlistVisualizer"),
])
def test_concrete_constructor_refuses_before_subclass_work(tmp_path, app, module, name):
    constructor = getattr(import_module("visualizers." + module), name)
    arguments = {
        name: str(tmp_path) if name == "project_path" else None
        for name, parameter in inspect.signature(constructor.__init__).parameters.items()
        if name != "self" and parameter.default is inspect.Parameter.empty
        and parameter.kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
    }
    _closed(tmp_path)
    with pytest.raises(access.MaintenanceClosed):
        constructor(**arguments)


def test_palette_workers_refuse_before_model_or_image_work(tmp_path, monkeypatch, app):
    from visualizers.palette_visualizer import _GenerationWorker, _MaskWorker

    workers = [_GenerationWorker(str(tmp_path), "fixture.mp4", "movie"),
               _MaskWorker(str(tmp_path), "cached.png", "fixture")]
    _closed(tmp_path)
    for worker in workers:
        body = Mock(side_effect=AssertionError("model/image work ran"))
        monkeypatch.setattr(worker, "_run_admitted", body)
        errors = []
        worker.failed.connect(errors.append)
        worker.run()
        assert len(errors) == 1 and "maintenance" in errors[0]
        body.assert_not_called()


def test_illustration_ipc_rechecks_delivery_and_queued_navigation(tmp_path, app):
    from types import SimpleNamespace
    from visualizers.illustration_visualizer import _IllIpcServer, _ill_ipc_send_navigate, IllustrationWindow

    server = _IllIpcServer(str(tmp_path))
    messages = []
    server.navigate_requested.connect(lambda *args: messages.append(args))
    navigation = Mock(side_effect=AssertionError("queued navigation ran"))
    window = SimpleNamespace(_project_path=str(tmp_path), _navigate_admitted=navigation)
    _closed(tmp_path)
    server._handle_message({"action": "navigate"})
    IllustrationWindow._on_ipc_navigate(window, "", "", "", "", "")
    assert messages == []
    navigation.assert_not_called()
    with pytest.raises(access.MaintenanceClosed):
        _ill_ipc_send_navigate(str(tmp_path))


def test_cached_delete_path_and_illustration_index_worker_refuse(tmp_path, monkeypatch, app):
    from visualizers.illustration_visualizer import _DeleteWorker, _IllustrationIndexWorker

    cached = tmp_path / "data" / "cached"
    cached.mkdir(parents=True)
    asset = cached / "asset.txt"
    asset.write_text("fixture")
    deleting = _DeleteWorker(cached, project_path=str(tmp_path))
    indexing = _IllustrationIndexWorker(str(tmp_path), ["movie"])
    body = Mock(side_effect=AssertionError("index job ran"))
    monkeypatch.setattr(indexing, "_run_admitted", body)
    errors = []
    indexing.finished.connect(lambda ok, error: errors.append((ok, error)))
    _closed(tmp_path)
    deleting.run()
    indexing.run()
    assert asset.read_text() == "fixture"
    assert len(errors) == 1 and errors[0][0] is False and "maintenance" in errors[0][1]
    body.assert_not_called()


def test_queued_callback_cannot_borrow_cli_operation(tmp_path, app):
    from PyQt5.QtCore import QTimer

    access.enroll(tmp_path, approved=True)
    results = []

    def request():
        with pytest.raises(access.MaintenanceBusy):
            with access.maintenance(tmp_path, "fixture", approved=True):
                pass

    def callback():
        try:
            with access.operation(tmp_path):
                results.append("admitted")
        except access.MaintenanceClosed:
            results.append("closed")

    with access.operation(tmp_path):
        worker = threading.Thread(target=request)
        worker.start()
        worker.join(5)
        assert not worker.is_alive()
        QTimer.singleShot(0, callback)
        with access.independent_operations():
            app.processEvents()
        assert results == ["closed"]


def test_annotation_and_generation_refuse_before_work(tmp_path):
    from data.annotate import annotate_all_files, annotate_file_shots
    from generators.cloud import cloud_from_annotations
    from services.engraving_batch import batch_generate_engravings

    _closed(tmp_path)
    for function in (annotate_all_files, annotate_file_shots, cloud_from_annotations, batch_generate_engravings):
        arguments = {
            name: tmp_path if name == "project_path" else None
            for name, parameter in inspect.signature(function).parameters.items()
            if parameter.default is inspect.Parameter.empty
            and parameter.kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
        }
        with pytest.raises(access.MaintenanceClosed):
            function(**arguments)


@pytest.mark.parametrize("selection", ["project", "project_path", "environment"])
def test_cli_explicit_and_environment_project_selection(tmp_path, monkeypatch, selection):
    import cli

    _closed(tmp_path)
    handler = Mock()
    args = Namespace(func=handler)
    if selection == "environment":
        monkeypatch.setenv("CROSSING_PROJECT", str(tmp_path))
    else:
        setattr(args, selection, str(tmp_path))
    parser = Mock()
    parser.parse_known_args.return_value = (args, [])
    monkeypatch.setattr(cli, "build_parser", lambda **kwargs: parser)
    monkeypatch.setattr("sys.argv", ["crossing", "fixture"])
    with pytest.raises(SystemExit, match="Project access refused"):
        cli.main()
    handler.assert_not_called()


_CHILD = """
import os
import sys
from tool import project_access as access
project, phase = sys.argv[1:]
if phase == 'before-request':
    os._exit(73)
if phase == 'requested':
    original = access._acquire
    calls = []
    def acquire(descriptor, timeout):
        calls.append(descriptor)
        if len(calls) == 2:
            os._exit(73)
        return original(descriptor, timeout)
    access._acquire = acquire
if phase == 'exclusive-before-state':
    original = access._write
    def write(descriptor, name, value):
        if name == 'state.json' and value.get('state') == 'maintenance':
            os._exit(73)
        return original(descriptor, name, value)
    access._write = write
if phase == 'operation':
    with access.operation(project):
        os._exit(73)
with access.maintenance(project, 'fixture', approved=True):
    os._exit(73)
"""


@pytest.mark.parametrize("phase", ["before-request", "requested", "exclusive-before-state", "active", "operation"])
def test_process_death_and_restart_persist_state(tmp_path, phase):
    access.enroll(tmp_path, approved=True)
    result = subprocess.run([sys.executable, "-c", _CHILD, str(tmp_path), phase], capture_output=True, text=True, timeout=15)
    assert result.returncode == 73, result.stderr
    if phase in ("before-request", "operation"):
        with access.operation(tmp_path):
            pass
    else:
        with pytest.raises(access.MaintenanceClosed):
            with access.operation(tmp_path):
                pytest.fail("process death reopened maintenance")
        with access.maintenance(tmp_path, "fixture", approved=True) as owner:
            assert owner.inspect()["state"] == "maintenance"


@pytest.mark.parametrize("kind", [
    "missing", "truncated", "version", "boolean-version", "identity", "unknown-state",
    "missing-anchor", "missing-control", "lock-replaced", "public-state", "state-symlink",
    "request-missing", "request-corrupt",
])
def test_corrupt_enrolled_evidence_is_closed(tmp_path, kind):
    access.enroll(tmp_path, approved=True)
    control = tmp_path / access.CONTROL
    state_file = control / "state.json"
    state = json.loads(state_file.read_text())
    if kind == "missing":
        state_file.unlink()
    elif kind == "truncated":
        state_file.write_text('{"version":')
    elif kind in ("version", "boolean-version"):
        state["version"] = 2 if kind == "version" else True
        state_file.write_text(json.dumps(state))
    elif kind == "identity":
        state["project"] = str(tmp_path / "different")
        state_file.write_text(json.dumps(state))
    elif kind == "unknown-state":
        state["state"] = "silently-open"
        state_file.write_text(json.dumps(state))
    elif kind == "missing-anchor":
        (tmp_path / access.ANCHOR).unlink()
    elif kind == "missing-control":
        shutil.rmtree(control)
    elif kind == "lock-replaced":
        (control / "owner.lock").unlink()
        (control / "owner.lock").write_bytes(b"")
    elif kind == "public-state":
        state_file.chmod(0o644)
    elif kind == "state-symlink":
        state_file.rename(control / "old-state.json")
        state_file.symlink_to(control / "old-state.json")
    else:
        _closed(tmp_path)
        if kind == "request-missing":
            (control / "request.json").unlink()
        else:
            (control / "request.json").write_text("{}")
    with pytest.raises(access.MaintenanceError):
        with access.operation(tmp_path):
            pytest.fail("corrupt evidence admitted")


def test_stale_pid_never_reopens_and_resume_requires_same_operation(tmp_path):
    _closed(tmp_path)
    state_file = tmp_path / access.CONTROL / "state.json"
    state = json.loads(state_file.read_text())
    state["pid"] = -12345
    state_file.write_text(json.dumps(state))
    with pytest.raises(access.MaintenanceClosed):
        with access.operation(tmp_path):
            pytest.fail("stale PID reopened")
    with pytest.raises(access.MaintenanceError, match="existing maintenance operation"):
        with access.maintenance(tmp_path, "different", approved=True):
            pass
    with access.maintenance(tmp_path, "fixture", approved=True) as owner:
        assert owner.inspect()["pid"] == os.getpid()


@pytest.mark.parametrize("target", ["project", "control", "anchor"])
def test_symlink_paths_are_refused(tmp_path, target):
    project = tmp_path / "project"
    project.mkdir()
    if target == "project":
        alias = tmp_path / "alias"
        alias.symlink_to(project, target_is_directory=True)
        project = alias
    elif target == "control":
        (project / access.CONTROL).symlink_to(tmp_path, target_is_directory=True)
    else:
        (project / access.ANCHOR).symlink_to(tmp_path / "missing.json")
    with pytest.raises(access.MaintenanceError):
        with access.operation(project):
            pytest.fail("symlink admitted")


def test_nested_calls_can_finish_but_new_thread_is_refused(tmp_path):
    access.enroll(tmp_path, approved=True)
    outcomes = []
    with access.operation(tmp_path):
        def request():
            try:
                with access.maintenance(tmp_path, "fixture", approved=True):
                    outcomes.append("unexpected")
            except access.MaintenanceBusy:
                outcomes.append("draining")

        worker = threading.Thread(target=request)
        worker.start()
        worker.join(5)
        assert not worker.is_alive()
        with access.operation(tmp_path):
            pass
        with pytest.raises(access.MaintenanceClosed):
            with access.session(tmp_path):
                pass
    assert outcomes == ["draining"]
    with access.maintenance(tmp_path, "fixture", approved=True):
        pass


def test_no_shared_to_exclusive_upgrade_or_unapproved_bypass(tmp_path, monkeypatch):
    with pytest.raises(access.MaintenanceError, match="approval"):
        access.enroll(tmp_path)
    access.enroll(tmp_path, approved=True)
    with access.operation(tmp_path):
        with pytest.raises(access.MaintenanceError, match="upgrade"):
            with access.maintenance(tmp_path, "fixture", approved=True):
                pass
    _closed(tmp_path)
    monkeypatch.setenv("CROSSING_IGNORE_MAINTENANCE", "1")
    with pytest.raises(access.MaintenanceClosed):
        with access.operation(tmp_path):
            pass
    with access.maintenance(tmp_path, "fixture", approved=True) as owner:
        with pytest.raises(access.IncompleteCoverage):
            owner.require_resource_mutation()


def test_competing_owners_cannot_acquire_even_in_same_process(tmp_path):
    access.enroll(tmp_path, approved=True)
    with access.maintenance(tmp_path, "fixture", approved=True):
        with pytest.raises(access.MaintenanceBusy):
            with access.maintenance(tmp_path, "fixture", approved=True):
                pytest.fail("competing owner acquired")


def test_subprocess_does_not_inherit_parent_admission(tmp_path):
    access.enroll(tmp_path, approved=True)
    with access.operation(tmp_path):
        def request():
            with pytest.raises(access.MaintenanceBusy):
                with access.maintenance(tmp_path, "fixture", approved=True):
                    pass

        worker = threading.Thread(target=request)
        worker.start()
        worker.join(5)
        assert not worker.is_alive()
        script = "from tool.project_access import operation; import sys;\nwith operation(sys.argv[1]): pass"
        result = subprocess.run([sys.executable, "-c", script, str(tmp_path)], capture_output=True, text=True, timeout=15)
        assert result.returncode != 0
        assert "MaintenanceClosed" in result.stderr


def test_project_switch_requires_new_admission(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    _closed(second)
    with access.operation(first):
        with pytest.raises(access.MaintenanceClosed):
            with access.operation(second):
                pass


def test_concurrent_readers_and_successful_drain(tmp_path):
    access.enroll(tmp_path, approved=True)
    ready = threading.Barrier(3)
    finish = threading.Event()
    outcomes = []

    def reader():
        with access.operation(tmp_path):
            ready.wait(timeout=5)
            assert finish.wait(5)

    readers = [threading.Thread(target=reader) for _ in range(2)]
    for reader_thread in readers:
        reader_thread.start()
    try:
        ready.wait(timeout=5)
        with pytest.raises(access.MaintenanceBusy):
            with access.maintenance(tmp_path, "fixture", approved=True):
                pytest.fail("concurrent readers did not hold leases")
    finally:
        finish.set()
        for reader_thread in readers:
            reader_thread.join(5)
            assert not reader_thread.is_alive()
    with access.maintenance(tmp_path, "fixture", approved=True) as owner:
        outcomes.append(owner.inspect()["state"])
    assert outcomes == ["maintenance"]


def test_async_child_cannot_reuse_parent_operation(tmp_path):
    access.enroll(tmp_path, approved=True)

    def request():
        with pytest.raises(access.MaintenanceBusy):
            with access.maintenance(tmp_path, "fixture", approved=True):
                pass

    async def child():
        with pytest.raises(access.MaintenanceClosed):
            with access.operation(tmp_path):
                pytest.fail("child task inherited authorization")

    async def parent():
        with access.operation(tmp_path):
            await asyncio.to_thread(request)
            await asyncio.create_task(child())
            with access.operation(tmp_path):
                pass

    asyncio.run(parent())


def test_fork_drops_authorization_without_unlocking_parent(tmp_path):
    script = """
import os
import sys
from tool import project_access as access
project = sys.argv[1]
access.enroll(project, approved=True)
child = None
with access.operation(project):
    child = os.fork()
    if child:
        os.waitpid(child, 0)
if child == 0:
    with access.maintenance(project, 'fixture', approved=True):
        raise AssertionError('fork child unlocked parent')
"""
    result = subprocess.run([sys.executable, "-c", script, str(tmp_path)], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert "MaintenanceBusy" in result.stderr
    assert access.status(tmp_path)["state"] == "maintenance-requested"
    with access.maintenance(tmp_path, "fixture", approved=True):
        pass


@pytest.mark.parametrize("phase", ["request", "pending-state", "active-state"])
def test_interrupted_state_sync_leaves_closed_evidence(tmp_path, monkeypatch, phase):
    access.enroll(tmp_path, approved=True)
    original = access._write

    def interrupted(descriptor, name, value):
        if ((phase == "request" and name == "request.json")
                or (phase == "pending-state" and value.get("state") == "maintenance-requested")
                or (phase == "active-state" and value.get("state") == "maintenance")):
            raise OSError(28, "fixture ENOSPC")
        return original(descriptor, name, value)

    monkeypatch.setattr(access, "_write", interrupted)
    with pytest.raises(OSError):
        with access.maintenance(tmp_path, "fixture", approved=True):
            pytest.fail("interrupted state entered")
    with pytest.raises(access.MaintenanceError):
        with access.operation(tmp_path):
            pytest.fail("state failure reopened project")


def test_lazy_and_coroutine_decorators_require_explicit_lifetime():
    def lazy(project):
        yield project

    async def asynchronous(project):
        return project

    for function in (lazy, asynchronous):
        with pytest.raises(TypeError, match="eager"):
            access.project_operation(function)







