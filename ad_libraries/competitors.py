"""Competidores de una marca, con el mismo código que AdsGPT (PR wortise/adsgpt#1470).

No se porta a Python: corre `readPage` del checkout de AdsGPT con Bun (read-competitors.ts),
como la evaluación de ese PR. Lee el sitio de la marca con Firecrawl, busca su rubro en la web y
GPT elige hasta 8 competidores con dominio verificado. Cuesta créditos de Firecrawl (~10 por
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


def read_competitors(domain: str) -> dict[str, Any]:
    """{name, domain, country, market, category, summary, competitors: [{name, domain, reason}]}."""
    env = {**os.environ, "ADSGPT_REPO": ADSGPT_REPO, "FIRECRAWL_API_KEY": firecrawl_key()}
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "brand.json"
        done = subprocess.run(
            ["bun", "run", "--preload", PRELOAD, str(RUNNER), f"https://{domain}", str(out)],
            cwd=Path(ADSGPT_REPO) / "apps" / "server",
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        if done.returncode == 3:
            raise ReaderUnavailable(f"Firecrawl no está disponible al leer {domain}: {done.stderr.strip().splitlines()[-1]}")
        if done.returncode != 0 or not out.exists():
            tail = (done.stderr or done.stdout).strip().splitlines()[-3:]
            raise SourceError(f"AdsGPT no pudo leer {domain}: {' '.join(tail)[:400]}")
        return json.loads(out.read_text())
