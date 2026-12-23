"""Cross-process serialization for operations that mutate one Folio project."""

from __future__ import annotations

import fcntl
import os
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
from threading import RLock, local


_registry_lock = RLock()
_project_locks: dict[Path, RLock] = {}
_thread_state = local()


@contextmanager
def project_mutation_lock(project_root: Path):
    """Hold the project's advisory lock across a complete mutation and rollback."""
    root = Path(project_root).resolve()
    with _registry_lock:
        project_lock = _project_locks.setdefault(root, RLock())

    with project_lock:
        held_locks = getattr(_thread_state, "held", None)
        if held_locks is None:
            held_locks = _thread_state.held = set()
        if root in held_locks:
            yield
            return

        lock_path = root / ".folio-authoring.lock"
        descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            held_locks.add(root)
            yield
        finally:
            held_locks.discard(root)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            finally:
                os.close(descriptor)


def serialize_project_mutation(function):
    """Decorate a project operation so threads and processes cannot interleave it."""

    @wraps(function)
    def serialized(project_root: Path, *args, **kwargs):
        with project_mutation_lock(project_root):
            return function(project_root, *args, **kwargs)

    return serialized
