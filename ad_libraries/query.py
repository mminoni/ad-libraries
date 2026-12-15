"""Clasifica una consulta de anunciante: id, dominio o nombre."""

from __future__ import annotations

import re
import unicodedata

from google_ads_transparency_mcp.analysis import normalize_domain

__all__ = ["kind_of_query", "named_like", "normalize_domain", "shared_domain"]

# Ids numéricos (Meta, TikTok, Apple) o de Google (AR + dígitos).
_ID = re.compile(r"^(AR)?\d{6,}$")


def kind_of_query(query: str) -> str:
    q = query.strip()
    if _ID.match(q):
        return "id"
    if "." in q and " " not in q:
        return "domain"
    return "name"


# La razón social que acompaña al nombre: «ROBLOX Corporation», «Epic Games, Inc.».
_COMPANY = set("sa srl inc llc corp corporation company co ltd limited plc gmbh".split())
# Palabras que acompañan a una marca sin hacerla otra: «Coppel Argentina», «Naldo Digital»,
# «Xbox Game Studios».
_SAME_BRAND = _COMPANY | set(
    "argentina ar chile uruguay mexico brasil brazil peru colombia paraguay espana latam global "
    "oficial official store tienda online digital shop hogar home group grupo game games studio studios".split()
)


def _words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return [w for w in re.split(r"[^a-z0-9]+", plain) if w]


def named_like(advertiser: str, domain: str, name: str, exact: bool = False) -> bool:
    """¿El anunciante se llama como la marca, sin la razón social? «Epic Games, Inc.» es epicgames.com,
    «Nintendo of Europe SE» es nintendo.com (salvo `exact`); «Starform, Inc.» no."""
    words = [w for w in _words(advertiser) if w not in _COMPANY]
    stem = re.sub(r"[^a-z0-9]", "", normalize_domain(domain).split(".")[0])
    own = "".join(w for w in _words(name) if w not in _COMPANY)
    return "".join(words) in {stem, own} - {""} or (not exact and stem in words)


def shared_domain(domain: str, name: str) -> bool:
    """¿El dominio es de la empresa madre y el competidor, uno de sus productos?

    «Google AdMob» en google.com: buscar por google.com trae a todo Google. Se nota porque el
    nombre trae la marca del dominio y además otra palabra que no es país ni «oficial».
    """
    stem = normalize_domain(domain).split(".")[0]
    tokens = set(_words(name))
    return stem in tokens and bool(tokens - {stem} - _SAME_BRAND)
