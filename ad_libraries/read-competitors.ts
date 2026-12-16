// Lee los competidores de una marca con el código de AdsGPT (readPage del PR wortise/adsgpt#1470: sitio
// con Firecrawl, búsqueda en la web y GPT elige hasta 8 competidores con dominio verificado) y escribe el
// resultado en JSON. Lo corre ad_libraries/competitors.py desde apps/server de un checkout de AdsGPT, para
// que Bun cargue su .env; ADSGPT_REPO dice dónde está ese checkout.
//
// Solo el camino que llega a los competidores, con las mismas funciones y el mismo prompt de readPage:
// la página con Firecrawl (texto, imágenes y HTML), readContent (GPT lee la marca), settlePlace y
// readCompetitors. Sin lo que el playground no usa y alarga la lectura: la captura de página completa,
// el branding, el mapa del sitio, el logo, los colores (otra llamada a GPT con la captura) y la subida
// de la captura y el logo al almacenamiento de AdsGPT. readContent no se exporta: un plugin de Bun lo
// exporta al cargar read-page.ts, sin tocar el checkout.
//
// FIRECRAWL_GUARDADO=<carpeta>: guarda cada respuesta de Firecrawl y, si ya está, la usa sin pedirla
// (para comparar modelos sobre la misma página y la misma búsqueda, sin créditos). Con FIRECRAWL_SIN_RED=1,
// lo que no está guardado falla en vez de pedirse (una búsqueda por nombre que falla deja a ese
// competidor sin sitio, como en readCompetitors).
// Solo para medir: ADSGPT_MODELO=<id>, otro modelo en lugar del de AdsGPT.
//
// En readCompetitors, dos cambios al cargarlo (el plugin, sin tocar el checkout): cuando la búsqueda del
// rubro da notas y listas en vez de sitios (Havanna: «Alfajores brands Argentina»), los competidores
// salen sin sitio y solo 4 se buscaban por nombre; ahora se buscan todos los que falten (hasta 8, 2
// créditos cada uno). Y el nombre se busca con el rubro: «Balcarce Argentina» daba la ciudad y
// «Balcarce Alfajores Argentina» da la marca.
//
// El país del playground (si no es ALL) va a Firecrawl como ubicación de la lectura, y es el mercado de
// la búsqueda de competidores: quien busca en AR quiere los de AR. AdsGPT lee despegar.com y naranjax.com
// como globales y les daba Expedia, Booking y PayPal; en AR, nacional en AR (salvo un negocio local de
// ese país, que sigue local).
//
// Uso: bun run --preload <preload> read-competitors.ts <url> <salida.json> [país]
import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

const repo = process.env.ADSGPT_REPO
if (!repo) throw new Error('Falta ADSGPT_REPO')

Bun.plugin({
  name: 'read-page-para-competidores',
  setup(build) {
    build.onLoad({ filter: /services\/brands\/read-page\.ts$/ }, async ({ path }) => {
      const contents = await Bun.file(path).text()
      return { contents: `${contents}\nexport { readContent, REAL_IMAGES_SCRIPT, pageMetadataSchema }\n`, loader: 'ts' }
    })
    build.onLoad({ filter: /services\/brands\/read-competitors\.ts$/ }, async ({ path }) => {
      let contents = await Bun.file(path).text()
      for (const [from, to] of [
        ['const NAME_SEARCHES_LIMIT = 4', 'const NAME_SEARCHES_LIMIT = 8'],
        ['search([named[i]?.name, place].filter(Boolean)', 'search([named[i]?.name, category, place].filter(Boolean)']
      ]) {
        if (!contents.includes(from)) throw new Error(`read-competitors.ts cambió: falta «${from}»`)
        contents = contents.replace(from, to)
      }
      return { contents, loader: 'ts' }
    })
    const model = process.env.ADSGPT_MODELO
    if (model) {
      build.onLoad({ filter: /agents\/assistant\/models\.ts$/ }, async ({ path }) => ({
        contents: (await Bun.file(path).text()).replace(/export const MODEL_ID = '[^']+'/, `export const MODEL_ID = '${model}'`),
        loader: 'ts'
      }))
    }
  }
})

const brands = `${repo}/packages/ai/src/services/brands`
const { pageMetadataSchema, readContent, REAL_IMAGES_SCRIPT } = await import(`${brands}/read-page`)
const { readCompetitors } = await import(`${brands}/read-competitors`)
const { settlePlace } = await import(`${brands}/settle-place`)
const { brandKeysOf } = await import(`${repo}/packages/domain/src/modules/brands/utils/brand-keys-of`)
const { canonicalLanguageTag } = await import(`${repo}/packages/libs/src/intl/language-tag`)
const { firecrawl } = await import(`${repo}/packages/libs/src/firecrawl/firecrawl`)

const saved = process.env.FIRECRAWL_GUARDADO
if (saved) {
  // El cliente es uno solo (firecrawl()): readCompetitors usa el mismo, con estos métodos.
  mkdirSync(saved, { recursive: true })
  const client = firecrawl()
  for (const method of ['scrape', 'search'] as const) {
    const real = client[method].bind(client)
    client[method] = (async (...args: unknown[]) => {
      const file = join(saved, `${method}-${createHash('sha1').update(JSON.stringify(args)).digest('hex')}.json`)
      if (existsSync(file)) return JSON.parse(readFileSync(file, 'utf8'))
      if (process.env.FIRECRAWL_SIN_RED) throw new Error(`Firecrawl ${method} no está guardado (FIRECRAWL_SIN_RED)`)
      const answer = await (real as (...a: unknown[]) => Promise<unknown>)(...args)
      writeFileSync(file, JSON.stringify(answer))
      return answer
    }) as never
  }
}

