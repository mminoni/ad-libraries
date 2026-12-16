"""Playground local para probar a mano las bibliotecas de Meta y Google.

Arranque: `.venv/bin/ad-libraries-playground` (http://127.0.0.1:8765; otro puerto con --port).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import logging
import os
import threading
import time
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import requests
import uvicorn
from google_ads_transparency_mcp.scraper import AdsTransparencyBlocked
from meta_ads_collector.exceptions import RateLimitError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from ..brand_site import BrandInputError, rank_sites, search_results, site_for
from ..competitors import ReaderUnavailable, read_competitors
from ..google import GoogleSource
from ..meta import MetaSource
from ..models import Advertiser, SourceError
from ..query import normalize_domain, products_of
from .cache import DiskCache, default_cache
from .google_queue import GoogleQueue

STATIC = Path(__file__).parent / "static"
# Las excepciones van acá (la terminal o el log de nohup), nunca a la página.
log = logging.getLogger("ad_libraries.playground")

cache = default_cache()
# Leer los competidores cuesta créditos de Firecrawl: se guardan 30 días por dominio.
brands = DiskCache(cache.root / "marcas", 30 * 86400)
# Las imágenes de Google que sirve google_media: un archivo por URL (no cambian), así la búsqueda
# repetida no las vuelve a pedir a Google (2-5 s cada tanda).
google_media_dir = cache.root / "google-medios"
# Segundos entre llamadas a Google: 0 por defecto. Por el proxy cada llamada tarda ~0,6 s y la IP de
# salida cambia cada 10; en directo, con 3 s la IP de la Mac quedó bloqueada el 15/12 tras ~40
# llamadas. Ante el primer 429 se corta (max_retries=1) en vez de insistir.
GOOGLE_INTERVAL = float(os.environ.get("AD_LIBRARIES_GOOGLE_INTERVAL", "0"))
# Con ~/.config/ad-libraries/proxy (chmod 600; hoy Netsocks con salida US) Google va por ahí,
# con una sesión nueva cada 10 pedidos y ante cada 429; sin el archivo, o si no conecta, directo.
PROXY_FILE = Path("~/.config/ad-libraries/proxy").expanduser()
# Por el proxy cada conexión sale por otra IP: 3 pedidos a la vez (con 8 el proxy se saturó) y un
# bloqueo no frena la cola. En directo, de a uno y 15 min sin pedir tras un bloqueo.
# Cómo se listan los anuncios de Google: por defecto "firecrawl" (la página pública leída por Firecrawl,
# 1 crédito por lectura, sin pedir nada a Google desde acá: no lo frena un bloqueo). Con
# ~/.config/ad-libraries/google-via se elige "rpc" (proxy o directo) o "fallback" (el RPC y, si falla,
# Firecrawl).
GOOGLE_VIA_FILE = Path("~/.config/ad-libraries/google-via").expanduser()
GOOGLE_VIA = GOOGLE_VIA_FILE.read_text().strip() if GOOGLE_VIA_FILE.exists() else "firecrawl"
# Por Firecrawl, los 8 competidores a la vez: sus pedidos se juntan en una misma lectura.
google_queue = (
    GoogleQueue(gap=GOOGLE_INTERVAL, workers=8, cooldown=0) if GOOGLE_VIA == "firecrawl"
    else GoogleQueue(gap=GOOGLE_INTERVAL, workers=3, cooldown=0) if PROXY_FILE.exists()
    else GoogleQueue(gap=GOOGLE_INTERVAL)
)
google = GoogleSource(
    via=GOOGLE_VIA,
    min_interval=GOOGLE_INTERVAL,
    max_retries=1,
    proxy=PROXY_FILE.read_text().strip() if PROXY_FILE.exists() else "",
    # La copia de un anuncio de texto no cambia: 30 días por creativo.
    previews=DiskCache(cache.root / "google-previews", 30 * 86400),
)
# Por dónde sale Meta (~/.config/ad-libraries/meta-via): "firecrawl" (por defecto, decisión de Matías
# por estabilidad), "directo" o "proxy". Por Firecrawl, el GraphQL sale de la página que abre Firecrawl,
# con su IP: un pedido por competidor y los de todos los competidores en la misma lectura; si Firecrawl
# falla, directo con pausa (DIRECT_GAP_S). Directo, de a un pedido por segundo y, si Meta limita, el
# intento siguiente por el proxy. Desde nuestra IP y desde Netsocks Meta limitó con 8 competidores a la
# vez (16/12, 03:45-03:52).
META_VIA_FILE = Path("~/.config/ad-libraries/meta-via").expanduser()
META_VIA = META_VIA_FILE.read_text().strip() if META_VIA_FILE.exists() else "firecrawl"
META_FIRECRAWL = META_VIA == "firecrawl"
PROXY = PROXY_FILE.read_text().strip() if PROXY_FILE.exists() else None
META_PROXY = PROXY if META_VIA == "proxy" else None
# La sesión de Meta no es segura entre hilos: cada hilo tiene la suya; los 8 competidores a la vez
# (directo, la pausa entre pedidos los ordena).
meta_pool = ThreadPoolExecutor(8, thread_name_prefix="meta")
# La página de Meta de cada competidor, por mucho tiempo: una búsqueda nueva lista sus anuncios con un
# solo pedido, sin buscarla. Si un día lista 0, se busca de nuevo.
meta_page_ids = DiskCache(cache.root / "meta-paginas", 90 * 86400)
meta_local = threading.local()
# Intentos ante un corte, un timeout o un 429, cada uno con una sesión nueva.
TRIES = 3
# Páginas de Meta que se prueban por competidor antes de las de sus productos.
MAX_PAGES = 3


def meta() -> MetaSource:
    if not hasattr(meta_local, "source"):
        meta_local.source = MetaSource(proxy=META_PROXY, firecrawl=META_FIRECRAWL)
    return meta_local.source


def retrying(label: str, fn: Callable[[], Any], reset: Callable[[], None], on_block: bool = True) -> Any:
    """`fn` hasta TRIES veces, con una sesión nueva entre intentos. Cada falla va al log."""
    for attempt in range(1, TRIES + 1):
        try:
            return fn()
        except BrandInputError:
            raise
        except Exception as exc:
            # Reintentar un bloqueo desde la misma IP lo alarga: solo si el intento siguiente sale por otra.
            if attempt == TRIES or (isinstance(exc, (AdsTransparencyBlocked, RateLimitError)) and not on_block):
                raise
            log.warning("%s: intento %d falló (%s: %s); reintento con otra sesión", label, attempt, type(exc).__name__, exc)
            reset()
            time.sleep(attempt)
inflight: dict[str, asyncio.Future[Any]] = {}


async def cached(
    key: list[str], refresh: bool, compute: Callable[[], Awaitable[Any]], store: DiskCache = cache
) -> dict[str, Any]:
    """Respuesta guardada si está vigente; si no, la calcula una sola vez aunque la pidan varios a la vez."""
    if not refresh and (hit := store.get(key)):
        return {"data": hit[0], "cached_at": hit[1], "from_cache": True, "seconds": 0}
    name = "|".join(key)
    task = inflight.get(name)
    if task is None:
        task = inflight[name] = asyncio.ensure_future(_compute(key, compute, store))
        task.add_done_callback(lambda _: inflight.pop(name, None))
    # shield: si el navegador corta, el pedido compartido sigue y queda en caché.
    return await asyncio.shield(task)


async def _compute(key: list[str], compute: Callable[[], Awaitable[Any]], store: DiskCache) -> dict[str, Any]:
    started = time.monotonic()
    data = await compute()
    seconds = round(time.monotonic() - started, 1)
    log.info("%s: %s s", "|".join(key), seconds)
    return {"data": data, "cached_at": store.put(key, data), "from_cache": False, "seconds": seconds}


def on_meta(fn: Callable[[], Any]) -> Awaitable[Any]:
    return asyncio.wrap_future(meta_pool.submit(fn))


def google_country(country: str) -> str:
    return "anywhere" if country == "ALL" else country


def args(request: Request) -> tuple[str, bool]:
    q = request.query_params
    return q.get("country", "AR").upper(), q.get("refresh") == "1"


async def meta_pages(request: Request) -> JSONResponse:
    country, refresh = args(request)
    q, by = request.query_params["q"].strip(), request.query_params.get("by", "nombre")
    if by == "dominio":
        fn = lambda: [a.to_dict() for a in meta().search_advertiser(normalize_domain(q), country)]
    else:
        fn = lambda: [a.to_dict() for a in meta().search_pages(q, country)]
    return JSONResponse(await cached(["meta-pages", by, q.lower(), country], refresh, lambda: on_meta(fn)))


async def meta_ads(request: Request) -> JSONResponse:
    country, refresh = args(request)
    page_id, active = request.query_params["id"], request.query_params.get("active", "1") == "1"
    limit = int(request.query_params.get("limit", "30"))
    page = Advertiser("meta", page_id)
    fn = lambda: [a.to_dict() for a in meta().list_ads(page, country, active_only=active, limit=limit)]
    return JSONResponse(await cached(["meta-ads", page_id, country, str(active), str(limit)], refresh, lambda: on_meta(fn)))


async def google_advertisers(request: Request) -> JSONResponse:
    country, refresh = args(request)
    q = request.query_params["q"].strip()
    fn = lambda: [a.to_dict() for a in google.search_advertiser(q, google_country(country))]
    return JSONResponse(
        await cached(
            ["google-advertisers", q.lower(), country],
            refresh,
            lambda: google_queue.run(f"Buscar «{q}»", fn),
        )
    )


async def google_ads(request: Request) -> JSONResponse:
    country, refresh = args(request)
    adv_id, active = request.query_params["id"], request.query_params.get("active", "1") == "1"
    limit = int(request.query_params.get("limit", "8"))
    name = request.query_params.get("name", adv_id)
    adv = Advertiser("google", adv_id, name)
    fn = lambda: [a.to_dict() for a in google.list_ads(adv, google_country(country), active_only=active, limit=limit)]
    return JSONResponse(
        await cached(
            ["google-ads", adv_id, country, str(active), str(limit)],
            refresh,
            lambda: google_queue.run(f"{limit} anuncios de {name}", fn),
        )
    )


def find_sites(name: str, country: str, typo: bool = False) -> list[str]:
    """Los sitios de un nombre en un país. Cada búsqueda cuesta créditos: se guardan los resultados
    crudos, así un cambio en cómo se eligen no obliga a pagarla de nuevo."""
    key = ["busqueda", name.lower(), country]
    if hit := brands.get(key):
        rows = hit[0]["rows"]
    else:
        rows = search_results(name, country)
        brands.put(key, {"rows": rows})
    return rank_sites(rows, name, country, typo)


async def brand(request: Request) -> JSONResponse:
    """Los competidores de la marca, leídos con el código de AdsGPT. `q`: dominio, URL o nombre.

    Un nombre se busca en el país elegido; `sites` trae el dominio usado y los otros candidatos.
    """
    country, refresh = args(request)
    domain, sites = await asyncio.to_thread(site_for, request.query_params["q"], country, find_sites)
    loop = asyncio.get_running_loop()

    def early(read: dict[str, Any]) -> None:
        # Los competidores que ya se conocen: la página los muestra (/api/marca/avance) y sus anuncios
        # se piden ya, mientras se buscan por nombre los demás.
        early_reads[domain] = read
        loop.call_soon_threadsafe(prefetch, read["competitors"], country, read["brand"])

    try:
        # Por país: el sitio puede ser otro según desde dónde se lee (ALL, como antes, sin país).
        key = ["marca", domain] if country == "ALL" else ["marca", domain, country]
        body = await cached(key, refresh, lambda: asyncio.to_thread(read_competitors, domain, country, early), brands)
    finally:
        early_reads.pop(domain, None)
    prefetch(body["data"]["competitors"], country, body["data"].get("name", ""))
    return JSONResponse({**body, "sites": sites})


early_reads: dict[str, dict[str, Any]] = {}


async def brand_early(request: Request) -> JSONResponse:
    """Los competidores ya conocidos de una lectura en curso (`q`: un dominio), o ninguno."""
    read = early_reads.get(normalize_domain(request.query_params["q"]), {"brand": "", "competitors": []})
    return JSONResponse(read)


async def rival_meta(domain: str, name: str, country: str, refresh: bool, products: list[str]) -> dict[str, Any]:
    """La página de Meta de un competidor, elegida sola, y sus anuncios activos.

    Se prueban las candidatas en orden (dominio, tienda de apps, nombre exacto, productos) hasta
    una con anuncios activos: «no anuncia» sale de todas, no de una sola búsqueda. Una página que
    tenía anuncios activos en la muestra y lista 0 es una falla de Meta (se reintenta), igual que
    0 anuncios de un competidor que la semana pasada tenía.
    """
    key = ["competidor-meta", domain, country]
    before = cache.get(key, expired=True)
    had_ads = bool(before and before[0]["ads"] and time.time() - before[1] < 7 * 86400)

    other: list[MetaSource] = []  # la sesión de otra salida para el intento siguiente

    def fn() -> dict[str, Any]:
        m = other[-1] if other else meta()
        known = meta_page_ids.get([domain, country])
        if known:
            page = Advertiser(**known[0])
            if ads := m.list_ads(page, country, active_only=True, limit=10):
                return {"page": page.to_dict(), "ads": [a.to_dict() for a in ads], "tried": 1}
        candidates = m.pages_for(domain, name, country)
        tried = set()
        for page in [*candidates[:MAX_PAGES], None]:
            if page is None:  # ninguna candidata anuncia: las páginas de sus productos
                extra = [p for p in m.product_pages(products, country) if p.id not in tried]
                candidates += extra
                page = extra[0] if extra else None
                if page is None:
                    break
            tried.add(page.id)
            ads = m.list_ads(page, country, active_only=True, limit=10)  # una página de resultados
            if m.third_party(page, ads, domain, name):
                continue
            if ads:
                meta_page_ids.put([domain, country], page.to_dict())
                return {"page": page.to_dict(), "ads": [a.to_dict() for a in ads], "tried": len(tried)}
            if page.ad_count:
                raise SourceError(f"Meta listó 0 anuncios de {page.name}, que tenía {page.ad_count} activos en la muestra")
        if had_ads:
            raise SourceError(f"Meta devolvió 0 anuncios de {domain}, que la última vez tenía")
        m.check_alive()  # «no anuncia» solo si Meta sigue respondiendo
        return {"page": candidates[0].to_dict() if candidates else None, "ads": [], "tried": len(tried)}

    resets: list[None] = []

    def reset() -> None:
        resets.append(None)
        if META_VIA == "directo" and PROXY:  # directo falló: por el proxy, cada vez por otra salida
            other.append(MetaSource(proxy=PROXY))
        elif META_PROXY and len(resets) == TRIES - 1:  # por el proxy, la última vez directo
            other.append(MetaSource())
        else:
            meta_local.source = MetaSource(proxy=META_PROXY, firecrawl=META_FIRECRAWL)

    return await cached(key, refresh, lambda: on_meta(lambda: retrying(f"Meta {domain}", fn, reset, on_block=META_FIRECRAWL or bool(PROXY))))


async def rival_google(domain: str, name: str, country: str, refresh: bool, products: list[str]) -> dict[str, Any]:
    """El anunciante de Google de un competidor, por dominio, nombre o producto, y sus anuncios activos."""

    def fn() -> dict[str, Any]:
        adv, ads, shared = google.ads_by_domain(domain, name, google_country(country), limit=8, products=products)
        return {"advertiser": adv.to_dict() if adv else None, "ads": [a.to_dict() for a in ads], "shared": shared}

    return await cached(
        ["competidor-google", domain, country],
        refresh,
        lambda: google_queue.run(
            f"Anuncios de {domain}",
            lambda: retrying(f"Google {domain}", fn, lambda: google.reset(google_country(country)), on_block=google.via == "proxy"),
        ),
    )


RIVALS = {"meta": rival_meta, "google": rival_google}


async def brand_rival(request: Request) -> JSONResponse:
    country, refresh = args(request)
    q = request.query_params
    domain, name = normalize_domain(q["domain"]), q.get("name", "")
    products = products_of(q.get("reason", ""), name, q.get("brand", ""))
    return JSONResponse(await RIVALS[request.path_params["src"]](domain, name, country, refresh, products))


def prefetch(competitors: list[dict[str, str]], country: str, brand: str) -> None:
    """Los anuncios de todos los competidores, pedidos ya, sin esperar a que la página los pida de a
    3 (el navegador abre 6 conexiones por servidor). Cuando la página los pide, se suma al pedido en
    curso o los toma de la caché. Una falla acá solo va al log: la página vuelve a pedir."""
    def logged(task: asyncio.Future[Any]) -> None:
        if not task.cancelled() and task.exception():
            log.warning("prefetch: %s", task.exception())

    for c in competitors:
        for fn in RIVALS.values():
            products = products_of(c.get("reason", ""), c.get("name", ""), brand)
            asyncio.ensure_future(fn(normalize_domain(c["domain"]), c.get("name", ""), country, False, products)).add_done_callback(logged)


async def queue_state(request: Request) -> JSONResponse:
    return JSONResponse({**google_queue.state(), "via": google.via})


async def google_media(request: Request) -> Response:
    """Las imágenes de los anuncios de Google, servidas desde acá: los bloqueadores de anuncios del
    navegador cortan tpc.googlesyndication.com y la tarjeta quedaba sin imagen."""
    url = request.query_params.get("u", "")
    if not url.startswith("https://tpc.googlesyndication.com/"):
        return Response(status_code=404)
    headers = {"Cache-Control": "public, max-age=86400"}
    name = hashlib.sha1(url.encode()).hexdigest()
    if saved := next(google_media_dir.glob(f"{name}.*"), None):
        return Response(saved.read_bytes(), media_type=saved.suffix[1:].replace("_", "/"), headers=headers)
    resp = await asyncio.to_thread(requests.get, url, timeout=20)
    media_type = resp.headers.get("content-type", "")
    if resp.ok and media_type.startswith("image/"):
        google_media_dir.mkdir(exist_ok=True)
        (google_media_dir / f"{name}.{media_type.replace('/', '_')}").write_bytes(resp.content)
    return Response(resp.content, status_code=resp.status_code, media_type=media_type or None, headers=headers)


async def index(request: Request) -> FileResponse:
    return FileResponse(STATIC / "index.html")


async def blocked(request: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, AdsTransparencyBlocked):
        msg = (
            "Google frenó los pedidos de esta conexión por exceso. Suele durar horas; "
            "la cola espera 15 min antes de volver a probar."
        )
    else:
        msg = "Meta limitó los pedidos (rate limit). Esperá unos minutos y reintentá."
    log.warning("%s bloqueado: %s", request.url.path, exc)
    return JSONResponse({"error": msg, "kind": "bloqueo"}, status_code=503)


async def unavailable(request: Request, exc: Exception) -> JSONResponse:
    """Firecrawl sin clave, sin créditos o limitado: es nuestro, no del sitio de la marca."""
    log.error("%s %s: el servicio que lee los sitios no está disponible: %s", request.url.path, dict(request.query_params), exc)
    msg = "El servicio que lee los sitios no está disponible (sin créditos o sin clave). No es tu marca."
    return JSONResponse({"error": msg, "kind": "servicio"}, status_code=503)


async def failed(request: Request, exc: Exception) -> JSONResponse:
    """Un mensaje corto en castellano; la excepción va solo al log del servidor."""
    path = request.url.path
    if isinstance(exc, BrandInputError):
        return JSONResponse({"error": exc.message, "kind": "entrada", "suggestions": exc.suggestions}, status_code=422)
    log.error("%s %s falló", path, dict(request.query_params), exc_info=exc)
    if path == "/api/marca":
        msg = "No pudimos leer el sitio de esa marca. Puede estar caído o no dejarse leer; reintentá en un rato o probá con otro dominio."
    elif "meta" in path:
        msg = "Meta no respondió bien. Reintentá en un rato."
    else:
        msg = "Google no respondió bien. Reintentá en un rato."
    return JSONResponse({"error": msg, "kind": "error"}, status_code=502)


app = Starlette(
    routes=[
        Route("/", index),
        Route("/api/meta/pages", meta_pages),
        Route("/api/meta/ads", meta_ads),
        Route("/api/google/advertisers", google_advertisers),
        Route("/api/google/ads", google_ads),
        Route("/api/marca", brand),
        Route("/api/marca/avance", brand_early),
        Route("/api/marca/{src:str}", brand_rival),
        Route("/api/queue", queue_state),
        Route("/api/google/media", google_media),
        Mount("/static", StaticFiles(directory=STATIC)),
    ],
    # Con su propio manejador, un error de entrada no pasa por el de 500 de Starlette, que deja una traza en el log.
    exception_handlers={
        BrandInputError: failed,
        ReaderUnavailable: unavailable,
        AdsTransparencyBlocked: blocked,
        RateLimitError: blocked,
        Exception: failed,
    },
)


def main() -> None:
    parser = argparse.ArgumentParser(prog="ad-libraries-playground")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1")
    opts = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    uvicorn.run(app, host=opts.host, port=opts.port, log_level="warning")


if __name__ == "__main__":
    main()
