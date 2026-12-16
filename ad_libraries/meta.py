"""Meta Ad Library sin token, sobre el fork mminoni/MetaAdsCollector."""

from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from google_ads_transparency_mcp.analysis import destination_host
from meta_ads_collector import MetaAdsCollector
from meta_ads_collector.constants import SEARCH_KEYWORD, SEARCH_PAGE
from meta_ads_collector.exceptions import RateLimitError
from meta_ads_collector.models import Ad as MetaAd
from meta_ads_collector.models import PageSearchResult

from .firecrawl_page import PageBatch
from .models import Ad, Advertiser, SourceError
from .query import (
    kind_of_query,
    name_keys,
    named_like,
    normalize_domain,
    part_of_name,
    shared_domain,
    stem_of,
)

# Anuncios del país que se miran para elegir la página correcta de un nombre o un dominio.
SAMPLE = 30
# Tiendas de apps: un juego o una app lleva ahí, no a su dominio.
APP_STORES = {"play.google.com", "apps.apple.com", "itunes.apple.com", "store.steampowered.com", "store.epicgames.com"}
# Anuncios hacia el dominio que necesita una página sin el nombre de la marca para ser la suya.
MIN_OWN = 5
# Una búsqueda que siempre trae anuncios activos: si viene vacía, Meta está frenando la IP. Una sola
# respuesta vale para todos los competidores durante CANARY_TTL.
CANARY = ("nike", "US")
CANARY_TTL = 60
_canary_pool = ThreadPoolExecutor(1)
_canary_lock = threading.Lock()
_canary: tuple[float, Future[bool]] | None = None
# Solo en la UE Meta publica el alcance de anuncios comerciales (DSA): se pide con enrich_ad.
EU = set(["AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"])


# El GraphQL de la Biblioteca, desde la página que abre Firecrawl (firecrawl_page.py): el payload que
# arma meta_ads_collector, con el token lsd y la versión de esa página.
_RUN = r"""(async () => {
const html = document.documentElement.innerHTML;
const lsd = (html.match(/"LSD",\[\],\{"token":"([^"]+)"/) || [])[1] || '';
const page = {lsd, jazoest: String(2 + [...lsd].reduce((a, ch) => a + ch.charCodeAt(0), 0))};
for (const [k, re] of [['__rev', /"server_revision":(\d+)/], ['__hs', /"haste_session":"([^"]+)"/],
    ['__spin_r', /"__spin_r":(\d+)/], ['__spin_t', /"__spin_t":(\d+)/], ['__hsi', /"hsi":"(\d+)"/]]) {
  const m = html.match(re); if (m) page[k] = m[1];
}
const one = async (p) => {
  const body = {...p, ...page};
  for (const k of ['__dyn', '__csr', 'fb_dtsg', '__hsdp', '__hblp']) delete body[k];
  try {
    const r = await fetch('/api/graphql/', {method: 'POST', body: new URLSearchParams(body).toString(), headers: {
      'content-type': 'application/x-www-form-urlencoded', 'x-fb-lsd': lsd, 'x-fb-friendly-name': p.fb_api_req_friendly_name}});
    return {status: r.status, body: await r.text()};
  } catch (e) { return {status: 0, body: String(e)}; }
};
// De a 3 a la vez, y el que Meta limita va de nuevo en la misma página después de 2 s (hasta 2 veces):
// cada lectura de Firecrawl cuenta, y todos los a la vez hacían que Meta limitara la página. Uno limitado
// todavía después de eso es que Meta limita la página: los que faltan no se hacen y responden lo mismo,
// para ir en la lectura siguiente (como el port a TypeScript, meta-graphql.ts).
const calls = %s, out = new Array(calls.length);
let next = 0, limited;
await Promise.all([0, 1, 2].map(async () => {
  while (next < calls.length && !limited) {
    const i = next++;
    for (let tries = 0; !limited; tries++) {
      out[i] = await one(calls[i]);
      if (!out[i].body.includes('Rate limit exceeded')) break;
      if (tries === 2) limited = out[i];
      else await new Promise((r) => setTimeout(r, 2000));
    }
  }
}));
return JSON.stringify(Array.from(out, (reply) => reply || limited));
})()"""
# Los de una ronda de todos los competidores van en una sola página (plan gratis de Firecrawl: 10
# lecturas por minuto), de a 3 a la vez dentro de ella. Se esperan 1 s: acá cada competidor arma su
# cliente de meta_ads_collector (un pedido a facebook.com por los tokens) y sus pedidos llegan hasta ~1 s
# separados. Con 200 ms, como el port a TypeScript, la primera ronda de Despegar AR fue en 5 lecturas
# (1, 1, 1, 4 y 2 pedidos) y el límite de 8 por minuto la frenó: 87 s y 11 créditos (16/12).
_BATCH = PageBatch(
    "https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=US&media_type=all", _RUN, "meta", 1500,
    window=1.0, max_calls=16,
)
# Lecturas por pedido limitado antes de dejar que la librería lo trate como límite.
FIRECRAWL_TRIES = 4


