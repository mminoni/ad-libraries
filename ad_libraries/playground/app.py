"""Playground local para probar a mano las bibliotecas de Meta y Google.

Arranque: `.venv/bin/ad-libraries-playground` (http://127.0.0.1:8765; otro puerto con --port).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import requests
import uvicorn
from google_ads_transparency_mcp.scraper import AdsTransparencyBlocked, AdsTransparencyError
from meta_ads_collector.exceptions import MetaAdsError, RateLimitError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from ..brand_site import BrandInputError, rank_sites, search_results, site_for
from ..competitors import stream_competitors
from ..google import GoogleSource
from ..meta import MetaSource
from ..models import Advertiser
from ..query import normalize_domain, shared_domain
from .cache import DiskCache, default_cache
from .google_queue import COOLDOWN, GoogleQueue

STATIC = Path(__file__).parent / "static"
# Las excepciones van acá (la terminal o el log de launchd), nunca a la página.
log = logging.getLogger("ad_libraries.playground")

# Ninguna llamada de red del playground queda colgada para siempre: el cliente de Google del fork
# no pone timeout en sus sesiones y el proxy puede cortar un túnel a mitad de un pedido. El de
# conexión es corto (un túnel muerto falla en 4 s en vez de esperar minutos); el de lectura deja
# bajar una portada lenta por el proxy.
CONNECT_TIMEOUT = float(os.environ.get("AD_LIBRARIES_CONNECT_TIMEOUT", "4"))
HTTP_TIMEOUT = float(os.environ.get("AD_LIBRARIES_HTTP_TIMEOUT", "10"))
_original_request = requests.Session.request


def _bounded_request(self: requests.Session, method: str, url: str, **kwargs: Any) -> requests.Response:
    if kwargs.get("timeout") is None:
        kwargs["timeout"] = (CONNECT_TIMEOUT, HTTP_TIMEOUT)
    return _original_request(self, method, url, **kwargs)


requests.Session.request = _bounded_request  # type: ignore[method-assign]

# El fork reintenta abrir sesión nueva hasta 3 veces por su cuenta; con el proxy caído eso son
# minutos. Los reintentos acotados los hace google_call (dos intentos, cada uno con sesión nueva).
import google_ads_transparency_mcp.scraper as _google_scraper  # noqa: E402

_google_scraper.NEW_EXIT_ATTEMPTS = int(os.environ.get("AD_LIBRARIES_GOOGLE_NEW_EXIT", "1"))

cache = default_cache()
# Los resultados crudos de buscar un nombre (Firecrawl) y la resolución nombre→sitio: 30 días.
brands = DiskCache(cache.root / "marcas", 30 * 86400)
# La lectura de una marca (Firecrawl + GPT) y sus competidores: 7 días, por dominio y país.
brand_reads = DiskCache(cache.root / "marca", 7 * 86400)

# Con ~/.config/ad-libraries/proxy (chmod 600; hoy Netsocks con salida US) Google va por ahí,
# con una sesión nueva cada 10 pedidos y ante cada 429 o túnel caído; sin el archivo, o si no
# conecta, directo.
PROXY_FILE = Path("~/.config/ad-libraries/proxy").expanduser()
PROXY = PROXY_FILE.read_text().strip() if PROXY_FILE.exists() else ""
# Segundos entre llamadas a Google. Por el proxy se pueden atender varios pedidos a la vez (cada
# sesión sale por otra IP); en directo, de a uno y espaciados.
GOOGLE_INTERVAL = float(os.environ.get("AD_LIBRARIES_GOOGLE_INTERVAL", "0"))
GOOGLE_WORKERS = int(os.environ.get("AD_LIBRARIES_GOOGLE_WORKERS", "1"))
GOOGLE_ATTEMPTS = int(os.environ.get("AD_LIBRARIES_GOOGLE_ATTEMPTS", "2"))
GOOGLE_MAX_RETRIES = int(os.environ.get("AD_LIBRARIES_GOOGLE_MAX_RETRIES", "1"))
GOOGLE_BACKOFF = float(os.environ.get("AD_LIBRARIES_GOOGLE_BACKOFF", "8"))
# Cada cuántos segundos se late la conexión del proxy (si el túnel queda ocioso, se cae).
GOOGLE_KEEPALIVE = float(os.environ.get("AD_LIBRARIES_GOOGLE_KEEPALIVE", "6"))
google_queue = GoogleQueue(
    gap=0.0 if PROXY else GOOGLE_INTERVAL,
    workers=GOOGLE_WORKERS,
    cooldown=0 if PROXY else COOLDOWN,
)
_google_local = threading.local()


def google_source() -> GoogleSource:
    """Un cliente por hilo: cada uno con su sesión y sus cookies (no se comparten entre hilos)."""
    src: GoogleSource | None = getattr(_google_local, "src", None)
    if src is None:
        src = GoogleSource(min_interval=GOOGLE_INTERVAL, max_retries=GOOGLE_MAX_RETRIES, proxy=PROXY)
        _google_local.src = src
    return src


_google_down_until = 0.0


async def google_call(label: str, fn: Callable[[GoogleSource], Any]) -> Any:
    """Un pedido a Google con reintentos acotados; ante un bloqueo o túnel caído, sesión nueva."""
    global _google_down_until
    if PROXY and time.time() < _google_down_until:
        raise SourceUnavailable("Google no respondió")
    last: Exception | None = None
    for attempt in range(1, GOOGLE_ATTEMPTS + 1):
        started = time.monotonic()

        def job() -> Any:
            src = google_source()
            try:
                return fn(src)
            except Exception:
                src.reset()
                raise

        try:
            result = await google_queue.run(label if attempt == 1 else f"{label} · reintento {attempt}", job)
            log.info("Google: %s listo en %.2f s", label, time.monotonic() - started)
            return result
        except (AdsTransparencyError, requests.RequestException, TimeoutError, ConnectionError) as exc:
            last = exc
            log.warning("Google: %s falló (intento %d/%d): %s", label, attempt, GOOGLE_ATTEMPTS, exc)
            if attempt < GOOGLE_ATTEMPTS:
                await asyncio.sleep(0.4 * attempt)
    log.error("Google: %s agotó los reintentos", label, exc_info=last)
    if PROXY and (
        isinstance(last, (requests.RequestException, TimeoutError, ConnectionError, AdsTransparencyBlocked))
        or "no conectó" in str(last)
        or "Could not reach" in str(last)
    ):
        # El proxy está caído o bloqueado: los próximos competidores fallan rápido con su
        # tarjeta «Reintentar» en vez de encolar minutos uno detrás de otro.
        _google_down_until = time.time() + GOOGLE_BACKOFF
    raise SourceUnavailable("Google no respondió")


# La sesión de Meta no es segura entre hilos: un cliente por hilo, y varios hilos para atender a
# los competidores en paralelo. Ante un error se descarta el cliente y se reintenta con uno nuevo.
META_WORKERS = int(os.environ.get("AD_LIBRARIES_META_WORKERS", "5"))
META_ATTEMPTS = int(os.environ.get("AD_LIBRARIES_META_ATTEMPTS", "3"))
meta_pool = ThreadPoolExecutor(META_WORKERS, thread_name_prefix="meta")
_meta_local = threading.local()


def meta_source() -> MetaSource:
    src: MetaSource | None = getattr(_meta_local, "src", None)
    if src is None:
        src = MetaSource()
        _meta_local.src = src
    return src


async def meta_call(label: str, fn: Callable[[MetaSource], Any]) -> Any:
    """Un pedido a Meta con reintentos acotados; si falla, sesión nueva."""
    last: Exception | None = None
    for attempt in range(1, META_ATTEMPTS + 1):
        started = time.monotonic()

        def job() -> Any:
            src = meta_source()
            try:
                return fn(src)
            except Exception:
                _meta_local.src = None
                raise

        try:
            result = await asyncio.wrap_future(meta_pool.submit(job))
            log.info("Meta: %s listo en %.2f s", label, time.monotonic() - started)
            return result
        except (MetaAdsError, requests.RequestException, TimeoutError, ConnectionError, OSError) as exc:
            last = exc
            log.warning("Meta: %s falló (intento %d/%d): %s", label, attempt, META_ATTEMPTS, exc)
            if attempt < META_ATTEMPTS:
                await asyncio.sleep(0.5 * attempt)
    log.error("Meta: %s agotó los reintentos", label, exc_info=last)
    raise SourceUnavailable("Meta no respondió")


inflight: dict[str, asyncio.Future[Any]] = {}
MSG_BRAND = "No pudimos leer el sitio de esa marca. Puede estar caído o no dejarse leer; reintentá en un rato o probá con otro dominio."


class SourceUnavailable(Exception):
    """Una fuente no respondió después de los reintentos; la página muestra el aviso y «Reintentar»."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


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
    return {"data": data, "cached_at": store.put(key, data), "from_cache": False, "seconds": round(time.monotonic() - started, 1)}


