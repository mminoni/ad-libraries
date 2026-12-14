"""Clasifica una consulta de anunciante: id, dominio o nombre."""

from __future__ import annotations

import re

from google_ads_transparency_mcp.analysis import normalize_domain

__all__ = ["kind_of_query", "normalize_domain"]

# Ids numéricos (Meta, TikTok, Apple) o de Google (AR + dígitos).
_ID = re.compile(r"^(AR)?\d{6,}$")


def kind_of_query(query: str) -> str:
    q = query.strip()
    if _ID.match(q):
        return "id"
    if "." in q and " " not in q:
        return "domain"
    return "name"
