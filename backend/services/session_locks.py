"""Leak-free non-blocking per-session lock manager."""
from contextlib import contextmanager
from threading import Lock


class SessionLockManager:
    """Tracks in-flight session IDs without retaining idle Lock objects."""

    def __init__(self):
        self._guard = Lock()
        self._active: set[str] = set()

    def try_acquire(self, session_id: str) -> bool:
        with self._guard:
            if session_id in self._active:
                return False
            self._active.add(session_id)
            return True

    def release(self, session_id: str) -> None:
        with self._guard:
            self._active.discard(session_id)

    def clear(self) -> None:
        with self._guard:
            self._active.clear()

    def __contains__(self, session_id: str) -> bool:
        with self._guard:
            return session_id in self._active

    def __len__(self) -> int:
        with self._guard:
            return len(self._active)

    @contextmanager
    def hold(self, session_id: str):
        acquired = self.try_acquire(session_id)
        try:
            yield acquired
        finally:
            if acquired:
                self.release(session_id)
