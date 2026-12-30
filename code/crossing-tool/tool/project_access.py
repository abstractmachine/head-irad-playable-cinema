"""Persistent project admission and inspection-only maintenance ownership.

Lock order: maintenance owner, project directory lease, registry/catalog locks.
No graph-access bypass or production reopening capability is provided here.
"""

from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from functools import wraps
import asyncio
import errno
import fcntl
import inspect
import json
import os
from pathlib import Path
import re
import stat
import threading
import time
from uuid import uuid4


CONTROL = ".crossing-maintenance"
ANCHOR = ".crossing-maintenance.enrolled"
ENROLLMENT_ATTRIBUTE = "user.crossing.maintenance"
CANONICAL_CONTEXT = "canonical-context.json"
CANONICAL_REGISTRY = "data/indexes/resources.sqlite3"
_held = ContextVar("crossing_project_operations", default=())
_descriptors = set()
_active = set()




class MaintenanceError(RuntimeError):
    """Project admission or maintenance evidence is unsafe."""


class MaintenanceClosed(MaintenanceError):
    """Ordinary project access is closed."""


class MaintenanceBusy(MaintenanceError):
    """An operation or maintenance owner has not drained."""


class IncompleteCoverage(MaintenanceError):
    """Resource maintenance requires entry-point qualification not yet available."""


def _track(descriptor):
    _descriptors.add(descriptor)
    return descriptor


def _close(descriptor):
    _descriptors.discard(descriptor)
    os.close(descriptor)


def _after_fork():
    for descriptor in tuple(_descriptors):
        os.close(descriptor)
    _descriptors.clear()
    _active.clear()
    _held.set(())


os.register_at_fork(after_in_child=_after_fork)


@contextmanager
def _root(project):
    path = Path(os.path.abspath(os.fspath(project)))
    if path == Path("/"):
        raise MaintenanceError("Filesystem root is not a project")
    descriptor = _track(os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC))
    process = os.getpid()
    try:
        for component in path.parts[1:]:
            child = _track(os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                   dir_fd=descriptor))
            _close(descriptor)
            descriptor = child
    except OSError as error:
        _close(descriptor)
        raise MaintenanceError(f"Unsafe or unavailable project/control path: {path}") from error
    try:
        yield path, descriptor
    finally:
        if os.getpid() == process:
            _close(descriptor)


def _identity(path, descriptor):
    info = os.fstat(descriptor)
    return {"project": str(path), "device": info.st_dev, "inode": info.st_ino}


def _exists(descriptor, name):
    try:
        os.stat(name, dir_fd=descriptor, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False


def _read(descriptor, name):
    handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=descriptor)
    try:
        info = os.fstat(handle)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o077
                or info.st_uid != os.getuid() or info.st_size > 65536):
            raise MaintenanceError("Unsafe maintenance evidence file")
        with os.fdopen(handle, "r", encoding="utf-8", closefd=False) as stream:
            value = json.load(stream)
        if not isinstance(value, dict) or type(value.get("version")) is not int or value["version"] != 1:
            raise MaintenanceError("Unknown maintenance evidence version")
        return value
    finally:
        os.close(handle)


def _write(descriptor, name, value):
    from data.annotate import atomic_write_text

    path = Path(f"/proc/self/fd/{descriptor}") / name
    atomic_write_text(path, json.dumps(value, sort_keys=True, allow_nan=False) + "\n")
    handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=descriptor)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)
    os.fsync(descriptor)


@contextmanager
def _control(root):
    descriptor = _track(os.open(CONTROL, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                dir_fd=root))
    process = os.getpid()
    try:
        info = os.fstat(descriptor)
        if info.st_mode & 0o077 or info.st_uid != os.getuid():
            raise MaintenanceError("Maintenance control directory must be private")
        yield descriptor
    finally:
        if os.getpid() == process:
            _close(descriptor)


