// Lee una marca con el código de AdsGPT (readPage del PR wortise/adsgpt#1470: sitio con Firecrawl,
// búsqueda en la web y GPT elige hasta 8 competidores con dominio verificado) y escribe el resultado
// en JSON. Lo corre ad_libraries/competitors.py desde apps/server de un checkout de AdsGPT, para que
// Bun cargue su .env; ADSGPT_REPO dice dónde está ese checkout.
// Uso: bun run --preload <preload> read-competitors.ts <url> <salida.json>

const repo = process.env.ADSGPT_REPO
if (!repo) throw new Error('Falta ADSGPT_REPO')

const { readPage } = await import(`${repo}/packages/ai/src/services/brands/read-page`)
const { brandKeysOf } = await import(`${repo}/packages/domain/src/modules/brands/utils/brand-keys-of`)

// Firecrawl sin clave válida (401), sin créditos (402) o limitando (429) no es culpa del sitio: sale
// con código 3 y el estado, para que el playground lo diga así.
const UNAVAILABLE = new Set([401, 402, 429])

function firecrawlStatus(error: unknown): number | undefined {
  for (let e = error; e && typeof e === 'object'; e = (e as { cause?: unknown }).cause) {
    const { status } = e as { status?: unknown }
    if (typeof status === 'number' && UNAVAILABLE.has(status)) return status
  }
}

const [url, out] = process.argv.slice(2)
const { domain, page } = brandKeysOf(url)
const read = await readPage(url, { domain, page, withBrand: true }).catch((error: unknown) => {
  const status = firecrawlStatus(error)
  if (status === undefined) throw error
  console.error(`firecrawl-unavailable ${status}`)
  process.exit(3)
})

await Bun.write(
  out,
  JSON.stringify({
    category: read.category,
    competitors: read.competitors ?? [],
    country: read.country,
    domain,
    market: read.market,
    name: read.name,
    summary: read.summary
  })
)
process.exit(0)
