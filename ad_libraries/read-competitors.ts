// Lee una marca con el código de AdsGPT (readPage del PR wortise/adsgpt#1470: sitio con Firecrawl,
// búsqueda en la web y GPT elige hasta 8 competidores con dominio verificado) y escribe el resultado
// en JSON. Lo corre ad_libraries/competitors.py desde apps/server de un checkout de AdsGPT, para que
// Bun cargue su .env; ADSGPT_REPO dice dónde está ese checkout.
// Uso: bun run --preload <preload> read-competitors.ts <url> <salida.json>

const repo = process.env.ADSGPT_REPO
if (!repo) throw new Error('Falta ADSGPT_REPO')

const { readPage } = await import(`${repo}/packages/ai/src/services/brands/read-page`)
const { brandKeysOf } = await import(`${repo}/packages/domain/src/modules/brands/utils/brand-keys-of`)

const [url, out] = process.argv.slice(2)
const { domain, page } = brandKeysOf(url)
const read = await readPage(url, { domain, page, withBrand: true })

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