def _state(path, root):
    anchored, controlled = _exists(root, ANCHOR), _exists(root, CONTROL)
    try:
        enrollment = os.getxattr(root, ENROLLMENT_ATTRIBUTE).decode("ascii")
    except OSError as error:
        if error.errno not in (errno.ENODATA, errno.ENOTSUP):
            raise MaintenanceError("Cannot validate project enrollment") from error
        enrollment = None
    except UnicodeError as error:
        raise MaintenanceError("Corrupt project enrollment attribute") from error
    if not anchored and not controlled and enrollment is None:
        return None
    try:
        if not anchored or not controlled or enrollment is None:
            raise MaintenanceError("Enrolled maintenance evidence is missing")
        anchor = _read(root, ANCHOR)
        if anchor.get("token") != enrollment:
            raise MaintenanceError("Project enrollment attribute mismatch")
        identity = _identity(path, root)
        if any(anchor.get(key) != value for key, value in identity.items()):
            raise MaintenanceError("Maintenance project identity mismatch")
        with _control(root) as control:
            info = os.fstat(control)
            lock_info = os.stat("owner.lock", dir_fd=control, follow_symlinks=False)
            if (anchor.get("control_inode") != info.st_ino or anchor.get("control_device") != info.st_dev
                    or anchor.get("lock_inode") != lock_info.st_ino or not stat.S_ISREG(lock_info.st_mode)
                    or lock_info.st_nlink != 1 or lock_info.st_mode & 0o077 or lock_info.st_uid != os.getuid()):
                raise MaintenanceError("Maintenance control/lock identity changed")
            state = _read(control, "state.json")
            if any(state.get(key) != value for key, value in anchor.items()):
                raise MaintenanceError("Maintenance state binding mismatch")
            if state.get("state") not in ("open", "maintenance-requested", "maintenance"):
                raise MaintenanceError("Unknown maintenance state")
            if _exists(control, "request.json"):
                request = _read(control, "request.json")
                if (any(request.get(key) != value for key, value in anchor.items())
                        or not isinstance(request.get("operation"), str) or not request["operation"]):
                    raise MaintenanceError("Maintenance request binding mismatch")
                if state["state"] == "open":
                    state = {**state, "state": "maintenance-requested", "operation": request["operation"],
                             "scope": request.get("scope", "inspection-only")}
                if state.get("operation") != request["operation"]:
                    raise MaintenanceError("Maintenance operation mismatch")
            elif state["state"] != "open":
                raise MaintenanceError("Maintenance request evidence is missing")
            return state
    except (OSError, ValueError, UnicodeError) as error:
        raise MaintenanceError("Missing or corrupt maintenance evidence; project remains closed") from error


def _check_path(path, root):
    with _root(path) as (current, descriptor):
        if _identity(current, descriptor) != _identity(path, root):
            raise MaintenanceError("Project path was substituted during admission")


def _execution():
    try:
        task = asyncio.current_task()
    except RuntimeError:
        task = None
    return os.getpid(), threading.get_ident(), task


def status(project):
    """Read only maintenance control evidence, never the resource graph."""
    with _root(project) as (path, root):
        return _state(path, root) or {"state": "legacy", **_identity(path, root)}


def _authorized(key):
    return any(held_key == key and lease in _active for held_key, lease in _held.get())


@contextmanager
def independent_operations():
    """Keep event-loop callbacks independent of their synchronous launch operation."""
    token = _held.set(())
    try:
        yield
    finally:
        _held.reset(token)


