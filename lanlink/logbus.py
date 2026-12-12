"""Thread-safe log bus with an on-disk journal."""
from __future__ import annotations

import queue
import threading
import time
from datetime import datetime
from pathlib import Path

LEVELS = ("debug", "info", "ok", "warn", "error", "cmd")


class LogBus:
    def __init__(self, directory: Path):
        self._q: queue.Queue[tuple[float, str, str]] = queue.Queue()
        self._lock = threading.Lock()
        self._dir = directory
        self._file = None
        self._path: Path | None = None
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            self._rotate_if_needed()
            self._path = self._dir / f"lanlink-{datetime.now():%Y%m%d}.log"
            self._file = open(self._path, "a", encoding="utf-8", buffering=1)
        except Exception:
            self._file = None

    def _rotate_if_needed(self) -> None:
        try:
            for p in self._dir.glob("lanlink-*.log"):
                if p.stat().st_size > 4 * 1024 * 1024:
                    p.rename(p.with_suffix(".old.log"))
        except Exception:
            pass

    @property
    def path(self) -> Path | None:
        return self._path

    def log(self, level: str, message: str) -> None:
        level = level if level in LEVELS else "info"
        ts = time.time()
        self._q.put((ts, level, str(message)))
        if self._file is not None:
            try:
                with self._lock:
                    self._file.write(
                        f"{datetime.fromtimestamp(ts):%Y-%m-%d %H:%M:%S.%f}"[:-3]
                        + f"  {level.upper():<5}  {message}\n"
                    )
            except Exception:
                pass

    def drain(self, limit: int = 500) -> list[tuple[float, str, str]]:
        out: list[tuple[float, str, str]] = []
        for _ in range(limit):
            try:
                out.append(self._q.get_nowait())
            except queue.Empty:
                break
        return out

    def close(self) -> None:
        if self._file is not None:
            try:
                self._file.close()
            except Exception:
                pass
            self._file = None
