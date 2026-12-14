"""Google Ads Transparency Center sin clave, sobre el fork mminoni/google-ads-transparency-mcp.

Google limita por IP: con ráfagas de ~30 llamadas responde 429 y después 302 a
/sorry/ durante horas (más de 4 h el 14/12/2026). Se espacia cada pedido
`min_interval` segundos (3 s por defecto). Para producción, un proxy residencial rotativo: variable
GOOGLE_ADS_TRANSPARENCY_PROXY o el archivo ~/.config/google-ads-transparency/residential-proxy.
"""

from __future__ import annotations

import unicodedata

from google_ads_transparency_mcp.scraper import GoogleAdsTransparency

from .models import Ad, Advertiser
from .query import kind_of_query, normalize_domain


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


class GoogleSource:
    platform = "google"

    def __init__(self, min_interval: float = 3.0):
        self._min_interval = min_interval
        self._clients: dict[str, GoogleAdsTransparency] = {}

    def _client(self, country: str) -> GoogleAdsTransparency:
        if country not in self._clients:
            self._clients[country] = GoogleAdsTransparency(region=country, min_interval=self._min_interval)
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
                )
            )
        return ads