def google_country(country: str) -> str:
    return "anywhere" if country == "ALL" else country


def args(request: Request) -> tuple[str, bool]:
    q = request.query_params
    return q.get("country", "AR").upper(), q.get("refresh") == "1"


async def meta_pages(request: Request) -> JSONResponse:
    country, refresh = args(request)
    q, by = request.query_params["q"].strip(), request.query_params.get("by", "nombre")
    if by == "dominio":
        fn = lambda src: [a.to_dict() for a in src.search_advertiser(normalize_domain(q), country)]
    else:
        fn = lambda src: [a.to_dict() for a in src.search_pages(q, country)]
    return JSONResponse(await cached(["meta-pages", by, q.lower(), country], refresh, lambda: meta_call(f"Páginas de «{q}»", fn)))


async def meta_ads(request: Request) -> JSONResponse:
    country, refresh = args(request)
    page_id, active = request.query_params["id"], request.query_params.get("active", "1") == "1"
    limit = int(request.query_params.get("limit", "30"))
    page = Advertiser("meta", page_id)
    fn = lambda src: [a.to_dict() for a in src.list_ads(page, country, active_only=active, limit=limit)]
    return JSONResponse(await cached(["meta-ads", page_id, country, str(active), str(limit)], refresh, lambda: meta_call(f"{limit} anuncios de {page_id}", fn)))


