"""Competidores de una marca, con el mismo código que AdsGPT (PR wortise/adsgpt#1470).

No se porta a Python: corre el camino de `readPage` que llega a los competidores, del checkout de
AdsGPT con Bun (read-competitors.ts). Lee el sitio de la marca con Firecrawl, busca su rubro en la
web y GPT elige hasta 8 competidores con dominio verificado. Cuesta créditos de Firecrawl (~7 por
marca) y tokens de OpenAI: el playground guarda el resultado por dominio.

Configuración (variables de entorno, con los valores de la Mac de Matías por defecto):
- ADSGPT_REPO: checkout de AdsGPT con el PR; su apps/server/.env da la clave de OpenAI.
- ADSGPT_OPENAI_PRELOAD: preload de Bun que llama a OpenAI directo en vez del AI Gateway.
- FIRECRAWL_KEY_FILE: archivo chmod 600 con la clave de Firecrawl (nunca se imprime);
  ~/.config/adsgpt/firecrawl-prod por defecto.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .models import SourceError

RUNNER = Path(__file__).with_name("read-competitors.ts")
ADSGPT_REPO = os.environ.get("ADSGPT_REPO", "/Users/matiminoni/orca/workspaces/adsgpt/basketstar")
PRELOAD = os.environ.get(
    "ADSGPT_OPENAI_PRELOAD",
    "/Users/matiminoni/orca/workspaces/adsgpt/hammerhead-dev-run/packages/ai/local-openai-preload.mjs",
)
FIRECRAWL_KEY_FILE = Path(os.environ.get("FIRECRAWL_KEY_FILE", "~/.config/adsgpt/firecrawl-prod")).expanduser()
# Estados de Firecrawl que son nuestros, no del sitio: clave inválida, sin créditos, límite.
UNAVAILABLE = {401, 402, 429}


class ReaderUnavailable(SourceError):
    """Firecrawl no está disponible para nosotros (sin clave, sin créditos o limitado): no es la marca."""


def firecrawl_key() -> str:
    try:
        return FIRECRAWL_KEY_FILE.read_text().strip()
    except FileNotFoundError as exc:
        raise ReaderUnavailable(f"No está la clave de Firecrawl en {FIRECRAWL_KEY_FILE}") from exc


def read_competitors(domain: str, country: str = "ALL", early: Callable[[dict[str, Any]], None] = lambda _: None) -> dict[str, Any]:
    """{name, domain, country, market, category, summary, competitors: [{name, domain, reason}]}.

    `country` (si no es ALL): desde dónde se lee el sitio, que puede cambiar con el país.
    `early` recibe la marca y los competidores que GPT nombró con su sitio apenas responde, antes de
    que se busquen por nombre los que vinieron sin sitio (unos 5 s antes de la lista final)."""
    env = {**os.environ, "ADSGPT_REPO": ADSGPT_REPO, "FIRECRAWL_API_KEY": firecrawl_key()}
    with tempfile.TemporaryDirectory() as tmp:
        out, err = Path(tmp) / "brand.json", Path(tmp) / "stderr.txt"
        with err.open("w") as err_file:
            proc = subprocess.Popen(
                ["bun", "run", "--preload", PRELOAD, str(RUNNER), f"https://{domain}", str(out), country],
                cwd=Path(ADSGPT_REPO) / "apps" / "server",
                env=env,
                stdout=subprocess.PIPE,
                stderr=err_file,
                text=True,
            )
            timer = threading.Timer(300, proc.kill)
            timer.start()
            assert proc.stdout is not None
            lines = []
            for line in proc.stdout:
                if line.startswith("avance "):
                    early(json.loads(line.removeprefix("avance ")))
                else:
                    lines.append(line)
            returncode = proc.wait()
            timer.cancel()
        stderr = err.read_text()
        if returncode == 3:
            raise ReaderUnavailable(f"Firecrawl no está disponible al leer {domain}: {stderr.strip().splitlines()[-1]}")
        if returncode != 0 or not out.exists():
            text = (stderr or "".join(lines)).strip().splitlines()
            # El error de Firecrawl trae su mensaje en una línea "message"; si no, las últimas.
            tail = [line.strip() for line in text if '"message"' in line][:2] or text[-3:]
            raise SourceError(f"AdsGPT no pudo leer {domain}: {' '.join(tail)[:400]}")
        return json.loads(out.read_text())
