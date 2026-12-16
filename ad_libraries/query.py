"""Clasifica una consulta de anunciante: id, dominio o nombre."""

from __future__ import annotations

import re
import unicodedata

from google_ads_transparency_mcp.analysis import normalize_domain

__all__ = ["kind_of_query", "name_keys", "named_like", "normalize_domain", "products_of", "shared_domain", "stem_of"]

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
# Palabras que acompañan a una marca sin hacerla otra: «Coppel Argentina», «Naldo Digital».
_SAME_BRAND = _COMPANY | set(
    "argentina ar chile uruguay mexico brasil brazil peru colombia paraguay espana latam global us usa "
    "oficial official store tienda online digital shop hogar home group grupo".split()
)


def _words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return [w for w in re.split(r"[^a-z0-9]+", plain) if w]


def stem_of(domain: str) -> str:
    """'re-logic.com' -> 'relogic'."""
    return re.sub(r"[^a-z0-9]", "", normalize_domain(domain).split(".")[0])


def name_keys(name: str) -> set[str]:
    """Formas exactas de un nombre: sin la razón social, sin país ni «oficial», sin lo que va entre paréntesis.
    «Sony Interactive Entertainment (PlayStation)» -> sonyinteractiveentertainment."""
    words = _words(re.sub(r"\(.*?\)", " ", name))
    return {"".join(w for w in words if w not in _COMPANY), "".join(w for w in words if w not in _SAME_BRAND)} - {""}


def named_like(advertiser: str, domain: str, name: str, exact: bool = False) -> bool:
    """¿El anunciante se llama como la marca, sin la razón social? «Epic Games, Inc.» es epicgames.com,
    «Nintendo of Europe SE» es nintendo.com (salvo `exact`); «Starform, Inc.» no."""
    stem = stem_of(domain)
    return bool(name_keys(advertiser) & ({stem} | name_keys(name))) or (not exact and stem in _words(advertiser))


# Palabras de enlace que no cuentan al comparar nombres: «Banco de Galicia» es «Banco Galicia».
_LINKING = set("de del la las los el y e of the and".split())


def name_first(advertiser: str, label: str) -> bool:
    """¿El anunciante empieza con el nombre de la marca? «UALA BANK S. A. U.» y «Banco de Galicia y
    Buenos Aires SAU» son Ualá y Banco Galicia; «Agustina Elena Balcarce» (una persona) y «Deposito
    Guaymallen SRL» (otro negocio con el nombre adentro) no son Balcarce ni Guaymallén."""
    def words(text: str) -> list[str]:
        return [w for w in _words(text) if w not in _LINKING]

    want = [w for w in words(label) if w not in _COMPANY]
    return bool(want) and words(advertiser)[: len(want)] == want


def part_of_name(advertiser: str, domain: str, name: str) -> bool:
    """¿El anunciante es la marca del dominio con parte del nombre del producto? «Amazon Music» para
    «Amazon Music Unlimited» en amazon.com; «Amazon» solo, no."""
    words = set(_words(advertiser))
    return normalize_domain(domain).split(".")[0] in words and len(words) > 1 and words <= set(_words(name))


def shared_domain(domain: str, name: str) -> bool:
    """¿El nombre es la marca del dominio más otra palabra propia? «Google AdMob» en google.com,
    «Apple Music» en apple.com. Es solo la condición previa: el dominio es compartido si además su
    dueño en la biblioteca se llama como el dominio y el producto tiene página o anunciante propio
    (lo decide cada fuente con lo que encuentra)."""
    stem = normalize_domain(domain).split(".")[0]
    tokens = set(_words(re.sub(r"\(.*?\)", " ", name)))
    return stem in tokens and bool(tokens - {stem} - _SAME_BRAND)


# Palabras con mayúscula que no son productos: comienzo de oración habitual, países, siglas comunes.
_NOT_PRODUCT = set(
    "the a an it its their this these both global provides offers offering develops competes compete compite compiten "
    "ofrece ofrecen vende venden una un el la los las su sus en con para de del y and or with through via online us usa "
    "uk eu pc ai argentina argentinos argentinas mexico chile brasil brazil espana spain europe america latam "
    # Plataformas donde se vende o se anuncia («crecer en Google»): no son productos del competidor.
    "google facebook instagram whatsapp youtube tiktok meta amazon apple android ios windows "
    # Palabras comunes que van con mayúscula: un idioma, una tecnología, un tipo de sitio.
    "english spanish wifi marketplace".split()
)


def products_of(reason: str, name: str, brand: str = "") -> list[str]:
    """Productos con nombre propio que el motivo de AdsGPT atribuye al competidor: «Epic Games compite
    con Fortnite» -> Fortnite; «Valve (Steam)» -> Steam. Sin el competidor ni la marca analizada; a lo sumo 3.
    Sirven para buscar la página o el anunciante del producto cuando el dominio y el nombre no dan nada."""
    found = re.findall(r"\(([^)]+)\)", name)
    for sentence in re.split(r"(?<=[.!?])\s+", reason):
        words = sentence.split()
        phrase: list[str] = []
        names: list[str] = []
        for i, raw in enumerate([*words, ""]):
            word = re.sub(r"(['’]s)?[^\w&+-]*$", "", raw).strip("“”\"'(")
            # «AI-powered», «DRM-free»: adjetivos con guion, no nombres.
            if i and word[:1].isupper() and word.lower() not in _NOT_PRODUCT and not re.search(r"-[a-z]", word):
                phrase.append(word)
                if not raw.endswith(","):  # «Coto, Carrefour»: dos nombres, no uno
                    continue
            if phrase:
                names.append(" ".join(phrase))
            phrase = []
        # Tres o más nombres en una oración son una lista de terceros («compara precios en Coto,
        # Carrefour, Día y Jumbo»), no productos del competidor.
        if len(names) < 3:
            found += names
    bare = re.sub(r"\(.*?\)", " ", name)
    own = name_keys(name) | name_keys(brand) | set(_words(bare)) | set(_words(brand))
    out: list[str] = []
    for p in found:
        key = "".join(_words(p))
        if len(key) >= 4 and key not in own and not (set(_words(p)) <= own) and p not in out:
            out.append(p)
    return out[:3]