async def google_advertisers(request: Request) -> JSONResponse:
    country, refresh = args(request)
    q = request.query_params["q"].strip()
    fn = lambda src: [a.to_dict() for a in src.search_advertiser(q, google_country(country))]
    return JSONResponse(await cached(["google-advertisers", q.lower(), country], refresh, lambda: google_call(f"Buscar «{q}»", fn)))


async def google_ads(request: Request) -> JSONResponse:
    country, refresh = args(request)
    adv_id, active = request.query_params["id"], request.query_params.get("active", "1") == "1"
    limit = int(request.query_params.get("limit", "8"))
    name = request.query_params.get("name", adv_id)
    adv = Advertiser("google", adv_id, name)
    fn = lambda src: [a.to_dict() for a in src.list_ads(adv, google_country(country), active_only=active, limit=limit)]
    return JSONResponse(await cached(["google-ads", adv_id, country, str(active), str(limit)], refresh, lambda: google_call(f"{limit} anuncios de {name}", fn)))


def find_sites(name: str, country: str, typo: bool = False) -> list[str]:
    """Los sitios de un nombre en un país. Cada búsqueda cuesta créditos: se guardan los resultados
    crudos, así un cambio en cómo se eligen no obliga a pagarla de nuevo. Para «Todos», si ese
    nombre ya se buscó en un país, se reutilizan sus resultados crudos y se rankean con el criterio
    de Todos (no se paga otra búsqueda por el mismo nombre)."""
    key = ["busqueda", name.lower(), country]
    hit = brands.get(key)
    if hit is None and country == "ALL":
        for other in ("AR", "MX", "ES", "US", "CL", "CO", "PE", "UY"):
            shared = brands.get(["busqueda", name.lower(), other])
            if shared is not None:
                hit = shared
                brands.put(key, shared[0])
                break
    if hit:
        rows = hit[0]["rows"]
    else:
        rows = search_results(name, country)
        brands.put(key, {"rows": rows})
    return rank_sites(rows, name, country, typo)


