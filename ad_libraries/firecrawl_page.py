"""Pedidos hechos desde una página que abre Firecrawl, juntos en una sola lectura.

Firecrawl abre la página con su navegador y su IP; un script en esa página hace los pedidos que la
página misma haría (el RPC de Google Transparency, el GraphQL de la Biblioteca de anuncios de Meta). No
pasan por nuestra IP ni por un proxy: no los frena un bloqueo ni un límite de pedidos nuestro.

Cada lectura cuesta 1 crédito y tarda unos 5-8 s, haga uno o treinta pedidos. Los que llegan juntos
(los competidores de una marca se piden todos a la vez) esperan WINDOW_S y van en la misma lectura,
en paralelo dentro de la página. El plan gratis de Firecrawl (el de Matías) permite 2 lecturas a la vez
y 10 por minuto: las de acá van de a 2 y a lo sumo READS_PER_MIN por minuto, y esperan su turno en vez
de recibir un 429. Queda lugar para la lectura del sitio de la marca, que hace read-competitors.ts.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import Future
from typing import Any

import requests

from .competitors import UNAVAILABLE, ReaderUnavailable, firecrawl_key
from .models import SourceError
from .playground.cache import save_raw

log = logging.getLogger(__name__)
SCRAPE = "https://api.firecrawl.dev/v2/scrape"
# Cuánto se espera a que lleguen más pedidos antes de hacer la lectura.
WINDOW_S = 0.4
MAX_CALLS = 10
# Lecturas por minuto y a la vez desde este proceso (plan gratis: 10 y 2, contando la del sitio).
READS_PER_MIN = 8
_slots = threading.BoundedSemaphore(2)
_turns = threading.Lock()
_started: list[float] = []


def _wait_turn() -> None:
    """Espera hasta que una lectura más no pase de READS_PER_MIN en los últimos 60 s."""
    with _turns:
        while True:
            now = time.monotonic()
            _started[:] = [t for t in _started if now - t < 60]
            if len(_started) < READS_PER_MIN:
                _started.append(now)
                return
            time.sleep(60 - (now - _started[0]) + 0.05)


def scrape(body: dict[str, Any]) -> dict[str, Any]:
    """Una lectura de Firecrawl, en su turno; espera y reintenta ante su límite por minuto (429)."""
    for wait in (5, 10, 0):
        _wait_turn()
        with _slots:
            resp = requests.post(SCRAPE, json=body, headers={"Authorization": f"Bearer {firecrawl_key()}"}, timeout=150)
        if resp.status_code != 429 or not wait:
            break
        time.sleep(float(resp.headers.get("Retry-After") or wait))
    if resp.status_code in UNAVAILABLE:
        raise ReaderUnavailable(f"Firecrawl respondió {resp.status_code} al leer {body['url']}")
    if not resp.ok:
        raise SourceError(f"Firecrawl no pudo leer {body['url']}: {resp.status_code} {resp.text[:200]}")
    return resp.json()["data"]


class PageBatch:
    """Junta los pedidos y los hace con `script` desde `url`. El script recibe la lista de pedidos (en
    lugar de su %s) y devuelve, como JSON, [{status, body}] en el mismo orden."""

    def __init__(self, url: str, script: str, raw: str, wait_ms: int = 500, window: float = WINDOW_S, max_calls: int = MAX_CALLS):
        """`raw`: la fuente con que se guarda cada respuesta (save_raw)."""
        self._url, self._script, self._raw, self._wait_ms, self._window, self._max = url, script, raw, wait_ms, window, max_calls
        self._lock = threading.Lock()
        self._pending: list[tuple[Any, Future[dict[str, Any]]]] = []

    def call(self, item: Any) -> dict[str, Any]:
        """{status, body} del pedido `item`, hecho junto con los que lleguen en los próximos WINDOW_S."""
        fut: Future[dict[str, Any]] = Future()
        with self._lock:
            self._pending.append((item, fut))
            if len(self._pending) == 1:
                threading.Timer(self._window, self._flush).start()
        return fut.result(timeout=300)

    def _flush(self) -> None:
        with self._lock:
            batch = self._pending[:]
            self._pending.clear()
        # De a `max_calls` por lectura: más pedidos a la vez desde una misma página hacen que el sitio
        # la limite (Meta: «Rate limit exceeded»). Las lecturas corren a la vez, cada una en su navegador.
        for i in range(self._max, len(batch), self._max):
            threading.Thread(target=self._read, args=(batch[i:i + self._max],)).start()
        self._read(batch[:self._max])

    def _read(self, batch: list[tuple[Any, Future[dict[str, Any]]]]) -> None:
        log.info("firecrawl-lectura|%s|%d pedidos", self._url.split("/")[2], len(batch))
        try:
            data = scrape({
                "url": self._url,
                "formats": ["rawHtml"],
                "actions": [
                    {"type": "wait", "milliseconds": self._wait_ms},
                    {"type": "executeJavascript", "script": self._script % json.dumps([item for item, _ in batch])},
                ],
            })
            results = json.loads(data["actions"]["javascriptReturns"][0]["value"])
        except (requests.RequestException, SourceError, KeyError, IndexError, ValueError) as exc:
            # La lectura falló: falla cada pedido, con su causa (si no, quedan esperando).
            for _, fut in batch:
                fut.set_exception(exc)
            return
        for (item, fut), res in zip(batch, results):
            save_raw(self._raw, item, res)
            fut.set_result(res)
