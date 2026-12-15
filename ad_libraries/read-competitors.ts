// Lee una marca con las piezas de AdsGPT (sitio con Firecrawl, GPT lee la marca, búsqueda web y GPT
// eligen hasta 8 competidores con dominio verificado), en etapas, y emite cada etapa como una línea
// NDJSON con prefijo @@ para que el playground muestre los competidores apenas llegan. El resultado
// final también se escribe en JSON. Lo corre ad_libraries/competitors.py desde apps/server de un
// checkout de AdsGPT, para que Bun cargue su .env; ADSGPT_REPO dice dónde está ese checkout.
// Uso: bun run --preload <preload> read-competitors.ts <url> <salida.json>

const repo = process.env.ADSGPT_REPO
if (!repo) throw new Error('Falta ADSGPT_REPO')

const [url, outPath] = process.argv.slice(2)
const started = performance.now()
const elapsed = () => Math.round(performance.now() - started)
const emit = (event: Record<string, unknown>) => {
  process.stdout.write(`@@${JSON.stringify(event)}\n`)
}

const { generateText, streamObject, Output, gateway } = await import(Bun.resolveSync('ai', `${repo}/apps/server`))
const { z } = await import(Bun.resolveSync('zod', `${repo}/apps/server`))
const { settlePlace } = await import(`${repo}/packages/ai/src/services/brands/settle-place`)
const { brandKeysOf } = await import(`${repo}/packages/domain/src/modules/brands/utils/brand-keys-of`)
const { model } = await import(`${repo}/packages/ai/src/agents/assistant/models`)
// Para leer la ficha de la marca alcanza un modelo chico y rápido; los competidores los elige el de AdsGPT.
const fastModel = gateway('openai/gpt-4.1-mini')
const { firecrawl } = await import(`${repo}/packages/libs/src/firecrawl/firecrawl`)

const { domain, page } = brandKeysOf(url)

/** OpenAI's strict schemas take no optional key: a missing value is `null`. */
const nullable = <T extends z.ZodType>(schema: T) =>
  schema.nullable().transform((value: unknown) => value ?? undefined)

/** Where the business sells: its market, with its country unless global and its area when local. */
const placeSchema = z.union([
  z.object({ market: z.literal('global') }),
  z.object({ country: z.string().regex(/^[A-Z]{2}$/), market: z.literal('national') }),
  z.object({ area: z.string(), country: z.string().regex(/^[A-Z]{2}$/), market: z.literal('local') })
])

/** Lo que el playground necesita para buscar los competidores de la marca. */
const contentSchema = z.object({
  category: z.string(),
  offer: z.enum(['app', 'brand', 'content', 'product', 'service', 'store']),
  ownBrandOnly: z.boolean(),
  place: placeSchema,
  name: nullable(z.string()),
  summary: z.string()
})

const CONTENT_PROMPT = [
  'Read this web page to describe its brand, in the language of the page, using only what the page states.',
  '',
  '- name: the brand, app or account the page is about, without what the site adds (" - Apps on Google Play"). Never a product\'s name. null when the page does not say.',
  '- category: the business\'s one main line, the one that pays its bills, in a few words as specific as a customer would search for it, such as "Pizzeria", "Men\'s clothing store", "Web hosting", "Thermoses" or "AI ad campaign software". Never several lines joined: when it sells several, the main one alone.',
  '- offer: app = software or mobile app; product = one physical product or a small line sold by its own brand; store = a shop or marketplace selling many products; service = a service, professional or venue; content = media; brand = a brand with none of the above.',
  '- ownBrandOnly: true when it sells only products of its own brand, as a brand\'s official store does; false when it also resells other brands.',
  '- summary: what the brand offers and to whom, in one or two sentences.',
  '- place: where the business sells. market: local (one place), national (one country, online or in stores) or global (sells alike in many countries). country: ISO 3166-1 alpha-2 code, from its address, phone, currency, prices, domain or shipping. area: the city or region when local, such as "Palermo, Buenos Aires".'
].join('\n')

// Y las piezas de readCompetitors de AdsGPT (mismos textos y criterios que su PR wortise/adsgpt#1470).
const RESULTS_LIMIT = 10
const SITE_RESULTS_LIMIT = 5
const NAME_SEARCHES_LIMIT = 3
const COMPETITORS_LIMIT = 8

const urlSchema = z.string().nullable()

const competitorsSchema = z.object({
  competitors: z.array(z.object({ url: urlSchema, name: z.string(), reason: z.string() }))
})

const sitesSchema = z.object({
  sites: z.array(z.object({ competitor: z.number(), url: urlSchema }))
})

