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

import requests
from google_ads_transparency_mcp.analysis import is_parent_entity
from google_ads_transparency_mcp.scraper import (
    HEADERS as GOOGLE_HEADERS,
    AdsTransparencyBlocked,
    AdsTransparencyError,
    GoogleAdsTransparency,
)

from .models import Ad, Advertiser
from .query import kind_of_query, normalize_domain


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


_preview_local = threading.local()


def _previewer() -> GoogleAdsTransparency:
    """Cliente mínimo para leer vistas previas: sesión directa (sin proxy), una por hilo."""
    g: GoogleAdsTransparency | None = getattr(_preview_local, "g", None)
    if g is None:
        g = object.__new__(GoogleAdsTransparency)
        session = requests.Session()
        session.headers.update(GOOGLE_HEADERS)
        session.trust_env = False
        g.session = session
        _preview_local.g = g
    return g


class GoogleSource:
    platform = "google"

    def __init__(self, min_interval: float = 3.0, max_retries: int = 5, proxy: str = "", rotate_every: int = 10):
        self._min_interval = min_interval
        # 1 = cortar en el primer bloqueo en vez de reintentar contra él (insistir alarga el castigo).
        self._max_retries = max_retries
        # Un proxy que cambia la IP de salida por conexión (Netsocks): sesión nueva cada
        # `rotate_every` pedidos y ante un bloqueo. Si no conecta, se va directo.
        self._proxy = proxy
        self._rotate_every = rotate_every
        self._clients: dict[str, GoogleAdsTransparency] = {}

    @property
    def via(self) -> str:
        return "proxy" if self._proxy else "directo"

    def warm(self, country: str) -> None:
        """Abre la sesión (cookies) del país para que el primer pedido real no pague la conexión."""
        self._client(country)

    def keep_alive(self) -> None:
        """Un GET mínimo por cada túnel abierto: si el proxy lo cierra por ocio, el próximo pedido
        real pagaría una conexión nueva de 5 a 20 s."""
        for client in list(self._clients.values()):
            for _ in range(2):
                try:
                    client.session.get("https://adstransparency.google.com/robots.txt", timeout=15)
                    break
                except Exception:
                    continue

    def reset(self) -> None:
        """Descarta los clientes: el próximo pedido abre una sesión nueva (y otro IP del proxy)."""
        self._clients.clear()

    def _client(self, country: str) -> GoogleAdsTransparency:
        if country not in self._clients:
            opts = {"region": country, "min_interval": self._min_interval, "max_retries": self._max_retries}
            if not self._proxy:
                self._clients[country] = GoogleAdsTransparency(**opts)
                return self._clients[country]
            try:
                self._clients[country] = GoogleAdsTransparency(
                    **opts, proxy={"http": self._proxy, "https": self._proxy}, rotate_every=self._rotate_every
                )
            except AdsTransparencyError as exc:
                # El proxy no conectó: esta vez directo, sin guardarlo, así el próximo pedido prueba el proxy.
                # Si la IP directa está bloqueada no es un bloqueo del proxy: la cola no se frena 15 min.
                try:
                    return GoogleAdsTransparency(**opts)
                except AdsTransparencyBlocked:
                    raise AdsTransparencyError("El proxy no conectó y la conexión directa está bloqueada.") from exc
        return self._clients[country]

    def search_advertiser(self, query: str, country: str = "AR") -> list[Advertiser]:
        """Id (AR…), dominio o nombre.

        Por nombre, las sugerencias de Google mezclan países y parecidos («Rappi» trae
        primero a RAPPING, de Grecia). Se ordenan: anunciantes del país pedido, después
        los que contienen todas las palabras de la consulta, después por cantidad de
        anuncios. Si solo hay sugerencias de dominio («Naranja X» -> naranjax.com), se
        resuelve la primera. Los acentos se quitan: «Frávega» no sugiere nada.
        """
        g = self._client(country)
        kind = kind_of_query(query)
        if kind == "id":
            return [Advertiser(self.platform, query.strip())]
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

    def search_by_domain(self, domain: str, name: str = "", country: str = "AR") -> tuple[Advertiser | None, list[dict]]:
        """Anunciante de un dominio y los creativos que llevan a ese sitio, con una sola llamada.

        La búsqueda por dominio trae los creativos de quien sea; el anunciante es el que más tiene,
        primero los que comparten nombre con el dominio.
        """
        domain = normalize_domain(domain)
        g = self._client(country)
        rows = g.search_creatives(domain=domain, count=40)  # una página: un solo pedido
        if not rows:
            return None, []
        counts = Counter(r["advertiser_id"] for r in rows)
        names = {r["advertiser_id"]: r["advertiser_name"] for r in rows}
        best = min(counts, key=lambda a: (is_parent_entity(domain, names[a], name), -counts[a]))
        adv = Advertiser(self.platform, best, names[best], counts[best], note=f"sus anuncios llevan a {domain}")
        return adv, rows

    def ads_from_rows(self, adv: Advertiser, rows: list[dict], country: str = "AR", limit: int = 8) -> list[Ad]:
        """Los anuncios activos del anunciante, con su vista previa leída por fuera del proxy.

        El texto y los medios salen de la vista previa de cada creativo (otro host, sin límite por
        IP): se pide directo y en paralelo, porque por el proxy cada conexión nueva tarda ~7 s.
        """
        chosen = [r for r in rows if r["advertiser_id"] == adv.id and r["active"]][:limit]

        def preview(r: dict) -> tuple[str, dict[str, str]]:
            # Video y texto con vista previa en content.js: solo el link a la biblioteca; leerla es un
            # pedido más por anuncio. Si la vista previa ya es una imagen, no cuesta nada.
            if r["format"] in ("video", "text") and "content.js" in r["preview"]:
                return r["format"], {}
            try:
                return _previewer().preview_content(r["preview"], r["format"])
            except Exception:
                # Un anuncio sin vista previa no tira abajo al resto del competidor.
                return r["format"], {}

        with ThreadPoolExecutor(max_workers=min(6, max(1, len(chosen))), thread_name_prefix="gprev") as pool:
            previews = list(pool.map(preview, chosen))
        ads = []
        for r, (fmt, content) in zip(chosen, previews):
            ads.append(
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
                    library_url=f"https://adstransparency.google.com/advertiser/{adv.id}/creative/{r['creative_id']}?region={country}",
                    cta=content.get("button_label", ""),
                )
            )
        return ads

    def ads_by_domain(self, domain: str, name: str = "", country: str = "AR", limit: int = 8) -> tuple[Advertiser | None, list[Ad]]:
        """Anunciante de un dominio y sus anuncios activos, con una sola llamada al Transparency Center."""
        adv, rows = self.search_by_domain(domain, name, country)
        if adv is None:
            return None, []
        return adv, self.ads_from_rows(adv, rows, country, limit)

    def list_ads(self, advertiser: Advertiser, country: str = "AR", active_only: bool = True, limit: int = 10) -> list[Ad]:
        g = self._client(country)
        ads = []
        for creative in g.search_creatives(advertiser.id, limit, active_only=active_only):
            detail = g.get_ad_detail(advertiser.id, creative["creative_id"])
            content = detail["content"]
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
                    format=detail["format"],
                    library_url=f"https://adstransparency.google.com/advertiser/{advertiser.id}/creative/{creative['creative_id']}?region={country}",
                    cta=content.get("button_label", ""),
                    regions=detail["regions"],
                )
            )
        return ads
