"""Meta Ad Library sin token, sobre el fork mminoni/MetaAdsCollector."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from datetime import datetime

from meta_ads_collector import MetaAdsCollector
from meta_ads_collector.models import Ad as MetaAd

from .models import Ad, Advertiser
from .query import kind_of_query, normalize_domain

# Anuncios del país que se miran para elegir la página correcta de un nombre o un dominio.
SAMPLE = 30
# Solo en la UE Meta publica el alcance de anuncios comerciales (DSA): se pide con enrich_ad.
EU = set("AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE".split())


class MetaSource:
    platform = "meta"

    def __init__(self, proxy: str | None = None):
        self._collector = MetaAdsCollector(proxy=proxy)

    def search_advertiser(self, query: str, country: str = "AR") -> list[Advertiser]:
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
            sample = [ad for ad in sample if any(stem in (c.link_url or "") for c in ad.creatives)]
        counts = Counter(ad.page.id for ad in sample if ad.page)
        names = {ad.page.id: ad.page.name for ad in sample if ad.page}
        found = [
            Advertiser(self.platform, pid, names[pid], n, note=f"{n} de {len(sample)} anuncios de la muestra en {country}")
            for pid, n in counts.most_common()
        ]
        # Páginas cuyo nombre coincide primero: la búsqueda también trae a quien menciona la marca o
        # enlaza a su sitio (un restaurante que linkea a su local en Rappi).
        want = _squash(stem)
        # Si la muestra no trae una página con ese nombre, el typeahead la completa.
        seen = set(counts)
        found += [
            Advertiser(self.platform, p.page_id, p.page_name, 0, note="typeahead; sin anuncios en la muestra")
            for p in self._collector.search_pages(query=stem, country=country)
            if p.page_id not in seen
        ]
        found.sort(key=lambda a: want not in _squash(a.name))
        return found

    def list_ads(self, advertiser: Advertiser, country: str = "AR", active_only: bool = True, limit: int = 20) -> list[Ad]:
        ads = self._collector.collect_by_page_id(
            advertiser.id, country=country, status="ACTIVE" if active_only else "ALL", max_results=limit
        )
        if country.upper() in EU:
            ads = (self._collector.enrich_ad(ad) for ad in ads)
        return [_to_ad(ad, country) for ad in ads]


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
    )


def _squash(text: str) -> str:
    """'Frávega' -> 'fravega', 'Pedidos Ya' -> 'pedidosya'."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", plain.lower())


def _day(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d") if value else ""
