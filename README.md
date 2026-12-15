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

- **Mi marca**: ponés el dominio (o una URL) o el nombre de tu marca, y el país. Un nombre se busca en ese país con Firecrawl (2 créditos) y el sitio se confirma gratis con un GET de su página de inicio antes de leerlo; si no se confirma, se ofrecen los candidatos (ver `ad_libraries/brand_site.py`). Se leen tus competidores con el código de AdsGPT (`readPage` del PR wortise/adsgpt#1470, corrido con Bun desde un checkout de AdsGPT: ver `ad_libraries/competitors.py`), y de cada uno se eligen solos la página de Meta (la que publica anuncios que llevan a su dominio; si no hay, la verificada o la de más seguidores con el nombre exacto) y el anunciante de Google (por dominio, una sola llamada). Se ven sus anuncios activos como tarjetas; los que no anuncian quedan plegados al final.
- **Buscar a mano**: nombre o dominio, elegís la página o el anunciante y ves sus anuncios.
- Google va por una cola, sin pausa entre llamadas (`AD_LIBRARIES_GOOGLE_INTERVAL` la agrega), y corta en el primer bloqueo, que se muestra en la página. Si existe `~/.config/ad-libraries/proxy` (chmod 600, la URL completa de un proxy que cambia de IP por conexión, como Netsocks con salida US), Google va por ese proxy con una sesión nueva cada 10 pedidos y ante cada 429; si no conecta, directo. Meta va siempre directo. Todo queda en caché en `~/.cache/ad-libraries` (12 h; los competidores, 30 días) y cada vista tiene «Refrescar».

### Servidor supervisado (playground-deepseek, puerto 8766)

Esta rama corre su propia instancia en el puerto **8766**, con su propia caché en
`~/.cache/ad-libraries-deepseek` (`AD_LIBRARIES_CACHE_DIR`). La supervisa launchd con la
etiqueta `com.argysolutions.playground-deepseek`
(`~/Library/LaunchAgents/com.argysolutions.playground-deepseek.plist`, copia en `scripts/`):
la arranca al iniciar sesión, la reinicia si se cae (`KeepAlive`) y escribe los logs en
`~/.orca/bots/forbes/work/ad-libraries/playground/logs/playground-deepseek.{out,err}.log`.

```sh
# instalar (una vez) y arrancar
cp scripts/com.argysolutions.playground-deepseek.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.argysolutions.playground-deepseek.plist

# reiniciar (por ejemplo, después de cambiar el código)
launchctl kickstart -k gui/$(id -u)/com.argysolutions.playground-deepseek

# parar
launchctl bootout gui/$(id -u)/com.argysolutions.playground-deepseek

# estado
launchctl print gui/$(id -u)/com.argysolutions.playground-deepseek | grep -E "state|pid"
```

A mano, sin launchd:
`AD_LIBRARIES_CACHE_DIR=~/.cache/ad-libraries-deepseek .venv/bin/ad-libraries-playground --port 8766`.

La clave de Firecrawl no vive en el repo: se lee del archivo que diga `FIRECRAWL_KEY_FILE`
(por defecto `~/.orca/bots/forbes/work/adsgpt-competidores/.firecrawl-prod`; el plist de esta
instancia apunta a `~/.config/adsgpt/firecrawl-prod`, chmod 600). `competitors.py` y
`brand_site.py` usan esa misma variable.

Qué cambió para que sea rápido y estable:

- **Mi marca en streaming** (`/api/marca/stream`, SSE): el sitio, la marca y los competidores
  aparecen apenas GPT los empieza a escribir (`read-competitors.ts` emite cada etapa); después
  Meta y Google de cada competidor se piden en paralelo (`/api/marca/rival`) y cada tarjeta se
  pinta cuando llega. La sesión del navegador se guarda en el hash de la URL y sobrevive a un
  reinicio del servidor.
- **Caché en disco de 7 días** (`~/.cache/ad-libraries-deepseek/marca/`) para la lectura de la
  marca (Firecrawl + GPT), por dominio y país; la resolución nombre→sitio también 7 días. La
  lectura de AdsGPT no depende del país, así que el contenido se comparte por dominio entre
  países (no se paga dos veces). Los anuncios por competidor siguen 12 h en `~/.cache/ad-libraries-deepseek`.
- **Reintentos acotados**: Google reintenta hasta 2 veces con sesión nueva del proxy ante 429,
  bloqueo o túnel caído (el fork además abre una sesión nueva una vez por RPC); si el proxy no
  conecta, un corte de 6 s hace fallar rápido a los demás competidores en vez de encolarlos
  minutos. Meta reintenta hasta 3 veces con sesión nueva. La página, al ver una fuente con error,
  la reintenta sola hasta dos veces más (a los 1,5 s y a los 4 s) antes de mostrar la tarjeta
  «Google no respondió» / «Meta no respondió» con su botón «Reintentar», sin esconder la otra
  fuente y sin contarla como «no anuncia».
- **Más rápido en frío**: Meta elige la página por typeahead cuando hay una sola página con el
  nombre exacto (o una sola verificada) y sólo pide la muestra de anuncios si el nombre es
  ambiguo; las vistas previas de Google se leen directo y en paralelo, fuera del proxy y de la
  cola; al arrancar se precalientan las sesiones del proxy (cada conexión nueva tarda ~7 s) y un
  latido cada 6 s mantiene el túnel abierto sin frenar pedidos reales.
- **Menos créditos de Firecrawl**: la lectura de la marca no pide el HTML crudo, el mapa del
  sitio, la captura ni la lectura de identidad visual (sólo el markdown y la ficha que hace falta
  para buscar competidores); la búsqueda de competidores mantiene los mismos 20 resultados y el
  mismo prompt y esquema que AdsGPT (las descripciones se recortan a 90 letras y se busca el
  sitio de hasta un competidor que no lo tuviera entre los resultados, para acotar el gasto de
  Firecrawl).
- **Robustez**: la caché recrea sus carpetas y escribe con archivo temporal + rename; las
  llamadas de red sin timeout usan 4 s de conexión y 10 s de lectura
  (`AD_LIBRARIES_CONNECT_TIMEOUT`, `AD_LIBRARIES_HTTP_TIMEOUT`); la confirmación de sitio por
  nombre lee sólo los primeros 160 KB de la portada.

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
