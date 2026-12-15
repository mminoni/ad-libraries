"""Competidores de una marca, con el mismo código que AdsGPT (PR wortise/adsgpt#1470).

No se porta a Python: corre `read-competitors.ts` del checkout de AdsGPT con Bun, que lee el sitio
de la marca con Firecrawl, busca su rubro en la web y GPT elige hasta 8 competidores con dominio
verificado. El script emite cada etapa como una línea NDJSON con prefijo `@@` (sitio, marca,
parcial, final) para que el playground muestre los competidores apenas llegan. Cuesta créditos de
Firecrawl y tokens de OpenAI: el playground guarda el resultado por dominio.

Configuración (variables de entorno, con los valores de la Mac de Matías por defecto):
- ADSGPT_REPO: checkout de AdsGPT con el PR; su apps/server/.env da la clave de OpenAI.
- ADSGPT_OPENAI_PRELOAD: preload de Bun que llama a OpenAI directo en vez del AI Gateway.
- FIRECRAWL_KEY_FILE: archivo chmod 600 con la clave de Firecrawl (nunca se imprime).
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .models import SourceError

RUNNER = Path(__file__).with_name("read-competitors.ts")
ADSGPT_REPO = os.environ.get("ADSGPT_REPO", "/Users/matiminoni/orca/workspaces/adsgpt/basketstar")
PRELOAD = os.environ.get(
    "ADSGPT_OPENAI_PRELOAD",
    "/Users/matiminoni/orca/workspaces/adsgpt/hammerhead-dev-run/packages/ai/local-openai-preload.mjs",
)
FIRECRAWL_KEY_FILE = Path(
    os.environ.get("FIRECRAWL_KEY_FILE", "~/.orca/bots/forbes/work/adsgpt-competidores/.firecrawl-prod")
).expanduser()
# Tope de tiempo de una lectura completa: una marca lenta no deja la página esperando para siempre.
TIMEOUT = float(os.environ.get("AD_LIBRARIES_BRAND_TIMEOUT", "180"))


def _env() -> dict[str, str]:
    return {
        **os.environ,
        "ADSGPT_REPO": ADSGPT_REPO,
        "FIRECRAWL_API_KEY": FIRECRAWL_KEY_FILE.read_text().strip(),
    }


def stream_competitors(domain: str, timeout: float = TIMEOUT) -> Iterator[dict[str, Any]]:
    """Cada evento del script de AdsGPT: {stage: sitio|marca|busqueda|parcial|elegidos|final|error}."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "brand.json"
        proc = subprocess.Popen(
            ["bun", "run", "--preload", PRELOAD, str(RUNNER), f"https://{domain}", str(out)],
            cwd=Path(ADSGPT_REPO) / "apps" / "server",
            env=_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        lines: queue.Queue[str | None] = queue.Queue()
        err: list[str] = []

        def read_stdout() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                lines.put(line)
            lines.put(None)

        def read_stderr() -> None:
            assert proc.stderr is not None
            for line in proc.stderr:
                err.append(line.rstrip())
                if len(err) > 40:
                    del err[:20]

        threading.Thread(target=read_stdout, daemon=True).start()
        threading.Thread(target=read_stderr, daemon=True).start()
        end = time.monotonic() + timeout
        final: dict[str, Any] | None = None
        try:
            while True:
                remaining = end - time.monotonic()
                if remaining <= 0:
                    raise SourceError(f"AdsGPT tardó más de {int(timeout)} s leyendo {domain}.")
                try:
                    line = lines.get(timeout=remaining)
                except queue.Empty:
                    raise SourceError(f"AdsGPT tardó más de {int(timeout)} s leyendo {domain}.") from None
                if line is None:
                    break
                if not line.startswith("@@"):
                    continue
                try:
                    event = json.loads(line[2:])
                except json.JSONDecodeError:
                    continue
                if event.get("stage") == "final":
                    final = event
                yield event
            code = proc.wait(timeout=10)
            if final is None:
                tail = " ".join(err[-3:]).strip()
                raise SourceError(f"AdsGPT no pudo leer {domain}: {tail[:400]}")
            if code != 0 and out.exists():
                final = json.loads(out.read_text())
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)


def read_competitors(domain: str) -> dict[str, Any]:
    """{name, domain, country, market, category, summary, competitors: [{name, domain, reason}]}."""
    result: dict[str, Any] | None = None
    for event in stream_competitors(domain):
        if event.get("stage") == "final":
            result = {k: event.get(k) for k in ("name", "domain", "country", "market", "category", "summary", "area", "offer", "competitors")}
    if result is None:
        raise SourceError(f"AdsGPT no pudo leer {domain}.")
    return result