const COMPETITORS_PROMPT = [
  'The brand below is a business. Name its competitors: other businesses that sell the same kind of thing to the same customers in the same market, from the web search results below or from what you know of that market.',
  '',
  '- Only businesses, never a directory, a marketplace, a delivery or booking app, a review site, a social network, a media outlet, nor the brand itself.',
  "- By the brand's market: for a local one, only businesses in its area; for a national one, businesses that sell in its country, those from that country first; for a global one, businesses that sell across countries too.",
  '- When the brand sells only its own products, as a brand or its official store does, other brands of the same kind of product, never stores or resellers that sell them.',
  "- name: the business's own name.",
  '- reason: why it competes with the brand, in one line, in the language of the brand\'s summary.',
  "- url: the URL of the business's own website among the results, exactly as given, or null when it is not among them. Never a URL that is not in the results.",
  `- Up to ${COMPETITORS_LIMIT}, the closest first, and among equally close ones those with a website: one without a site is no use. None when you know none.`
].join('\n')

const SITES_PROMPT =
  'For each business below, the web search for its name gave the results listed under it. Answer the URL of the business\'s own website among them, exactly as given, or null when none is its own site: a directory, a social network, a marketplace, a review, an article, a page on another company\'s site, such as its group\'s, or another business with a similar name is not.'

interface Result {
  description?: string
  title?: string
  url: string
}

const resultsText = (results: Result[]) =>
  results
    .map(({ description, title, url }) => `- ${url}\n  ${title ?? ''}\n  ${(description ?? '').slice(0, 90)}`)
    .join('\n')

const OWN_PRODUCTS = new Set(['brand', 'product'])

const metaText = (value: unknown): string => {
  const first = Array.isArray(value) ? value[0] : value
  return typeof first === 'string' ? first : ''
}

const clean = (text: string) => text.replace(/\s+/g, ' ').trim()

/** Los competidores que ya tienen sitio entre los resultados de la primera búsqueda. */
function pickedFrom(
  named: { name: string; reason: string; url: string | null }[],
  urls: (string | null)[]
) {
  const picked = new Map<string, { domain: string; name: string; reason: string; url: string }>()
  named.forEach((competitor, i) => {
    const url = urls[i]
    const site = url ? brandKeysOf(url).domain : null
    if (url && site && site !== domain && !picked.has(site)) {
      picked.set(site, { domain: site, name: competitor.name, reason: competitor.reason, url })
    }
  })
  return [...picked.values()]
}

async function live(competitors: { domain: string; name: string; reason: string; url: string }[]) {
  const { lookup } = await import('node:dns/promises')
  const checks = await Promise.all(
    competitors.map(({ url }) =>
      lookup(new URL(url).hostname).then(
        () => true,
        () => false
      )
    )
  )
  return competitors
    .filter((_, i) => checks[i])
    .map(({ domain: site, name, reason }) => ({ domain: site, name, reason }))
}

