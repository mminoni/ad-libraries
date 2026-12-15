"""Cola de pedidos a Google: varios trabajadores si hay proxy, y pausa entre trabajos si no.

Google bloquea la IP por horas si recibe muchas llamadas seguidas. Por el proxy (que cambia la IP
de salida por conexión) se pueden atender varios pedidos a la vez, cada uno con su sesión; en
directo, uno por vez y con una pausa mínima entre trabajos. Ante un bloqueo, quien llama reintenta
con una sesión nueva (ver app.google_call); acá solo se recuerda el bloqueo cuando se va directo.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TypeVar

from google_ads_transparency_mcp.scraper import AdsTransparencyBlocked

T = TypeVar("T")

# Después de un bloqueo en directo no se vuelve a llamar por este tiempo: insistir alarga el castigo.
COOLDOWN = 15 * 60


class GoogleQueue:
    def __init__(self, gap: float = 3.0, workers: int = 1, cooldown: float = COOLDOWN):
        self.gap = gap
        self.workers = max(1, workers)
        self.cooldown = cooldown
        self._pool = ThreadPoolExecutor(self.workers, thread_name_prefix="google")
        self._lock = threading.Lock()
        self._waiting: list[dict[str, Any]] = []
        self._running: dict[int, dict[str, Any]] = {}
        self._last_end = 0.0
        self._done = 0
        self._blocked_at: float | None = None
        self._blocked_detail = ""

    async def run(self, label: str, fn: Callable[[], T]) -> T:
        if self.cooldown and self._blocked_at and time.time() - self._blocked_at < self.cooldown:
            since = time.strftime("%H:%M", time.localtime(self._blocked_at))
            raise AdsTransparencyBlocked(
                f"Google bloqueó esta IP a las {since}; no se vuelve a pedir hasta {self.cooldown // 60} min después. "
                + self._blocked_detail
            )
        job = {"label": label, "queued_at": time.time()}
        with self._lock:
            self._waiting.append(job)
        return await asyncio.wrap_future(self._pool.submit(self._work, job, fn))

    def _work(self, job: dict[str, Any], fn: Callable[[], T]) -> T:
        with self._lock:
            self._waiting.remove(job)
            self._running[threading.get_ident()] = job
            job["started_at"] = time.time()
        if self.workers == 1:
            wait = self.gap - (time.monotonic() - self._last_end)
            if wait > 0:
                time.sleep(wait)
        try:
            result = fn()
            self._blocked_at = None
            return result
        except AdsTransparencyBlocked as exc:
            if self.cooldown:
                self._blocked_at, self._blocked_detail = time.time(), str(exc)
            raise
        finally:
            with self._lock:
                self._running.pop(threading.get_ident(), None)
                self._last_end = time.monotonic()
                self._done += 1

    def state(self) -> dict[str, Any]:
        with self._lock:
            running = list(self._running.values())
            return {
                "running": running[0] if running else None,
                "running_count": len(running),
                "waiting": list(self._waiting),
                "done": self._done,
                "gap_seconds": self.gap,
                "workers": self.workers,
                "blocked_at": self._blocked_at,
            }
