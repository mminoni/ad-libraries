"""El listado de Google Transparency leído por Firecrawl, en vez del RPC.

Firecrawl abre la página pública con su navegador y su IP y devuelve el HTML ya armado (rawHtml):
no pasa por nuestro proxy ni por nuestra IP, así que no lo frena un bloqueo de Google. Cada página
cuesta 1 crédito (también si Firecrawl la tiene en su caché).

- Dominio: la página muestra 4 creativos y el botón «See all ads», que se aprieta para ver 40, cada
  uno con su anunciante.
- Nombre: se escribe en el buscador y se elige la primera sugerencia, como haría una persona; la
  página pasa a listar los anuncios de ese anunciante (y de sus cuentas con el mismo nombre).
- Anunciante: 40 creativos.
Cada creativo trae su imagen (simgad), la miniatura de YouTube, la copia de un aviso de hotel o el
script de su vista previa content.js, que se lee como siempre (otro host, sin bloqueo). Con fechas de
ayer a hoy, la página solo lista lo que estuvo en circulación: los activos. No trae fechas por creativo.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import re
import time
from typing import Any

import requests

from .competitors import UNAVAILABLE, ReaderUnavailable, firecrawl_key
from .models import SourceError

SCRAPE = "https://api.firecrawl.dev/v2/scrape"
BASE = "https://adstransparency.google.com"
# Firecrawl guarda la página: una lectura de hace menos de 1 h vuelve en 2-3 s en vez de 5-8. Con
# acciones (apretar o escribir) no se usa: la página depende de ellas.
MAX_AGE_MS = 3600 * 1000

_IDS = re.compile(r"/advertiser/(AR\d+)/creative/(CR\d+)")
_NAME = re.compile(r'class="advertiser-name[^"]*"[^>]*>([^<]*)<')
_PREVIEW = re.compile(r'<script[^>]+src="(https://displayads-formats\.googleusercontent\.com/ads/preview/content\.js[^"]+)"')
_SIMGAD = re.compile(r'<img src="(https://tpc\.googlesyndication\.com/(?:archive/)?simgad/\d+)"[^>]*width="([\d.]+)"')
# Un aviso de hotel: nombre, logo y sus frases en el data-p del renderer de viajes.
_TRAVEL = re.compile(r'data-p="%\.@\.(?:null,)*\[&quot;(.*?)&quot;,&quot;//www\.gstatic\.com/travel-hotels[^\[]*?\[(&quot;.*?&quot;)\]')
# Un anuncio de texto se lista como la imagen de su texto, siempre de 348 de ancho; las de imagen
# miden otra cosa (719,5, 734, 710 en Razer).
TEXT_WIDTH = "348"
# La biblioteca no muestra algunos creativos («Sorry, we're not able to show you this ad»): no hay
# nada que mostrar de ellos, así que no se listan.
HIDDEN = "not able to show you this ad"

# Esperas medidas: con 1,5 s la página ya mostró el botón y, tras apretarlo, los 40 creativos.
_EXPAND = [
    {"type": "wait", "milliseconds": 1500},
    {"type": "executeJavascript", "script": "document.querySelector('.grid-expansion-button')?.click()"},
    {"type": "wait", "milliseconds": 1500},
]


def _search(name: str) -> list[dict[str, Any]]:
    return [
        {"type": "wait", "milliseconds": 1000},
        {"type": "click", "selector": "input"},
        {"type": "write", "text": name},
        {"type": "wait", "milliseconds": 2000},
        {"type": "executeJavascript", "script": "document.querySelector('material-select-item')?.click()"},
        {"type": "wait", "milliseconds": 2500},
    ]


def _page(url: str, actions: list[dict[str, Any]] | None = None) -> str:
    body: dict[str, Any] = {"url": url, "formats": ["rawHtml"]}
    if actions:
        body["actions"] = actions
    else:
        body["maxAge"] = MAX_AGE_MS
    for wait in (5, 10, 0):
        resp = requests.post(SCRAPE, json=body, headers={"Authorization": f"Bearer {firecrawl_key()}"}, timeout=120)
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
    """Los creativos de la página, con las claves de las filas del RPC (search_creatives). Lo que ya
    viene en el listado (la imagen, la copia de un aviso de hotel) queda en `content`."""
    rows = []
    for item in page.split("<creative-preview")[1:]:
        ids = _IDS.search(item)
        if not ids or HIDDEN in item:
            continue
        name = _NAME.search(item)
        preview = _PREVIEW.search(item)
        image = _SIMGAD.search(item)
        travel = _TRAVEL.search(item)
        row: dict[str, Any] = {
            "advertiser_id": ids.group(1),
            "advertiser_name": html.unescape(name.group(1)).strip() if name else "",
            "creative_id": ids.group(2),
            "format": "video" if "videocam" in item else "text" if travel or (image and image.group(2) == TEXT_WIDTH) else "image",
            "preview": html.unescape(preview.group(1)) if preview else "",
            "active": True,
            "first_shown": "",
            "last_shown": "",
        }
        if travel:
            lines = json.loads(f"[{html.unescape(travel.group(2))}]")
            row["content"] = {"headline": html.unescape(travel.group(1)), "description": " · ".join(lines)}
        elif image and not preview:
            row["content"] = {"image_url": image.group(1)}
        rows.append(row)
    return rows


def _url(path: str, region: str, **params: str) -> str:
    today = dt.date.today()
    query = {"region": region, **params, "start-date": str(today - dt.timedelta(days=1)), "end-date": str(today)}
    return f"{BASE}{path}?" + "&".join(f"{k}={v}" for k, v in query.items())


def by_domain(domain: str, region: str) -> list[dict[str, Any]]:
    """Los creativos activos que llevan a `domain`, hasta 40, de quien sea."""
    return _rows(_page(_url("/", region, domain=domain), _EXPAND))


def by_name(name: str, region: str) -> list[dict[str, Any]]:
    """Los creativos activos del anunciante que el buscador sugiere primero para `name` (puede no
    llamarse así: quien llama compara el nombre)."""
    return _rows(_page(_url("/", region), _search(name)))


def by_advertiser(advertiser_id: str, region: str, active_only: bool = True) -> list[dict[str, Any]]:
    """Los creativos de un anunciante: hasta 40, los activos si `active_only`."""
    url = _url(f"/advertiser/{advertiser_id}", region) if active_only else f"{BASE}/advertiser/{advertiser_id}?region={region}"
    return _rows(_page(url))
