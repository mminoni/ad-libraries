"""El dominio de la marca a partir de lo que escribe el usuario: un dominio, una URL o un nombre.

Un nombre («Wortise», «Frávega») se resuelve con una búsqueda de Firecrawl en el país elegido (2
créditos, el mínimo: cobra 2 por cada 10 resultados). Valen los resultados cuyo dominio lleva el
nombre; primero los del país (.ar, .com.ar con Argentina; .com con todos los países), después los
genéricos, y al final las variantes de otro país (havannausa.com, argysolutions.co.uk). Antes de
leerlo (~10 créditos) se confirma gratis con un GET de su página de inicio: que lleve el nombre y
que sea del país elegido. Si ningún candidato pasa, no se lee y el usuario elige. Un dominio que no existe en el DNS no se lee (leerlo cuesta ~10
créditos); se busca su nombre para sugerir el correcto («fravga.com» → fravega.com).
"""

from __future__ import annotations

import difflib
import re
import socket
import unicodedata
from collections.abc import Callable
from urllib.parse import urlparse

import requests

from .competitors import FIRECRAWL_KEY_FILE
from .query import normalize_domain

SEARCH_URL = "https://api.firecrawl.dev/v2/search"
# Los países del selector, con el nombre que entiende el `location` de la búsqueda.
COUNTRY_NAMES = {
    "AR": "Argentina", "UY": "Uruguay", "CL": "Chile", "PY": "Paraguay", "BR": "Brazil", "MX": "Mexico",
    "CO": "Colombia", "PE": "Peru", "US": "United States", "ES": "Spain", "FR": "France", "DE": "Germany",
    "IT": "Italy",
}
_GENERIC_TLDS = {"com", "net", "org", "io", "ai", "app", "co"}
# Lo que, pegado al nombre en el dominio, lo hace la versión de otro país: havanna«usa».com.
_OTHER_COUNTRY = {"usa", "us", "uk", "es", "mx", "cl", "uy", "br", "eu", "intl", "global", "latam", "espana", "mexico", "chile"}


class BrandInputError(Exception):
    """Lo que escribió el usuario no lleva a un sitio; `message` se muestra tal cual, con los dominios
    que puede elegir a un clic."""

    def __init__(self, message: str, suggestions: list[str] | None = None):
        super().__init__(message)
        self.message, self.suggestions = message, suggestions or []


