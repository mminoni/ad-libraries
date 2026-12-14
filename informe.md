# Informe: bibliotecas de anuncios de Meta, Google, TikTok y Apple

Pruebas contra los servicios reales el 14/12/2026 desde una IP de Argentina (Mac de Matías, sin proxy).
Cada caso es un comando del CLI; su salida cruda, con el comando, está en `resultados/<fuente>/<caso>.json`.
La matriz se corre con `.venv/bin/python scripts/matriz.py <fuentes>`.

## Resumen

- **Meta**: 12/12 OK, sin token. Texto, título, link, medios, fechas y ubicaciones en todos; alcance solo en la UE.
- **Google**: 12/12 OK, sin clave, después de esperar que Google levantara el bloqueo de la IP (más de 4 h). Con 3 s entre llamadas, unas 200 llamadas en 12 min no volvieron a bloquear.
- **Apple**: OK en la UE, sin clave (Booking DE, Temu DE, Spotify IT). Ninguna marca argentina: la API solo cubre el App Store de 25 países de la UE.
- **TikTok**: FAIL en los 12 casos. Falta el permiso de la Commercial Content API, que además cubre solo UE, EEE, Suiza y Reino Unido. La biblioteca pública no sirve sin sesión: devuelve CAPTCHA y respuestas vacías.

## Matriz

Columnas: OK = encontró al anunciante y trajo anuncios activos; «OK (0 anuncios)» = la fuente respondió bien, pero no hay anuncios activos en ese país.
«Campos con datos» = campos de la forma común con valor en al menos un anuncio.
Comando de cada fila: `ad-libraries ads <fuente> "<consulta>" --country <país> --limit <n>` (5 anuncios, 3 en Google para no gastar llamadas).

#### Meta

| Fuente | Consulta | País | Resultado | Seg. | Anunciante elegido | Anuncios | Campos con datos | Error |
|---|---|---|---|---|---|---|---|---|
| meta | Mercado Pago | AR | OK | 13.6 | Mercado Pago (102115481535702) | 2 | text, title, link, media_urls, first_shown, last_shown, placements, country, active |  |
| meta | mercadopago.com.ar | AR | OK | 16.4 | Mercado Pago (146814615361772) | 5 | text, title, link, media_urls, first_shown, last_shown, placements, country, active |  |
| meta | Rappi | AR | OK | 15.2 | Rappi (159070314716838) | 5 | text, title, link, media_urls, first_shown, last_shown, placements, country, active |  |
| meta | rappi.com.ar | AR | OK | 13.7 | Rappi (159070314716838) | 5 | text, title, link, media_urls, first_shown, last_shown, placements, country, active |  |
| meta | Naranja X | AR | OK | 14.8 | Naranja X (155986701109376) | 5 | text, title, link, media_urls, first_shown, last_shown, placements, country, active |  |
| meta | naranjax.com | AR | OK | 13.6 | Naranja X (155986701109376) | 5 | text, title, link, media_urls, first_shown, last_shown, placements, country, active |  |
| meta | Frávega | AR | OK | 19.9 | Frávega (246298762055609) | 5 | text, title, link, media_urls, first_shown, last_shown, placements, country, active |  |
| meta | fravega.com | AR | OK | 15.7 | Frávega (246298762055609) | 5 | text, title, link, media_urls, first_shown, last_shown, placements, country, active |  |
| meta | PedidosYa | AR | OK | 17.3 | PedidosYa (122623507778526) | 5 | text, title, link, media_urls, first_shown, last_shown, placements, country, active |  |
| meta | pedidosya.com.ar | AR | OK | 48.6 | PedidosYa (122623507778526) | 5 | text, title, link, media_urls, first_shown, last_shown, placements, country, active |  |
| meta | Spotify | FR | OK | 24.4 | Spotify (6243987495) | 5 | text, title, link, media_urls, first_shown, last_shown, placements, country, reach, active |  |
| meta | booking.com | DE | OK | 17.6 | Booking.com (131840030178250) | 5 | text, title, link, media_urls, first_shown, last_shown, placements, country, reach, active |  |

