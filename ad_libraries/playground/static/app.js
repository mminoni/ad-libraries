// Playground de bibliotecas de anuncios: Meta y Google, sin build.

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

/** Crea un elemento; los textos van siempre como texto, nunca como HTML. */
function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k in el && typeof v !== "string") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const icon = (name, fill = false) => h("i", { class: `${fill ? "ph-fill" : "ph"} ph-${name}`, "aria-hidden": "true" });

const COUNTRIES = [
  ["AR", "Argentina"], ["UY", "Uruguay"], ["CL", "Chile"], ["PY", "Paraguay"], ["BR", "Brasil"],
  ["MX", "México"], ["CO", "Colombia"], ["PE", "Perú"], ["US", "Estados Unidos"], ["ES", "España"],
  ["FR", "Francia"], ["DE", "Alemania"], ["IT", "Italia"], ["ALL", "Todos los países"],
];
const regionName = new Intl.DisplayNames(["es"], { type: "region" });
const nf = new Intl.NumberFormat("es-AR");
const compact = new Intl.NumberFormat("es-AR", { notation: "compact", maximumFractionDigits: 1 });
const df = new Intl.DateTimeFormat("es-AR", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const tf = new Intl.DateTimeFormat("es-AR", { hour: "2-digit", minute: "2-digit" });

const FORMAT = {
  image: "Imagen", video: "Video", text: "Texto", carousel: "Carrusel", dco: "Dinámico",
  dpa: "Catálogo", multi_images: "Varias imágenes", multi_videos: "Varios videos", page_like: "Me gusta de página",
};
const PLACEMENT = {
  FACEBOOK: "Facebook", INSTAGRAM: "Instagram", MESSENGER: "Messenger", AUDIENCE_NETWORK: "Audience Network",
  THREADS: "Threads", WHATSAPP: "WhatsApp",
};
const SOURCE_NAME = { meta: "Meta", google: "Google" };

const state = {
  q: "", country: "AR", kind: "nombre", active: true, sourceFilter: "all", format: "", days: "",
  meta: freshSource(), google: freshSource(),
};
function freshSource() {
  return { list: null, loading: false, error: null, stamp: null, selected: null, ads: [], adsLoading: false, adsError: null, adsStamp: null, by: "nombre", token: 0, adsToken: 0 };
}

/* ---------- API ---------- */

/** Si el servidor no contesta (se está reiniciando), reintenta solo: `tries` veces, 1, 2, 3… s de espera. */
async function api(path, params, tries = 6) {
  let res;
  for (let i = 1; ; i++) {
    try {
      res = await fetch(`${path}?${new URLSearchParams(params)}`);
      break;
    } catch (err) {
      if (i >= tries) throw Object.assign(new Error("No hay conexión con el servidor del playground."), { kind: "error" });
      await new Promise((r) => setTimeout(r, i * 1000));
    }
  }
  const body = await res.json().catch(() => ({ error: `El servidor respondió HTTP ${res.status}.`, kind: "error" }));
  if (!res.ok) {
    const err = new Error(body.error || `HTTP ${res.status}`);
    err.kind = body.kind || "error";
    err.suggestions = body.suggestions || [];
    throw err;
  }
  return body;
}

const isDomain = (q) => /\./.test(q) && !/\s/.test(q.trim());
const hostOf = (url) => {
  try { return new URL(url.includes("://") ? url : `https://${url}`).hostname.replace(/^www\./, ""); } catch { return url; }
};
// Un anuncio local de Google trae el nombre del negocio en lugar de la URL visible.
const isUrl = (link) => !!link && !/\s/.test(link);
const day = (iso) => (iso ? df.format(new Date(`${iso}T00:00:00Z`)) : "");

function stampText(r) {
  if (!r) return "";
  const when = tf.format(new Date(r.cached_at * 1000));
  return r.from_cache ? `De la caché, guardado a las ${when}` : `Recién traído a las ${when}, en ${nf.format(r.seconds)} s`;
}

/* ---------- Búsqueda ---------- */

function search(q, country, preselect = {}) {
  state.q = q.trim();
  state.country = country;
  state.kind = isDomain(state.q) ? "dominio" : "nombre";
  $("#intro").hidden = true;
  $("#workspace").hidden = false;
  for (const src of ["meta", "google"]) {
    const keep = state[src];
    state[src] = freshSource();
    state[src].token = keep.token + 1;
    state[src].adsToken = keep.adsToken + 1;
  }
  state.meta.by = state.kind;
  $("#meta-domain-form").hidden = state.kind === "dominio";
  loadList("meta");
  loadList("google");
  if (preselect.meta) select("meta", { id: preselect.meta, name: preselect.metaName || preselect.meta });
  if (preselect.google) select("google", { id: preselect.google, name: preselect.googleName || preselect.google });
  writeHash();
  render();
}

async function loadList(src, refresh = false, metaQuery) {
  const s = state[src];
  const token = ++s.token;
  s.loading = true;
  s.error = null;
  renderPick(src);
  try {
    const params = { q: metaQuery || state.q, country: state.country, refresh: refresh ? "1" : "0" };
    if (src === "meta") params.by = s.by;
    const r = await api(src === "meta" ? "/api/meta/pages" : "/api/google/advertisers", params);
    if (token !== s.token) return;
    s.list = r.data;
    s.stamp = r;
  } catch (err) {
    if (token !== s.token) return;
    s.error = err;
  }
  s.loading = false;
  renderPick(src);
  render();
}

async function select(src, adv, refresh = false) {
  const s = state[src];
  s.selected = adv;
  const token = ++s.adsToken;
  s.adsLoading = true;
  s.adsError = null;
  s.ads = [];
  writeHash();
  renderPick(src);
  render();
  try {
    const params = { id: adv.id, country: state.country, active: state.active ? "1" : "0", refresh: refresh ? "1" : "0" };
    if (src === "google") Object.assign(params, { name: adv.name || adv.id, limit: $("#google-limit").value });
    else params.limit = "30";
    const r = await api(src === "meta" ? "/api/meta/ads" : "/api/google/ads", params);
    if (token !== s.adsToken) return;
    s.ads = r.data;
    s.adsStamp = r;
  } catch (err) {
    if (token !== s.adsToken) return;
    s.adsError = err;
  }
  s.adsLoading = false;
  render();
}

/* ---------- Columna de anunciantes ---------- */

function notice(err, retry) {
  const blocked = err.kind === "bloqueo";
  return h("div", { class: `notice ${blocked ? "block" : "error"}`, role: "alert" },
    h("strong", {}, blocked ? "Pedidos frenados por un rato" : "No se pudo completar"),
    err.message,
    retry ? h("button", { type: "button", class: "secondary small", onclick: retry }, icon("arrow-clockwise"), "Reintentar") : null,
  );
}

/** Lo escrito no lleva a un sitio confirmado: sin «Reintentar», con los dominios para elegir a un clic. */
function inputNotice(err) {
  const use = (domain) => { $("#brand").value = domain; runBrand(domain, brandState.country); };
  return h("div", { class: "notice error", role: "alert" },
    h("strong", {}, "Revisá la marca"),
    err.message,
    err.suggestions.length ? h("p", { class: "brand-alts" },
      ...err.suggestions.map((d) => h("button", { type: "button", class: "secondary small", onclick: () => use(d) }, `Ver ${d}`))) : null,
  );
}

function initials(name) {
  return (name || "?").replace(/[^\p{L}\p{N} ]/gu, "").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase() || "?";
}

function avatar(adv) {
  if (adv.picture) {
    const img = h("img", { class: "cand-pic", src: adv.picture, alt: "", loading: "lazy", referrerpolicy: "no-referrer" });
    img.addEventListener("error", () => img.replaceWith(h("span", { class: "cand-pic" }, initials(adv.name))));
    return img;
  }
  return h("span", { class: "cand-pic", "aria-hidden": "true" }, initials(adv.name));
}

function metaCandidate(adv) {
  const facts = [];
  if (adv.likes) facts.push(`${compact.format(adv.likes)} seguidores`);
  if (state.meta.by === "dominio" && adv.ad_count) facts.push(`${adv.ad_count} anuncios lo enlazan`);
  else if (adv.note && !adv.note.startsWith("typeahead")) facts.push(adv.note);
  const url = adv.url ? adv.url.replace(/^https:\/\/www\./, "") : "";
  return [
    h("span", { class: "cand-name" }, h("span", {}, adv.name || adv.id),
      adv.verified ? h("i", { class: "ph-fill ph-seal-check", title: "Verificada", "aria-label": "Verificada" }) : null),
    h("span", { class: "cand-meta" }, facts.join(" · ") || `id ${adv.id}`),
    url ? h("span", { class: "cand-meta" }, url) : null,
  ];
}

function googleCandidate(adv) {
  const facts = [];
  if (adv.note) facts.push(regionLabel(adv.note));
  if (adv.ad_count) facts.push(`${compact.format(adv.ad_count)} anuncios`);
  return [
    h("span", { class: "cand-name" }, h("span", {}, adv.name || adv.id)),
    h("span", { class: "cand-meta" }, facts.join(" · ") || "Sin cantidad informada"),
    h("span", { class: "cand-meta num" }, adv.id),
  ];
}

function regionLabel(code) {
  try { return regionName.of(code) || code; } catch { return code; }
}

function renderPick(src) {
  const s = state[src];
  const body = $(`[data-body="${src}"]`);
  $(`[data-stamp="${src === "meta" ? "meta-pages" : "google-advertisers"}"]`).textContent =
    s.loading ? (src === "google" ? "Buscando en la cola de Google…" : "Buscando…") : stampText(s.stamp);
  const kids = [];
  if (s.loading) kids.push(h("div", { class: "skel" }), h("div", { class: "skel" }), h("div", { class: "skel" }));
  else if (s.error) kids.push(notice(s.error, () => loadList(src, true)));
  else if (s.list && !s.list.length) {
    kids.push(h("p", { class: "pick-note" }, src === "meta"
      ? (s.by === "dominio" ? "Ninguna página tiene anuncios que lleven a ese dominio." : "Meta no encontró páginas con ese nombre.")
      : "Google no tiene un anunciante para esa búsqueda."));
  } else if (s.list) {
    const shown = s.showAll ? s.list : s.list.slice(0, 6);
    for (const adv of shown) {
      const pressed = s.selected && s.selected.id === adv.id;
      kids.push(h("button", { type: "button", class: "cand", "aria-pressed": pressed ? "true" : "false", onclick: () => select(src, adv) },
        avatar(adv), h("span", {}, ...(src === "meta" ? metaCandidate(adv) : googleCandidate(adv)))));
    }
    if (shown.length < s.list.length) {
      kids.push(h("button", { type: "button", class: "more", onclick: () => { s.showAll = true; renderPick(src); } },
        `Ver ${s.list.length - shown.length} más`));
    }
    if (s.selected && !s.list.some((a) => a.id === s.selected.id)) {
      kids.unshift(h("p", { class: "pick-note" }, `Elegido: ${s.selected.name} (${s.selected.id})`));
    }
  }
  body.replaceChildren(...kids);
}

/* ---------- Anuncios ---------- */

const formatKey = (ad) => (ad.format || "").toLowerCase().replace(/^unknown.*/, "");
const formatLabel = (ad) => FORMAT[formatKey(ad)] || (formatKey(ad) ? formatKey(ad).replace(/_/g, " ") : "Otro");

function visibleAds() {
  const since = state.days ? new Date(Date.now() - Number(state.days) * 86400000).toISOString().slice(0, 10) : "";
  const out = { meta: [], google: [] };
  for (const src of ["meta", "google"]) {
    for (const ad of state[src].ads) {
      if (state.format && formatLabel(ad) !== state.format) continue;
      if (since && (!ad.first_shown || ad.first_shown < since)) continue;
      out[src].push(ad);
    }
  }
  return out;
}

function render() {
  const shown = visibleAds();
  for (const src of ["meta", "google"]) $(`[data-count="${src}"]`).textContent = nf.format(shown[src].length);
  $('[data-count="all"]').textContent = nf.format(shown.meta.length + shown.google.length);

  // Opciones de formato según lo traído.
  const select = $("#format-filter");
  const labels = [...new Set([...state.meta.ads, ...state.google.ads].map(formatLabel))].sort();
  const current = state.format;
  select.replaceChildren(h("option", { value: "" }, "Todos los formatos"), ...labels.map((l) => h("option", { value: l }, l)));
  select.value = labels.includes(current) ? current : "";

  const status = [];
  for (const src of ["meta", "google"]) {
    const s = state[src];
    if (s.error && !s.selected) {
      status.push(h("span", { class: s.error.kind === "bloqueo" ? "warnc" : "err" }, h("b", { class: "inherit" }, `${SOURCE_NAME[src]}: `), s.error.message));
      continue;
    }
    if (!s.selected) continue;
    if (s.adsLoading) {
      status.push(h("span", { class: "loading" }, `${SOURCE_NAME[src]}: trayendo anuncios de ${s.selected.name || s.selected.id}`,
        src === "google" ? " (va por la cola)" : ""));
    } else if (!s.adsError) {
      status.push(h("span", {}, h("b", {}, `${SOURCE_NAME[src]}: ${s.selected.name || s.selected.id}. `),
        `${nf.format(s.ads.length)} ${state.active ? "activos" : "anuncios"}. ${stampText(s.adsStamp)}. `,
        h("button", { type: "button", class: "more", onclick: () => select(src, s.selected, true) }, "Refrescar")));
    }
  }
  $("#source-status").replaceChildren(...status);

  const grid = $("#grid");
  const cards = [];
  for (const src of ["meta", "google"]) {
    if (state.sourceFilter !== "all" && state.sourceFilter !== src) continue;
    const s = state[src];
    if (s.adsError) cards.push(h("div", { class: "ad" }, h("div", { class: "ad-body" }, notice(s.adsError, () => select(src, s.selected, true)))));
    shown[src].forEach((ad, i) => cards.push(adCard(ad, i)));
  }
  grid.replaceChildren(...cards);

  const anySelected = state.meta.selected || state.google.selected;
  const loading = state.meta.adsLoading || state.google.adsLoading;
  const empty = $("#empty");
  empty.hidden = cards.length > 0 || loading;
  if (!anySelected) empty.querySelector("p").textContent = "Elegí una página de Meta o un anunciante de Google para ver sus anuncios.";
  else if (state.meta.ads.length + state.google.ads.length) empty.querySelector("p").textContent = "Ningún anuncio pasa los filtros elegidos.";
  else empty.querySelector("p").textContent = state.active
    ? "No hay anuncios activos en este país. Destildá «Solo activos» para ver los anteriores (en Meta, fuera de la UE, solo hay activos)."
    : "No hay anuncios para este anunciante en este país.";
}

const isVideo = (u) => /\.mp4(\?|$)|googlevideo\.com|videoplayback|\/v\/t42\.|video[-.][^/]*fbcdn/.test(u);
const youtubeId = (u) => (u.match(/youtube\.com\/watch\?v=([\w-]{6,})/) || [])[1];

// Por el servidor: los bloqueadores de anuncios cortan tpc.googlesyndication.com.
const viaServer = (u) => (u.startsWith("https://tpc.googlesyndication.com/") ? `/api/google/media?${new URLSearchParams({ u })}` : u);
const missing = () => h("p", { class: "media-missing" }, "La fuente no dio una vista previa. Abrilo en la biblioteca.");
/** Si la imagen no carga, el aviso en vez de un hueco. */
const adImg = (src, alt) => {
  const img = h("img", { src: viaServer(src), alt, loading: "lazy", referrerpolicy: "no-referrer" });
  img.addEventListener("error", () => img.replaceWith(missing()), { once: true });
  return img;
};

function media(ad) {
  const urls = ad.media_urls.filter((u) => /^https?:\/\//.test(u));
  const yt = urls.map(youtubeId).find(Boolean);
  const videos = urls.filter((u) => !youtubeId(u) && isVideo(u));
  const images = urls.filter((u) => !youtubeId(u) && !isVideo(u) && !u.includes("content.js"));
  if (yt) {
    const btn = h("button", { type: "button", class: "yt", "aria-label": "Reproducir el video de YouTube" },
      h("img", { src: `https://i.ytimg.com/vi/${yt}/hqdefault.jpg`, alt: "", loading: "lazy" }), icon("play", true));
    btn.addEventListener("click", () => btn.replaceWith(h("iframe", {
      src: `https://www.youtube-nocookie.com/embed/${yt}?autoplay=1`, title: "Video del anuncio",
      allow: "autoplay; encrypted-media; picture-in-picture", allowfullscreen: true,
    })), { once: true });
    return h("div", { class: "media" }, btn);
  }
  if (videos.length) {
    return h("div", { class: "media" }, h("video", { src: videos[0], poster: images[0] && viaServer(images[0]), controls: true, preload: "none", playsinline: true }));
  }
  if (images.length > 1) {
    return h("div", { class: "media" },
      h("div", { class: "strip", tabindex: "0", "aria-label": `${images.length} imágenes, deslizá para ver` },
        images.map((src) => adImg(src, ""))),
      h("span", { class: "strip-count" }, `${images.length} imágenes`));
  }
  if (images.length) return h("div", { class: "media" }, adImg(images[0], ad.title || ""));
  return h("div", { class: "media" }, missing());
}

function serp(ad) {
  const host = isUrl(ad.link) ? hostOf(ad.link) : "";
  return h("div", { class: "serp" },
    h("div", { class: "serp-tag" }, "Patrocinado"),
    h("div", { class: "serp-site" },
      h("span", { class: "serp-fav" }, host ? h("img", { src: `https://www.google.com/s2/favicons?domain=${encodeURIComponent(host)}&sz=32`, alt: "" }) : null),
      h("span", {}, h("div", { class: "serp-host" }, ad.advertiser || host), h("div", { class: "serp-url" }, host ? `https://${host}` : ad.link))),
    ad.title ? h("div", { class: "serp-title" }, ad.title) : null,
    ad.text ? h("div", { class: "serp-desc" }, ad.text) : null);
}

/** Video o texto de Google sin vista previa: el link a la biblioteca, para abrirlo o copiarlo. */
function external(ad) {
  const what = formatKey(ad) === "video" ? "el video" : "el anuncio";
  const copy = h("button", { type: "button", class: "secondary small" }, icon("copy"), "Copiar link");
  copy.addEventListener("click", async () => {
    await navigator.clipboard.writeText(ad.library_url);
    copy.lastChild.textContent = "Copiado";
  });
  return h("div", { class: "media external" },
    h("a", { class: "secondary small", href: ad.library_url, target: "_blank", rel: "noopener noreferrer" }, icon("arrow-square-out"), `Ver ${what} en Google`),
    copy);
}

function adCard(ad, i) {
  const bare = ad.platform === "google" && ["video", "text"].includes(formatKey(ad)) && !ad.media_urls.length && !ad.title;
  // Un aviso de texto sin su copia pero con la imagen de su texto (listado por Firecrawl): la imagen.
  const isSearch = !bare && ad.platform === "google" && formatKey(ad) === "text" && (ad.title || !ad.media_urls.length);
  const card = h("article", { class: "ad", style: `animation-delay:${Math.min(i, 12) * 30}ms` });
  card.append(h("div", { class: "ad-head" },
    h("span", { class: "ad-src" }, SOURCE_NAME[ad.platform]),
    h("span", { class: "ad-fmt" }, formatLabel(ad)),
    ad.active === null ? null : h("span", { class: `pill ${ad.active ? "on" : "off"}` }, ad.active ? "Activo" : "Inactivo")));
  card.append(bare ? external(ad) : isSearch ? serp(ad) : media(ad));

  const body = h("div", { class: "ad-body" });
  if (!isSearch) {
    if (ad.title) body.append(h("p", { class: "ad-title" }, ad.title));
    if (ad.text) {
      const long = ad.text.length > 220 || ad.text.split("\n").length > 5;
      const text = h("p", { class: `ad-text${long ? " clamp" : ""}` }, ad.text);
      body.append(text);
      if (long) {
        const more = h("button", { type: "button", class: "more" }, "Ver todo el texto");
        more.addEventListener("click", () => { text.classList.remove("clamp"); more.remove(); });
        body.append(more);
      }
    }
  }
  if (ad.cta || isUrl(ad.link)) {
    body.append(h("div", { class: "cta-row" },
      ad.cta ? h("span", { class: "cta" }, ad.cta) : null,
      isUrl(ad.link) ? h("a", { class: "landing", href: ad.link.includes("://") ? ad.link : `https://${ad.link}`, target: "_blank", rel: "noopener noreferrer", title: ad.link },
        icon("arrow-up-right"), h("span", {}, hostOf(ad.link))) : null));
  }
  if (body.childNodes.length) card.append(body);

  const facts = h("dl", { class: "ad-facts" });
  const add = (k, v, title) => { if (v) facts.append(h("dt", {}, k), h("dd", { title }, v)); };
  const end = ad.last_shown ? day(ad.last_shown) : ad.active ? "hoy" : "";
  add("Fechas", ad.first_shown ? `${day(ad.first_shown)}${end ? ` a ${end}` : ""}` : end ? `hasta ${end}` : "");
  add("Dónde", ad.placements.map((p) => PLACEMENT[p] || p).join(", "));
  if (ad.regions && ad.regions.length) {
    const names = ad.regions.map(regionLabel);
    add("Países", names.length > 6 ? `${names.slice(0, 6).join(", ")} y ${names.length - 6} más` : names.join(", "), names.join(", "));
  }
  if (ad.reach) add("Alcance UE", nf.format(ad.reach));
  card.append(facts);

  card.append(h("div", { class: "ad-foot" },
    h("a", { href: ad.library_url, target: "_blank", rel: "noopener noreferrer" }, "Ver en la biblioteca", icon("arrow-square-out")),
    h("span", { class: "ad-id", title: ad.ad_id }, ad.ad_id)));
  return card;
}

/* ---------- Cola de Google ---------- */

async function pollQueue() {
  try {
    const q = await api("/api/queue", {}, 1);
    const el = $("#queue");
    $(".queue-label").textContent = q.via === "firecrawl" ? "Google por Firecrawl" : q.via === "proxy" ? "Google por proxy" : "Cola de Google";
    if (q.gap_seconds !== gap) setGap(q.gap_seconds);
    let text = `libre, ${nf.format(q.done)} pedidos hechos`;
    let mode = "idle";
    if (q.running) {
      const secs = Math.round(Date.now() / 1000 - q.running.started_at);
      text = `${q.running.label} (${secs} s)`;
      if (q.waiting.length) text += `, ${q.waiting.length} en espera`;
      mode = "busy";
    } else if (q.waiting.length) {
      text = `${q.waiting.length} en espera`;
      mode = "busy";
    }
    if (q.blocked_at) {
      text = `bloqueada desde las ${tf.format(new Date(q.blocked_at * 1000))}`;
      mode = "blocked";
    }
    el.dataset.state = mode;
    $("#queue-text").textContent = text;
  } catch {
    $("#queue-text").textContent = "sin conexión con el servidor";
  }
}

let gap = null;

/** El tiempo estimado de traer anuncios de Google: una llamada por la lista y una por anuncio. */
function setGap(seconds) {
  gap = seconds;
  for (const opt of $("#google-limit").options) {
    const n = Number(opt.value);
    const secs = (n + 1) * gap;
    opt.textContent = secs ? `${n} (≈ ${secs >= 90 ? `${Math.round(secs / 60)} min` : `${secs} s`})` : String(n);
  }
}

/* ---------- Mi marca ---------- */

const brandState = { run: 0, domain: "", country: "AR", info: null, rivals: [], filter: "all", typed: "" };

/** Dominio o nombre: sin https://, www., ruta ni espacios de más. */
function cleanBrand(text) {
  const q = text.trim().replace(/\s+/g, " ");
  if (!q.includes(".") || q.includes(" ")) return q;
  return q.toLowerCase().replace(/^[a-z]+:\/\//, "").replace(/^www\./, "").replace(/[/?#].*$/, "");
}

/** `refresh`: "ads" vuelve a pedir los anuncios; "all", también los competidores (cuesta créditos de Firecrawl). */
async function runBrand(domain, country, refresh = "") {
  const run = ++brandState.run;
  const typed = cleanBrand(domain);
  Object.assign(brandState, { domain: typed, typed, country, info: null, rivals: [], sites: [], changing: false, final: false });
  brandState.timing = { t0: performance.now(), meta: 0, google: 0, rivals: 0, end: 0, cached: true };
  tickTiming();
  history.replaceState(null, "", `#${new URLSearchParams({ marca: typed, c: country })}`);
  $("#rivals").replaceChildren();
  $("#no-ads").hidden = true;
  $("#brand-toolbar").hidden = true;
  const what = typed.includes(".") ? typed : `el sitio de «${typed}»`;
  brandStatus(h("span", { class: "loading" }, `Leyendo ${what} y buscando sus competidores en la web. La primera vez tarda cerca de un minuto.`));
  let info;
  // De a 3 competidores a la vez por fuente (el navegador abre 6 conexiones por servidor); cada uno
  // se muestra apenas llega. Los que ya se pidieron no se piden de nuevo.
  const chain = async (src) => {
    const todo = brandState.rivals.filter((r) => !r.asked[src]);
    todo.forEach((r) => { r.asked[src] = true; });
    const worker = async () => {
      for (let rival; (rival = todo.shift()) && run === brandState.run;) await loadRival(rival, src, refresh ? "1" : "0");
    };
    await Promise.all([worker(), worker(), worker()]);
  };
  // Mientras se buscan por nombre los competidores sin sitio, los que GPT ya nombró con el suyo
  // (/api/marca/avance) se muestran y se piden sus anuncios.
  let final = false;
  const early = (async () => {
    while (!final && run === brandState.run) {
      await new Promise((resolve) => setTimeout(resolve, 1000));
      if (final || run !== brandState.run) return;
      const body = await api("/api/marca/avance", { q: typed }).catch(() => null);
      if (final || run !== brandState.run || !body || !body.competitors.length) continue;
      brandState.info = { name: body.brand, domain: typed, competitors: body.competitors };
      brandState.rivals = body.competitors.map((c) => ({ ...c, meta: null, google: null, el: null, asked: {} }));
      $("#brand-toolbar").hidden = false;
      renderRivals();
      await Promise.all([chain("meta"), chain("google")]);
      return;
    }
  })();
  try {
    const body = await api("/api/marca", { q: typed, country, refresh: refresh === "all" ? "1" : "0" });
    info = body.data;
    brandState.sites = body.sites;
    brandState.timing.rivals = performance.now() - brandState.timing.t0;
    brandState.timing.cached &&= body.from_cache;
  } catch (err) {
    final = true;
    brandState.timing.stopped = true;
    if (run === brandState.run) brandStatus(err.kind === "entrada" ? inputNotice(err) : notice(err, () => runBrand(domain, country, "all")));
    return;
  } finally {
    final = true;
  }
  if (run !== brandState.run) return;
  brandState.info = info;
  brandState.domain = info.domain || typed;
  history.replaceState(null, "", `#${new URLSearchParams({ marca: brandState.domain, c: country })}`);
  // La lista final; los del avance siguen con lo que ya trajeron.
  const shown = new Map(brandState.rivals.map((r) => [r.domain, r]));
  brandState.rivals = info.competitors.map((c) => shown.has(c.domain)
    ? Object.assign(shown.get(c.domain), c) : { ...c, meta: null, google: null, el: null, asked: {} });
  brandState.final = true;
  if (!brandState.rivals.length) {
    brandState.timing.stopped = true;
    brandStatus(h("span", {}, `No se encontraron competidores de ${info.name || brandState.domain}.`));
    return;
  }
  $("#brand-toolbar").hidden = false;
  renderRivals();
  checkEnd();
  await Promise.all([chain("meta"), chain("google"), early]);
}

/** La búsqueda termina cuando la lista final está y todos sus competidores respondieron en las dos fuentes. */
function checkEnd() {
  const t = brandState.timing;
  if (brandState.final && !t.end && brandState.rivals.every((r) => r.meta && r.google)) {
    t.end = performance.now() - t.t0;
    renderRivals();
  }
}

async function loadRival(rival, src, refresh = "0") {
  const run = brandState.run;
  try {
    // El motivo de AdsGPT nombra sus productos (Epic Games: Fortnite): si el dominio y el nombre no dan nada.
    rival[src] = await api(`/api/marca/${src}`, {
      domain: rival.domain, name: rival.name, country: brandState.country, refresh,
      reason: rival.reason || "", brand: (brandState.info && brandState.info.name) || "",
    });
  } catch (err) {
    rival[src] = { error: err };
  }
  if (run !== brandState.run) return;
  const t = brandState.timing;
  t[src] = performance.now() - t.t0;  // hasta su último resultado, con errores y reintentos
  t.cached &&= Boolean(rival[src].from_cache);
  renderRivals();
  checkEnd();
}

/** «Usamos havanna.com.ar para «Havanna» · cambiar»: los otros candidatos, a un clic; o escribir otro dominio. */
function resolvedLine() {
  const [used, ...others] = brandState.sites || [];
  if (!used) return null;
  const toggle = h("a", { href: "#", onclick: (e) => { e.preventDefault(); brandState.changing = !brandState.changing; renderRivals(); } }, "cambiar");
  const use = (domain) => { $("#brand").value = domain; runBrand(domain, brandState.country); };
  const typeOwn = h("a", { href: "#", onclick: (e) => { e.preventDefault(); const el = $("#brand"); el.value = used; el.focus(); el.select(); } }, "escribir otro dominio");
  return h("div", { class: "brand-resolved" },
    h("p", {}, "Usamos ", h("b", {}, used), ` para «${brandState.typed}» · `, toggle),
    brandState.changing ? h("p", { class: "brand-alts" },
      others.length ? "También aparecieron: " : "No aparecieron otros sitios. ",
      ...others.map((d) => h("button", { type: "button", class: "secondary small", onclick: () => use(d) }, d)),
      others.length ? " o " : "", typeOwn, ".") : null,
  );
}

const seconds = (ms) => `${(ms / 1000).toLocaleString("es-AR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} s`;

/** «Búsqueda completa en 21,4 s · Meta 12,1 s · Google 19,8 s · competidores 6,2 s», o el tiempo corriendo. */
function timingText() {
  const t = brandState.timing;
  if (!t) return "";
  if (!t.end) return `Buscando… ${seconds(performance.now() - t.t0)}`;
  if (t.cached) return `Búsqueda completa desde caché, ${seconds(t.end)}`;
  return `Búsqueda completa en ${seconds(t.end)} · Meta ${seconds(t.meta)} · Google ${seconds(t.google)} · competidores ${seconds(t.rivals)}`;
}

/** El tiempo de la búsqueda en curso, cada décima, hasta que termina. */
function tickTiming() {
  const run = brandState.run;
  const tick = () => {
    const el = $("#brand-status .brand-timing");
    if (el) el.textContent = timingText();
    if (run === brandState.run && !brandState.timing.end && !brandState.timing.stopped) setTimeout(tick, 100);
  };
  tick();
}

function brandStatus(...kids) {
  $("#brand-status").replaceChildren(...kids.filter(Boolean));
}

const adsOf = (r) => (r && r.data ? r.data.ads : []);
/** Anuncia: tiene anuncios activos en alguna fuente. No anuncia: las dos respondieron sin anuncios. */
function rivalState(rival) {
  if (adsOf(rival.meta).length || adsOf(rival.google).length) return "yes";
  const answered = (r) => r && r.data;
  if (answered(rival.meta) && answered(rival.google)) return "no";
  return rival.meta && rival.google ? "unknown" : "pending";
}

function renderRivals() {
  const { info, rivals, filter } = brandState;
  if (!info) return;
  const done = (src) => rivals.filter((r) => r[src]).length;
  const finished = done("meta") === rivals.length && done("google") === rivals.length;
  // Solo cuentan los que tienen dato: un bloqueo no es un «no anuncia».
  const yes = rivals.filter((r) => rivalState(r) === "yes").length;
  const known = rivals.filter((r) => ["yes", "no"].includes(rivalState(r))).length;
  const sourceLine = (src) => {
    const answered = rivals.filter((r) => r[src] && r[src].data).length;
    const blockedN = rivals.filter((r) => r[src] && r[src].error && r[src].error.kind === "bloqueo").length;
    const failedN = rivals.filter((r) => r[src] && r[src].error && r[src].error.kind !== "bloqueo").length;
    const parts = [`${answered} con datos`];
    if (blockedN) parts.push(`${blockedN} bloqueados`);
    if (failedN) parts.push(`${failedN} con error`);
    return `${SOURCE_NAME[src]}: ${answered === 0 && blockedN ? "bloqueado" : parts.join(", ")}`;
  };
  // Los anuncios son del país elegido, no del mercado que AdsGPT le asigna a la marca.
  const place = brandState.country === "ALL" ? "todo el mundo" : regionLabel(brandState.country);
  const blocked = rivals.map((r) => r.google && r.google.error).find((e) => e && e.kind === "bloqueo");
  brandStatus(
    h("p", { class: "brand-line" }, h("b", {}, info.name || brandState.domain), ` · ${info.category || ""}`),
    resolvedLine(),
    blocked ? h("div", { class: "notice block" }, h("strong", {}, "Google no responde ahora"), blocked.message,
      " Meta sigue completándose; Google se llena cuando se levante el bloqueo (Refrescar anuncios).") : null,
    h("p", { class: "brand-sub" },
      `${rivals.length} competidores, anuncios activos en ${place}. `,
      finished
        ? [known ? h("b", {}, `Anuncian ${yes} de ${known} con datos. `) : h("b", {}, "Sin datos todavía. "), `${sourceLine("meta")}; ${sourceLine("google")}.`]
        : h("span", { class: "loading" },
          `Meta ${done("meta")} de ${rivals.length}, Google ${done("google")} de ${rivals.length}.`)),
    h("p", { class: "brand-timing" }, timingText()),
  );

  let metaCount = 0, googleCount = 0;
  const main = [], quiet = [];
  for (const rival of rivals) {
    metaCount += adsOf(rival.meta).length;
    googleCount += adsOf(rival.google).length;
    (rivalState(rival) === "no" ? quiet : main).push(rival);
  }
  $('[data-brand-count="meta"]').textContent = nf.format(metaCount);
  $('[data-brand-count="google"]').textContent = nf.format(googleCount);
  $('[data-brand-count="all"]').textContent = nf.format(metaCount + googleCount);

  // Los que anuncian primero, en el orden de AdsGPT.
  main.sort((a, b) => (rivalState(a) === "yes" ? 0 : 1) - (rivalState(b) === "yes" ? 0 : 1));
  $("#rivals").replaceChildren(...main.map((r) => rivalSection(r, filter)));
  $("#no-ads").hidden = !quiet.length;
  $("#no-ads summary").textContent = `No anuncian (${quiet.length}): sin anuncios activos en Meta ni en Google`;
  $("#no-ads-list").replaceChildren(...quiet.map((r) => h("li", {},
    h("b", {}, r.name), ` ${r.domain}. `, matchText(r, "meta"), " ", matchText(r, "google"))));
}

function matchText(rival, src) {
  const r = rival[src];
  if (!r) return h("span", { class: "waiting" }, src === "google" ? "Google: en cola." : "Meta: buscando.");
  if (r.error) {
    const retry = h("button", { type: "button", class: "secondary small" }, icon("arrow-clockwise"), "Reintentar");
    retry.addEventListener("click", () => { rival[src] = null; renderRivals(); loadRival(rival, src); });
    return h("span", { class: "err" }, `${SOURCE_NAME[src]} no respondió. `, retry);
  }
  const who = src === "meta" ? r.data.page : r.data.advertiser;
  // «Ver en la biblioteca»: la página o el anunciante elegido; si no hay, la búsqueda del dominio.
  const region = brandState.country === "ALL" ? "anywhere" : brandState.country;
  const library = src === "meta"
    ? `https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=${brandState.country}&` +
      (who ? `view_all_page_id=${who.id}` : `q=${encodeURIComponent(rival.domain)}&search_type=keyword_unordered`)
    : who ? `https://adstransparency.google.com/advertiser/${who.id}?region=${region}`
      : `https://adstransparency.google.com/?region=${region}&domain=${encodeURIComponent(rival.domain)}`;
  const see = h("a", { href: library, target: "_blank", rel: "noopener noreferrer" }, "ver en la biblioteca");
  if (r.data.shared) return h("span", {}, `${SOURCE_NAME[src]}: ${rival.domain} es de la empresa madre; Google lista sus anuncios juntos y no se pueden separar (`, see, ").");
  const change = h("a", { href: "#", onclick: (e) => { e.preventDefault(); openManual(src === "meta" ? rival.name : rival.domain); } }, "cambiar");
  if (!who) return h("span", {}, `${SOURCE_NAME[src]}: ${src === "meta" ? "ninguna página" : "ningún anunciante"} para ${rival.domain} (`, see, " · ", change, ").");
  return h("span", {}, `${SOURCE_NAME[src]}: `, h("b", {}, who.name || who.id), who.verified && !who.note.includes("verificada") ? " (verificada)" : "",
    `, ${who.note}. ${nf.format(r.data.ads.length)} activos${r.from_cache ? ", de la caché" : ""} (`, see, " · ", change, ").");
}

function rivalSection(rival, filter) {
  const cards = [];
  for (const src of ["meta", "google"]) {
    if (filter !== "all" && filter !== src) continue;
    const r = rival[src];
    if (!r) cards.push(h("div", { class: "ad ad-skel", "aria-hidden": "true" }, h("div", { class: "skel tall" })));
    else if (r.data) r.data.ads.forEach((ad, i) => cards.push(adCard(ad, i)));
  }
  const state = rivalState(rival);
  return h("section", { class: "rival" },
    h("header", { class: "rival-head" },
      h("div", { class: "rival-title" },
        h("h2", {}, rival.name),
        h("a", { href: `https://${rival.domain}`, target: "_blank", rel: "noopener noreferrer" }, rival.domain),
        state === "unknown" ? h("span", { class: "verdict unknown" }, "Sin dato completo") : null),
      rival.reason ? h("p", { class: "rival-reason" }, rival.reason) : null,
      h("p", { class: "rival-match" }, matchText(rival, "meta")),
      h("p", { class: "rival-match" }, matchText(rival, "google"))),
    cards.length ? h("div", { class: "strip-cards" }, cards) : h("p", { class: "pick-note" }, "Sin anuncios activos de esta fuente."));
}

function openManual(query) {
  showView("buscar");
  $("#q").value = query;
  $("#country").value = brandState.country;
  search(query, brandState.country);
}

/* ---------- Navegación y estado en la URL ---------- */

function showView(view) {
  $("#view-marca").hidden = view !== "marca";
  $("#view-buscar").hidden = view !== "buscar";
  $$(".view-tab").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === view)));
  if (view === "marca" && brandState.domain) history.replaceState(null, "", `#${new URLSearchParams({ marca: brandState.domain, c: brandState.country })}`);
  else if (view === "buscar") writeHash();
}

