"""Thread-safe and process-safe file mutex for Microsoft Word COM operations."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from outreach.core.logger_util import get_logger

logger = get_logger(__name__)

_PROCESS_THREAD_LOCK = threading.Lock()


class WordCOMLock:
    """Context manager combining an in-process thread lock with an atomic file lock.

    Prevents concurrent MS Word COM invocations across threads or separate processes,
    and automatically clears stale lock files left behind after crashes.
    """

    def __init__(
        self,
        lock_path: str | Path = "scratch/.word_com.lock",
        timeout: float = 120.0,
        poll_interval: float = 0.25,
        stale_ttl: float = 180.0,
    ) -> None:
        self.lock_path = Path(lock_path)
        self.timeout = timeout
        self.poll_interval = poll_interval
        self.stale_ttl = stale_ttl
        self._fd: int | None = None
        self._thread_acquired = False

    def __enter__(self) -> WordCOMLock:
        deadline = time.monotonic() + self.timeout
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)

        remaining = max(0.0, deadline - time.monotonic())
        if not _PROCESS_THREAD_LOCK.acquire(timeout=remaining):
            raise TimeoutError(f"Timed out waiting for thread Word COM lock after {self.timeout}s")
        self._thread_acquired = True

        try:
            while True:
                try:
                    self._fd = os.open(
                        str(self.lock_path),
                        os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                    )
                    payload = f"{os.getpid()}|{time.time():.3f}\n".encode("utf-8")
                    os.write(self._fd, payload)
                    os.close(self._fd)
                    self._fd = None
                    return self
                except FileExistsError:
                    if self._is_lock_stale():
                        logger.warning("Removing stale Word COM lock file: %s", self.lock_path)
                        self._safe_unlink()
                        continue
                    if time.monotonic() >= deadline:
                        raise TimeoutError(
                            f"Timed out waiting for file Word COM lock '{self.lock_path}' after {self.timeout}s"
                        )
                    time.sleep(self.poll_interval)
        except Exception:
            if self._thread_acquired:
                _PROCESS_THREAD_LOCK.release()
                self._thread_acquired = False
            raise

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        try:
            self._safe_unlink()
        finally:
            if self._thread_acquired:
                _PROCESS_THREAD_LOCK.release()
                self._thread_acquired = False

    def _is_lock_stale(self) -> bool:
        try:
            age = time.time() - self.lock_path.stat().st_mtime
            return age > self.stale_ttl
        except FileNotFoundError:
            return False
        except OSError:
            return False

    def _safe_unlink(self) -> None:
        try:
            if self.lock_path.exists():
                self.lock_path.unlink()
        except OSError as exc:
            logger.warning("Could not remove lock file %s: %s", self.lock_path, exc)