#### Google

| Fuente | Consulta | País | Resultado | Seg. | Anunciante elegido | Anuncios | Campos con datos | Error |
|---|---|---|---|---|---|---|---|---|
| google | Mercado Pago | AR | OK | 6.6 | MERCADO PAGO INSTITUICAO DE PAGAMENTO LTDA (AR10594399093218344961) | 1 | media_urls, first_shown, last_shown, country, active |  |
| google | mercadopago.com.ar | AR | OK | 16.7 | MercadoLibre SRL (AR13325780933769428993) | 3 | link, media_urls, first_shown, last_shown, country, active |  |
| google | Rappi | AR | OK | 12.6 | Rappi ARG S.A.S. (AR11291769926592757761) | 3 | media_urls, first_shown, last_shown, country, active |  |
| google | rappi.com.ar | AR | OK | 15.7 | Rappi ARG S.A.S. (AR11291769926592757761) | 3 | media_urls, first_shown, last_shown, country, active |  |
| google | Naranja X | AR | OK | 18.6 | TARJETA NARANJA S.A.U. (AR00585821444546494465) | 3 | text, title, link, media_urls, first_shown, last_shown, country, active |  |
| google | naranjax.com | AR | OK | 15.8 | TARJETA NARANJA S.A.U. (AR00585821444546494465) | 3 | text, title, link, media_urls, first_shown, last_shown, country, active |  |
| google | Frávega | AR | OK | 12.8 | Fravega Saciei (AR04274173469534453761) | 3 | media_urls, first_shown, last_shown, country, active |  |
| google | fravega.com | AR | OK | 15.7 | Fravega Saciei (AR04274173469534453761) | 3 | media_urls, first_shown, last_shown, country, active |  |
| google | PedidosYa | AR | OK | 14.5 | PEDIDOSYA S.A. (AR14402774666487791617) | 3 | link, media_urls, first_shown, last_shown, country, active |  |
| google | pedidosya.com.ar | AR | OK | 17.6 | PEDIDOSYA S.A. (AR14402774666487791617) | 3 | link, media_urls, first_shown, last_shown, country, active |  |
| google | Spotify | FR | OK | 12.7 | Spotify USA Inc (AR04217635482122584065) | 3 | media_urls, first_shown, last_shown, country, active |  |
| google | booking.com | DE | OK | 15.6 | Booking.com (AR02934798844673654785) | 3 | media_urls, first_shown, last_shown, country, active |  |

#### Apple y TikTok