@dataclass
class _Reply:
    """Lo que meta_ads_collector lee de una respuesta: el estado y el texto."""

    status_code: int
    text: str

    def json(self) -> Any:
        return json.loads(self.text.removeprefix("for (;;);"))


# Desde nuestra IP, un pedido al GraphQL de Meta cada DIRECT_GAP_S como mucho, entre todos los hilos:
# Meta limita la IP tras una ráfaga (la evaluación, con ~6 pedidos por competidor y varios a la vez).
DIRECT_GAP_S = 1.0
_direct_lock = threading.Lock()
_direct_last = [0.0]


def _pace_direct() -> None:
    with _direct_lock:
        wait = _direct_last[0] + DIRECT_GAP_S - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _direct_last[0] = time.monotonic()


class MetaSource:
    platform = "meta"

    def __init__(self, proxy: str | None = None, firecrawl: bool = False):
        """Con `firecrawl`, cada pedido al GraphQL sale de la página que abre Firecrawl, junto con los
        de los otros competidores; sin pausas entre páginas (no es nuestra IP)."""
        # Meta da 10 anuncios por pedido; el siguiente lleva un cursor de la misma sesión, y por Firecrawl
        # cada lectura es otra sesión (Meta lo rechaza como «Rate limit exceeded»): por Firecrawl, 10.
        self._sample = 10 if firecrawl else SAMPLE
        self._sample_ads: dict[tuple[str, str], list[MetaAd]] = {}
        if not firecrawl:
            # Por el proxy, una salida que no responde se deja rápido: quien llama prueba otra.
            self._collector = MetaAdsCollector(proxy=proxy, timeout=15, max_retries=1) if proxy else MetaAdsCollector()
            if not proxy:
                client = self._collector.client
                send = client._make_graphql_request

                def paced(payload: dict[str, str], headers: dict[str, str]) -> Any:
                    _pace_direct()
                    return send(payload, headers)

                client._make_graphql_request = paced
            return
        self._collector = MetaAdsCollector(rate_limit_delay=0, jitter=0)
        client = self._collector.client
        # No abre facebook.com desde acá: el token y la versión son los de la página de Firecrawl. Sin
        # _init_time la sesión contaba como vieja y cada hilo la renovaba con un pedido a facebook.com
        # (~0,6-1 s, desparejo): los pedidos de los competidores llegaban separados, en varias lecturas.
        client._initialized = True
        client._init_time = time.time()
        client._max_session_age = float("inf")
        direct = client._make_graphql_request

        def request(payload: dict[str, str], headers: dict[str, str]) -> Any:
            try:
                # Meta limita a veces una página de Firecrawl («Rate limit exceeded»): el pedido va de
                # nuevo, ya, en la lectura siguiente (otra página, otra IP), sin la espera de la librería.
                for _ in range(FIRECRAWL_TRIES):
                    res = _BATCH.call(payload)
                    if "Rate limit exceeded" not in res["body"]:
                        break
                return _Reply(res["status"], res["body"])
            except SourceError:
                # Firecrawl no está (sin créditos, caído): directo desde acá, con pausa y un token propio.
                _pace_direct()
                client.initialize()
                payload |= {"lsd": client._tokens.get("lsd", ""), "jazoest": client._calculate_jazoest(client._tokens.get("lsd", ""))}
                headers["x-fb-lsd"] = payload["lsd"]
                return direct(payload, headers)

        client._make_graphql_request = request

    def search_advertiser(self, query: str, country: str = "AR", active_only: bool = False) -> list[Advertiser]:
        """Id de página, dominio o nombre -> páginas, la que más anuncia en el país primero.

        El typeahead de Meta devuelve todas las páginas homónimas (Mercado Pago tiene
        una por país) sin decir cuál anuncia dónde, así que se cruza con una muestra
        de anuncios del país: buscar el nombre o el dominio y contar por página.
        `active_only`: solo cuentan los anuncios activos de la muestra.
        """
        kind = kind_of_query(query)
        if kind == "id":
            return [Advertiser(self.platform, query.strip())]
        q = normalize_domain(query) if kind == "domain" else query.strip()
        sample = list(
            self._collector.search(query=q, country=country, status="ALL", max_results=self._sample)
        )
        if active_only:
            sample = [ad for ad in sample if ad.is_active is not False]
        stem = q.split(".")[0] if kind == "domain" else q
        if kind == "domain":
            # El host del link es el dominio o un subdominio: «unity» no vale para unityxsphere.com.
            sample = [ad for ad in sample if any(_on_domain(c.link_url or "", q) for c in ad.creatives)]
        counts = Counter(ad.page.id for ad in sample if ad.page)
        names = {ad.page.id: ad.page.name for ad in sample if ad.page}
        found = [
            Advertiser(self.platform, pid, names[pid], n, note=f"{n} de {len(sample)} anuncios de la muestra en {country}")
            for pid, n in counts.most_common()
        ]
        # Páginas cuyo nombre coincide primero: la búsqueda también trae a quien menciona la marca o
        # enlaza a su sitio (un restaurante que linkea a su local en Rappi).
        want = _squash(stem)
        # Si la muestra no trae una página con ese nombre, el typeahead la completa; de él salen
        # también la foto, los seguidores y la verificación de las páginas de la muestra.
        pages = {p.id: p for p in self.search_pages(stem, country)}
        for a in found:
            if a.id in pages:
                p = pages.pop(a.id)
                a.picture, a.likes, a.verified, a.url = p.picture, p.likes, p.verified, p.url
            else:
                a.url = f"https://www.facebook.com/{a.id}"
        for p in pages.values():
            p.ad_count, p.note = 0, "typeahead; sin anuncios en la muestra"
        found += pages.values()
        found.sort(key=lambda a: want not in _squash(a.name))
        return found

    def pages_for(self, domain: str, name: str = "", country: str = "AR") -> list[Advertiser]:
        """Las páginas que pueden ser de un competidor, en el orden en que se prueban; `note` dice por qué.

        1. Las que hoy publican anuncios activos que llevan a su dominio, si se llaman como la marca o
           tienen la mayoría de esos anuncios: un revendedor o un juego de la tienda de epicgames.com
           también lleva al dominio y no es la marca. Después, las que llevan a una tienda de apps
           (Google Play, App Store) con el nombre de la marca.
        2. Las del typeahead con el nombre exacto de la marca o del dominio: verificada primero.
        Si el nombre es la marca del dominio más otra palabra («Apple Music» en apple.com), el dueño del
        dominio («Apple») anuncia hacia él y el producto tiene página propia, el dominio es compartido:
        solo cuentan las páginas con el nombre completo.
        Meta limita la IP tras una ráfaga: el caso común es un solo pedido. La muestra del dominio (30
        anuncios en una página de resultados) ya trae los anuncios de la página que lleva a él, y
        list_ads los usa sin pedir de nuevo; el typeahead se pide solo si la muestra no alcanza.
        Meta frenada devuelve vacío sin error: «no anuncia» sale después de una búsqueda de control
        (check_alive, en quien llama).
        """
        domain = normalize_domain(domain)
        stem = stem_of(domain)
        sample = self._search(query=domain, country=country)
        self._sample_ads = {}
        linked, store, names, info = Counter(), Counter(), {}, {}
        for ad in sample:
            if not ad.page:
                continue
            names[ad.page.id], info[ad.page.id] = ad.page.name, ad.page
            self._sample_ads.setdefault((ad.page.id, country), []).append(ad)
            links = [c.link_url or "" for c in ad.creatives]
            if any(_on_domain(u, domain) for u in links):
                linked[ad.page.id] += 1
            elif any(destination_host(u) in APP_STORES for u in links):
                store[ad.page.id] += 1
        total = sum(linked.values())
        # Sin el nombre de la marca, solo una página que domina la muestra: «Aibotagency» con 2 de 3
        # anuncios hacia epicgames.com es un tercero. Si el dominio es una tienda (steampowered.com), los
        # que llevan a él son sus juegos: solo cuenta el nombre.
        store_domain = any(_on_domain(f"https://{s}/", domain) for s in APP_STORES)
        own = [pid for pid in linked if named_like(names[pid], domain, name)
               or (not store_domain and linked[pid] * 2 > total and linked[pid] >= MIN_OWN)]
        own.sort(key=lambda pid: (not named_like(names[pid], domain, name), -linked[pid]))

        def from_sample(pid: str) -> Advertiser:
            page = info[pid]
            return Advertiser(self.platform, pid, page.name, picture=page.profile_picture_url or "",
                              likes=page.likes, verified=page.verified, url=f"https://www.facebook.com/{pid}")

        if own and not shared_domain(domain, name):
            # La página de la marca está en la muestra con sus anuncios: sin typeahead (un pedido menos).
            out = [from_sample(pid) for pid in own]
            for page in out:
                page.ad_count, page.note = linked[page.id], f"sus anuncios llevan a {domain}"
            return out
        # El dominio solo si el nombre no es ya la marca del dominio («Naldo» y naldo.com.ar traen lo mismo).
        queries = [name] if stem in name_keys(name) else [name, stem]
        with ThreadPoolExecutor(2) as pool:  # a la vez: por Firecrawl, en la misma lectura
            found = list(pool.map(lambda q: self.search_pages(q, country), dict.fromkeys(filter(None, queries))))
        typeahead = {p.id: p for pages in found for p in pages}
        # Sin el país, «Argentina Virtual» queda en «virtual», un pedazo de la marca: no la nombra.
        full = {k for k in name_keys(name) if k == stem or k not in stem}
        exact = [p for p in typeahead.values() if name_keys(p.name) & (full | {stem})]
        exact.sort(key=lambda p: (not p.verified, -(p.likes or 0)))
        product_pages = [p for p in exact if name_keys(p.name) & full and stem not in name_keys(p.name)]
        owners = [names[pid] for pid in own if stem in name_keys(names[pid])] + [p.name for p in exact if stem in name_keys(p.name)]
        # Páginas con la marca y parte del nombre del producto («Amazon Music») que anuncian hacia el dominio.
        product_pages = [
            typeahead.get(pid) or from_sample(pid)
            for pid, _ in linked.most_common() if part_of_name(names[pid], domain, name)
        ] + product_pages
        # Compartido solo si el producto tiene página propia: «HubSpot Campaign Assistant» no la tiene.
        if shared_domain(domain, name) and owners and product_pages:
            # La página del dueño del dominio («Google») anuncia de todo: no es la del producto.
            for p in product_pages:
                p.note = f"página de {name}; {domain} es de {owners[0]}"
            return product_pages
        out: list[Advertiser] = []
        for pid in own:
            page = typeahead.get(pid) or from_sample(pid)
            page.ad_count, page.note = linked[pid], f"sus anuncios llevan a {domain}"
            out.append(page)
        for pid, n in store.most_common():
            if named_like(names[pid], domain, name):
                page = typeahead.get(pid) or from_sample(pid)
                page.ad_count, page.note = n, "sus anuncios llevan a su app en la tienda"
                out.append(page)
        # Con el nombre de la marca y la mayoría de la muestra, aunque sus anuncios lleven a WhatsApp o a
        # un socio («Buepp.ok» lleva a bancociudad.com.ar).
        for pid, n in Counter(ad.page.id for ad in sample if ad.page).most_common():
            if pid not in linked and n * 2 > len(sample) and named_like(names[pid], domain, name):
                page = typeahead.get(pid) or from_sample(pid)
                page.ad_count, page.note = n, f"{n} de {len(sample)} anuncios de la muestra, con su nombre"
                out.append(page)
        for p in exact:
            if all(q.id != p.id for q in out):  # ya está antes, con su motivo
                p.note = "página verificada con ese nombre" if p.verified else "página con ese nombre"
                out.append(p)
        # Cada página una vez, donde aparece primero (antes quedaba donde aparecía última: «Santander
        # Argentina», que lleva a santander.com.ar, pasaba detrás de Santander Brasil y México).
        first: dict[str, Advertiser] = {}
        for p in out:
            first.setdefault(p.id, p)
        return list(first.values())

    def product_pages(self, products: list[str], country: str = "AR") -> list[Advertiser]:
        """Páginas verificadas con el nombre exacto de un producto del competidor («Fortnite» de Epic Games)."""
        def page_of(product: str) -> Advertiser | None:
            for p in self.search_pages(product, country):
                # «Candy Crush Saga» es Candy Crush: el nombre del producto, quizás con algo más.
                if p.verified and any(k.startswith(product_key) for k in name_keys(p.name) for product_key in name_keys(product)):
                    p.note = f"página verificada de su producto {product}"
                    return p
            return None

        if not products:
            return []
        with ThreadPoolExecutor(len(products)) as pool:  # a la vez: por Firecrawl, en la misma lectura
            return [p for p in pool.map(page_of, products) if p]

    @staticmethod
    def third_party(page: Advertiser, ads: list[Ad], domain: str, name: str) -> bool:
        """¿Una página sin el nombre de la marca, elegida por llevar al dominio, lleva sobre todo a otros?
        «Genesis Ayden» anuncia cursos de inglés hacia busuu.com, duolingo.com y englishclub.com."""
        links = [ad.link for ad in ads if ad.link]
        return (
            not named_like(page.name, domain, name)
            and page.note.startswith("sus anuncios llevan a")
            and sum(_on_domain(u, normalize_domain(domain)) for u in links) * 2 < len(links)
        )

    def _search(self, country: str, query: str = "", limit: int = SAMPLE, search_type: str = SEARCH_KEYWORD, **kwargs: Any) -> list[MetaAd]:
        """Anuncios activos de una búsqueda. Directo, la muestra entera (las páginas que hagan falta); por
        Firecrawl, solo la primera página de resultados, en un pedido: la siguiente llevaría un cursor de
        otra sesión. Meta frenada por Firecrawl responde «Rate limit exceeded»: RateLimitError, y quien
        llama reintenta en otra lectura."""
        if self._sample == SAMPLE:
            return list(self._collector.search(query=query, country=country, status="ACTIVE", max_results=limit, search_type=search_type, **kwargs))
        response, _ = self._collector.client.search_ads(
            query=query, country=country, active_status="ACTIVE", first=min(limit, self._sample), search_type=search_type, **kwargs)
        if response.get("rate_limited") or response.get("error"):
            raise RateLimitError(f"Meta por Firecrawl: {response.get('error')}")
        return [MetaAd.from_graphql_response(ad) for ad in response.get("ads", [])]

    def _answers(self) -> Future[bool]:
        """¿Meta responde la búsqueda de control? Empieza con el primer listado que pide una página, así va
        en la misma lectura (una ronda menos que pedirla al final); una respuesta sirve CANARY_TTL."""
        global _canary
        query, where = CANARY
        with _canary_lock:
            last = _canary[1] if _canary else None
            # Una respuesta vacía o fallida no se reusa: el reintento pregunta de nuevo.
            if not last or time.monotonic() - _canary[0] > CANARY_TTL or (last.done() and (last.exception() or not last.result())):
                _canary = (time.monotonic(), _canary_pool.submit(lambda: bool(self._search(query=query, country=where, limit=1))))
            return _canary[1]

    def check_alive(self) -> None:
        """Meta frenada devuelve listas vacías sin error: una búsqueda que siempre trae anuncios lo confirma."""
        if not self._answers().result(timeout=300):
            raise SourceError(f"Meta devolvió vacía también la búsqueda de control «{CANARY[0]}» en {CANARY[1]}")

    def search_pages(self, query: str, country: str = "AR") -> list[Advertiser]:
        """Páginas del typeahead de la Ad Library (`--search-pages`), en su orden, sin muestra de anuncios."""
        return [_page(p) for p in self._collector.search_pages(query=query.strip(), country=country)]

    def list_ads(self, advertiser: Advertiser, country: str = "AR", active_only: bool = True, limit: int = 20) -> list[Ad]:
        # Los activos de la página que trajo la muestra de pages_for, si son por lo menos la mitad de los
        # pedidos: sin otro pedido. Si son menos, puede tener más: se listan.
        sampled = self._sample_ads.pop((advertiser.id, country), []) if active_only else []
        if len(sampled) * 2 >= limit:
            ads = sampled
        elif self._sample != SAMPLE and active_only:  # por Firecrawl, una sola página de resultados
            self._answers()  # el control, en la misma lectura que este listado, que puede venir vacío
            ads = self._search(country=country, search_type=SEARCH_PAGE, page_ids=[advertiser.id])
        else:
            ads = self._collector.collect_by_page_id(
                advertiser.id, country=country, status="ACTIVE" if active_only else "ALL", max_results=limit
            )
        ads = list(ads)[:limit]
        if country.upper() in EU:
            ads = (self._collector.enrich_ad(ad) for ad in ads)
        return [_to_ad(ad, country) for ad in ads]


