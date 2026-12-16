"""Google Ads Transparency Center sin clave, sobre el fork mminoni/google-ads-transparency-mcp.

Google limita por IP: con ráfagas de ~30 llamadas responde 429 y después 302 a
/sorry/ durante horas (más de 4 h el 14/12/2026). Se espacia cada pedido
`min_interval` segundos (3 s por defecto). Para producción, un proxy residencial rotativo: variable
GOOGLE_ADS_TRANSPARENCY_PROXY o el archivo ~/.config/google-ads-transparency/residential-proxy.
"""

from __future__ import annotations

import threading
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

import requests
from google_ads_transparency_mcp.scraper import (
    AdsTransparencyBlocked,
    AdsTransparencyError,
    GoogleAdsTransparency,
)

from . import google_firecrawl
from .google_previews import PreviewSession
from .models import Ad, Advertiser
from .query import (
    kind_of_query,
    name_keys,
    named_like,
    normalize_domain,
    shared_domain,
    stem_of,
)

if TYPE_CHECKING:
    from .playground.cache import DiskCache


def _format_of(fmt: str, content: dict[str, str]) -> str:
    """El formato por lo que trae la vista previa, no por la etiqueta: una «imagen» que solo trae
    título y descripción es un anuncio de texto; una con id de YouTube o video, un video."""
    if content.get("video_url"):
        return "video"
    if content.get("image_url"):
        return "image"
    return "text" if content.get("headline") else fmt


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