// Los competidores que GPT nombra con un sitio de la búsqueda se conocen apenas responde, antes de
// buscar por nombre los que vinieron sin sitio: salen ya por stdout («avance <json>»), así el playground
// los muestra y pide sus anuncios mientras tanto. La lista final, la del JSON, es la de readCompetitors.
const results = new Set<string>()
// El nombre de la marca como lo da el JSON final; el playground lo usa para no tomarla por un producto.
let brandName = ''
{
  const client = firecrawl()
  const search = client.search.bind(client)
  client.search = (async (...args: Parameters<typeof search>) => {
    const answer = await search(...args)
    for (const result of answer.web ?? []) if ('url' in result) results.add(result.url)
    return answer
  }) as typeof search
}
const realFetch = globalThis.fetch
let announced = false
globalThis.fetch = (async (...args: Parameters<typeof fetch>) => {
  const response = await realFetch(...args)
  const body = args[1]?.body
  if (!announced && typeof body === 'string' && body.includes('Name its competitors')) {
    announced = true
    response
      .clone()
      .json()
      .then((answer: unknown) => {
        const named = competitorsIn(answer)
        if (!named) return
        const early = new Map<string, { domain: string; name: string; reason: string }>()
        for (const { name: rival, reason, url: site } of named.slice(0, 8)) {
          const key = site && results.has(site) ? brandKeysOf(site).domain : null
          if (key && key !== domain && !early.has(key)) early.set(key, { domain: key, name: rival, reason })
        }
        console.log(`avance ${JSON.stringify({ brand: brandName, competitors: [...early.values()] })}`)
      })
      .catch(() => {}) // el avance es opcional: la lista final llega igual
  }
  return response
}) as typeof fetch

/** La lista de GPT dentro de la respuesta del modelo: el texto JSON con `competitors`, donde esté. */
function competitorsIn(value: unknown): { name: string; reason: string; url: string | null }[] | undefined {
  if (typeof value === 'string') {
    if (!value.includes('"competitors"')) return undefined
    try {
      return competitorsIn(JSON.parse(value))
    } catch {
      return undefined
    }
  }
  if (!value || typeof value !== 'object') return undefined
  if (Array.isArray((value as { competitors?: unknown }).competitors)) return (value as { competitors: never }).competitors
  for (const child of Object.values(value)) {
    const found = competitorsIn(child)
    if (found) return found
  }
}

// Firecrawl sin clave válida (401), sin créditos (402) o limitando (429) no es culpa del sitio: sale
// con código 3 y el estado, para que el playground lo diga así.
const UNAVAILABLE = new Set([401, 402, 429])

function firecrawlStatus(error: unknown): number | undefined {
  for (let e = error; e && typeof e === 'object'; e = (e as { cause?: unknown }).cause) {
    const { status } = e as { status?: unknown }
    if (typeof status === 'number' && UNAVAILABLE.has(status)) return status
  }
}

const started = performance.now()
const seconds = () => ((performance.now() - started) / 1000).toFixed(1)
const [url, out, where] = process.argv.slice(2)
const { domain } = brandKeysOf(url)
// Lo mismo que lee readPage para el texto, las imágenes y el lugar (settlePlace lee el HTML).
const scraped = await firecrawl()
  .scrape(url, {
    formats: ['images', 'markdown', 'rawHtml'],
    actions: [{ script: REAL_IMAGES_SCRIPT, type: 'executeJavascript' }],
    onlyMainContent: true,
    ...(where && where !== 'ALL' ? { location: { country: where } } : {})
  })
  .catch((error: unknown) => {
    const status = firecrawlStatus(error)
    if (status === undefined) throw error
    console.error(`firecrawl-unavailable ${status}`)
    process.exit(3)
  })
console.error(`[${seconds()} s] página leída`)
const meta = pageMetadataSchema.parse(scraped.metadata ?? {})
const { statusCode = 200 } = meta
if (statusCode >= 300 && statusCode !== 304) throw new Error(`La página respondió ${statusCode}`)
const images = [...new Set((scraped.images ?? []).filter((image: string) => image.startsWith('https://')))]
const { content } = await readContent({ images, markdown: scraped.markdown ?? '', meta, structured: undefined, url })
console.error(`[${seconds()} s] marca leída`)
// El idioma de la página, como en readPage, para settlePlace.
const lang = meta.language && canonicalLanguageTag(meta.language)
const written = canonicalLanguageTag(content.language)
const sameLanguage = lang && written && new Intl.Locale(lang).language === new Intl.Locale(written).language
const place = settlePlace(content.place, { domain, html: scraped.rawHtml ?? '', lang: sameLanguage ? lang : undefined })
const chosen = where && where !== 'ALL' ? where : undefined
const local = place.market === 'local' && 'country' in place && place.country === chosen
const market = chosen && !local ? 'national' : place.market
const country = chosen ?? ('country' in place ? place.country : undefined)
const area = local || !chosen ? ('area' in place ? place.area : undefined) : undefined
const { category, name, offer, ownBrandOnly, site, summary } = content
// Como readPage: los títulos pueden nombrar un producto y `site` puede ser el dominio.
brandName = meta.ogSiteName || name || site || meta.ogTitle || meta.title || ''
const found = await readCompetitors({ area, category, country, domain, market, name, offer, ownBrandOnly, summary })
  .catch((error: unknown) => {
    // Como readPage: una búsqueda fallida deja la marca sin competidores.
    console.error(`competidores no leídos: ${error}`)
  })
console.error(`[${seconds()} s] competidores`)

await Bun.write(
  out,
  JSON.stringify({
    category,
    competitors: found?.competitors ?? [],
    country,
    domain,
    market,
    name: brandName,
    summary
  })
)
process.exit(0)
