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
from typing import Any

import requests
from google_ads_transparency_mcp.scraper import (
    REGIONS,
    AdsTransparencyError,
    GoogleAdsTransparency,
)

from .firecrawl_page import PageBatch, scrape
from .playground.cache import save_raw

BASE = "https://adstransparency.google.com"
# Firecrawl guarda la página de un anunciante: una lectura de hace menos de 1 h vuelve en 2-3 s.
MAX_AGE_MS = 3600 * 1000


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
# 1 s de espera junta en una lectura los pedidos de todos los competidores (plan gratis: 10 por minuto).
_BATCH = PageBatch(f"{BASE}/?region=anywhere", _RUN, "google", window=1.0)


def rpc(path: str, req_body: dict[str, Any], authuser: str = "") -> dict[str, Any]:
    """Un pedido al RPC, en la misma lectura que los que lleguen junto con él."""
    res = _BATCH.call((path, req_body, authuser))
    if res["status"] != 200:
        raise AdsTransparencyError(f"{path} por Firecrawl respondió {res['status']}: {res['body'][:200]}")
    return json.loads(res["body"])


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

    @property
    def _previews(self) -> _SavedPreviews:
        return _SavedPreviews(self.preview_session)


class _SavedPreviews:
    """La sesión de las vistas previas, que guarda cada content.js que lee (save_raw)."""

    def __init__(self, session: requests.Session):
        self._session = session

    def get(self, url: str, **kwargs: Any) -> requests.Response:
        resp = self._session.get(url, **kwargs)
        if "content.js" in url:
            save_raw("google-preview", url, {"status": resp.status_code, "body": resp.text})
        return resp

    def __getattr__(self, name: str) -> Any:
        return getattr(self._session, name)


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
    page = scrape({"url": url, "formats": ["rawHtml"], "maxAge": MAX_AGE_MS})["rawHtml"]
    save_raw("google-pagina", url, page)
    return _rows(page)
