"""Forma común de anunciantes y anuncios para las cuatro fuentes."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Advertiser:
    platform: str
    id: str
    name: str = ""
    # Cuántos anuncios tiene, si la fuente lo informa (Google: total; Meta: en la muestra del país).
    ad_count: int | None = None
    # Lo que la fuente necesita para listar anuncios además del id (p. ej. Apple: APP o DEVELOPER).
    kind: str = ""
    note: str = ""
    # Para elegir la página correcta (Meta): foto, seguidores, verificación y su URL.
    picture: str = ""
    likes: int | None = None
    verified: bool | None = None
    url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Ad:
    platform: str
    advertiser: str
    advertiser_id: str
    ad_id: str
    text: str = ""
    title: str = ""
    link: str = ""
    media_urls: list[str] = field(default_factory=list)
    first_shown: str = ""  # YYYY-MM-DD
    last_shown: str = ""  # YYYY-MM-DD; vacío si sigue activo y la fuente no lo dice
    placements: list[str] = field(default_factory=list)
    country: str = ""
    reach: int | None = None
    active: bool | None = None
    format: str = ""
    library_url: str = ""
    cta: str = ""
    # Google: países donde se mostró (ISO).
    regions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SourceError(RuntimeError):
    """La fuente respondió con un error o no se puede usar (permiso, región, bloqueo)."""
