"""Caché en disco de las respuestas del playground, por consulta y con vencimiento."""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any


def default_cache() -> DiskCache:
    """~/.cache/ad-libraries, con vencimiento de AD_LIBRARIES_CACHE_HOURS (12 h por defecto)."""
    root = Path(os.environ.get("AD_LIBRARIES_CACHE_DIR", Path.home() / ".cache" / "ad-libraries"))
    return DiskCache(root, float(os.environ.get("AD_LIBRARIES_CACHE_HOURS", "12")) * 3600)


class DiskCache:
    def __init__(self, root: Path, ttl_seconds: float):
        self.root = root
        self.ttl = ttl_seconds
        root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: list[str]) -> Path:
        return self.root / (hashlib.sha1(json.dumps(key).encode()).hexdigest() + ".json")

    def get(self, key: list[str], expired: bool = False) -> tuple[Any, float] | None:
        """(valor, guardado_en) si hay una respuesta vigente (o vencida, con `expired`); None si no hay."""
        path = self._path(key)
        if not path.exists():
            return None
        entry = json.loads(path.read_text())
        if not expired and time.time() - entry["saved_at"] > self.ttl:
            return None
        return entry["value"], entry["saved_at"]

    def put(self, key: list[str], value: Any) -> float:
        saved_at = time.time()
        self._path(key).write_text(json.dumps({"key": key, "saved_at": saved_at, "value": value}, ensure_ascii=False))
        return saved_at
