"""Clasifica una consulta de anunciante: id, dominio o nombre."""

from __future__ import annotations

import re
import unicodedata

from google_ads_transparency_mcp.analysis import normalize_domain

__all__ = ["kind_of_query", "normalize_domain", "shared_domain"]

# Ids numéricos (Meta, TikTok, Apple) o de Google (AR + dígitos).
_ID = re.compile(r"^(AR)?\d{6,}$")


def kind_of_query(query: str) -> str:
    q = query.strip()
    if _ID.match(q):
        return "id"
    if "." in q and " " not in q:
        return "domain"
    return "name"


# Palabras que acompañan a una marca sin hacerla otra: «Coppel Argentina», «Naldo Digital».
_SAME_BRAND = set(
    "argentina ar chile uruguay mexico brasil brazil peru colombia paraguay espana latam global "
    "oficial official store tienda online digital shop hogar home group grupo sa srl inc llc".split()
)


def shared_domain(domain: str, name: str) -> bool:
    """¿El dominio es de la empresa madre y el competidor, uno de sus productos?

    «Google AdMob» en google.com: buscar por google.com trae a todo Google. Se nota porque el
    nombre trae la marca del dominio y además otra palabra que no es país ni «oficial».
    """
    stem = normalize_domain(domain).split(".")[0]
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    tokens = set(re.split(r"[^a-z0-9]+", plain)) - {""}
    return stem in tokens and bool(tokens - {stem} - _SAME_BRAND)
