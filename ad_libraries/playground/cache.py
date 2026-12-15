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

    def get(self, key: list[str]) -> tuple[Any, float] | None:
        """(valor, guardado_en) si hay una respuesta vigente; None si no hay o venció."""
        path = self._path(key)
        try:
            entry = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(entry, dict) or "saved_at" not in entry or "value" not in entry:
            return None
        if time.time() - entry["saved_at"] > self.ttl:
            return None
        return entry["value"], entry["saved_at"]

    def put(self, key: list[str], value: Any) -> float:
        saved_at = time.time()
        path = self._path(key)
        # La carpeta puede haber sido borrada mientras el servidor corre; se recrea siempre.
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.{time.time_ns()}.tmp")
        tmp.write_text(json.dumps({"key": key, "saved_at": saved_at, "value": value}, ensure_ascii=False))
        os.replace(tmp, path)
        return saved_at
