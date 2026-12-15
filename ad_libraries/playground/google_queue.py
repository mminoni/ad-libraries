"""Cola de pedidos a Google: `workers` trabajos a la vez y una pausa mínima entre trabajos.

Google bloquea la IP por horas si recibe muchas llamadas seguidas. Cada cliente ya
espacia sus llamadas (`GoogleSource(min_interval=…)`); la cola evita que
dos búsquedas corran a la vez y deja `gap` segundos entre el final de un trabajo y el
comienzo del siguiente, que puede usar otro cliente (otro país). Por un proxy que cambia la
IP de salida en cada conexión van varios a la vez y un bloqueo no frena la cola (`cooldown=0`).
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

# Después de un bloqueo no se vuelve a llamar por este tiempo: insistir alarga el castigo.
COOLDOWN = 15 * 60


class GoogleQueue:
    def __init__(self, gap: float = 3.0, workers: int = 1, cooldown: float = COOLDOWN):
        self.gap = gap
        self._cooldown = cooldown
        self._pool = ThreadPoolExecutor(workers, thread_name_prefix="google")
        self._lock = threading.Lock()
        self._waiting: list[dict[str, Any]] = []
        self._running: list[dict[str, Any]] = []
        self._last_end = 0.0
        self._done = 0
        self._blocked_at: float | None = None
        self._blocked_detail = ""

    async def run(self, label: str, fn: Callable[[], T]) -> T:
        if self._blocked_at and time.time() - self._blocked_at < self._cooldown:
            since = time.strftime("%H:%M", time.localtime(self._blocked_at))
            raise AdsTransparencyBlocked(
                f"Google bloqueó esta IP a las {since}; no se vuelve a pedir hasta {self._cooldown // 60:.0f} min después. "
                + self._blocked_detail
            )
        job = {"label": label, "queued_at": time.time()}
        with self._lock:
            self._waiting.append(job)
        return await asyncio.wrap_future(self._pool.submit(self._work, job, fn))

    def _work(self, job: dict[str, Any], fn: Callable[[], T]) -> T:
        with self._lock:
            self._waiting.remove(job)
            self._running.append(job)
            job["started_at"] = time.time()
        wait = self.gap - (time.monotonic() - self._last_end)
        if wait > 0:
            time.sleep(wait)
        try:
            result = fn()
            self._blocked_at = None
            return result
        except AdsTransparencyBlocked as exc:
            if self._cooldown:
                self._blocked_at, self._blocked_detail = time.time(), str(exc)
            raise
        finally:
            with self._lock:
                self._running.remove(job)
                self._last_end = time.monotonic()
                self._done += 1

    def state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": self._running[0] if self._running else None,
                "waiting": list(self._waiting),
                "done": self._done,
                "gap_seconds": self.gap,
                "blocked_at": self._blocked_at,
            }
