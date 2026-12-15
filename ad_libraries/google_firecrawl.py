"""El listado de Google Transparency leído por Firecrawl, en vez del RPC.

Firecrawl abre la página pública con su navegador y su IP y devuelve el HTML ya armado (rawHtml):
no pasa por nuestro proxy ni por nuestra IP, así que sirve cuando el proxy no responde o Google
bloqueó la conexión. Cada página cuesta 1 crédito (también si Firecrawl la tiene en su caché).

- La página de un dominio muestra 4 creativos, con su anunciante: alcanza para saber quién anuncia
  hacia ese sitio.
- La de un anunciante muestra 40, cada uno con su imagen (simgad), la miniatura de YouTube o el
  script de su vista previa content.js, que se lee como siempre (otro host, sin bloqueo).
- Con fechas de ayer a hoy, la página solo trae lo que estuvo en circulación: los activos. No trae
  fechas por creativo.
"""

from __future__ import annotations

import datetime as dt
import html
import re
import time
from typing import Any

import requests

from .competitors import UNAVAILABLE, ReaderUnavailable, firecrawl_key
from .models import SourceError

SCRAPE = "https://api.firecrawl.dev/v2/scrape"
BASE = "https://adstransparency.google.com"
# Firecrawl guarda la página: una lectura de hace menos de 1 h vuelve en 2-3 s en vez de 5-8.
MAX_AGE_MS = 3600 * 1000

_IDS = re.compile(r"/advertiser/(AR\d+)/creative/(CR\d+)")
_NAME = re.compile(r'class="advertiser-name[^"]*"[^>]*>([^<]*)<')
_PREVIEW = re.compile(r'<script[^>]+src="(https://displayads-formats\.googleusercontent\.com/ads/preview/content\.js[^"]+)"')
_SIMGAD = re.compile(r'<img src="(https://tpc\.googlesyndication\.com/(?:archive/)?simgad/\d+)"[^>]*width="([\d.]+)"')
# Un anuncio de texto se lista como la imagen de su texto, siempre de 348 de ancho; las de imagen
# miden otra cosa (719,5, 734, 710 en Razer).
TEXT_WIDTH = "348"


def _page(url: str) -> str:
    for wait in (5, 10, 0):
        resp = requests.post(
            SCRAPE,
            json={"url": url, "formats": ["rawHtml"], "maxAge": MAX_AGE_MS},
            headers={"Authorization": f"Bearer {firecrawl_key()}"},
            timeout=90,
        )
        if resp.status_code != 429 or not wait:
            break
        # Límite de pedidos por minuto del plan: se espera lo que pide y se vuelve a probar.
        time.sleep(float(resp.headers.get("Retry-After") or wait))
    if resp.status_code in UNAVAILABLE:
        raise ReaderUnavailable(f"Firecrawl respondió {resp.status_code} al leer Google Transparency")
    if not resp.ok:
        raise SourceError(f"Firecrawl no pudo leer {url}: {resp.status_code} {resp.text[:200]}")
    return resp.json()["data"]["rawHtml"]


def _rows(page: str) -> list[dict[str, Any]]:
    """Los creativos de la página, con las claves de las filas del RPC (search_creatives)."""
    rows = []
    for item in page.split("<creative-preview")[1:]:
        ids = _IDS.search(item)
        if not ids:
            continue
        name = _NAME.search(item)
        preview = _PREVIEW.search(item)
        image = _SIMGAD.search(item)
        row: dict[str, Any] = {
            "advertiser_id": ids.group(1),
            "advertiser_name": html.unescape(name.group(1)).strip() if name else "",
            "creative_id": ids.group(2),
            "format": "video" if "videocam" in item else "text" if image and image.group(2) == TEXT_WIDTH else "image",
            "preview": html.unescape(preview.group(1)) if preview else "",
            "active": True,
            "first_shown": "",
            "last_shown": "",
        }
        if image and not preview:
            row["image_url"] = image.group(1)  # la imagen ya está en el listado
        rows.append(row)
    return rows


def _url(path: str, region: str, active_only: bool, **params: str) -> str:
    query = {"region": region, **params}
    if active_only:
        today = dt.date.today()
        query |= {"start-date": str(today - dt.timedelta(days=1)), "end-date": str(today)}
    return f"{BASE}{path}?" + "&".join(f"{k}={v}" for k, v in query.items())


def by_domain(domain: str, region: str) -> list[dict[str, Any]]:
    """Los creativos activos que llevan a `domain` (los 4 que muestra la página), de quien sea."""
    return _rows(_page(_url("/", region, True, domain=domain)))


def by_advertiser(advertiser_id: str, region: str, active_only: bool = True) -> list[dict[str, Any]]:
    """Los creativos de un anunciante: hasta 40, los activos si `active_only`."""
    return _rows(_page(_url(f"/advertiser/{advertiser_id}", region, active_only)))