async function main() {
  const scraped = await firecrawl().scrape(url, {
    formats: ['markdown'],
    onlyMainContent: true,
    maxAge: 7 * 24 * 3_600_000
  })
  const metadata = (scraped.metadata ?? {}) as Record<string, unknown>
  const statusCode = Number(metadata.statusCode ?? 200)
  if (statusCode >= 300 && statusCode !== 304) {
    throw new Error(`El sitio respondió ${statusCode}.`)
  }
  const markdown = scraped.markdown ?? ''
  const title = metaText(metadata.ogTitle) || metaText(metadata.title)
  const description = metaText(metadata.ogDescription) || metaText(metadata.description)
  emit({ stage: 'sitio', seconds: elapsed(), chars: markdown.length })

  const validPlace = (p: unknown): boolean => {
    if (!p || typeof p !== 'object') return false
    const place = p as { market?: string; country?: unknown; area?: unknown }
    if (place.market === 'global') return true
    if (typeof place.country !== 'string' || !/^[A-Z]{2}$/.test(place.country)) return false
    if (place.market === 'national') return true
    return place.market === 'local' && typeof place.area === 'string' && place.area.trim().length > 0
  }
  const queryOf = (category: string, offer: string, ownBrandOnly: boolean, place: any) => {
    const country = 'country' in place ? (place.country as string | undefined) : undefined
    const area = 'area' in place ? (place.area as string | undefined) : undefined
    const placeName =
      place.market === 'local'
        ? area
        : country
          ? (new Intl.DisplayNames(['en'], { type: 'region' }).of(country) ?? undefined)
          : undefined
    const ownProducts = OWN_PRODUCTS.has(offer) || (offer === 'store' && ownBrandOnly)
    return { line: ownProducts ? `${category} brands` : category, placeName, country }
  }

  let credits = 0
  const search = async (query: string, limit: number, country?: string): Promise<Result[]> => {
    const response = await firecrawl().search(query, {
      ...(country ? { country } : {}),
      limit
    })
    const web = ((response as { web?: unknown[] }).web ?? []).filter(
      (result): result is Result => typeof result === 'object' && result !== null && 'url' in result
    )
    credits += Math.ceil(web.length / 10) * 2
    return web
  }

  const { output: content } = await generateText({
    model: fastModel,
    output: Output.object({ schema: contentSchema }),
    prompt: [
      CONTENT_PROMPT,
      `## Page\n${url}\nTitle: ${title}\nDescription: ${description}`,
      `## Content\n${markdown.slice(0, 5000)}`
    ].join('\n\n')
  })

  // El HTML no se pide (encarece el scrape); settlePlace usa el dominio y el país que leyó GPT.
  const place = settlePlace(content.place, { domain, html: '' })
  const country = 'country' in place ? place.country : undefined
  const area = 'area' in place ? place.area : undefined
  const market = place.market
  const name = metaText(metadata.ogSiteName) || content.name || title || domain
  const brand = {
    name: clean(name),
    domain,
    category: clean(content.category),
    summary: clean(content.summary),
    market,
    country: country ?? null,
    area: area ?? null,
    offer: content.offer,
    ownBrandOnly: content.ownBrandOnly
  }
  emit({ stage: 'marca', brand, seconds: elapsed() })

  const searchQuery = queryOf(content.category, content.offer, content.ownBrandOnly, content.place)
  const results = await search([searchQuery.line, searchQuery.placeName].filter(Boolean).join(' '), RESULTS_LIMIT, searchQuery.country)
  emit({ stage: 'busqueda', seconds: elapsed(), results: results.length })

  const ownProducts = OWN_PRODUCTS.has(content.offer) || (content.offer === 'store' && content.ownBrandOnly)
  const placeName =
    market === 'local'
      ? area
      : country
        ? (new Intl.DisplayNames(['en'], { type: 'region' }).of(country) ?? undefined)
        : undefined

  const prompt = [
    COMPETITORS_PROMPT,
    `## Brand\nName: ${name}\nSite: ${domain}\nLine: ${content.category}\nOffer: ${content.offer}${ownProducts ? ', only its own brand' : ''}\nMarket: ${[market, area, country].filter(Boolean).join(', ')}\nSummary: ${content.summary}`,
    `## Results\n${resultsText(results)}`
  ].join('\n\n')

  const stream = streamObject({ model, schema: competitorsSchema, prompt })
  let shown = ''
  for await (const partial of stream.partialObjectStream) {
    const items = (partial?.competitors ?? []) as { name?: string; reason?: string; url?: string | null }[]
    const ready = items
      .filter(
        (c) =>
          typeof c?.name === 'string' &&
          c.name.trim() &&
          typeof c?.url === 'string' &&
          results.some((r) => r.url === c.url) &&
          typeof c?.reason === 'string'
      )
      .map((c) => ({ name: c.name as string, reason: '', url: c.url as string }))
    const signature = ready.map((c) => `${c.name}|${c.url}`).join('\n')
    if (ready.length && signature !== shown) {
      shown = signature
      const partialCompetitors = pickedFrom(ready, ready.map((c) => c.url))
      emit({
        stage: 'parcial',
        brand,
        competitors: partialCompetitors.map(({ domain: site, name: rival, reason }) => ({
          domain: site,
          name: rival,
          reason
        })),
        seconds: elapsed()
      })
    }
  }
  const first = await stream.object
  const named = (first.competitors ?? []).slice(0, COMPETITORS_LIMIT)
  const urls: (string | null)[] = named.map(({ url }) =>
    url && results.some((r) => r.url === url) ? url : null
  )
  const missing = named
    .flatMap((competitor, i) => (urls[i] ? [] : [i]))
    .slice(0, NAME_SEARCHES_LIMIT)

  emit({ stage: 'elegidos', seconds: elapsed(), named: named.length, missing: missing.length })

  if (missing.length) {
    try {
      const found = await Promise.all(
        missing.map((i) =>
          search([named[i]?.name, placeName].filter(Boolean).join(' '), SITE_RESULTS_LIMIT).catch(
            () => [] as Result[]
          )
        )
      )
      const sites = await generateText({
        model,
        output: Output.object({ schema: sitesSchema }),
        prompt: [
          SITES_PROMPT,
          ...missing.map((i, n) => `## ${i + 1}. ${named[i]?.name}\n${resultsText(found[n] ?? [])}`)
        ].join('\n\n')
      })
      for (const { competitor, url } of sites.output.sites ?? []) {
        const n = missing.indexOf(competitor - 1)
        if (n >= 0 && url && found[n]?.some((r) => r.url === url)) urls[competitor - 1] = url
      }
    } catch {
      // Sin la segunda pasada quedan los competidores que ya tenían sitio en los resultados.
    }
  }

  const competitors = await live(pickedFrom(named, urls))
  const result = { ...brand, competitors, seconds: elapsed(), credits }
  emit({ stage: 'final', ...result })
  await Bun.write(outPath, JSON.stringify(result))
}

try {
  await main()
  process.exit(0)
} catch (error) {
  const message = error instanceof Error ? error.message : String(error)
  emit({ stage: 'error', message: message.slice(0, 300), seconds: elapsed() })
  console.error(message)
  process.exit(1)
}