def _squash(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", plain)


def _names_match(stem: str, name: str, typo: bool = False) -> bool:
    """El dominio lleva el nombre. Con `typo`, también uno parecido (fravga → fravega)."""
    a, b = _squash(stem), _squash(name)
    if not a or not b:
        return False
    if a == b or (min(len(a), len(b)) >= 4 and (a in b or b in a)):
        return True
    return typo and difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


# Segundos niveles de los ccTLD: en tienda.coto.com.ar el sitio es coto.com.ar.
_SECOND_LEVELS = {"com", "net", "org", "gob", "gov", "edu", "co", "ac", "mil"}


def _site(host: str) -> str:
    """El dominio registrable: garbarino-ar.open-closed.net es open-closed.net, no Garbarino."""
    labels = host.split(".")
    keep = 3 if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVELS else 2
    return ".".join(labels[-keep:])


def _score(host: str, home: bool, name: str, country: str) -> int:
    stem, *rest = host.split(".")
    tld = rest[-1] if rest else ""
    if country == "ALL":
        score = 2 if tld == "com" else 1 if tld in _GENERIC_TLDS else 0
    else:
        score = 3 if tld == country.lower() else 1 if tld in _GENERIC_TLDS else -2
    extra = _squash(stem).replace(_squash(name), "", 1)
    if not extra:
        score += 2  # el dominio es el nombre, sin agregados
    elif extra in _OTHER_COUNTRY:
        score -= 2
    return score + (1 if home else 0)


def rank_sites(rows: list[dict[str, str]], name: str, country: str, typo: bool = False) -> list[str]:
    """Los dominios de los resultados que llevan el nombre, del más probable al menos; sin repetir."""
    best: dict[str, tuple[int, int]] = {}
    for i, row in enumerate(rows):
        host = _site(normalize_domain(row["url"]))
        if not _names_match(host.split(".")[0], name, typo):
            continue
        key = (-_score(host, urlparse(row["url"]).path.strip("/") == "", name, country), i)
        best[host] = min(best.get(host, key), key)
    return sorted(best, key=best.__getitem__)


def search_results(name: str, country: str) -> list[dict[str, str]]:
    """Los resultados web ({url, title, description}) de buscar `name` en `country` («ALL»: todo el mundo)."""
    body: dict[str, object] = {"query": name, "limit": 10}
    if place := COUNTRY_NAMES.get(country):
        body.update(query=f"{name} {place}", country=country, location=place)
    resp = requests.post(
        SEARCH_URL,
        headers={"Authorization": f"Bearer {FIRECRAWL_KEY_FILE.read_text().strip()}"},
        json=body,
        timeout=30,
    )
    resp.raise_for_status()
    return [{k: row.get(k, "") for k in ("url", "title", "description")} for row in resp.json()["data"]["web"]]


def search_sites(name: str, country: str, typo: bool = False) -> list[str]:
    """Los sitios candidatos de `name` en `country`, el oficial primero."""
    return rank_sites(search_results(name, country), name, country, typo)


def _exists(domain: str) -> bool:
    try:
        socket.getaddrinfo(domain, 443)
        return True
    except socket.gaierror:
        return False


_UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"}


def _meta(html: str, prop: str) -> str:
    for tag in re.findall(r"<meta\b[^>]*>", html, re.IGNORECASE):
        if re.search(rf"(property|name)\s*=\s*[\"']{prop}[\"']", tag, re.IGNORECASE):
            m = re.search(r"content\s*=\s*[\"']([^\"']*)", tag, re.IGNORECASE)
            return m.group(1) if m else ""
    return ""


def check_site(domain: str, name: str, country: str) -> str | None:
    """None si `domain` es el sitio de `name` para `country`; si no, el motivo. Gratis: un GET directo.

    Nombre: en el dominio, en og:site_name o como primer tramo del título. País: el ccTLD, las variantes de otro país en el
    dominio, y en los genéricos el hreflang o el idioma con región que declare la página.
    """
    try:
        # Sólo hacen falta el título y los meta del <head>: se corta a los 160 KB en vez de
        # bajarse una portada entera (el nombre se resuelve en la mitad de tiempo).
        with requests.get(f"https://{domain}/", headers=_UA, timeout=8, stream=True) as resp:
            final, ok, enc = _site(normalize_domain(resp.url)), resp.ok, resp.encoding or "utf-8"
            chunks: list[bytes] = []
            size = 0
            for chunk in resp.iter_content(65536):
                chunks.append(chunk)
                size += len(chunk)
                if size >= 160_000:
                    break
            html = b"".join(chunks).decode(enc, errors="ignore") if ok else ""
    except requests.RequestException:
        final, html = domain, ""  # no se deja leer: solo cuenta el dominio
    stem, *rest = final.split(".")
    # El título solo vale si su primer tramo es el nombre: «Garbarino Horario, AR» es un directorio.
    title = re.search(r"<title[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    head = re.split(r"\s[|\-–·:]\s", title.group(1).strip())[0] if title else ""
    if not (_names_match(stem, name) or _squash(name) in _squash(_meta(html, "og:site_name")) or _squash(head) == _squash(name)):
        return f"{final} no lleva el nombre «{name}»"
    if country == "ALL":
        return None
    cc, tld = country.lower(), rest[-1] if rest else ""
    if len(tld) == 2 and tld not in _GENERIC_TLDS and tld != cc:
        return f"{final} es de otro país (.{tld})"
    if _squash(stem).replace(_squash(name), "", 1) in _OTHER_COUNTRY - {cc}:
        return f"{final} es la versión de otro país"
    if tld == cc:
        return None
    langs = [x.lower() for x in re.findall(r"hreflang\s*=\s*[\"']([a-zA-Z-]+)", html)]
    if langs and not any(x.endswith(f"-{cc}") or x in ("x-default",) for x in langs):
        return f"{final} no tiene versión para {COUNTRY_NAMES.get(country, country)}"
    lang = re.search(r"<html\b[^>]*\blang\s*=\s*[\"']([a-zA-Z]{2})[-_]([a-zA-Z]{2})", html, re.IGNORECASE)
    if not langs and lang and lang.group(2).lower() != cc:
        return f"{final} es para otro país ({lang.group(1)}-{lang.group(2).upper()})"
    return None


def site_for(
    text: str, country: str, find: Callable[..., list[str]] = search_sites, check: Callable[[str, str, str], str | None] = check_site
) -> tuple[str, list[str]]:
    """(dominio, candidatos si salió de buscar el nombre). Acepta https://, www., rutas y espacios de más."""
    q = " ".join(text.split())
    if "." in q and " " not in q:
        domain = normalize_domain(q)
        if _exists(domain):
            return domain, []
        guess = next((d for d in find(domain.split(".")[0], country, typo=True) if d != domain), None)
        if guess:
            raise BrandInputError(f"No existe {domain}. ¿Quisiste decir {guess}?", [guess])
        raise BrandInputError(f"No existe {domain}. Revisá cómo está escrito.")
    # Una marca chica puede no salir buscando en el país («ArgySolutions Argentina»): sin país.
    sites = (find(q, country) or (find(q, "ALL") if country != "ALL" else []))[:4]
    if not sites:
        raise BrandInputError(f"No encontramos el sitio oficial de «{q}». Escribí su dominio, por ejemplo {_squash(q) or 'marca'}.com.")
    for site in sites:
        if check(site, q, country) is None:
            return site, [site, *[s for s in sites if s != site]]
    place = "" if country == "ALL" else f" en {COUNTRY_NAMES.get(country, country)}"
    raise BrandInputError(f"No pudimos confirmar el sitio oficial de «{q}»{place}. Elegí uno o escribí su dominio.", sites)
