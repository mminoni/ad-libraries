"""Vistas previas de Google en directo, con el proxy de respaldo.

Las vistas previas (content.js en googleusercontent, imágenes en googlesyndication) no son el
Transparency Center: en directo tardan ~2 s y por el proxy ~8 s, a veces con 504. Cada pedido va
una vez en directo y, si falla, una vez por el proxy; nunca se reintenta en directo. Si el directo
responde 429, 403, CAPTCHA o /sorry/, todas las vistas previas van por el proxy durante 30 min.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any
from urllib.parse import urlsplit

import requests
from google_ads_transparency_mcp.scraper import HEADERS

log = logging.getLogger("ad_libraries.google")

# Minutos sin vistas previas en directo después de que Google las frene.
BREAKER = 30 * 60
# Vistas previas a la vez, entre todos los pedidos: con 18 el directo recibió un 429.
PARALLEL = 6


def _blocked(resp: requests.Response) -> bool:
    if resp.status_code in (403, 429) or "/sorry/" in resp.url:
        return True
    return "recaptcha" in resp.text[:4000].lower()


class PreviewSession(requests.Session):
    def __init__(self, proxy: str):
        super().__init__()
        self.headers.update(HEADERS)
        self.trust_env = False
        self._proxies = {"http": proxy, "https": proxy}
        self._lock = threading.Lock()
        self._direct_off_until = 0.0
        self._slots = threading.BoundedSemaphore(PARALLEL)

    def request(self, method: str | bytes, url: str | bytes, *args: Any, **kwargs: Any) -> requests.Response:
        with self._slots:
            return self._request(method, url, *args, **kwargs)

    def _request(self, method: str | bytes, url: str | bytes, *args: Any, **kwargs: Any) -> requests.Response:
        if time.time() < self._direct_off_until:
            return super().request(method, url, *args, proxies=self._proxies, **kwargs)
        try:
            resp = super().request(method, url, *args, **kwargs)
        except requests.RequestException as exc:
            log.warning("vista previa en directo falló (%s); va por el proxy", type(exc).__name__)
            return super().request(method, url, *args, proxies=self._proxies, **kwargs)
        if not _blocked(resp):
            return resp
        with self._lock:
            if time.time() >= self._direct_off_until:
                self._direct_off_until = time.time() + BREAKER
                log.warning(
                    "Google frenó las vistas previas en directo (HTTP %s en %s): %d min por el proxy",
                    resp.status_code,
                    urlsplit(resp.url).hostname,
                    BREAKER // 60,
                )
        return super().request(method, url, *args, proxies=self._proxies, **kwargs)