function writeHash() {
  if (!state.q) return;
  const p = new URLSearchParams({ q: state.q, c: state.country });
  if (state.meta.selected) p.set("meta", state.meta.selected.id), p.set("mn", state.meta.selected.name || "");
  if (state.google.selected) p.set("google", state.google.selected.id), p.set("gn", state.google.selected.name || "");
  history.replaceState(null, "", `#${p}`);
}

function readHash() {
  const p = new URLSearchParams(location.hash.slice(1));
  if (p.get("marca")) {
    $("#brand").value = p.get("marca");
    $("#brand-country").value = p.get("c") || "AR";
    return runBrand(p.get("marca"), p.get("c") || "AR");
  }
  if (!p.get("q")) return;
  showView("buscar");
  $("#q").value = p.get("q");
  $("#country").value = p.get("c") || "AR";
  search(p.get("q"), p.get("c") || "AR", { meta: p.get("meta"), metaName: p.get("mn"), google: p.get("google"), googleName: p.get("gn") });
}

/* ---------- Arranque ---------- */

for (const sel of ["#country", "#brand-country"]) {
  $(sel).replaceChildren(...COUNTRIES.map(([code, name]) => h("option", { value: code }, name)));
}

$("#search-form").addEventListener("submit", (e) => {
  e.preventDefault();
  search($("#q").value, $("#country").value);
});
$("#q").addEventListener("input", () => {
  const q = $("#q").value.trim();
  $("#search-hint").textContent = !q
    ? "Un nombre busca páginas y anunciantes por nombre. Un dominio busca a quien anuncia con links a ese sitio."
    : isDomain(q)
      ? "Se busca como dominio: en Meta, páginas cuyos anuncios llevan a ese sitio; en Google, su anunciante."
      : "Se busca como nombre: en Meta, las páginas con ese nombre; en Google, sus sugerencias de anunciantes.";
});
$$("[data-example]").forEach((b) => b.addEventListener("click", () => {
  $("#q").value = b.dataset.example;
  search(b.dataset.example, $("#country").value);
}));
$("#meta-domain-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const domain = $("#meta-domain").value.trim();
  if (!domain) return;
  state.meta.by = "dominio";
  loadList("meta", false, domain);
});
$$("[data-refresh]").forEach((b) => b.addEventListener("click", () => {
  const src = b.dataset.refresh;
  loadList(src, true, src === "meta" && state.meta.by === "dominio" && state.kind === "nombre" ? $("#meta-domain").value.trim() : undefined);
  if (state[src].selected) select(src, state[src].selected, true);
}));
$$("[data-source-filter]").forEach((b) => b.addEventListener("click", () => {
  state.sourceFilter = b.dataset.sourceFilter;
  $$("[data-source-filter]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  render();
}));
$("#active-only").addEventListener("change", (e) => {
  state.active = e.target.checked;
  for (const src of ["meta", "google"]) if (state[src].selected) select(src, state[src].selected);
});
$("#format-filter").addEventListener("change", (e) => { state.format = e.target.value; render(); });
$("#date-filter").addEventListener("change", (e) => { state.days = e.target.value; render(); });
$("#google-limit").addEventListener("change", () => { if (state.google.selected) select("google", state.google.selected); });
$$("[data-view]").forEach((b) => b.addEventListener("click", (e) => { e.preventDefault(); showView(b.dataset.view); }));
$("#brand-form").addEventListener("submit", (e) => {
  e.preventDefault();
  runBrand($("#brand").value, $("#brand-country").value);
});
$("#brand-refresh").addEventListener("click", () => runBrand(brandState.domain, brandState.country, "ads"));
$$("[data-brand-filter]").forEach((b) => b.addEventListener("click", () => {
  brandState.filter = b.dataset.brandFilter;
  $$("[data-brand-filter]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  renderRivals();
}));

readHash();
pollQueue();
setInterval(() => { if (!document.hidden) pollQueue(); }, 1500);