def resolve_site(q: str, country: str) -> tuple[str, list[str]]:
    """Dominio y candidatos de lo escrito, con la resolución guardada 7 días (el GET de
    confirmación no se repite en cada búsqueda tibia)."""
    key = ["sitio", " ".join(q.split()).lower(), country]
    if hit := brand_reads.get(key):
        return hit[0]["domain"], hit[0]["sites"]
    domain, sites = site_for(q, country, find_sites)
    brand_reads.put(key, {"domain": domain, "sites": sites})
    return domain, sites


def brand_key(domain: str, country: str) -> list[str]:
    return ["marca", domain, country]


def brand_shared_key(domain: str) -> list[str]:
    # La lectura de AdsGPT no depende del país (solo del dominio): se comparte entre países para
    # no pagar dos veces la misma lectura, pero cada país tiene su propia entrada por dominio.
    return ["marca-sitio", domain]


def cached_brand(domain: str, country: str) -> tuple[dict[str, Any], float] | None:
    hit = brand_reads.get(brand_key(domain, country))
    if hit is None:
        shared = brand_reads.get(brand_shared_key(domain))
        if shared is None:
            return None
        data, saved_at = shared
        brand_reads.put(brand_key(domain, country), data)
        return data, saved_at
    return hit


def normalize_brand(ev: dict[str, Any], domain: str) -> dict[str, Any]:
    rivals: list[dict[str, str]] = []
    seen: set[str] = set()
    for c in ev.get("competitors") or []:
        d = (c.get("domain") or "").strip()
        if not d or d in seen:
            continue
        seen.add(d)
        rivals.append({"domain": d, "name": (c.get("name") or d).strip(), "reason": (c.get("reason") or "").strip()})
    return {
        "name": ev.get("name") or domain,
        "domain": ev.get("domain") or domain,
        "category": ev.get("category") or "",
        "summary": ev.get("summary") or "",
        "market": ev.get("market"),
        "country": ev.get("country"),
        "area": ev.get("area"),
        "offer": ev.get("offer"),
        "competitors": rivals,
    }


brand_jobs: dict[str, dict[str, Any]] = {}


def publish(job: dict[str, Any], event: dict[str, Any]) -> None:
    for q in list(job["subs"]):
        try:
            q.put_nowait(event)
        except Exception:
            pass


async def run_brand(domain: str, country: str, key: str) -> None:
    """Lee la marca en un hilo (Bun + Firecrawl + GPT) y transmite cada etapa a los que escuchan."""
    job = brand_jobs[key]
    started = time.monotonic()
    inbox: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def work() -> None:
        try:
            for ev in stream_competitors(domain):
                loop.call_soon_threadsafe(inbox.put_nowait, ("event", ev))
        except Exception as exc:
            loop.call_soon_threadsafe(inbox.put_nowait, ("error", exc))
        finally:
            loop.call_soon_threadsafe(inbox.put_nowait, ("end", None))

    threading.Thread(target=work, name=f"marca-{domain}", daemon=True).start()
    brand_ev: dict[str, Any] | None = None
    competitors: list[dict[str, str]] = []
    final_ev: dict[str, Any] | None = None
    failure: Exception | None = None
    try:
        while True:
            kind, value = await inbox.get()
            if kind == "end":
                break
            if kind == "error":
                failure = value
                continue
            ev = value
            stage = ev.get("stage")
            if stage in ("sitio", "marca", "busqueda", "parcial", "elegidos", "final"):
                log.info("Marca %s: %s en %.2f s", domain, stage, time.monotonic() - started)
            if stage == "marca":
                brand_ev = ev.get("brand") or {}
                publish(job, {
                    "stage": "marca",
                    "brand": normalize_brand({**brand_ev, "competitors": []}, domain),
                    "seconds": round(time.monotonic() - started, 2),
                })
            elif stage == "parcial":
                competitors = normalize_brand({"competitors": ev.get("competitors") or []}, domain)["competitors"]
                publish(job, {"stage": "competidores", "competitors": competitors, "parcial": True})
            elif stage == "final":
                final_ev = ev
    except Exception as exc:
        failure = exc
    seconds = round(time.monotonic() - started, 2)
    if final_ev is not None:
        data = normalize_brand(final_ev, domain)
        saved = brand_reads.put(brand_key(domain, country), data)
        brand_reads.put(brand_shared_key(domain), data)
        result = {"data": data, "cached_at": saved, "from_cache": False, "seconds": seconds}
        job["result"] = result
        publish(job, {"stage": "listo", **result})
    elif brand_ev is not None and competitors:
        # Quedó la lista parcial (falló la segunda pasada): se muestra igual, sin guardarla 7 días.
        data = normalize_brand({**brand_ev, "competitors": competitors}, domain)
        result = {"data": data, "cached_at": time.time(), "from_cache": False, "seconds": seconds, "parcial": True}
        job["result"] = result
        log.warning("Marca %s: lista parcial (%s)", domain, failure)
        publish(job, {"stage": "listo", **result})
    else:
        job["error"] = (MSG_BRAND, "error")
        log.error("Marca %s falló: %s", domain, failure)
        publish(job, {"stage": "error", "error": MSG_BRAND, "kind": "error"})
    publish(job, {"stage": "_end"})
    brand_jobs.pop(key, None)


