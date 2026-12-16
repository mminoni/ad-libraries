"""Google Transparency por Firecrawl: el mismo RPC, llamado desde la página que abre Firecrawl.

Firecrawl abre adstransparency.google.com con su navegador y su IP, y un script en esa página llama
al RPC interno (SearchCreatives, SearchSuggestions…) como lo hace la propia página. No pasa por nuestro
proxy ni por nuestra IP, así que no lo frena un bloqueo, y trae lo mismo que el RPC directo: estado
activo, fechas y el link de la vista previa de cada creativo.

Cada lectura de Firecrawl cuesta 1 crédito y tarda unos 5 s, haga uno o treinta pedidos: los pedidos
que llegan juntos (los competidores de una marca se piden todos a la vez) se juntan en una sola
lectura y corren en paralelo dentro de la página. El plan de Firecrawl permite 2 lecturas a la vez.

`advertiser_page` lee la página pública de un anunciante (los creativos activos con su imagen o su
vista previa) para «Buscar a mano», que pide de a un anunciante.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import re
import threading
import time
from concurrent.futures import Future
from typing import Any

import requests
from google_ads_transparency_mcp.scraper import (
    REGIONS,
    AdsTransparencyError,
    GoogleAdsTransparency,
)

from .competitors import UNAVAILABLE, ReaderUnavailable, firecrawl_key
from .models import SourceError

SCRAPE = "https://api.firecrawl.dev/v2/scrape"
BASE = "https://adstransparency.google.com"
# Firecrawl guarda la página: una lectura de hace menos de 1 h vuelve en 2-3 s en vez de 5-8. Con
# acciones (un script) no se usa: lo que vuelve es lo que el script trae ahora.
MAX_AGE_MS = 3600 * 1000
# Cuánto se espera a que lleguen más pedidos antes de hacer la lectura.
WINDOW_S = 0.4


def _scrape(body: dict[str, Any]) -> dict[str, Any]:
    for wait in (5, 10, 0):
        resp = requests.post(SCRAPE, json=body, headers={"Authorization": f"Bearer {firecrawl_key()}"}, timeout=150)
        if resp.status_code != 429 or not wait:
            break
        # Límite de pedidos por minuto del plan: se espera lo que pide y se vuelve a probar.
        time.sleep(float(resp.headers.get("Retry-After") or wait))
    if resp.status_code in UNAVAILABLE:
        raise ReaderUnavailable(f"Firecrawl respondió {resp.status_code} al leer Google Transparency")
    if not resp.ok:
        raise SourceError(f"Firecrawl no pudo leer {body['url']}: {resp.status_code} {resp.text[:200]}")
    return resp.json()["data"]


# Corre los pedidos en paralelo desde la página y devuelve [{status, body}] en el mismo orden.
_RUN = """(async () => {
const calls = %s;
const out = await Promise.all(calls.map(async ([path, body, authuser]) => {
  try {
    const r = await fetch(path + '?authuser=' + authuser, {method: 'POST',
      headers: {'content-type': 'application/x-www-form-urlencoded'}, body: 'f.req=' + encodeURIComponent(JSON.stringify(body))});
    return {status: r.status, body: await r.text()};
  } catch (e) { return {status: 0, body: String(e)}; }
}));
return JSON.stringify(out);
})()"""


def _run(calls: list[tuple[str, dict[str, Any], str]]) -> list[dict[str, Any]]:
    data = _scrape({
        "url": f"{BASE}/?region=anywhere",
        "formats": ["rawHtml"],
        "actions": [{"type": "wait", "milliseconds": 500}, {"type": "executeJavascript", "script": _RUN % json.dumps(calls)}],
    })
    return json.loads(data["actions"]["javascriptReturns"][0]["value"])


_lock = threading.Lock()
_pending: list[tuple[tuple[str, dict[str, Any], str], Future[dict[str, Any]]]] = []


def _flush() -> None:
    with _lock:
        batch = _pending[:]
        _pending.clear()
    try:
        results = _run([call for call, _ in batch])
    except (requests.RequestException, SourceError, KeyError, IndexError, ValueError) as exc:
        # La lectura falló: falla cada pedido, con su causa (si no, quedan esperando).
        for _, fut in batch:
            fut.set_exception(exc)
        return
    for (call, fut), res in zip(batch, results):
        if res["status"] == 200:
            fut.set_result(json.loads(res["body"]))
        else:
            fut.set_exception(AdsTransparencyError(f"{call[0]} por Firecrawl respondió {res['status']}: {res['body'][:200]}"))


def rpc(path: str, req_body: dict[str, Any], authuser: str = "") -> dict[str, Any]:
    """Un pedido al RPC, hecho junto con los que lleguen en los próximos WINDOW_S segundos."""
    fut: Future[dict[str, Any]] = Future()
    with _lock:
        _pending.append(((path, req_body, authuser), fut))
        if len(_pending) == 1:
            threading.Timer(WINDOW_S, _flush).start()
    return fut.result(timeout=300)


class FirecrawlClient(GoogleAdsTransparency):
    """El cliente del RPC con los pedidos por Firecrawl y las vistas previas por `previews` (directo)."""

    def __init__(self, region: str, previews: requests.Session):
        # Sin el __init__ del cliente: ese abre el Transparency Center desde acá para tomar cookies.
        self.preview_session = previews
        self._region = region
        self._use_region = region != "anywhere"
        self._region_num = REGIONS[region]["1"] if self._use_region else 0

    def _rpc(self, path: str, req_body: dict[str, Any], authuser: str = "") -> dict[str, Any]:
        return rpc(path, req_body, authuser)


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


def advertiser_page(advertiser_id: str, region: str, active_only: bool = True) -> list[dict[str, Any]]:
    """Los creativos de la página de un anunciante: hasta 40, los activos (de ayer a hoy) si `active_only`."""
    url = f"{BASE}/advertiser/{advertiser_id}?region={region}"
    if active_only:
        today = dt.date.today()
        url += f"&start-date={today - dt.timedelta(days=1)}&end-date={today}"
    return _rows(_scrape({"url": url, "formats": ["rawHtml"], "maxAge": MAX_AGE_MS})["rawHtml"])