def _page(p: PageSearchResult) -> Advertiser:
    return Advertiser(
        "meta",
        p.page_id,
        p.page_name,
        note=p.category or "",
        picture=p.page_logo_url or "",
        likes=p.page_like_count,
        # El typeahead manda BLUE_VERIFIED / NOT_VERIFIED aunque el modelo diga bool.
        verified=p.page_verified == "BLUE_VERIFIED",
        url=f"https://www.facebook.com/{p.page_alias or p.page_id}",
    )


def _to_ad(ad: MetaAd, country: str) -> Ad:
    first = ad.creatives[0] if ad.creatives else None
    media: list[str] = []
    for c in ad.creatives:
        for url in (c.video_hd_url or c.video_sd_url, c.image_url or c.original_image_url, c.thumbnail_url):
            if url and url not in media:
                media.append(url)
    reach = ad.eu_total_reach
    if reach is None and ad.reach:
        reach = ad.reach.lower_bound
    return Ad(
        platform="meta",
        advertiser=ad.page.name if ad.page else "",
        advertiser_id=ad.page.id if ad.page else "",
        ad_id=ad.id,
        text=(first.body or "") if first else "",
        title=(first.title or first.caption or "") if first else "",
        link=(first.link_url or "") if first else "",
        media_urls=media,
        first_shown=_day(ad.delivery_start_time),
        last_shown=_day(ad.delivery_stop_time),
        placements=list(ad.publisher_platforms),
        country=country,
        reach=reach,
        active=ad.is_active,
        format=ad.display_format or "",
        library_url=f"https://www.facebook.com/ads/library/?id={ad.id}",
        cta=(first.cta_text or "") if first else "",
    )


def _on_domain(url: str, domain: str) -> bool:
    host = destination_host(url)
    return host == domain or host.endswith("." + domain)


def _squash(text: str) -> str:
    """'Frávega' -> 'fravega', 'Pedidos Ya' -> 'pedidosya'."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", plain.lower())


def _day(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d") if value else ""
