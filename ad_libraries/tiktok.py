"""TikTok Commercial Content API (oficial), cliente directo y mínimo.

Necesita un cliente de investigación aprobado (producto «Commercial Content API» en
developers.tiktok.com): TIKTOK_CLIENT_KEY y TIKTOK_CLIENT_SECRET en el entorno.
Cubre solo anuncios mostrados en la UE, el EEE, Suiza y el Reino Unido.
La biblioteca pública (library.tiktok.com) no sirve sin sesión: la API responde 200
con cuerpo vacío y la página muestra un CAPTCHA (ver informe.md).

Docs: https://developers.tiktok.com/doc/commercial-content-api-getting-started
"""

from __future__ import annotations

import os
import time
from datetime import date, timedelta

import requests

from .models import Ad, Advertiser, SourceError
from .query import kind_of_query

API = "https://open.tiktokapis.com/v2"
AD_FIELDS = (
    "ad.id,ad.first_shown_date,ad.last_shown_date,ad.status,ad.videos,ad.image_urls,"
    "ad.reach,advertiser.business_id,advertiser.business_name"
)
ADVERTISER_FIELDS = "business_id,business_name,country_code"
PAGE = 10  # máximo de max_count en ad/query (en advertiser/query es 50)
MAX_PAGES = 30


class TikTokSource:
    platform = "tiktok"

    def __init__(self, timeout: float = 30) -> None:
        self._key = os.environ.get("TIKTOK_CLIENT_KEY", "")
        self._secret = os.environ.get("TIKTOK_CLIENT_SECRET", "")
        if not self._key or not self._secret:
            raise SourceError(
                "Faltan TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET de un cliente aprobado para la Commercial Content API"
            )
        self._session = requests.Session()
        self._timeout = timeout
        self._token = ""
        self._expires = 0.0

    def _auth(self) -> str:
        if self._token and time.time() < self._expires - 60:
            return self._token
        resp = self._session.post(
            f"{API}/oauth/token/",
            data={"client_key": self._key, "client_secret": self._secret, "grant_type": "client_credentials"},
            timeout=self._timeout,
        )
        body = resp.json()
        if "access_token" not in body:
            raise SourceError(f"TikTok oauth HTTP {resp.status_code}: {body.get('error')} {body.get('error_description')}")
        self._token = body["access_token"]
        self._expires = time.time() + int(body.get("expires_in", 7200))
        return self._token

    def _post(self, path: str, fields: str, payload: dict) -> dict:
        resp = self._session.post(
            f"{API}/research/adlib/{path}/query/",
            params={"fields": fields},
            json=payload,
            headers={"Authorization": f"Bearer {self._auth()}"},
            timeout=self._timeout,
        )
        body = resp.json()
        error = body.get("error") or {}
        if error.get("code") not in (None, "ok"):
            raise SourceError(f"TikTok {path} HTTP {resp.status_code}: {error.get('code')} {error.get('message')} (log_id {error.get('log_id')})")
        return body.get("data") or {}

    def search_advertiser(self, query: str, country: str = "") -> list[Advertiser]:
        """Nombre (o la primera etiqueta de un dominio) -> negocios de TikTok; un id pasa tal cual."""
        kind = kind_of_query(query)
        if kind == "id":
            return [Advertiser(self.platform, query.strip())]
        name = query.strip().split(".")[0] if kind == "domain" else query.strip()
        data = self._post("advertiser", ADVERTISER_FIELDS, {"search_term": name[:50], "max_count": 10})
        return [
            Advertiser(self.platform, str(a["business_id"]), a.get("business_name", ""), note=a.get("country_code", ""))
            for a in data.get("advertisers", [])
        ]

    def list_ads(self, advertiser: Advertiser, country: str = "FR", active_only: bool = True, limit: int = 20) -> list[Ad]:
        """ad/query no filtra por anunciante: se busca su nombre y se filtra por business_id."""
        if not advertiser.name:
            raise SourceError("TikTok no filtra anuncios por id de anunciante: buscá por nombre")
        # El rango de publicación es obligatorio, con `min` dentro del último año.
        today = date.today()
        filters: dict = {
            "country_code_list": [country.upper()],
            "ad_published_date_range": {
                "min": (today - timedelta(days=364)).strftime("%Y%m%d"),
                "max": today.strftime("%Y%m%d"),
            },
        }
        if active_only:
            filters["ad_status"] = "ACTIVE"
        ads: list[Ad] = []
        search_id = ""
        # Tope de páginas: un nombre genérico puede traer miles de anuncios de otros.
        for _ in range(MAX_PAGES):
            if len(ads) >= limit:
                break
            payload: dict = {"filters": filters, "search_term": advertiser.name[:50], "max_count": PAGE}
            if search_id:
                payload["search_id"] = search_id
            data = self._post("ad", AD_FIELDS, payload)
            for raw in data.get("ads", []):
                ad = _to_ad(raw, country.upper())
                if ad.advertiser_id == advertiser.id:
                    ads.append(ad)
            search_id = data.get("search_id", "")
            # La doc. muestra has_more como bool y como "true".
            if data.get("has_more") not in (True, "true") or not search_id:
                break
        return ads[:limit]


def _to_ad(raw: dict, country: str) -> Ad:
    ad = raw.get("ad") or {}
    adv = raw.get("advertiser") or {}
    media = [v["url"] for v in ad.get("videos") or [] if v.get("url")] + list(ad.get("image_urls") or [])
    return Ad(
        platform="tiktok",
        advertiser=adv.get("business_name", ""),
        advertiser_id=str(adv.get("business_id", "")),
        ad_id=str(ad.get("id", "")),
        media_urls=media,
        first_shown=_day(ad.get("first_shown_date")),
        last_shown=_day(ad.get("last_shown_date")),
        country=country,
        reach=_count((ad.get("reach") or {}).get("unique_users_seen")),
        active=ad.get("status") == "active",
        library_url=f"https://library.tiktok.com/ads/detail/?ad_id={ad.get('id')}",
    )


def _day(value: str | int | None) -> str:
    """TikTok da YYYYMMDD."""
    v = str(value or "")
    return f"{v[:4]}-{v[4:6]}-{v[6:8]}" if len(v) == 8 else v


def _count(value: str | int | None) -> int | None:
    """'11K' / '1.2M' -> entero."""
    s = str(value or "").strip().upper()
    mult = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}
    try:
        return int(float(s[:-1]) * mult[s[-1]]) if s and s[-1] in mult else int(float(s))
    except ValueError:
        return None
