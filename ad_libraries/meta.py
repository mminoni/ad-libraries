"""Meta Ad Library sin token, sobre el fork mminoni/MetaAdsCollector."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from datetime import datetime

from google_ads_transparency_mcp.analysis import destination_host, is_parent_entity
from meta_ads_collector import MetaAdsCollector
from meta_ads_collector.models import Ad as MetaAd
from meta_ads_collector.models import PageSearchResult

from .models import Ad, Advertiser
from .query import kind_of_query, normalize_domain, shared_domain

# Anuncios del país que se miran para elegir la página correcta de un nombre o un dominio. La
# muestra es una sola página de Meta (10): pedir 30 multiplica por tres la espera.
SAMPLE = 10
# Solo en la UE Meta publica el alcance de anuncios comerciales (DSA): se pide con enrich_ad.
EU = set(["AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"])


class MetaSource:
    platform = "meta"

    def __init__(self, proxy: str | None = None):
        self._collector = MetaAdsCollector(proxy=proxy)

    def search_advertiser(self, query: str, country: str = "AR", known: list[Advertiser] | None = None) -> list[Advertiser]:
        """Id de página, dominio o nombre -> páginas, la que más anuncia en el país primero.

        El typeahead de Meta devuelve todas las páginas homónimas (Mercado Pago tiene
        una por país) sin decir cuál anuncia dónde, así que se cruza con una muestra
        de anuncios del país: buscar el nombre o el dominio y contar por página.
        """
        kind = kind_of_query(query)
        if kind == "id":
            return [Advertiser(self.platform, query.strip())]
        q = normalize_domain(query) if kind == "domain" else query.strip()
        sample = list(
            self._collector.search(query=q, country=country, status="ALL", max_results=SAMPLE)
        )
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
        pages = {p.id: p for p in (known if known is not None else self.search_pages(stem, country))}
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

    def page_for(self, domain: str, name: str = "", country: str = "AR") -> Advertiser | None:
        """La página de un competidor, sin preguntar: la que publica anuncios que llevan a su dominio.

        El typeahead no trae la web de cada página, así que «su web coincide con el dominio» se lee
        en sus anuncios. Si ninguna página con ese nombre anuncia hacia el dominio, la del typeahead
        con el nombre exacto: verificada primero, después la de más seguidores.
        Si el dominio es de la empresa madre («Google AdMob» en google.com), solo por nombre.
        Cuando el typeahead ya da una sola página con el nombre exacto (o una sola verificada), se
        la usa sin pedir la muestra de anuncios: en Meta esa búsqueda puede tardar 10-40 s.
        `note` dice cómo se eligió.
        """
        domain = normalize_domain(domain)
        shared = shared_domain(domain, name)
        # Solo nombres exactos (sin acentos ni espacios): «Luis Pardo» no es Pardo.
        wants = ({_squash(name)} if shared else {_squash(name), _squash(domain.split(".")[0])}) - {""}
        pages: list[Advertiser] = []
        if not shared:
            got: dict[str, Advertiser] = {}
            for query in [name, domain.split(".")[0]]:
                if not query:
                    continue
                for p in self.search_pages(query, country):
                    got.setdefault(p.id, p)
            pages = list(got.values())
            named = [p for p in pages if _squash(p.name) in wants]
            if len(named) == 1 or len([p for p in named if p.verified]) == 1:
                best = min(named, key=lambda p: (not p.verified, -(p.likes or 0)))
                best.note = "página verificada con ese nombre" if best.verified else "página con ese nombre y más seguidores"
                return best
            # Nombre ambiguo o sin página con ese nombre: muestra de anuncios, como antes.
            pages = self.search_advertiser(domain, country, known=pages)
        linked = [p for p in pages if p.ad_count and not is_parent_entity(domain, p.name, name)]
        if linked:
            best = min(linked, key=lambda p: (_squash(p.name) not in wants, -(p.ad_count or 0)))
            best.note = f"sus anuncios llevan a {domain}"
            return best
        seen = {p.id for p in pages}
        candidates = pages + [p for p in self.search_pages(name, country) if p.id not in seen] if name else pages
        named = [p for p in candidates if _squash(p.name) in wants]
        if not named:
            return None
        best = min(named, key=lambda p: (not p.verified, -(p.likes or 0)))
        best.note = "página verificada con ese nombre" if best.verified else "página con ese nombre y más seguidores"
        if shared:
            best.note = f"{domain} es compartido; {best.note}"
        return best

    def search_pages(self, query: str, country: str = "AR") -> list[Advertiser]:
        """Páginas del typeahead de la Ad Library (`--search-pages`), en su orden, sin muestra de anuncios."""
        return [_page(p) for p in self._collector.search_pages(query=query.strip(), country=country)]

    def list_ads(self, advertiser: Advertiser, country: str = "AR", active_only: bool = True, limit: int = 20) -> list[Ad]:
        ads = self._collector.collect_by_page_id(
            advertiser.id, country=country, status="ACTIVE" if active_only else "ALL", max_results=limit
        )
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