async def follow_brand(domain: str, country: str, refresh: bool) -> AsyncIterator[dict[str, Any]]:
    """Sigue la lectura de una marca; si ya está en curso, se suma a la misma."""
    key = f"{domain}|{country}|{'r' if refresh else ''}"
    job = brand_jobs.get(key)
    if job is None:
        job = {"subs": []}
        brand_jobs[key] = job
        job["task"] = asyncio.ensure_future(run_brand(domain, country, key))
    q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    job["subs"].append(q)
    try:
        while True:
            ev = await q.get()
            if ev.get("stage") == "_end":
                break
            yield ev
    finally:
        if q in job["subs"]:
            job["subs"].remove(q)


def sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def brand_stream(request: Request) -> StreamingResponse:
    """Mi marca en streaming: sitio, marca, competidores parciales, lista final."""
    country, refresh = args(request)
    text = request.query_params["q"]

    async def gen() -> AsyncIterator[str]:
        try:
            domain, sites = await asyncio.to_thread(resolve_site, text, country)
        except BrandInputError as exc:
            yield sse("error", {"error": exc.message, "kind": "entrada", "suggestions": exc.suggestions})
            return
        except Exception as exc:
            log.error("/api/marca/stream %s: no se pudo resolver el sitio", text, exc_info=exc)
            yield sse("error", {"error": MSG_BRAND, "kind": "error"})
            return
        yield sse("sitio", {"domain": domain, "sites": sites})
        if not refresh:
            hit = cached_brand(domain, country)
            if hit is not None:
                data, saved_at = hit
                yield sse("listo", {"data": data, "cached_at": saved_at, "from_cache": True, "seconds": 0, "sites": sites})
                return
        async for ev in follow_brand(domain, country, refresh):
            stage = ev.get("stage")
            if stage == "marca":
                yield sse("marca", ev)
            elif stage == "competidores":
                yield sse("competidores", ev)
            elif stage == "listo":
                yield sse("listo", {**ev, "sites": sites})
            elif stage == "error":
                yield sse("error", {"error": ev.get("error", MSG_BRAND), "kind": ev.get("kind", "error")})
                return

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


async def brand(request: Request) -> JSONResponse:
    """Los competidores de la marca, leídos con el código de AdsGPT. `q`: dominio, URL o nombre."""
    country, refresh = args(request)
    domain, sites = await asyncio.to_thread(resolve_site, request.query_params["q"], country)
    if not refresh:
        hit = cached_brand(domain, country)
        if hit is not None:
            data, saved_at = hit
            return JSONResponse({"data": data, "cached_at": saved_at, "from_cache": True, "seconds": 0, "sites": sites})
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    async for ev in follow_brand(domain, country, refresh):
        if ev.get("stage") == "listo":
            result = ev
        elif ev.get("stage") == "error":
            error = ev
    if error is not None:
        return JSONResponse({"error": error.get("error", MSG_BRAND), "kind": error.get("kind", "error")}, status_code=502)
    assert result is not None
    return JSONResponse({**result, "sites": sites})