@contextmanager
def operation(project):
    """Hold admission for one complete eager operation, including nested calls."""
    process = os.getpid()
    with _root(project) as (path, root):
        key = (_execution(), str(path), os.fstat(root).st_dev, os.fstat(root).st_ino)
        if _authorized(key):
            _check_path(path, root)
            yield path
            return
        state = _state(path, root)
        if state is not None and state["state"] != "open":
            raise MaintenanceClosed(f"Project is in {state['state']}: {path}")
        try:
            fcntl.flock(root, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise MaintenanceBusy("Exclusive project maintenance is active") from error
        token = None
        authorization = object()
        try:
            _check_path(path, root)
            state = _state(path, root)
            if state is not None and state["state"] != "open":
                raise MaintenanceClosed(f"Project is in {state['state']}: {path}")
            _active.add(authorization)
            token = _held.set((*_held.get(), (key, authorization)))
            yield path
        finally:
            if os.getpid() == process:
                _active.discard(authorization)
                if token is not None:
                    _held.reset(token)
                fcntl.flock(root, fcntl.LOCK_UN)


def project_operation(function):
    """Guard an eager public API with an explicit project/project_path parameter."""
    signature = inspect.signature(function)
    parameter = next((name for name in ("project_path", "project") if name in signature.parameters), None)
    if parameter is None or inspect.isgeneratorfunction(function) or inspect.iscoroutinefunction(function):
        raise TypeError("Project decorator requires an eager function with an explicit project")

    @wraps(function)
    def guarded(*args, **kwargs):
        arguments = signature.bind(*args, **kwargs)
        arguments.apply_defaults()
        project = arguments.arguments[parameter]
        if project is None:
            return function(*args, **kwargs)
        with operation(project):
            if "registry" in signature.parameters and arguments.arguments.get("registry") is None:
                arguments.arguments["registry"] = canonical_registry(project)
            return function(*arguments.args, **arguments.kwargs)

    return guarded


def project_iterator(function):
    """Keep admission through iteration, including pauses between yielded values."""
    signature = inspect.signature(function)
    parameter = next((name for name in ("project_path", "project") if name in signature.parameters), None)
    if parameter is None or not inspect.isgeneratorfunction(function):
        raise TypeError("Project iterator requires a generator with an explicit project")

    @wraps(function)
    def guarded(*args, **kwargs):
        arguments = signature.bind(*args, **kwargs)
        arguments.apply_defaults()
        execution = _execution()
        context = copy_context()
        context.run(_held.set, ())

        def iterate():
            with operation(arguments.arguments[parameter]):
                if "registry" in signature.parameters and arguments.arguments.get("registry") is None:
                    arguments.arguments["registry"] = canonical_registry(arguments.arguments[parameter])
                yield from function(*arguments.args, **arguments.kwargs)

        iterator = iterate()
        try:
            while True:
                if execution != _execution():
                    raise MaintenanceError("Project iterator cannot change execution owner")
                try:
                    value = context.run(next, iterator)
                except StopIteration:
                    return
                yield value
        finally:
            context.run(iterator.close)

    return guarded


def canonical_registry(project):
    """Resolve the permanent canonical binding, never historical migration evidence."""
    return _canonical_registry(project)


def recover_registry(project, *, approved=False):
    """Allow SQLite to roll back a hot journal without resuming application publications."""
    from data.resource_storage import RegistryRollbackRequired

    if not approved:
        raise ValueError("Explicit storage write approval required")
    try:
        registry = canonical_registry(project)
    except RegistryRollbackRequired:
        _canonical_registry(project, recover_sqlite=True)
        canonical_registry(project)
        return True
    if registry is None:
        raise ValueError("No canonical registry to recover")
    return False


def _canonical_registry(project, *, recover_sqlite=False):
    with operation(project), _root(project) as (path, root):
        if not _exists(root, CONTROL):
            return None
        with _control(root) as control:
            if not _exists(control, CANONICAL_CONTEXT):
                raise MaintenanceError("Missing canonical project context")
            context = _read(control, CANONICAL_CONTEXT)
        if any(context.get(key) != value for key, value in _identity(path, root).items()):
            raise MaintenanceError("Canonical context project identity differs")
        if context.get("layout") != "media-first-v1":
            raise MaintenanceError("Permanent media-first canonical context required; explicit normalization needed")
        if context.get("registry") != CANONICAL_REGISTRY:
            raise MaintenanceError("Canonical registry binding differs")
        from data.resource_locations import project_file
        from data.resource_storage import registry_lock, _registry_metadata
        registry = project_file(path, context["registry"])
        with registry_lock(path, registry, exclusive=recover_sqlite):
            info = registry.stat()
            if (info.st_dev, info.st_ino) != (context.get("registry_device"), context.get("registry_inode")):
                raise MaintenanceError("Canonical registry identity differs")
            metadata = (_registry_metadata(path, registry, recover_sqlite=True)
                        if recover_sqlite else _registry_metadata(path, registry))
            if any(metadata.get(key) != "1" for key in ("storage_schema_version", "location_schema_version")):
                raise MaintenanceError("Canonical registry storage schema differs")
            after = registry.stat()
            if (after.st_dev, after.st_ino) != (info.st_dev, info.st_ino):
                raise MaintenanceError("Canonical registry was substituted during resolution")
        return registry


@contextmanager
def session(project):
    """Hold a lifetime lease without authorizing new callbacks as nested work."""
    process = os.getpid()
    with _root(project) as (path, root):
        state = _state(path, root)
        if state is not None and state["state"] != "open":
            raise MaintenanceClosed(f"Project is in {state['state']}: {path}")
        try:
            fcntl.flock(root, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise MaintenanceBusy("Exclusive project maintenance is active") from error
        try:
            _check_path(path, root)
            state = _state(path, root)
            if state is not None and state["state"] != "open":
                raise MaintenanceClosed(f"Project is in {state['state']}: {path}")
            yield path
        finally:
            if os.getpid() == process:
                fcntl.flock(root, fcntl.LOCK_UN)


def enroll(project, *, approved=False):
    """Explicitly initialize canonical storage and enroll a new project."""
    if approved is not True:
        raise MaintenanceError("Explicit enrollment approval required")
    with _root(project) as (path, root):
        existing = _state(path, root)
        if existing is not None:
            if existing["state"] == "open":
                canonical_registry(path)
            return existing
        _acquire(root, 0)
        if _state(path, root) is not None:
            raise MaintenanceBusy("Project enrollment changed during initialization")
        token = uuid4().hex
        os.setxattr(root, ENROLLMENT_ATTRIBUTE, token.encode("ascii"), flags=os.XATTR_CREATE)
        os.fsync(root)
        os.mkdir(CONTROL, mode=0o700, dir_fd=root)
        os.fsync(root)
        with _control(root) as control:
            lock = os.open("owner.lock", os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                           0o600, dir_fd=control)
            try:
                os.fsync(lock)
                anchor = {"version": 1, **_identity(path, root), "token": token,
                          "control_inode": os.fstat(control).st_ino, "control_device": os.fstat(control).st_dev,
                          "lock_inode": os.fstat(lock).st_ino}
                _write(root, ANCHOR, anchor)
                from data.resource_storage import _initialize_registry
                registry = _initialize_registry(path)
                info = registry.stat()
                _write(control, CANONICAL_CONTEXT, {
                    "version": 1, **_identity(path, root), "registry": CANONICAL_REGISTRY,
                    "layout": "media-first-v1", "registry_device": info.st_dev,
                    "registry_inode": info.st_ino,
                })
                _write(control, "state.json", {**anchor, "state": "open"})
            finally:
                os.close(lock)
        return _state(path, root)


def _acquire(descriptor, timeout):
    deadline = time.monotonic() + timeout
    while True:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError as error:
            if time.monotonic() >= deadline:
                raise MaintenanceBusy("Maintenance owner/active operations did not drain") from error
            time.sleep(min(0.01, max(0, deadline - time.monotonic())))


class _InspectionOwner:
    def __init__(self, project, operation_id):
        self.project = project
        self.operation_id = operation_id
        self.execution = _execution()
        self.active = True

    def inspect(self):
        if not self.active or self.execution != _execution():
            raise MaintenanceError("Maintenance inspection capability is no longer owned")
        result = status(self.project)
        if result.get("operation") != self.operation_id:
            raise MaintenanceError("Maintenance inspection operation changed")
        return result

    def require_resource_mutation(self):
        self.inspect()
        raise IncompleteCoverage("Full entry-point exclusion is not qualified; resource maintenance is unavailable")












@contextmanager
def maintenance(project, operation_id, *, approved=False, timeout=0, interrupt=None):
    """Request/drain exclusive inspection ownership; retain persistent closure on exit.

    This does not certify unguarded clients or authorize resource mutation/reopening.
    """
    if approved is not True or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", operation_id):
        raise MaintenanceError("Explicit maintenance approval and valid operation ID required")
    if not isinstance(timeout, (int, float)) or not 0 <= timeout <= 3600:
        raise MaintenanceError("Bounded nonnegative maintenance timeout required")
    with _root(project) as (path, root):
        key = (_execution(), str(path), os.fstat(root).st_dev, os.fstat(root).st_ino)
        if _authorized(key):
            raise MaintenanceError("Normal operation cannot upgrade into maintenance")
        state = _state(path, root)
        if state is None:
            raise MaintenanceError("Project must be explicitly enrolled before maintenance")
        with _control(root) as control:
            owner_lock = _track(os.open("owner.lock", os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=control))
            process = os.getpid()
            owner = None
            try:
                _acquire(owner_lock, timeout)
                _check_path(path, root)
                state = _state(path, root)
                if os.fstat(owner_lock).st_ino != state["lock_inode"]:
                    raise MaintenanceError("Maintenance owner lock was substituted")
                if state["state"] != "open" and (
                        state.get("operation") != operation_id or state.get("scope", "inspection-only") != "inspection-only"):
                    raise MaintenanceError("Resume requires the existing maintenance operation ID")
                request = {key: value for key, value in state.items() if key not in ("state", "operation", "pid", "scope")}
                request.update(operation=operation_id, scope="inspection-only")
                if not _exists(control, "request.json"):
                    placeholder = os.open("request.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                          0o600, dir_fd=control)
                    try:
                        os.fsync(placeholder)
                    finally:
                        os.close(placeholder)
                    os.fsync(control)
                    _write(control, "request.json", request)
                pending = {**request, "state": "maintenance-requested", "pid": os.getpid()}
                _write(control, "state.json", pending)
                if interrupt is not None:
                    interrupt("maintenance-requested")
                    interrupt("active-operation-draining")
                _acquire(root, timeout)
                _check_path(path, root)
                _state(path, root)
                _write(control, "state.json", {**pending, "state": "maintenance"})
                owner = _InspectionOwner(path, operation_id)
                if interrupt is not None:
                    interrupt("maintenance-owned")
                yield owner
            finally:
                if owner is not None:
                    owner.active = False
                if os.getpid() == process:
                    fcntl.flock(root, fcntl.LOCK_UN)
                    fcntl.flock(owner_lock, fcntl.LOCK_UN)
                    _close(owner_lock)
