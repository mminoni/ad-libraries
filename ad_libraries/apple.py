"""Apple Ad Repository API (oficial, pública, solo App Store en la UE).

Documento: https://developer.apple.com/support/downloads/Ad-Repository.pdf
El servidor responde 501 a cualquier pedido con `Accept: */*` (el default de curl
y de requests): hay que mandar `Accept: application/json`.
"""

from __future__ import annotations

import requests

from .models import Ad, Advertiser, SourceError
from .query import kind_of_query

BASE = "https://adrepository.apple.com/api/v1"
PAGE = 100  # máximo que acepta `limit`


class AppleSource:
    platform = "apple"

    def __init__(self, timeout: float = 30):
        self._session = requests.Session()
        self._session.headers["Accept"] = "application/json"
        self._timeout = timeout

    def _get(self, path: str, params: dict[str, str | int]) -> dict:
        resp = self._session.get(f"{BASE}/{path}", params=params, timeout=self._timeout)
        if resp.status_code != 200:
            raise SourceError(f"Apple {path} HTTP {resp.status_code}: {resp.text[:300]}")
        return resp.json()

    def countries(self) -> list[str]:
        return [c["code"] for c in self._get("countries-or-regions", {})["data"]]

    def search_advertiser(self, query: str, country: str = "") -> list[Advertiser]:
        """Nombre de app o desarrollador. Un dominio se busca por su primera etiqueta
        (booking.com -> booking): Apple no indexa dominios. Un id numérico pasa tal cual
        y `list_ads` prueba APP y después DEVELOPER."""
        kind = kind_of_query(query)
        if kind == "id":
            return [Advertiser(self.platform, query.strip())]
        name = query.strip().split(".")[0] if kind == "domain" else query.strip()
        data = self._get("ad-repository-entities", {"name": name, "limit": 50})["data"]
        # Los desarrolladores primero: un desarrollador cubre todas sus apps.
        data.sort(key=lambda e: e["type"] != "DEVELOPER")
        return [Advertiser(self.platform, str(e["id"]), e["name"], kind=e["type"]) for e in data]

    def list_ads(self, advertiser: Advertiser, country: str = "FR", active_only: bool = True, limit: int = 20) -> list[Ad]:
        kinds = [advertiser.kind] if advertiser.kind else ["APP", "DEVELOPER"]
        for kind in kinds:
            ads = self._list(kind, advertiser.id, country.upper(), active_only, limit)
            if ads:
                return ads
        return []

    def _list(self, kind: str, entity_id: str, country: str, active_only: bool, limit: int) -> list[Ad]:
        # Apple publica con 7 días de demora: "activo" = con impresiones el último día publicado.
        ql = f"type=={kind};id=={entity_id};countryOrRegion=={country};datePreset=={'LAST_90_DAYS' if active_only else 'LAST_YEAR'}"
        out: list[Ad] = []
        offset = 0
        while len(out) < limit:
            page = self._get("ad-repository-ads", {"ql": ql, "offset": offset, "limit": PAGE})
            for raw in page["data"]:
                ad = _to_ad(raw, page["dataEndDate"])
                if ad.active or not active_only:
                    out.append(ad)
            offset += PAGE
            if offset >= page["pagination"]["totalResults"]:
                break
        return out[:limit]


def _to_ad(raw: dict, data_end: str) -> Ad:
    banner = raw.get("adBanner") or {}
    media = [banner["iconPictureUrl"]] if banner.get("iconPictureUrl") else []
    for asset in raw.get("adAssets") or []:
        for key in ("videoUrl", "pictureUrl"):
            if asset.get(key) and asset[key] != "null":
                media.append(asset[key])
    last = (raw.get("lastImpressionDate") or "")[:10]
    country = raw.get("countryOrRegion") or ""
    return Ad(
        platform="apple",
        advertiser=raw.get("developerName") or "",
        advertiser_id=str(raw.get("developerId") or ""),
        ad_id=raw["adId"],
        text=banner.get("promotionalText") or banner.get("shortDescription") or "",
        title=" — ".join(x for x in (raw.get("appName"), banner.get("subtitle")) if x),
        link=f"https://apps.apple.com/{country.lower()}/app/id{raw.get('appId')}",
        media_urls=media,
        first_shown=(raw.get("firstImpressionDate") or "")[:10],
        last_shown=last,
        placements=[raw["placement"]] if raw.get("placement") else [],
        country=country,
        active=last >= data_end,
        format=raw.get("format") or "",
    )