def error_body(path: str, exc: Exception) -> dict[str, Any]:
    if isinstance(exc, BrandInputError):
        return {"error": exc.message, "kind": "entrada", "suggestions": exc.suggestions}
    if isinstance(exc, SourceUnavailable):
        log.error("%s: %s", path, exc.message)
        return {"error": exc.message, "kind": "fuente"}
    log.error("%s falló", path, exc_info=exc)
    if isinstance(exc, AdsTransparencyBlocked) or "google" in path:
        return {"error": "Google no respondió", "kind": "fuente"}
    if isinstance(exc, (RateLimitError, MetaAdsError)) or "meta" in path:
        return {"error": "Meta no respondió", "kind": "fuente"}
    return {"error": MSG_BRAND, "kind": "error"}


async def competidor_meta(domain: str, name: str, country: str, refresh: bool) -> dict[str, Any]:
    """La página de Meta de un competidor, elegida sola, y sus anuncios activos."""
    def fn(src: MetaSource) -> dict[str, Any]:
        page = src.page_for(domain, name, country)
        ads = src.list_ads(page, country, active_only=True, limit=10) if page else []
        return {"page": page.to_dict() if page else None, "ads": [a.to_dict() for a in ads]}

    return await cached(["competidor-meta", domain, country], refresh, lambda: meta_call(f"Meta de {domain}", fn))


async def competidor_google(domain: str, name: str, country: str, refresh: bool) -> dict[str, Any]:
    """El anunciante de Google de un competidor, por dominio, y sus anuncios activos: una llamada."""
    if shared_domain(domain, name):
        # Google lista los anuncios por anunciante: los de AdMob son de Google LLC, no se separan.
        return {"data": {"advertiser": None, "ads": [], "shared": True}, "from_cache": False, "cached_at": time.time(), "seconds": 0}

    async def compute() -> dict[str, Any]:
        # La llamada al Transparency Center va por la cola y el proxy; las vistas previas salen
        # directo y en paralelo, fuera de la cola (otro host, sin límite por IP).
        adv, rows = await google_call(
            f"Google de {domain}",
            lambda src: src.search_by_domain(domain, name, google_country(country)),
        )
        if adv is None:
            return {"advertiser": None, "ads": []}
        ads = await asyncio.to_thread(google_source().ads_from_rows, adv, rows, google_country(country), 8)
        return {"advertiser": adv.to_dict(), "ads": [a.to_dict() for a in ads]}

    return await cached(["competidor-google", domain, country], refresh, compute)


async def brand_meta(request: Request) -> JSONResponse:
    country, refresh = args(request)
    domain, name = normalize_domain(request.query_params["domain"]), request.query_params.get("name", "")
    return JSONResponse(await competidor_meta(domain, name, country, refresh))


async def brand_google(request: Request) -> JSONResponse:
    country, refresh = args(request)
    domain, name = normalize_domain(request.query_params["domain"]), request.query_params.get("name", "")
    return JSONResponse(await competidor_google(domain, name, country, refresh))


async def brand_rival(request: Request) -> JSONResponse:
    """Meta y Google de un competidor en un solo pedido, cada fuente por separado (una conexión
    del navegador por competidor, sin cola de 6 conexiones)."""
    country, refresh = args(request)
    domain, name = normalize_domain(request.query_params["domain"]), request.query_params.get("name", "")

    async def one(src: str) -> dict[str, Any]:
        try:
            if src == "meta":
                return await competidor_meta(domain, name, country, refresh)
            return await competidor_google(domain, name, country, refresh)
        except Exception as exc:
            return {"error": error_body(f"/api/marca/{src}", exc)}

    meta_body, google_body = await asyncio.gather(one("meta"), one("google"))
    return JSONResponse({"meta": meta_body, "google": google_body})


async def queue_state(request: Request) -> JSONResponse:
    return JSONResponse({**google_queue.state(), "via": "proxy" if PROXY else "directo"})