| Fuente | Consulta | País | Resultado | Seg. | Anunciante elegido | Anuncios | Campos con datos | Error |
|---|---|---|---|---|---|---|---|---|
| apple | Mercado Pago | AR | FAIL | 0.8 | — | 0 | — | SourceError: ningún anunciante coincide con 'Mercado Pago' |
| apple | mercadopago.com.ar | AR | FAIL | 0.8 | — | 0 | — | SourceError: ningún anunciante coincide con 'mercadopago.com.ar' |
| apple | Rappi | AR | FAIL | 0.8 | — | 0 | — | SourceError: ningún anunciante coincide con 'Rappi' |
| apple | rappi.com.ar | AR | FAIL | 0.8 | — | 0 | — | SourceError: ningún anunciante coincide con 'rappi.com.ar' |
| apple | Naranja X | AR | FAIL | 0.7 | — | 0 | — | SourceError: ningún anunciante coincide con 'Naranja X' |
| apple | naranjax.com | AR | FAIL | 0.8 | — | 0 | — | SourceError: ningún anunciante coincide con 'naranjax.com' |
| apple | Frávega | AR | FAIL | 0.8 | — | 0 | — | SourceError: ningún anunciante coincide con 'Frávega' |
| apple | fravega.com | AR | FAIL | 0.8 | — | 0 | — | SourceError: ningún anunciante coincide con 'fravega.com' |
| apple | PedidosYa | AR | FAIL | 0.8 | — | 0 | — | SourceError: ningún anunciante coincide con 'PedidosYa' |
| apple | pedidosya.com.ar | AR | FAIL | 0.7 | — | 0 | — | SourceError: ningún anunciante coincide con 'pedidosya.com.ar' |
| apple | Spotify | FR | OK (0 anuncios) | 1.0 | Spotify (324684583) | 0 | — |  |
| apple | booking.com | DE | OK | 1.2 | Booking.com (367003842) | 5 | text, title, link, media_urls, first_shown, last_shown, placements, country, active |  |
| tiktok | Mercado Pago | AR | FAIL | 0.0 | — | 0 | — | SourceError: Faltan TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET de un cliente aprobado para la Commercial Content API |
| tiktok | mercadopago.com.ar | AR | FAIL | 0.0 | — | 0 | — | SourceError: Faltan TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET de un cliente aprobado para la Commercial Content API |
| tiktok | Rappi | AR | FAIL | 0.0 | — | 0 | — | SourceError: Faltan TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET de un cliente aprobado para la Commercial Content API |
| tiktok | rappi.com.ar | AR | FAIL | 0.0 | — | 0 | — | SourceError: Faltan TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET de un cliente aprobado para la Commercial Content API |
| tiktok | Naranja X | AR | FAIL | 0.0 | — | 0 | — | SourceError: Faltan TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET de un cliente aprobado para la Commercial Content API |
| tiktok | naranjax.com | AR | FAIL | 0.0 | — | 0 | — | SourceError: Faltan TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET de un cliente aprobado para la Commercial Content API |
| tiktok | Frávega | AR | FAIL | 0.0 | — | 0 | — | SourceError: Faltan TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET de un cliente aprobado para la Commercial Content API |
| tiktok | fravega.com | AR | FAIL | 0.0 | — | 0 | — | SourceError: Faltan TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET de un cliente aprobado para la Commercial Content API |
| tiktok | PedidosYa | AR | FAIL | 0.0 | — | 0 | — | SourceError: Faltan TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET de un cliente aprobado para la Commercial Content API |
| tiktok | pedidosya.com.ar | AR | FAIL | 0.0 | — | 0 | — | SourceError: Faltan TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET de un cliente aprobado para la Commercial Content API |
| tiktok | Spotify | FR | FAIL | 0.0 | — | 0 | — | SourceError: Faltan TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET de un cliente aprobado para la Commercial Content API |
| tiktok | booking.com | DE | FAIL | 0.0 | — | 0 | — | SourceError: Faltan TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET de un cliente aprobado para la Commercial Content API |

### Casos extra (`resultados/extra/`)

| Caso | Resultado |
|---|---|
| `ad-libraries ads apple Spotify --country FR --all` | OK (0 anuncios): Spotify no anunció en el App Store de Francia en el último año. |
| `ad-libraries ads apple Spotify --country IT --all` | OK: 5 anuncios de Spotify (inactivos desde 2026-09-29), con texto, título, link, ícono y capturas. |
| `ad-libraries ads apple Temu --country DE` | OK: 5 anuncios activos. |
| `ad-libraries ads apple 367003839 --country DE` (id de app) | OK: anuncios de Booking.com. |
| `ad-libraries ads apple booking.com --country AR` | FAIL: `Apple ad-repository-ads HTTP 400: {"errors":[{"messageCode":"INVALID_INPUT","message":"Invalid country code present...","field":"AR"}]}` |
| `TIKTOK_CLIENT_KEY=invalido TIKTOK_CLIENT_SECRET=invalido ad-libraries ads tiktok Spotify --country FR` | FAIL esperado: `TikTok oauth HTTP 200: invalid_client Client info is illegal or malformed.` (el cliente llega al endpoint OAuth real). |
| Biblioteca pública de TikTok, API: `POST https://library.tiktok.com/api/v1/search?region=FR&type=1&...` con `{"query":"spotify",...}` | FAIL: HTTP 200, `content-length: 0` (`tiktok-public-headers.txt`, `tiktok-public-body.txt`). |
| Biblioteca pública de TikTok en un navegador real sin sesión (perfil aislado de Orca): `https://library.tiktok.com/ads?region=FR&adv_name=spotify` | FAIL: CAPTCHA «Selecciona 2 objetos de la misma forma» y «Total de anuncios: 0» (`tiktok-public-browser-snapshot.txt`). |
| 40 llamadas seguidas a `ad-repository-entities` de Apple, sin pausa | 40 × HTTP 200 en 34 s. |