class GoogleSource:
    platform = "google"

    def __init__(
        self,
        min_interval: float = 3.0,
        max_retries: int = 5,
        proxy: str = "",
        rotate_every: int = 10,
        previews: DiskCache | None = None,
        via: str = "rpc",
    ):
        self._min_interval = min_interval
        # Copia de los anuncios de texto leída de su vista previa, por creativo: no cambia.
        self._previews = previews
        # 1 = cortar en el primer bloqueo en vez de reintentar contra él (insistir alarga el castigo).
        self._max_retries = max_retries
        # Un proxy que cambia la IP de salida por conexión (Netsocks): sesión nueva cada
        # `rotate_every` pedidos y ante un bloqueo. Si no conecta, se va directo.
        self._proxy = proxy
        self._rotate_every = rotate_every
        self._clients: dict[tuple[str, int], GoogleAdsTransparency] = {}
        # Con proxy, las vistas previas van en directo (más rápido) y el proxy queda de respaldo.
        self._preview_session = PreviewSession(proxy) if proxy else None
        # Cómo se lista: "rpc" (proxy o directo), "firecrawl" (la página pública leída por Firecrawl,
        # sin tocar Google desde acá) o "fallback" (el RPC y, si falla, Firecrawl).
        self._via = via

    @property
    def via(self) -> str:
        if self._via == "firecrawl":
            return "firecrawl"
        return ("proxy" if self._proxy else "directo") + (" + firecrawl" if self._via == "fallback" else "")

    def _previewer(self) -> GoogleAdsTransparency:
        """Un cliente que solo lee vistas previas: con Firecrawl no se abre el Transparency Center."""
        return GoogleAdsTransparency.for_previews(self._preview_session or requests.Session())

    def _client(self, country: str) -> GoogleAdsTransparency:
        # Un cliente por país y por hilo: la cola corre varios pedidos a la vez y cada cliente
        # cambia su sesión (y su IP de salida) por su cuenta.
        key = (country, threading.get_ident())
        if key not in self._clients:
            opts = {"region": country, "min_interval": self._min_interval, "max_retries": self._max_retries}
            if not self._proxy:
                self._clients[key] = GoogleAdsTransparency(**opts)
                return self._clients[key]
            try:
                self._clients[key] = GoogleAdsTransparency(
                    **opts, proxy={"http": self._proxy, "https": self._proxy}, rotate_every=self._rotate_every
                )
                self._clients[key].preview_session = self._preview_session
            except AdsTransparencyError as exc:
                # El proxy no conectó: esta vez directo, sin guardarlo, así el próximo pedido prueba el proxy.
                # Si la IP directa está bloqueada no es un bloqueo del proxy: la cola no se frena 15 min.
                try:
                    return GoogleAdsTransparency(**opts)
                except AdsTransparencyBlocked:
                    raise AdsTransparencyError("El proxy no conectó y la conexión directa está bloqueada.") from exc
        return self._clients[key]

    def reset(self, country: str) -> None:
        """Descarta el cliente de este hilo: el próximo pedido abre una sesión nueva (otra salida del proxy)."""
        self._clients.pop((country, threading.get_ident()), None)

    def search_advertiser(self, query: str, country: str = "AR") -> list[Advertiser]:
        """Id (AR…), dominio o nombre.

        Por nombre, las sugerencias de Google mezclan países y parecidos («Rappi» trae
        primero a RAPPING, de Grecia). Se ordenan: anunciantes del país pedido, después
        los que contienen todas las palabras de la consulta, después por cantidad de
        anuncios. Si solo hay sugerencias de dominio («Naranja X» -> naranjax.com), se
        resuelve la primera. Los acentos se quitan: «Frávega» no sugiere nada.
        """
        kind = kind_of_query(query)
        if kind == "id":
            return [Advertiser(self.platform, query.strip())]
        if self._via == "firecrawl":
            rows = (
                google_firecrawl.by_domain(normalize_domain(query), country) if kind == "domain"
                else google_firecrawl.by_name(_plain(query.strip()), country)
            )
            counts = Counter((r["advertiser_id"], r["advertiser_name"]) for r in rows)
            return [Advertiser(self.platform, a, n, c) for (a, n), c in counts.most_common()]
        g = self._client(country)
        if kind == "domain":
            adv = g.search_advertiser_by_domain(normalize_domain(query))
            return [Advertiser(self.platform, adv["advertiser_id"], adv["name"], adv["ad_count"])] if adv else []
        name = _plain(query.strip())
        suggestions = g.search_suggestions(name)
        found = [
            Advertiser(
                self.platform,
                s["1"].get("2", ""),
                s["1"].get("1", ""),
                g._suggestion_to_advertiser(s["1"])["ad_count"],
                note=s["1"].get("3", ""),
            )
            for s in suggestions
            if "1" in s
        ]
        words = set(name.lower().split())
        found.sort(key=lambda a: (a.note != country, not words <= set(_plain(a.name).lower().split()), -(a.ad_count or 0)))
        if not found:
            domains = [s["2"]["1"] for s in suggestions if s.get("2", {}).get("1")]
            if domains:
                return self.search_advertiser(domains[0], country)
        return found

    def ads_by_domain(
        self, domain: str, name: str = "", country: str = "AR", limit: int = 8, products: list[str] | None = None
    ) -> tuple[Advertiser | None, list[Ad], bool]:
        if self._via == "firecrawl":
            return self._ads_by_domain(domain, name, country, limit, products, firecrawl=True)
        try:
            return self._ads_by_domain(domain, name, country, limit, products)
        except AdsTransparencyError:
            if self._via != "fallback":
                raise
            return self._ads_by_domain(domain, name, country, limit, products, firecrawl=True)

    def _ads_by_domain(
        self, domain: str, name: str, country: str, limit: int, products: list[str] | None, firecrawl: bool = False
    ) -> tuple[Advertiser | None, list[Ad], bool]:
        """(anunciante, anuncios activos, dominio compartido) de un competidor.

        La búsqueda por dominio trae los creativos que llevan a ese sitio, de quien sea: también
        terceros (los juegos de la tienda de epicgames.com, un revendedor). Vale el anunciante con
        anuncios activos que se llama como la marca o que tiene la mayoría. Si no hay, el anunciante
        con el nombre exacto de la marca y, después, el de cada producto (`products`), el primero con
        anuncios activos. Si el nombre es la marca del dominio más otra palabra («Google AdMob») y el
        dueño del dominio se llama como él (Google LLC), el dominio es compartido: solo vale un
        anunciante con el nombre completo. El texto y los medios salen de la vista previa de cada
        creativo (otro host, sin límite por IP).

        Con `firecrawl`, el dominio y el nombre se leen de la página pública (google_firecrawl.py):
        1 crédito por lectura, sin pedir nada a Google desde acá.
        """
        domain = normalize_domain(domain)
        stem = stem_of(domain)
        g = self._previewer() if firecrawl else self._client(country)
        # Una página: un solo pedido.
        rows = google_firecrawl.by_domain(domain, country) if firecrawl else g.search_creatives(domain=domain, count=40)
        counts = Counter(r["advertiser_id"] for r in rows)
        active = Counter(r["advertiser_id"] for r in rows if r["active"])
        names = {r["advertiser_id"]: r["advertiser_name"] for r in rows}
        named = {a for a in counts if named_like(names[a], domain, name)}
        if firecrawl:
            # La página lista solo activos, de muchos revendedores: vale el que más tiene si llega a un
            # tercio (Stanley: PMI 16 de 40, Pacific Market 10, el resto menos).
            top = counts.most_common(1)[0][0] if counts else ""
            mine = [a for a in counts if a in named or (a == top and counts[a] * 3 >= len(rows))]
        else:
            mine = [a for a in counts if a in named or counts[a] * 2 > len(rows)]
        shared = shared_domain(domain, name) and any(stem in name_keys(names[a]) for a in mine)
        own = [] if shared else [a for a in mine if active[a]]
        best, note = None, f"sus anuncios llevan a {domain}"
        if own:
            best = min(own, key=lambda a: (a not in named, -active[a]))
        if firecrawl and best and best not in named and name:
            # La página solo lista activos: en un dominio que es también una tienda (epicgames.com) la
            # mayoría activa puede ser un tercero. Si hay un anunciante con el nombre de la marca, es él.
            found, found_rows = self._named_firecrawl(name, "", country)
            if found:
                best, rows, note = found.id, found_rows, "anunciante con ese nombre"
                names[best], counts[best] = found.name, found.ad_count
        else:
            for label in [name, *([] if shared else products or [])]:
                if not label:
                    continue
                exclude = stem if shared else ""
                if firecrawl:
                    found, found_rows = self._named_firecrawl(label, exclude, country)
                else:
                    found = self._named(g, label, exclude)
                    found_rows = g.search_creatives(found.id, limit, active_only=True) if found else []
                if found and found_rows:
                    best, rows = found.id, found_rows
                    names[best], counts[best] = found.name, found.ad_count or len(found_rows)
                    note = "anunciante con ese nombre" if label == name else f"anunciante de su producto {label}"
                    break
        if best is None:
            if shared:
                return None, [], True
            if not mine:
                return None, [], False
            best = max(mine, key=lambda a: counts[a])  # suyo, pero sin anuncios activos hoy
        adv = Advertiser(self.platform, best, names[best], counts[best], note=note)
        picked = [r for r in rows if r["advertiser_id"] == best and r["active"]][:limit]
        return adv, self._ads(g, picked, adv, country), False

    def _ads(self, g: GoogleAdsTransparency, rows: list[dict], adv: Advertiser, country: str) -> list[Ad]:
        """Los anuncios de estas filas, con el texto y los medios de su vista previa."""

        def preview(r: dict) -> tuple[str, dict[str, str]]:
            # La vista previa content.js es otro host, no el RPC que bloquea (ver google_previews.py):
            # trae el texto, la imagen (simgad o, en las de catálogo con itemIds, la foto del producto)
            # y el id de YouTube de los videos. Se lee una vez y queda en caché por creativo.
            fmt, link = r["format"], r["preview"]
            if "content" in r:  # Firecrawl: la imagen o la copia ya vinieron en el listado
                return fmt, r["content"]
            if "content.js" not in link:
                return g.preview_content(link, fmt) if link else (fmt, {})
            key = ["google-preview", r["creative_id"]]
            if self._previews and (hit := self._previews.get(key)):
                return _format_of(fmt, hit[0]), hit[0]
            fmt, content = g.preview_content(link, fmt)
            for k in ("image_url", "video_url"):
                if "content.js" in content.get(k, ""):
                    del content[k]  # el renderer no trajo el medio: no hay imagen ni video
            if self._previews and (content.get("headline") or content.get("image_url") or content.get("video_url")):
                self._previews.put(key, content)
            return _format_of(fmt, content), content

        with ThreadPoolExecutor(6) as pool:  # a lo sumo 6 vistas previas a la vez
            previews = list(pool.map(preview, rows))
        return [
            Ad(
                platform=self.platform,
                advertiser=adv.name,
                advertiser_id=adv.id,
                ad_id=r["creative_id"],
                text=content.get("description", ""),
                title=content.get("headline", ""),
                link=content.get("destination_url", ""),
                media_urls=[content[k] for k in ("image_url", "video_url") if content.get(k)],
                first_shown=r["first_shown"],
                last_shown=r["last_shown"],
                country=country,
                active=r["active"],
                format=fmt,
                library_url=f"https://adstransparency.google.com/advertiser/{r['advertiser_id']}/creative/{r['creative_id']}?region={country}",
                cta=content.get("button_label", ""),
            )
            for r, (fmt, content) in zip(rows, previews)
        ]

    def _named(self, g: GoogleAdsTransparency, label: str, exclude: str = "") -> Advertiser | None:
        """El anunciante cuyo nombre es exactamente `label`, sin la razón social; el que más anuncia.
        `exclude`: una forma de nombre que no vale (el dueño de un dominio compartido)."""
        want = name_keys(label)
        found = [s["1"] for s in g.search_suggestions(_plain(label)) if "1" in s]
        found = [s for s in found if name_keys(s.get("1", "")) & want and exclude not in name_keys(s.get("1", ""))]
        if not found:
            return None
        best = max(found, key=lambda s: g._suggestion_to_advertiser(s)["ad_count"] or 0)
        return Advertiser(self.platform, best.get("2", ""), best.get("1", ""), g._suggestion_to_advertiser(best)["ad_count"])

    def _named_firecrawl(self, label: str, exclude: str, country: str) -> tuple[Advertiser | None, list[dict]]:
        """Como _named, por el buscador de la página pública: la primera sugerencia para `label`, si
        se llama así; con sus anuncios activos (la página ya los lista)."""
        want = name_keys(label)
        rows = [
            r for r in google_firecrawl.by_name(_plain(label), country)
            if name_keys(r["advertiser_name"]) & want and exclude not in name_keys(r["advertiser_name"])
        ]
        if not rows:
            return None, []
        best, n = Counter(r["advertiser_id"] for r in rows).most_common(1)[0]
        return Advertiser(self.platform, best, next(r["advertiser_name"] for r in rows if r["advertiser_id"] == best), n), rows

    def list_ads(self, advertiser: Advertiser, country: str = "AR", active_only: bool = True, limit: int = 10) -> list[Ad]:
        if self._via == "firecrawl":
            rows = google_firecrawl.by_advertiser(advertiser.id, country, active_only)[:limit]
            return self._ads(self._previewer(), rows, advertiser, country)
        g = self._client(country)
        ads = []
        for creative in g.search_creatives(advertiser.id, limit, active_only=active_only):
            detail = g.get_ad_detail(advertiser.id, creative["creative_id"])
            content = {k: v for k, v in detail["content"].items() if "content.js" not in v}  # renderer sin medio
            media = [content[k] for k in ("image_url", "video_url") if content.get(k)]
            ads.append(
                Ad(
                    platform=self.platform,
                    advertiser=creative["advertiser_name"] or advertiser.name,
                    advertiser_id=advertiser.id,
                    ad_id=creative["creative_id"],
                    text=content.get("description", ""),
                    title=content.get("headline", ""),
                    link=content.get("destination_url", ""),
                    media_urls=media,
                    first_shown=creative["first_shown"],
                    last_shown=creative["last_shown"] or detail["last_shown"],
                    country=country,
                    active=creative["active"],
                    format=_format_of(detail["format"], content),
                    library_url=f"https://adstransparency.google.com/advertiser/{advertiser.id}/creative/{creative['creative_id']}?region={country}",
                    cta=content.get("button_label", ""),
                    regions=detail["regions"],
                )
            )
        return ads
