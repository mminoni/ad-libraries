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

## Playground

Una página local para probar Meta y Google a mano:

```sh
.venv/bin/ad-libraries-playground   # http://127.0.0.1:8765 (otro puerto: --port)
```

En la Mac de Matías corre bajo launchd, que lo levanta al iniciar sesión y lo relanza si se cae; el log va a `~/.orca/bots/forbes/work/ad-libraries/playground/logs/playground.log`:

```sh
cp scripts/com.mminoni.ad-libraries-playground.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.mminoni.ad-libraries-playground.plist   # arrancar
launchctl kickstart -k gui/$(id -u)/com.mminoni.ad-libraries-playground                              # reiniciar (después de cambiar el código)
launchctl bootout gui/$(id -u)/com.mminoni.ad-libraries-playground                                   # parar
```

La página guarda la marca y el país en la URL y reintenta sola si el servidor se está reiniciando; la caché está en disco, así que después de un reinicio la misma búsqueda vuelve al instante.

- **Mi marca**: ponés el dominio (o una URL) o el nombre de tu marca, y el país. Un nombre se busca en ese país con Firecrawl (2 créditos) y el sitio se confirma gratis con un GET de su página de inicio antes de leerlo; si no se confirma, se ofrecen los candidatos (ver `ad_libraries/brand_site.py`). Se leen tus competidores con el código de AdsGPT (`readPage` del PR wortise/adsgpt#1470, corrido con Bun desde un checkout de AdsGPT: ver `ad_libraries/competitors.py`), y de cada uno se eligen solos la página de Meta (la que publica anuncios que llevan a su dominio; si no hay, la verificada o la de más seguidores con el nombre exacto) y el anunciante de Google (por dominio, una sola llamada). Se ven sus anuncios activos como tarjetas; los que no anuncian quedan plegados al final.
- **Buscar a mano**: nombre o dominio, elegís la página o el anunciante y ves sus anuncios.
- Google va por una cola, sin pausa entre llamadas (`AD_LIBRARIES_GOOGLE_INTERVAL` la agrega). Si existe `~/.config/ad-libraries/proxy` (chmod 600, la URL completa de un proxy que cambia de IP por conexión, como Netsocks con salida US), Google va por ese proxy, 3 pedidos a la vez, con una sesión nueva cada 10 pedidos y ante cada 429; si no conecta, directo. En directo va de a uno y tras un bloqueo no pide por 15 min. Por defecto, Google se lista con Firecrawl: lee la página pública del Transparency Center (otra IP, sin proxy; 1 crédito por lectura: la del dominio, con «See all ads», y la del nombre en el buscador si el dominio no alcanza). `~/.config/ad-libraries/google-via` con `rpc` vuelve al RPC (proxy o directo, como se describe acá) y con `fallback` usa el RPC y, si falla, Firecrawl. Meta va siempre directo, 4 pedidos a la vez, cada uno con su sesión. La página pide 3 competidores a la vez por fuente y muestra cada uno apenas llega. Un corte, un timeout o un 429 se reintentan solos (3 intentos, sesión nueva en cada uno); si igual falla, el competidor dice «Meta/Google no respondió» con «Reintentar». Todo queda en caché en `~/.cache/ad-libraries` (12 h; los competidores y la copia de cada anuncio de texto de Google, leída de su vista previa de a 3 por el proxy, 30 días) y cada vista tiene «Refrescar».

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