## Qué devuelve cada fuente

| Campo | Meta | Google | Apple | TikTok (según la doc.) |
|---|---|---|---|---|
| Texto / título | sí | solo anuncios de texto (búsqueda); en imagen y video el texto está dentro del medio | descripción y subtítulo de la app | no (la API no da texto) |
| Link de destino | sí | anuncios de texto y algunos videos (DV360, YouTube) | link al App Store | no |
| Medios | video, imagen, miniatura | imagen (`simgad`), MP4 o YouTube | ícono, capturas, video | videos e imágenes |
| Primera / última vez | sí | sí | sí (con 7 días de demora) | sí |
| Ubicaciones | Facebook, Instagram, Messenger, Audience Network, Threads | no | ubicación en el App Store | no |
| Alcance | solo anuncios mostrados en la UE | no | no | sí (usuarios únicos) |
| Gasto / impresiones | solo anuncios políticos | no | no | no |

## Detalles por fuente

### Meta

- Base: fork [mminoni/MetaAdsCollector](https://github.com/mminoni/MetaAdsCollector), sin cambios. Usa los endpoints internos de la Ad Library pública.
- **Búsqueda por nombre**: el typeahead devuelve todas las páginas homónimas (Mercado Pago tiene una por país). Para elegir, se buscan anuncios del país con ese nombre y se cuentan por página; primero van las páginas cuyo nombre contiene la consulta.
  - «Mercado Pago» en AR elige la página de México (102115481535702), porque sus anuncios también se muestran en Argentina.
  - Por dominio, `mercadopago.com.ar` elige la página argentina (146814615361772). **Para Meta conviene buscar por dominio.**
- **Búsqueda por dominio**: busca el dominio como palabra clave y se queda con los anuncios que enlazan a él.
  - Antes de ordenar por nombre, `rappi.com.ar` elegía a «Burger Couple La Mansión», un restaurante que enlaza a su local en Rappi.
  - `pedidosya.com.ar` elegía a Coca-Cola. Ya está corregido.
- **Alcance**: en la UE se pide el detalle de cada anuncio (`enrich_ad`, ~1 s por anuncio) y viene `eu_total_reach`. Por ejemplo, Booking DE: 2.876.827.
  - En AR no hay alcance, gasto ni impresiones: Meta solo los publica para anuncios políticos.
- **API oficial (Ad Library API, `ads_archive`)**: no se usa.
  - Requiere confirmar la identidad en facebook.com/ID; nuestro token dio «no permission».
  - Fuera de la UE y el Reino Unido devuelve solo anuncios políticos, así que para Argentina no agrega nada.

### Google

- Base: fork [mminoni/google-ads-transparency-mcp](https://github.com/mminoni/google-ads-transparency-mcp). Usa los RPC internos de adstransparency.google.com.
- Cambios en el fork, con tests:
  - `1e48268`: `search_creatives` trae la primera y la última vez mostrado y si está activo, sin una llamada extra por anuncio. También saca el MP4 y el destino de los videos DV360, que vienen como VAST y no como id de YouTube.
  - `b77c520`: lee el texto de los anuncios de búsqueda cuyo `overlay` solo trae `additionalSearchAdData` (los de Naranja X venían vacíos).
- **Búsqueda por nombre**: las sugerencias de Google mezclan países y nombres parecidos («Rappi» trae primero a RAPPING, de Grecia).
  - El adaptador ordena primero los anunciantes del país pedido, después los que contienen todas las palabras de la consulta y después por cantidad de anuncios.
  - Si solo hay sugerencias de dominio, resuelve la primera («Naranja X» → naranjax.com).
  - Les quita los acentos («Frávega» no sugiere nada; «Fravega» sí).
- Google registra **razones sociales**, no marcas:
  - Mercado Pago en AR es «MercadoLibre SRL».
  - Naranja X es «TARJETA NARANJA S.A.U.».
  - «Mercado Pago» por nombre lleva a la entidad brasileña. **También acá conviene el dominio.**
- `faniAhmed/GoogleAdsTransparencyScraper` (PyPI `Google-Ads-Transparency-Scraper`) no aporta nada que este fork no tenga. Su búsqueda por dominio vuelve vacía y toma la primera sugerencia sin más («rappi» → «RAPPING»).
- El dataset oficial `bigquery-public-data.google_ads_transparency_center` cubre solo el EEE y Turquía, sin texto de los anuncios. No sirve para Argentina.

### Apple

- Cliente directo de la Ad Repository API oficial (documento de marzo de 2025), sin clave.
- **El 501 de antes era por el encabezado**: el servidor rechaza `Accept: */*`, que es el que manda curl por defecto. Con `Accept: application/json` responde 200.
- Busca por nombre de app o desarrollador. Un dominio se busca por su primera parte (booking.com → «booking»). Un id numérico prueba APP y después DEVELOPER.
- Límites de la API:
  - `limit` hasta 100;
  - un país por consulta en el adaptador (la API acepta varios, pero no los 25 juntos: `Number of countries greater than allowed limit`);
  - datos con 7 días de demora.
- «Activo» = con impresiones el último día publicado.

### TikTok

- Cliente directo y mínimo de la Commercial Content API oficial (`ad_libraries/tiktok.py`):
  - OAuth con credenciales de cliente;
  - `/v2/research/adlib/advertiser/query/` para buscar anunciantes;
  - `/v2/research/adlib/ad/query/` para listar anuncios.
- Lee `TIKTOK_CLIENT_KEY` y `TIKTOK_CLIENT_SECRET` del entorno y queda listo para cuando aprueben el permiso. No usa el fork AdsLibrary.
- Según la documentación actual, `ad/query` no filtra por anunciante. El cliente busca su nombre (`search_term`), filtra por país (`country_code_list`) y estado (`ad_status`), y se queda con los anuncios de su `business_id`.
  - Trae 10 anuncios por página, con un tope de 30 páginas.
  - El rango de publicación es obligatorio y empieza como mucho un año atrás.
- Se probó sin red, con el ejemplo de respuesta de la documentación. Contra el servicio real solo se probó el OAuth (con credenciales inválidas; ver «Casos extra»).
- La app «ArgySolutions» de TikTok for Business (Marketing API) no da acceso a la biblioteca: es otro producto, con otras credenciales.

## Camino

### Por plataforma

- **Meta**
  - **Sin permiso, hoy**: todo lo comercial de cualquier país con el scraper. Incluye texto, link, medios, fechas y ubicaciones, y el alcance en la UE.
  - **Con permiso**: la Ad Library API oficial no suma nada para Argentina (solo da anuncios políticos fuera de la UE). Si igual se quiere:
    1. Confirmar la identidad en https://www.facebook.com/ID.
    2. Crear una app en https://developers.facebook.com/apps.
    3. Pedir el acceso en https://www.facebook.com/ads/library/api.
  - **Regiones**: el scraper cubre todos los países.
- **Google**
  - **Sin permiso, hoy**: anunciantes por nombre, dominio o id, anuncios con fechas, estado, imagen o video, y el texto de los anuncios de búsqueda. Cubre cualquier país.
  - **Con permiso**: no hay API oficial de la biblioteca. BigQuery es solo EEE y Turquía, sin texto.
  - **Límite**: Google bloquea la IP por horas si se lo apura.
- **Apple**
  - **Sin permiso, hoy**: todo lo que tiene la API, que es pública.
  - **Regiones**: solo el App Store de 25 países de la UE; Argentina no existe.
  - Sirve para competidores que anuncian apps en Europa.
- **TikTok**
  - **Sin permiso, hoy**: nada; la biblioteca pública pide CAPTCHA.
  - **Con permiso**: la Commercial Content API da anunciantes y anuncios con medios, fechas y alcance, sin texto.
  - **Regiones**: solo anuncios mostrados en UE, EEE, Suiza y Reino Unido. Ninguna marca argentina va a aparecer salvo que anuncie en Europa.
  - Pasos para pedir el acceso desde nuestra cuenta de desarrollador:
    1. Entrar con la cuenta de TikTok for Developers en https://developers.tiktok.com/login. Si no existe, crearla; es distinta de la de TikTok for Business, donde está «ArgySolutions».
    2. Completar el formulario de https://developers.tiktok.com/application/commercial-content-api. Pide datos del solicitante y de la organización, y el uso previsto: describirlo como investigación y transparencia de publicidad de competidores. TikTok usa esos datos para validar que la solicitud es genuina.
    3. Esperar la respuesta, que según TikTok llega en 2 días hábiles. Las preguntas llegan desde commercial-research-questions@tiktok.com.
    4. Una vez aprobado, abrir https://developers.tiktok.com/research/, elegir el proyecto y copiar el *Client key* y el *Client secret*.
    5. Guardarlos fuera del repo (por ejemplo, un archivo `chmod 600`) y exportarlos como `TIKTOK_CLIENT_KEY` y `TIKTOK_CLIENT_SECRET`.
    6. Probar: `ad-libraries ads tiktok Spotify --country FR`.

### Límites de uso encontrados

- **Google**: unas 30 llamadas rápidas (menos de 1 s entre una y otra) llevaron a un 429 y después a un 302 a `/sorry/`.
  - El bloqueo duró más de 4 h: había empezado antes de las 13:43 y seguía a las 17:38; se levantó a las 17:48.
  - Afecta los RPC; la página principal sigue respondiendo 200.
  - IPv6 también estaba bloqueado.
  - Con **3 s entre llamadas** pasaron unas 200 llamadas en ~12 min (17:48 a 18:00) sin bloqueo. Es el valor por defecto del adaptador.
  - Cada `ads` cuesta de 4 a 6 llamadas RPC (3 anuncios) y entre 7 y 19 s.
- **Meta**: el colector espera 2 s + hasta 1 s al azar entre pedidos.
  - Unas 150 llamadas en ~8 min sin errores ni bloqueos.
  - Cada `ads` tarda de 13 a 49 s (la búsqueda por dominio es la más lenta: pagina hasta juntar la muestra).
- **Apple**: 40 llamadas seguidas sin pausa, todas con 200. No se encontró límite.
- **TikTok**: sin acceso no se pudo medir. TikTok no publica la cuota de esta API; ver el portal cuando esté aprobada.

### Qué necesita un producto en producción

- **Proxy residencial rotativo para Google**, y probablemente también para Meta. Con una sola IP, Google corta durante horas.
  - El fork ya lo soporta: `GOOGLE_ADS_TRANSPARENCY_PROXY` o `~/.config/google-ads-transparency/residential-proxy`.
  - El colector de Meta acepta `proxy=`.
- **Caché por anunciante y país** (por ejemplo, 24 h; Apple ya trae 7 días de demora).
  - Los anuncios cambian poco en el día.
  - Una consulta cuesta entre 10 y 50 s y gasta llamadas.
  - Guardar también la resolución nombre/dominio → id de anunciante, que es la parte más cara y la más propensa a errores.
- **Cola de trabajos con concurrencia baja por fuente** (1 por IP en Google y Meta) y reintentos con espera.
  - Las consultas son lentas para un pedido web síncrono: el usuario pide, el trabajo corre y se avisa al terminar.
- **Entrada por dominio** en la interfaz: resuelve mejor que el nombre en Meta y Google.
- **Vigilar las fuentes no oficiales** (Meta y Google): son endpoints internos que pueden cambiar. Conviene una prueba diaria con un caso conocido, por ejemplo esta matriz con un solo anunciante.