async def google_media(request: Request) -> Response:
    """Las imágenes de los anuncios de Google, servidas desde acá: los bloqueadores de anuncios del
    navegador cortan tpc.googlesyndication.com y la tarjeta quedaba sin imagen."""
    url = request.query_params.get("u", "")
    if not url.startswith("https://tpc.googlesyndication.com/"):
        return Response(status_code=404)
    resp = await asyncio.to_thread(requests.get, url, timeout=20)
    return Response(
        resp.content,
        status_code=resp.status_code,
        media_type=resp.headers.get("content-type"),
        headers={"Cache-Control": "public, max-age=86400"},
    )


async def precalentar() -> None:
    """Abre las sesiones del proxy para AR y ALL mientras llega el primer pedido: cada conexión
    nueva del proxy tarda ~7 s. Corre en segundo plano, sin bloquear el arranque."""
    if not PROXY:
        return
    for country in ("AR", "anywhere"):
        try:
            await google_queue.run(f"Precalentar Google {country}", lambda c=country: google_source().warm(c))
            log.info("Google: sesión de %s lista", country)
        except Exception as exc:
            log.warning("No se pudo precalentar Google (%s): %s", country, exc)
    try:
        # Latido inmediato: la sesión de AR quedó ociosa mientras se abría la de ALL.
        await google_queue.run("Latido Google", lambda: google_source().keep_alive())
    except Exception:
        pass


async def mantener_google() -> None:
    """Late la conexión del proxy cada pocos segundos para que no se caiga por ociosa."""
    if not PROXY or GOOGLE_KEEPALIVE <= 0:
        return
    while True:
        await asyncio.sleep(GOOGLE_KEEPALIVE)
        st = google_queue.state()
        if st["done"] < 1 or st["running"] or st["waiting"]:
            continue  # espera a que no haya pedidos reales: el latido no los frena
        started = time.monotonic()
        try:
            await google_queue.run("Latido Google", lambda: google_source().keep_alive())
            log.info("Latido Google en %.2f s", time.monotonic() - started)
        except Exception as exc:
            log.warning("Latido Google falló: %s", exc)
            await asyncio.sleep(12)


@asynccontextmanager
async def vida(app: Starlette):
    asyncio.create_task(precalentar())
    asyncio.create_task(mantener_google())
    yield


async def index(request: Request) -> FileResponse:
    return FileResponse(STATIC / "index.html")


async def blocked(request: Request, exc: Exception) -> JSONResponse:
    is_google = isinstance(exc, AdsTransparencyBlocked)
    log.warning("%s bloqueado: %s", request.url.path, exc)
    return JSONResponse({"error": "Google no respondió" if is_google else "Meta no respondió", "kind": "fuente"}, status_code=503)


async def failed(request: Request, exc: Exception) -> JSONResponse:
    """Un mensaje corto en castellano; la excepción va solo al log del servidor."""
    path = request.url.path
    if isinstance(exc, BrandInputError):
        return JSONResponse({"error": exc.message, "kind": "entrada", "suggestions": exc.suggestions}, status_code=422)
    if isinstance(exc, SourceUnavailable):
        log.error("%s %s: %s", path, dict(request.query_params), exc.message)
        return JSONResponse({"error": exc.message, "kind": "fuente"}, status_code=502)
    log.error("%s %s falló", path, dict(request.query_params), exc_info=exc)
    if path == "/api/marca":
        msg = MSG_BRAND
    elif "meta" in path:
        msg = "Meta no respondió"
    else:
        msg = "Google no respondió"
    return JSONResponse({"error": msg, "kind": "error"}, status_code=502)


app = Starlette(
    routes=[
        Route("/", index),
        Route("/api/meta/pages", meta_pages),
        Route("/api/meta/ads", meta_ads),
        Route("/api/google/advertisers", google_advertisers),
        Route("/api/google/ads", google_ads),
        Route("/api/marca", brand),
        Route("/api/marca/stream", brand_stream),
        Route("/api/marca/meta", brand_meta),
        Route("/api/marca/google", brand_google),
        Route("/api/marca/rival", brand_rival),
        Route("/api/queue", queue_state),
        Route("/api/google/media", google_media),
        Mount("/static", StaticFiles(directory=STATIC)),
    ],
    exception_handlers={AdsTransparencyBlocked: blocked, RateLimitError: blocked, Exception: failed},
    lifespan=vida,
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
