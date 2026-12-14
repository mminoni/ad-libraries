# ad-libraries

Búsqueda de anuncios de la competencia en las bibliotecas públicas de Meta, Google, TikTok y Apple, con una sola interfaz.

Resultados de las pruebas contra los servicios reales y el camino recomendado: [informe.md](informe.md).

## Instalar

```sh
uv venv -p 3.12 .venv && uv pip install -p .venv -e .
```

## Usar

```sh
# anunciantes que coinciden con un nombre, un dominio o un id
.venv/bin/ad-libraries search meta "Mercado Pago" --country AR
# anuncios del primer anunciante (activos; --all incluye los inactivos)
.venv/bin/ad-libraries ads google mercadopago.com.ar --country AR --limit 5
.venv/bin/ad-libraries ads apple Spotify --country FR
```

Desde Python, cada fuente tiene la misma interfaz:

```python
from ad_libraries.meta import MetaSource

meta = MetaSource()
page = meta.search_advertiser("mercadopago.com.ar", country="AR")[0]
ads = meta.list_ads(page, country="AR", active_only=True, limit=20)
print(ads[0].to_dict())
```

Fuentes: `ad_libraries.meta.MetaSource`, `ad_libraries.google.GoogleSource`, `ad_libraries.tiktok.TikTokSource`, `ad_libraries.apple.AppleSource`. Cada anuncio sale con la forma de `ad_libraries.models.Ad`: plataforma, anunciante, id, texto, título, link, URLs de medios, primera y última vez mostrado, ubicaciones, país, alcance (si hay) y si está activo.

| Fuente | Base | Credenciales |
|---|---|---|
| Meta | fork [mminoni/MetaAdsCollector](https://github.com/mminoni/MetaAdsCollector) (endpoints internos de la Ad Library) | ninguna |
| Google | fork [mminoni/google-ads-transparency-mcp](https://github.com/mminoni/google-ads-transparency-mcp) (RPC internos del Transparency Center) | ninguna; proxy opcional en `GOOGLE_ADS_TRANSPARENCY_PROXY` |
| TikTok | cliente directo de la Commercial Content API oficial | `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET` (cliente de investigación aprobado) |
| Apple | cliente directo de la Ad Repository API oficial | ninguna |

## Matriz de pruebas

```sh
.venv/bin/python scripts/matriz.py meta apple tiktok google
```

Guarda la salida cruda de cada caso en `resultados/<fuente>/` y la tabla en `resultados/matriz-*.md`.
