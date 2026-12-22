"use strict";
/* CAR Fluxo: interface web. Fala com a API em /v1 (api/app.py). */

const API = "/v1";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const plural = (n, um, varios) => `${n} ${Number(n) === 1 ? um : varios}`;
const num = (v, casas = 2) =>
  v == null || Number.isNaN(Number(v)) ? "—" : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: casas, maximumFractionDigits: casas });
const numLivre = (v) => (v == null ? "—" : Number(v).toLocaleString("pt-BR", { maximumFractionDigits: 4 }));

const ROT_PRIOR = { bloqueia: "bloqueia o envio", importante: "importante", conferir: "conferir" };
const ROT_STATUS = { automatico: "automático", conferir: "conferir", sugestao: "sugestão", revisao: "só conferência" };
const ROT_ESTADO = { automatico: "automático", informado: "informado", conferir: "conferir", preencher: "preencher" };
const ROT_FONTE = { ok: "consultada", indisponivel: "indisponível", sem_cobertura: "sem cobertura", nao_consultada: "não consultada" };
const ABAS_FICHA = ["Cadastrante", "Imóvel", "Domínio", "Documentação", "Geo", "Informações"];
const OCULTAS_PADRAO = new Set([
  "consolidada", "uso_restrito_25_45", "uso_restrito_pantanal", "app_vegetada", "app_recompor",
  "app_recompor_pos_2008", "rl_recompor", "agua",
  // o declarado no SICAR fica desligado: liga-se pelo "Ver no mapa" da análise ou na aba Camadas
  "decl_vegetacao", "decl_consolidada", "decl_app", "decl_rl", "decl_agua", "decl_nascente",
]);
const ROT_SIT = { pendencia: "pendência", atencao: "atenção", conforme: "conforme", nao_verificavel: "não verificável" };
const ROT_SIT_N = { pendencia: "pendências", atencao: "atenção", conforme: "conformes", nao_verificavel: "não verificáveis" };
const SITUACOES = ["pendencia", "atencao", "conforme", "nao_verificavel"];
const GRUPOS_VAL = { sicar: "Situação no SICAR", art43: "Análise automática (IN MMA 2/2014, art. 43)", analise: "Declarado x referência", complementar: "Complementares" };
const TIPO_CAMPO = {
  cadastrante_nascimento: "date", data_documento: "date", area_documento_ha: "number", email: "email", telefone: "tel",
  titulares: "textarea", acesso: "textarea", correspondencia: "textarea", rl_averbada: "textarea", tac_prad: "textarea",
  pra: "select",
};

const estado = {
  id: null, dados: null, geojson: null, metodo: "codigo", modo: null, vertices: [], timer: null,
  visiveis: {}, camadasMapa: {}, filtroPend: "abertas", abaAtiva: "resumo",
  fundo: "sat", falsaCor: false,
  legendaAberta: !matchMedia("(max-width: 900px)").matches, // no celular o mapa é pequeno: começa recolhida
};

/* ------------------------------------------------------------------ mapa */

const mapa = new maplibregl.Map({
  container: "mapa",
  style: {
    version: 8,
    sources: {
      sat: {
        type: "raster", tileSize: 256, maxzoom: 19,
        tiles: ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"],
        attribution: "Imagem: Esri, Maxar, Earthstar Geographics",
      },
      rot: {
        type: "raster", tileSize: 256, maxzoom: 19,
        tiles: ["https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}"],
      },
      osm: {
        type: "raster", tileSize: 256, maxzoom: 19,
        tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
        attribution: "© colaboradores do OpenStreetMap",
      },
    },
    layers: [
      { id: "osm", type: "raster", source: "osm", layout: { visibility: "none" } },
      { id: "sat", type: "raster", source: "sat" },
      { id: "rot", type: "raster", source: "rot" },
    ],
  },
  center: [-51.5, -14.5],
  zoom: 3.6,
  attributionControl: { compact: true },
});

class ControleBase {
  onAdd(m) {
    this.el = document.createElement("div");
    this.el.className = "maplibregl-ctrl maplibregl-ctrl-group base-ctrl";
    this.el.innerHTML = `<button type="button" data-b="sat" class="ativo">Satélite</button><button type="button" data-b="osm">Mapa</button>
      <button type="button" data-b="marco" hidden>2008</button><button type="button" data-b="atual" hidden>Landsat atual</button>`;
    this.el.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      mudarFundo(b.dataset.b);
    });
    return this.el;
  }
  onRemove() { this.el.remove(); }
}

mapa.addControl(new maplibregl.NavigationControl({ visualizePitch: false }), "top-right");
mapa.addControl(new ControleBase(), "top-right");
mapa.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");

// Basta o estilo carregado para adicionar fontes e camadas; o evento "load" esperaria todos os
// ladrilhos da vista inicial (o Brasil inteiro) e atrasaria o zoom no imóvel.
const mapaPronto = new Promise((ok) => {
  if (mapa.isStyleLoaded()) ok();
  else mapa.once("style.load", ok);
});

mapaPronto.then(() => {
  mapa.addSource("desenho", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
  mapa.addLayer({ id: "desenho-f", type: "fill", source: "desenho", filter: ["==", ["geometry-type"], "Polygon"], paint: { "fill-color": "#ffd43b", "fill-opacity": 0.2 } });
  mapa.addLayer({ id: "desenho-l", type: "line", source: "desenho", filter: ["!=", ["geometry-type"], "Point"], paint: { "line-color": "#ffd43b", "line-width": 2.5 } });
  mapa.addLayer({ id: "desenho-p", type: "circle", source: "desenho", filter: ["==", ["geometry-type"], "Point"], paint: { "circle-radius": 5, "circle-color": "#ffd43b", "circle-stroke-color": "#1d262d", "circle-stroke-width": 1.5 } });
});

function avisoMapa(txt) {
  const el = $("#avisoMapa");
  el.textContent = txt || "";
  el.hidden = !txt;
}

function definirModo(modo) {
  estado.modo = modo;
  const wrap = $(".mapa-wrap");
  wrap.classList.toggle("modo-desenho", modo === "desenho");
  wrap.classList.toggle("modo-sede", modo === "sede");
  if (modo === "desenho") {
    mapa.doubleClickZoom.disable();
    avisoMapa("Clique nos vértices do perímetro, em ordem.");
  } else if (modo === "sede") {
    mapa.doubleClickZoom.disable();
    avisoMapa("Clique no local da sede (Esc cancela).");
  } else {
    mapa.doubleClickZoom.enable();
    avisoMapa("");
  }
}

function areaAnelHa(anel) {
  // Área esférica aproximada (só para orientar o desenho; o servidor calcula a área geodésica).
  const R = 6378137, rad = Math.PI / 180;
  let s = 0;
  for (let i = 0; i < anel.length; i++) {
    const [x1, y1] = anel[i], [x2, y2] = anel[(i + 1) % anel.length];
    s += (x2 - x1) * rad * (2 + Math.sin(y1 * rad) + Math.sin(y2 * rad));
  }
  return Math.abs((s * R * R) / 2) / 1e4;
}

function atualizarDesenho() {
  const v = estado.vertices;
  const feats = v.map((c) => ({ type: "Feature", geometry: { type: "Point", coordinates: c }, properties: {} }));
  if (v.length >= 3) feats.push({ type: "Feature", geometry: { type: "Polygon", coordinates: [[...v, v[0]]] }, properties: {} });
  else if (v.length === 2) feats.push({ type: "Feature", geometry: { type: "LineString", coordinates: v }, properties: {} });
  mapa.getSource("desenho")?.setData({ type: "FeatureCollection", features: feats });
  $("#infoDesenho").textContent = v.length === 0
    ? "Nenhum vértice ainda."
    : v.length < 3
      ? `${v.length} vértice(s). Faltam ${3 - v.length} para fechar o polígono.`
      : `${v.length} vértices · cerca de ${num(areaAnelHa(v), 2)} ha`;
}

mapa.on("click", (e) => {
  if (estado.modo === "desenho") {
    estado.vertices.push([+e.lngLat.lng.toFixed(7), +e.lngLat.lat.toFixed(7)]);
    atualizarDesenho();
    return;
  }
  if (estado.modo === "sede") {
    marcarSede([e.lngLat.lng, e.lngLat.lat]);
    return;
  }
  const ids = Object.values(estado.camadasMapa).flat().filter((id) => mapa.getLayer(id) && mapa.getLayoutProperty(id, "visibility") !== "none");
  if (!ids.length) return;
  const f = mapa.queryRenderedFeatures(e.point, { layers: ids })[0];
  if (!f) return;
  const p = f.properties || {};
  const linhas = Object.entries(p)
    .filter(([k, v]) => !["camada", "titulo"].includes(k) && v !== null && v !== "" && v !== "null")
    .slice(0, 8)
    .map(([k, v]) => `<div class="pp">${esc(k.replace(/_/g, " "))}: ${esc(typeof v === "number" ? numLivre(v) : v)}</div>`)
    .join("");
  new maplibregl.Popup({ maxWidth: "320px" }).setLngLat(e.lngLat).setHTML(`<strong>${esc(p.titulo || "")}</strong>${linhas}`).addTo(mapa);
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && estado.modo === "sede") definirModo(null);
});

function limitesDe(geojson, filtro) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  const visita = (c) => {
    if (typeof c[0] === "number") {
      x0 = Math.min(x0, c[0]); y0 = Math.min(y0, c[1]); x1 = Math.max(x1, c[0]); y1 = Math.max(y1, c[1]);
    } else c.forEach(visita);
  };
  for (const f of geojson.features) if (!filtro || filtro(f)) visita(f.geometry.coordinates);
  return Number.isFinite(x0) ? [[x0, y0], [x1, y1]] : null;
}

function aproximar(limites) {
  if (!limites) return;
  const [[x0, y0], [x1, y1]] = limites;
  if (x0 === x1 && y0 === y1) mapa.flyTo({ center: [x0, y0], zoom: 16 });
  else mapa.fitBounds(limites, { padding: 60, duration: 700, maxZoom: 17 });
}

function visivelPadrao(c) {
  return !OCULTAS_PADRAO.has(c.id);
}

/* Fundo do mapa: satélite recente, mapa de ruas ou as imagens Landsat do processo (2008 e atual). */
function urlImagem(chave) {
  const arq = estado.dados.imagens[chave].arquivos[estado.falsaCor ? "falsa" : "natural"];
  return `${API}/processos/${encodeURIComponent(estado.id)}/arquivos/imagens/${arq}?v=${encodeURIComponent(estado.dados.gerado_em || "")}`;
}

async function mudarFundo(b) {
  await mapaPronto;
  const imgs = estado.dados?.imagens || {};
  if (["marco", "atual"].includes(b) && !imgs[b]) b = "sat";
  estado.fundo = b;
  const landsat = b === "marco" || b === "atual";
  const ver = (id, v) => mapa.setLayoutProperty(id, "visibility", v ? "visible" : "none");
  ver("sat", b === "sat"); ver("rot", b === "sat"); ver("osm", b === "osm");
  if (mapa.getLayer("landsat")) mapa.removeLayer("landsat");
  if (mapa.getSource("landsat")) mapa.removeSource("landsat");
  if (landsat) {
    mapa.addSource("landsat", { type: "image", url: urlImagem(b), coordinates: imgs.cantos });
    mapa.addLayer({ id: "landsat", type: "raster", source: "landsat", paint: { "raster-resampling": "nearest", "raster-fade-duration": 0 } }, "desenho-f");
  }
  // Sobre o Landsat as camadas ficam só no contorno: o preenchimento esconderia a cor do terreno.
  for (const c of estado.dados?.camadas || []) {
    const id = `cf-f-${c.id}`;
    if (c.id !== "area_imovel" && mapa.getLayer(id)) mapa.setPaintProperty(id, "fill-opacity", landsat ? 0 : opacidade(c));
  }
  $$(".base-ctrl button").forEach((x) => {
    x.classList.toggle("ativo", x.dataset.b === b);
    if (["marco", "atual"].includes(x.dataset.b)) x.hidden = !imgs[x.dataset.b];
  });
  const cx = $("#legImagem");
  cx.hidden = !landsat;
  if (landsat) {
    cx.innerHTML = `<p><strong>${b === "marco" ? "Marco de 22/07/2008" : "Situação atual"}</strong><span class="leg-detalhe"> · pixel de 30 m<br>${esc(imgs[b].descricao || "")}</span></p>
      <label class="check"><input type="checkbox" id="chkFalsa" ${estado.falsaCor ? "checked" : ""}> <span>Falsa cor<span class="leg-detalhe"> (vegetação densa em verde, solo e pasto seco em rosa)</span></span></label>`;
    $("#chkFalsa").onchange = (e) => { estado.falsaCor = e.target.checked; mudarFundo(b); renderImagens(); };
  }
}

function contornoImovel(cantos) {
  const y = (lat) => Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360)) * (180 / Math.PI);
  const [x0, n] = cantos[0], [x1, s] = cantos[2];
  const larg = x1 - x0, alt = y(n) - y(s), h = (alt / larg) * 1000;
  const f = estado.geojson?.features.find((q) => q.properties.camada === "area_imovel");
  const polis = !f ? [] : f.geometry.type === "Polygon" ? [f.geometry.coordinates] : f.geometry.coordinates;
  const d = polis.flat().map((a) => `M${a.map(([lx, ly]) => `${(((lx - x0) / larg) * 1000).toFixed(1)},${(((y(n) - y(ly)) / larg) * 1000).toFixed(1)}`).join(" L")} Z`).join(" ");
  return { h, d };
}

function blocoImagens() {
  const imgs = estado.dados.imagens;
  if (!imgs) return "";
  const { h, d } = contornoImovel(imgs.cantos);
  const fig = (k, t) => !imgs[k]
    ? `<div class="sat-vazio">${t}: sem imagem aproveitável.</div>`
    : `<button type="button" class="sat" data-fundo="${k}"><svg viewBox="0 0 1000 ${h.toFixed(1)}" aria-hidden="true">
        <image href="${esc(urlImagem(k))}" width="1000" height="${h.toFixed(1)}" preserveAspectRatio="none" style="image-rendering:pixelated"/>
        <path d="${d}" fill="none" stroke="#010404" stroke-width="16"/><path d="${d}" fill="none" stroke="#ffd43b" stroke-width="9"/></svg>
        <strong>${t}</strong><span>${esc(imgs[k].descricao || "")}</span></button>`;
  return `<h2>Imagem de 2008 e atual</h2><div class="sats">${fig("marco", "Marco de 22/07/2008")}${fig("atual", "Atual")}</div>
    <p class="dica">Landsat, pixel de 30 m, do catálogo do INPE. A imagem do marco só usa cenas até 22/07/2008. Clique para abrir no mapa. É evidência visual: as áreas vêm do PRODES.</p>`;
}

function renderImagens() {
  const el = $("#blocoImagens");
  if (!el) return;
  el.innerHTML = blocoImagens();
  $$(".sat", el).forEach((b) => (b.onclick = () => {
    mudarFundo(b.dataset.fundo);
    const c = estado.dados.imagens.cantos;
    aproximar([c[3], c[1]]);
  }));
}

async function montarCamadasNoMapa(ajustar) {
  await mapaPronto;
  for (const ids of Object.values(estado.camadasMapa)) for (const id of ids) if (mapa.getLayer(id)) mapa.removeLayer(id);
  estado.camadasMapa = {};
  const r = await fetch(`${API}/processos/${encodeURIComponent(estado.id)}/camadas.geojson`, { cache: "no-cache" });
  if (!r.ok) return;
  estado.geojson = await r.json();
  if (mapa.getSource("cf")) mapa.getSource("cf").setData(estado.geojson);
  else mapa.addSource("cf", { type: "geojson", data: estado.geojson });

  const cams = estado.dados.camadas || [];
  const vis = (c) => ((estado.visiveis[c.id] ?? visivelPadrao(c)) ? "visible" : "none");
  const filtro = (c) => ["==", ["get", "camada"], c.id];
  const add = (c, def) => {
    mapa.addLayer({ ...def, source: "cf", filter: filtro(c), layout: { ...(def.layout || {}), visibility: vis(c) } });
    (estado.camadasMapa[c.id] ||= []).push(def.id);
  };
  const polis = cams.filter((c) => c.tipo === "Polygon");
  for (const c of polis) {
    if (c.id === "area_imovel") continue;
    add(c, { id: `cf-f-${c.id}`, type: "fill", paint: { "fill-color": c.cor, "fill-opacity": opacidade(c) } });
  }
  for (const c of polis) {
    if (c.id === "area_imovel") continue;
    const paint = { "line-color": c.cor, "line-width": ehAlerta(c) ? 2 : 1.3, "line-opacity": 0.9 };
    if (ehAlerta(c)) paint["line-dasharray"] = [2, 1.5];
    add(c, { id: `cf-c-${c.id}`, type: "line", paint });
  }
  for (const c of cams.filter((c) => c.tipo === "LineString")) {
    const div = c.id.startsWith("div_");
    add(c, { id: `cf-l-${c.id}`, type: "line", layout: { "line-cap": "round" },
      paint: { "line-color": c.cor, "line-width": div ? 4 : 2.4, ...(div ? { "line-dasharray": [1.5, 1] } : {}) } });
  }
  const im = cams.find((c) => c.id === "area_imovel");
  if (im) {
    add(im, { id: "cf-f-area_imovel", type: "fill", paint: { "fill-color": "#ffffff", "fill-opacity": 0.01 } });
    add(im, { id: "cf-c-area_imovel", type: "line", paint: { "line-color": "#ffd43b", "line-width": 2.6 } });
  }
  for (const c of cams.filter((c) => c.tipo === "Point")) {
    const sede = c.id === "sede";
    add(c, {
      id: `cf-p-${c.id}`, type: "circle",
      paint: {
        "circle-radius": sede ? 7 : 5, "circle-color": sede ? "#ffffff" : c.cor,
        "circle-stroke-color": sede ? "#d6336c" : "#ffffff", "circle-stroke-width": sede ? 3 : 1.5,
      },
    });
  }
  if (ajustar) {
    const b = estado.dados.imovel?.bbox;
    aproximar(b ? [[b[0], b[1]], [b[2], b[3]]] : limitesDe(estado.geojson));
  }
  renderLegenda();
  await mudarFundo(estado.fundo);
  renderImagens(); // o contorno das miniaturas depende das camadas
}

/* Simbologia: o mapa e a legenda usam as mesmas regras. */
function ehAlerta(c) {
  return /^(sobrep_|embargo|desmate_|div_|decl_imovel)/.test(c.id);
}

function opacidade(c) {
  if (c.id.startsWith("div_")) return 0.3;
  if (ehAlerta(c)) return 0.1;
  if (["remanescente", "consolidada"].includes(c.id)) return 0.22;
  if (["app_total", "decl_vegetacao", "decl_consolidada", "decl_app"].includes(c.id)) return 0.18;
  return 0.35;
}

function comAlfa(cor, alfa) {
  return /^#[0-9a-f]{6}$/i.test(cor) ? cor + Math.round(alfa * 255).toString(16).padStart(2, "0") : cor;
}

function simbolo(c) {
  if (c.id === "area_imovel") return `<span class="simb pol" style="border:2.5px solid #ffd43b;background:transparent"></span>`;
  if (c.id === "sede") return `<span class="simb pto" style="background:#fff;border:3px solid #d6336c"></span>`;
  if (c.tipo === "Point") return `<span class="simb pto" style="background:${esc(c.cor)};border:1.5px solid #fff"></span>`;
  if (c.tipo === "LineString") {
    const tr = c.id.startsWith("div_") ? "dashed" : "solid";
    return `<span class="simb lin" style="border-top:3px ${tr} ${esc(c.cor)}"></span>`;
  }
  const borda = ehAlerta(c) ? `2px dashed ${c.cor}` : `1.3px solid ${c.cor}`;
  return `<span class="simb pol" style="background:${esc(comAlfa(c.cor, Math.max(opacidade(c), 0.18)))};border:${esc(borda)}"></span>`;
}

function renderLegenda() {
  const el = $("#legenda");
  const cams = (estado.dados?.camadas || []).filter((c) => estado.camadasMapa[c.id] && camadaVisivel(c.id));
  el.hidden = !estado.dados || $("#telaResultado").hidden;
  if (el.hidden) return;
  el.classList.toggle("recolhida", !estado.legendaAberta);
  $("#legendaCab").setAttribute("aria-expanded", String(estado.legendaAberta));
  $("#legendaCont").textContent = cams.length;
  // O imóvel primeiro; depois na ordem do catálogo, agrupado.
  const ordem = [...cams.filter((c) => c.id === "area_imovel"), ...cams.filter((c) => c.id !== "area_imovel")];
  let h = "", grupo = null;
  for (const c of ordem) {
    if (c.grupo !== grupo && c.id !== "area_imovel") { grupo = c.grupo; h += `<li class="leg-grupo">${esc(grupo)}</li>`; }
    h += `<li>${simbolo(c)}<span>${esc(c.id === "area_imovel" ? "Limite do imóvel" : c.titulo)}</span></li>`;
  }
  $("#legendaLista").innerHTML = h || `<li class="leg-vazia">Nenhuma camada ligada. Ligue na aba Camadas.</li>`;
}

function camadaVisivel(id) {
  if (id in estado.visiveis) return estado.visiveis[id];
  const c = estado.dados?.camadas?.find((x) => x.id === id);
  return c ? visivelPadrao(c) : false;
}

function mostrarCamada(id, ligar) {
  estado.visiveis[id] = ligar;
  for (const lid of estado.camadasMapa[id] || []) if (mapa.getLayer(lid)) mapa.setLayoutProperty(lid, "visibility", ligar ? "visible" : "none");
  for (const chk of $$(`input[data-cam="${CSS.escape(id)}"]`)) chk.checked = ligar;
  for (const b of $$(`button[data-vercam="${CSS.escape(id)}"]`)) b.outerHTML = botaoVer(id);
  renderLegenda();
}

function aproximarCamada(id) {
  if (estado.geojson) aproximar(limitesDe(estado.geojson, (f) => f.properties.camada === id));
}

/* "Ver no mapa" alterna: liga e aproxima; no segundo clique, desliga. */
function alternarCamada(id) {
  if (camadaVisivel(id)) mostrarCamada(id, false);
  else {
    mostrarCamada(id, true);
    aproximarCamada(id);
  }
}

const ICONE = {
  olho: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
  ocultar: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 3l18 18M10.6 5.1A10.6 10.6 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-3.2 4.1M6.6 6.6C3.8 8.4 2 12 2 12s3.6 7 10 7a9.9 9.9 0 0 0 5.4-1.6M9.9 9.9a3 3 0 0 0 4.2 4.2"/></svg>',
  alvo: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/></svg>',
  lista: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6h12M9 12h12M9 18h12M4 6h.01M4 12h.01M4 18h.01"/></svg>',
  editar: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>',
  pino: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/></svg>',
};

function botaoVer(id) {
  const vis = camadaVisivel(id);
  return `<button type="button" class="acao${vis ? " ativo" : ""}" data-vercam="${esc(id)}" aria-pressed="${vis}">${vis ? ICONE.ocultar + "Ocultar do mapa" : ICONE.olho + "Ver no mapa"}</button>`;
}

function botoesMapa(id) {
  return botaoVer(id) + `<button type="button" class="acao icone" data-zoomcam="${esc(id)}" title="Aproximar desta camada" aria-label="Aproximar desta camada">${ICONE.alvo}</button>`;
}

const acao = (attr, valor, icone, rotulo) => `<button type="button" class="acao" ${attr}="${esc(valor)}">${icone}${esc(rotulo)}</button>`;

/* ------------------------------------------------------------------ rede */

async function api(caminho, opcoes = {}) {
  const r = await fetch(API + caminho, opcoes);
  let j = null;
  try { j = await r.json(); } catch { /* corpo vazio */ }
  if (!r.ok) {
    let d = j?.detail ?? `Erro ${r.status}`;
    if (Array.isArray(d)) d = d.map((x) => x.msg || JSON.stringify(x)).join("; ");
    throw new Error(d);
  }
  return j;
}

const postJson = (caminho, corpo) => api(caminho, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corpo) });

/* ------------------------------------------------------------------ telas */

function mostrarTela(nome) {
  $("#telaEntrada").hidden = nome !== "entrada";
  $("#telaProgresso").hidden = nome !== "progresso";
  $("#telaResultado").hidden = nome !== "resultado";
  $("#topoAcoes").hidden = nome !== "resultado";
  if (nome === "entrada" && estado.metodo === "desenho") definirModo("desenho");
  else if (estado.modo === "desenho") definirModo(null);
  renderLegenda();
}

function escolherMetodo(m) {
  estado.metodo = m;
  $$(".seletor button").forEach((b) => b.classList.toggle("ativo", b.dataset.metodo === m));
  $$(".metodo").forEach((d) => (d.hidden = d.dataset.metodo !== m));
  definirModo(m === "desenho" ? "desenho" : null);
  $("#erroEntrada").hidden = true;
}

function erroEntrada(msg) {
  const el = $("#erroEntrada");
  el.textContent = msg;
  el.hidden = !msg;
}

function lerParametros() {
  const par = {};
  const a = parseFloat($("#parArea2008").value);
  if (a > 0) par.area_2008_ha = a;
  const s = parseFloat($("#parServidao").value);
  if (s > 0) par.servidao_confirmada_ha = s;
  par.permitir_art15 = $("#parArt15").checked;
  return par;
}

async function gerar() {
  const fd = new FormData();
  if (estado.metodo === "codigo") {
    const t = $("#txtCodigo").value.trim();
    if (!t) return erroEntrada("Cole o código do CAR (ou um GeoJSON/WKT do perímetro).");
    fd.append("texto", t);
  } else if (estado.metodo === "arquivo") {
    const f = $("#arquivo").files[0];
    if (!f) return erroEntrada("Escolha o arquivo com o perímetro.");
    fd.append("arquivo", f);
    const epsg = $("#epsg").value.trim();
    if (epsg) fd.append("epsg", epsg);
  } else {
    const v = estado.vertices;
    if (v.length < 3) return erroEntrada("Desenhe pelo menos três vértices no mapa.");
    fd.append("geojson", JSON.stringify({ type: "Polygon", coordinates: [[...v, v[0]]] }));
  }
  fd.append("parametros", JSON.stringify(lerParametros()));
  erroEntrada("");
  const btn = $("#btnGerar");
  btn.disabled = true;
  btn.textContent = estado.metodo === "codigo" ? "Buscando o imóvel no SICAR..." : "Lendo o perímetro...";
  try {
    const j = await api("/processos", { method: "POST", body: fd });
    acompanhar(j.id); // o desenho continua no mapa até o resultado chegar
  } catch (e) {
    erroEntrada(e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Gerar pré-cadastro";
  }
}

function acompanhar(id) {
  estado.id = id;
  history.replaceState(null, "", `?p=${encodeURIComponent(id)}`);
  mostrarTela("progresso");
  $("#erroProgresso").hidden = true;
  $("#btnVoltar").hidden = true;
  $("#barra").style.width = "2%";
  $("#etapa").textContent = "Na fila";
  const t0 = Date.now();
  clearInterval(estado.timer);
  let ocupado = false;
  const passo = async () => {
    if (ocupado) return;
    ocupado = true;
    try {
      const j = await api(`/processos/${encodeURIComponent(id)}`);
      $("#barra").style.width = `${Math.max(2, Math.round((j.progresso || 0) * 100))}%`;
      $("#etapa").textContent = j.etapa || "";
      $("#tempo").textContent = `${Math.round((Date.now() - t0) / 1000)} s. A primeira consulta a cada região demora mais; depois as bases ficam em cache.`;
      if (j.status === "pronto") {
        clearInterval(estado.timer);
        carregarResultado(j.resultado, true);
      } else if (j.status === "erro") {
        clearInterval(estado.timer);
        $("#erroProgresso").textContent = `Não foi possível gerar: ${j.erro}`;
        $("#erroProgresso").hidden = false;
        $("#btnVoltar").hidden = false;
      }
    } catch (e) {
      clearInterval(estado.timer);
      $("#erroProgresso").textContent = e.message;
      $("#erroProgresso").hidden = false;
      $("#btnVoltar").hidden = false;
    } finally {
      ocupado = false;
    }
  };
  estado.timer = setInterval(passo, 900);
  passo();
}

async function carregarResultado(dados, ajustar) {
  estado.dados = dados;
  estado.vertices = [];
  atualizarDesenho();
  mostrarTela("resultado");
  renderTudo();
  await montarCamadasNoMapa(ajustar);
}

function renderTudo() {
  const d = estado.dados;
  const im = d.imovel;
  $("#topoImovel").textContent = `${im.municipio || "—"}/${im.uf || "—"} · ${num(im.area_ha, 2)} ha`;
  const base = `${API}/processos/${encodeURIComponent(estado.id)}/arquivos/`;
  $("#btnPacote").href = base + `car_fluxo_${estado.id}.zip`;
  $("#btnFicha").href = base + "ficha.html";
  renderResumo();
  renderPendencias();
  renderValidacao();
  renderFicha();
  renderCamadas();
  renderArquivos();
  trocarAba(estado.abaAtiva);
}

function trocarAba(aba) {
  estado.abaAtiva = aba;
  $$(".abas button").forEach((b) => b.classList.toggle("ativo", b.dataset.aba === aba));
  $$(".aba").forEach((d) => (d.hidden = d.dataset.aba !== aba));
  // no celular a barra rola na horizontal: traz a aba ativa para a vista sem mexer na rolagem da página
  const barra = $(".abas"), btn = $(`.abas button[data-aba="${aba}"]`);
  if (barra && btn && barra.scrollWidth > barra.clientWidth) {
    const esq = btn.getBoundingClientRect().left - barra.getBoundingClientRect().left + barra.scrollLeft;
    const dir = esq + btn.offsetWidth;
    if (esq < barra.scrollLeft) barra.scrollLeft = esq - 8;
    else if (dir > barra.scrollLeft + barra.clientWidth) barra.scrollLeft = dir - barra.clientWidth + 8;
  }
}

/* ------------------------------------------------------------------ resumo */

function kpi(rot, val, det, classe = "") {
  return `<div class="kpi ${classe}"><div class="rot">${esc(rot)}</div><div class="val">${val}</div>${det ? `<div class="det">${det}</div>` : ""}</div>`;
}

function pendenciasAbertas() {
  return (estado.dados.pendencias || []).filter((p) => p.status !== "feito");
}

function itemSobreposicao(x) {
  const nome = x.nome || x.cod_imovel || x.numero || x.num_tad || x.classe || x.tipo || "Registro";
  const area = x.area_sobreposta_ha ?? x.area_no_imovel_ha ?? x.area_ha;
  const extra = Object.entries(x)
    .filter(([k, v]) => v != null && v !== "" && typeof v !== "object" && !["nome", "cod_imovel", "area_sobreposta_ha", "area_no_imovel_ha", "area_ha"].includes(k))
    .slice(0, 5)
    .map(([k, v]) => `${esc(k.replace(/_/g, " "))}: ${esc(typeof v === "number" ? numLivre(v) : v)}`)
    .join(" · ");
  return `<li><strong>${esc(nome)}</strong>${area != null ? ` · ${num(area, 2)} ha no imóvel` : ""}<br><span class="dica">${extra}</span></li>`;
}

function renderResumo() {
  const d = estado.dados;
  const im = d.imovel, app = d.app, rl = d.reserva_legal, rel = d.relevo || {};
  const cad = d.cadastro?.resumo || {};
  const pend = d.pendencias || [];
  const bloq = pend.filter((p) => p.prioridade === "bloqueia" && p.status !== "feito").length;
  const feitas = pend.filter((p) => p.status === "feito").length;
  const biomas = (im.biomas || []).map((b) => `${b.nome}${(im.biomas.length > 1) ? ` ${num(b.pct, 0)}%` : ""}`).join(", ");
  const cod = d.entrada?.cod_imovel;
  const deficit = rl.deficit_final_ha || 0;

  let h = `<div class="cabecalho-imovel">
    <div class="titulo">${esc(im.municipio)}/${esc(im.uf)}</div>
    <div class="sub">${esc(biomas)}${im.amazonia_legal?.dentro ? " · Amazônia Legal" : ""} · ${esc(im.faixa_tamanho || "")}</div>
    ${cod ? `<div class="sub">CAR ${esc(cod)}${d.entrada.atributos_sicar?.status ? ` · ${esc(d.entrada.atributos_sicar.status)}` : ""}${d.entrada.atributos_sicar?.condicao ? ` · ${esc(d.entrada.atributos_sicar.condicao)}` : ""}</div>` : ""}
  </div>
  <div class="kpis">
    ${kpi("Área do imóvel", `${num(im.area_ha, 2)} <small>ha</small>`, `${num(im.perimetro_m / 1000, 2)} km de perímetro`)}
    ${kpi("Módulos fiscais", num(im.modulos_fiscais, 2), im.modulo_fiscal_ha ? `módulo de ${num(im.modulo_fiscal_ha, 0)} ha no município` : "módulo não identificado", im.modulo_fiscal_ha ? "" : "alerta")}
    ${kpi("APP total", `${num(app.total_ha, 2)} <small>ha</small>`, `${num(app.recompor_61a_ha + (app.recompor_pos_2008_ha || 0), 2)} ha a recompor`)}
    ${kpi("Reserva Legal proposta", `${num(rl.rl_proposta_ha, 2)} <small>ha</small>`,
      deficit > 0 ? `déficit de ${num(deficit, 2)} ha` : `mínimo ${num(rl.rl_minima_ha, 2)} ha (${num(rl.percentual, 0)}%)`, deficit > 0 ? "alerta" : "ok")}
    ${kpi("Pendências que bloqueiam o envio", String(bloq), `${feitas} de ${pend.length} concluídas`, bloq ? "alerta" : "ok")}
    ${kpi("Ficha do cadastro", `${num(cad.pct_preenchido, 0)}<small>%</small>`, `${cad.automatico || 0} automáticos · ${cad.conferir || 0} a conferir`)}
  </div>`;

  if (d.avisos?.length) h += `<ul class="avisos">${d.avisos.map((a) => `<li>${esc(typeof a === "string" ? a : a.texto || JSON.stringify(a))}</li>`).join("")}</ul>`;

  h += `<div id="blocoImagens"></div>`;

  // Quadro de áreas
  h += `<h2>Quadro de áreas</h2><table><thead><tr><th>Item</th><th class="num">ha</th><th class="num">%</th></tr></thead><tbody>`;
  let grupo = null;
  for (const q of d.quadro_areas || []) {
    if (q.grupo !== grupo) { grupo = q.grupo; h += `<tr class="grupo"><td colspan="3">${esc(grupo)}</td></tr>`; }
    h += `<tr><td>${esc(q.item)}</td><td class="num">${num(q.area_ha, 4)}</td><td class="num">${num(q.pct, 2)}</td></tr>`;
  }
  h += `</tbody></table>`;

  // Reserva Legal
  h += `<h2>Reserva Legal</h2><div class="caixa">
    <p><strong>${esc(rl.situacao || "")}</strong></p>
    <p>Base de cálculo ${num(rl.base_calculo_ha, 2)} ha · percentual ${num(rl.percentual, 0)}% · mínimo ${num(rl.rl_minima_ha, 4)} ha</p>
    <p>Vegetação nativa fora de APP: ${num(rl.remanescente_fora_app_ha, 2)} ha${rl.usa_art15 ? " · APP computada (art. 15)" : ""}${rl.usa_art67 ? " · regra do art. 67 (até 4 módulos)" : ""}</p>
    ${(rl.composicao_percentual || []).length > 1 ? `<ul>${rl.composicao_percentual.map((c) => `<li>${esc(c.situacao)}: ${num(c.area_ha, 2)} ha a ${num(c.pct, 0)}%</li>`).join("")}</ul>` : ""}
    ${(rl.notas || []).length ? `<ul>${rl.notas.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}
  </div>`;

  // APP
  const tipos = Object.entries(app.por_tipo_ha || {});
  h += `<h2>Áreas de Preservação Permanente</h2><div class="caixa">
    ${tipos.length ? `<table><tbody>${tipos.map(([t, a]) => `<tr><td>${esc(t)}</td><td class="num">${num(a, 4)} ha</td></tr>`).join("")}</tbody></table>` : `<p class="vazio">Nenhuma APP identificada nas bases públicas.</p>`}
    <p>Com vegetação nativa ${num(app.vegetada_ha, 2)} ha · em área consolidada ${num(app.consolidada_em_app_ha, 2)} ha · a recompor (art. 61-A) ${num(app.recompor_61a_ha, 2)} ha${app.recompor_pos_2008_ha ? ` · recomposição integral (uso após 2008) ${num(app.recompor_pos_2008_ha, 2)} ha` : ""}${app.teto_61b_ha != null ? ` · teto do art. 61-B ${num(app.teto_61b_ha, 2)} ha` : ""}</p>
    ${(app.notas || []).length ? `<ul>${app.notas.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}
    ${(app.dispensadas || []).length ? `<p class="dica">Sem APP por lei: ${app.dispensadas.map((x) => esc(typeof x === "string" ? x : x.motivo || JSON.stringify(x))).join("; ")}</p>` : ""}
  </div>`;

  // Sobreposições
  const s = d.sobreposicoes || {};
  h += `<h2>Sobreposições e alertas</h2>`;
  if (s.car?.length) {
    const tot = s.car.reduce((a, x) => a + (x.area_sobreposta_ha || 0), 0);
    h += `<h3>Outros imóveis no CAR (${s.car.length}, ${num(tot, 2)} ha somados)</h3>
      <table><thead><tr><th>Código</th><th class="num">ha</th><th class="num">% do imóvel</th></tr></thead><tbody>
      ${s.car.map((x) => `<tr><td style="word-break:break-all">${esc(x.cod_imovel)}<br><span class="dica">${esc(x.status)} · ${esc(x.tipo)}</span></td><td class="num">${num(x.area_sobreposta_ha, 2)}</td><td class="num">${num(x.pct_do_imovel, 1)}</td></tr>`).join("")}
      </tbody></table><p class="dica">Áreas somadas podem contar duas vezes o mesmo trecho quando os vizinhos também se sobrepõem entre si.</p>`;
  }
  const blocos = [["terras_indigenas", "Terras indígenas"], ["unidades_conservacao", "Unidades de conservação"], ["embargos_ibama", "Embargos do Ibama"], ["prodes_pos_2008", "Desmatamento PRODES após 22/07/2008"]];
  let algum = !!s.car?.length;
  for (const [k, t] of blocos) {
    if (s[k]?.length) { algum = true; h += `<h3>${t}</h3><ul>${s[k].map(itemSobreposicao).join("")}</ul>`; }
  }
  if (!algum) h += `<p class="vazio">Nenhuma sobreposição encontrada nas bases consultadas.</p>`;

  // Relevo
  h += `<h2>Relevo</h2>`;
  h += rel.ok
    ? `<p>Altitude de ${num(rel.altitude_min_m, 0)} a ${num(rel.altitude_max_m, 0)} m · declividade máxima ${num(rel.declividade_max_graus, 1)}° · ${num(rel.pct_area_acima_25_graus, 1)}% da área acima de 25°</p>`
    : `<p class="vazio">Relevo não avaliado (modelo digital de superfície indisponível).</p>`;

  // Servidão sugerida
  if (d.servidao_sugerida?.length) {
    h += `<h2>Servidão administrativa sugerida</h2><ul>${d.servidao_sugerida.map((x) => `<li>${esc(x.descricao || x.tipo || x.nome || "faixa")}${x.area_ha != null ? ` · ${num(x.area_ha, 2)} ha` : ""}</li>`).join("")}</ul>
      <p class="dica">Só entra no cálculo da Reserva Legal depois de confirmada (campo abaixo).</p>`;
  }

  // Parâmetros
  const par = d.parametros || {};
  h += `<h2>Parâmetros do cálculo</h2><div class="caixa">
    <label for="rpArea2008">Área do imóvel em 22/07/2008 (ha)</label>
    <input type="number" id="rpArea2008" step="0.0001" min="0" value="${par.area_2008_ha ?? ""}" placeholder="em branco: ${num(im.area_ha, 2)} ha (área atual)">
    <label for="rpServidao">Servidão administrativa confirmada (ha)</label>
    <input type="number" id="rpServidao" step="0.0001" min="0" value="${par.servidao_confirmada_ha || ""}" placeholder="0">
    <label class="check"><input type="checkbox" id="rpArt15" ${par.permitir_art15 === false ? "" : "checked"}> Permitir computar APP na Reserva Legal (art. 15)</label>
    <div class="linha-botoes"><button type="button" class="btn escuro" id="btnRecalcular">Recalcular</button></div>
  </div>`;

  // Fontes
  const fontes = d.fontes || [];
  const falhas = fontes.filter((f) => f.status === "indisponivel").length;
  h += `<h2>Fontes consultadas</h2>
    ${falhas ? `<p class="erro">${plural(falhas, "fonte não respondeu", "fontes não responderam")}: os itens que dependem delas ficaram como não avaliados nas pendências.</p>` : ""}
    <details><summary>${fontes.length} fontes, com data da consulta</summary><ul class="fontes">
    ${fontes.map((f) => `<li><span class="st ${esc(f.status)}">${esc(ROT_FONTE[f.status] || f.status)}</span> ${esc(f.titulo)} · ${esc(f.orgao)}${f.escala ? ` · ${esc(f.escala)}` : ""}${f.consultado_em ? ` · ${esc(f.consultado_em.slice(0, 10))}` : ""}${f.observacao ? `<br><span class="dica">${esc(f.observacao)}</span>` : ""}</li>`).join("")}
    </ul></details>
    <p class="dica">Gerado em ${esc((d.gerado_em || "").replace("T", " ").slice(0, 16))} UTC · versão ${esc(d.versao)} · regras ${esc(d.regras)} · ${num(d.segundos, 1)} s</p>`;

  $("#abaResumo").innerHTML = h;
  $("#btnRecalcular").onclick = recalcular;
  renderImagens();
}

async function recalcular() {
  const corpo = {
    area_2008_ha: parseFloat($("#rpArea2008").value) || 0,
    servidao_confirmada_ha: parseFloat($("#rpServidao").value) || 0,
    permitir_art15: $("#rpArt15").checked,
  };
  try {
    await postJson(`/processos/${encodeURIComponent(estado.id)}/reprocessar`, corpo);
    acompanhar(estado.id);
  } catch (e) {
    alert(e.message);
  }
}

/* ------------------------------------------------------------------ pendências */

function renderPendencias() {
  const pend = estado.dados.pendencias || [];
  const abertas = pend.filter((p) => p.status !== "feito");
  const bloq = abertas.filter((p) => p.prioridade === "bloqueia").length;
  $("#contPend").textContent = abertas.length || "";
  const f = estado.filtroPend;
  const lista = pend.filter((p) => (f === "todas" ? true : f === "bloqueia" ? p.prioridade === "bloqueia" && p.status !== "feito" : p.status !== "feito"));

  let h = `<div class="pend-topo"><div class="progresso">${pend.length - abertas.length} de ${pend.length} concluídas · ${bloq} bloqueiam o envio</div></div>
    <div class="filtros">
      <button type="button" data-filtro="abertas" class="${f === "abertas" ? "ativo" : ""}">Abertas (${abertas.length})</button>
      <button type="button" data-filtro="bloqueia" class="${f === "bloqueia" ? "ativo" : ""}">Bloqueiam o envio (${bloq})</button>
      <button type="button" data-filtro="todas" class="${f === "todas" ? "ativo" : ""}">Todas (${pend.length})</button>
    </div>`;
  if (!lista.length) h += `<p class="vazio">Nada aqui. ${f !== "todas" ? "Veja a lista completa em Todas." : ""}</p>`;
  let etapa = null;
  for (const p of lista) {
    if (p.etapa !== etapa) { etapa = p.etapa; h += `<div class="etapa-titulo">${esc(etapa)}</div>`; }
    const feito = p.status === "feito";
    const acoes = [];
    if (p.camada && estado.dados.camadas?.some((c) => c.id === p.camada)) acoes.push(botoesMapa(p.camada));
    if (p.id === "sede") acoes.push(acao("data-sede", "1", ICONE.pino, "Marcar a sede no mapa"));
    if (["dados_imovel", "cadastrante", "dominio", "documentos", "informacoes", "area_documental", "rl_averbada"].includes(p.id)) acoes.push(acao("data-irficha", p.etapa, ICONE.editar, "Preencher na ficha"));
    h += `<div class="pend ${esc(p.prioridade)} ${feito ? "feito" : ""}">
      <div class="pend-cab">
        <input type="checkbox" data-pend="${esc(p.id)}" ${feito ? "checked" : ""} title="Marcar como feito" aria-label="Marcar como feito">
        <div>
          <div class="pend-tit">${esc(p.titulo)} <span class="st ${feito ? "feito" : esc(p.prioridade)}">${feito ? "feito" : esc(ROT_PRIOR[p.prioridade] || p.prioridade)}</span></div>
          <div class="pend-mot">${esc(p.motivo)}</div>
        </div>
      </div>
      <details><summary>Passo a passo</summary>
        <ol>${(p.passos || []).map((s) => `<li>${esc(s)}</li>`).join("")}</ol>
        ${p.base_legal ? `<div class="lei">Base: ${esc(p.base_legal)}</div>` : ""}
      </details>
      ${acoes.length ? `<div class="acoes">${acoes.join("")}</div>` : ""}
    </div>`;
  }
  $("#abaPendencias").innerHTML = h;
}

async function salvarFeitos() {
  const feitos = $$("#abaPendencias input[data-pend]").filter((c) => c.checked).map((c) => c.dataset.pend);
  // Mantém os feitos que estão fora do filtro atual.
  const visiveis = new Set($$("#abaPendencias input[data-pend]").map((c) => c.dataset.pend));
  const anteriores = (estado.dados.parametros?.feitos || []).filter((id) => !visiveis.has(id));
  try {
    const r = await postJson(`/processos/${encodeURIComponent(estado.id)}/atualizar`, { feitos: [...anteriores, ...feitos] });
    estado.dados = r.resultado;
    renderTudo();
  } catch (e) {
    alert(e.message);
  }
}

/* ------------------------------------------------------------------ validação */

function chipsSituacao(resumo) {
  return `<div class="chips-sit">${SITUACOES.map((s) => {
    const n = resumo?.[s] ?? 0;
    return `<span class="st ${s}">${n} ${esc(n === 1 ? ROT_SIT[s] : ROT_SIT_N[s])}</span>`;
  }).join("")}</div>`;
}

function itemValidacao(i) {
  const acoes = [];
  if (i.camada && estado.dados.camadas?.some((c) => c.id === i.camada)) acoes.push(botoesMapa(i.camada));
  if (i.pendencia && (estado.dados.pendencias || []).some((p) => p.id === i.pendencia)) acoes.push(acao("data-irpend", i.pendencia, ICONE.lista, "Ver na lista do analista"));
  if (i.id === "area_documental" && i.situacao === "nao_verificavel") acoes.push(acao("data-irficha", "Documentação", ICONE.editar, "Informar na ficha"));
  const passos = i.passos || [];
  return `<div class="pend val ${esc(i.situacao)}">
    <div class="pend-tit">${i.inciso ? `<span class="inciso">${esc(i.inciso)}</span>` : ""}${esc(i.titulo)} <span class="st ${esc(i.situacao)}">${esc(ROT_SIT[i.situacao] || i.situacao)}</span></div>
    <div class="pend-mot">${esc(i.detalhe)}</div>
    ${passos.length || i.base_legal ? `<details><summary>${passos.length ? "O que fazer" : "Base legal"}</summary>
      ${passos.length ? `<ol>${passos.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>` : ""}
      ${i.base_legal ? `<div class="lei">Base: ${esc(i.base_legal)}</div>` : ""}</details>` : ""}
    ${acoes.length ? `<div class="acoes">${acoes.join("")}</div>` : ""}
  </div>`;
}

function listaValidacao(itens) {
  let h = "", grupo = null;
  for (const i of itens) {
    if (i.grupo !== grupo) { grupo = i.grupo; h += `<div class="etapa-titulo">${esc(GRUPOS_VAL[grupo] || grupo)}</div>`; }
    h += itemValidacao(i);
  }
  return h;
}

function fmtDif(v, unidade) {
  if (v == null) return "—";
  const casas = unidade === "n" ? 0 : 2;
  return `${v > 0 ? "+" : ""}${num(v, casas)}`;
}

function formAnalise(cod, rotulo) {
  return `<div class="form-analise">
    <label for="codAnalise">Código do CAR inscrito</label>
    <input id="codAnalise" type="text" spellcheck="false" autocomplete="off" value="${esc(cod || "")}" placeholder="UF-0000000-XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX">
    <div class="linha-botoes"><button type="button" class="btn escuro" id="btnAnalisar">${esc(rotulo)}</button></div>
    <div class="erro" id="erroAnalise" hidden></div>
  </div>`;
}

function renderValidacao() {
  const d = estado.dados;
  const pa = d.pre_analise;
  const an = d.analise;
  const nPend = (pa?.resumo?.pendencia || 0) + (an && !an.erro ? an.resumo?.pendencia || 0 : 0);
  $("#contVal").textContent = nPend || "";
  let h = "";
  if (!pa) {
    $("#abaValidacao").innerHTML = `<p class="vazio">Este processo foi gerado antes da validação existir. Gere de novo para ver a pré-análise: as bases já consultadas estão em cache e o cálculo leva poucos segundos.</p>
      <div class="linha-botoes"><button type="button" class="btn escuro" id="btnPreAnalise">Gerar a pré-análise</button></div>`;
    $("#btnPreAnalise").onclick = async () => {
      try {
        await postJson(`/processos/${encodeURIComponent(estado.id)}/reprocessar`, {});
        estado.abaAtiva = "validacao";
        acompanhar(estado.id);
      } catch (e) {
        alert(e.message);
      }
    };
    return;
  }

  // ---------------------------------------------------- pré-análise
  h += `<h2 style="margin-top:0">Pré-análise</h2>
    <p class="dica">O que a análise automática do SICAR (IN MMA 2/2014, art. 43, incisos I a XI) vai apontar neste pré-cadastro, antes do envio.</p>
    ${chipsSituacao(pa.resumo)}
    <div class="caixa conclusao">${esc(pa.conclusao)}</div>
    ${listaValidacao(pa.itens)}`;

  // ---------------------------------------------------- análise do CAR inscrito
  const sug = (an && an.cod_imovel) || pa.cod_sugerido || "";
  h += `<h2>Análise do CAR inscrito</h2>`;
  if (!an) {
    h += `<div class="caixa">
      <p>Baixa da consulta pública do CAR o que já foi declarado (vegetação nativa, área consolidada, APP, hidrografia, Reserva Legal, servidão) e compara com a referência calculada aqui, como na análise dinamizada. Mostra também a situação da análise, as retificações e as sobreposições que o próprio SICAR calculou.</p>
      ${sug ? "" : `<p class="dica">Nenhum CAR inscrito coincide com este perímetro. Informe o código de um CAR que cubra a maior parte dele.</p>`}
      ${formAnalise(sug, "Cruzar com o SICAR")}
    </div>`;
  } else if (an.erro) {
    h += `<div class="caixa"><p class="erro">${esc(an.erro)}</p>${formAnalise(sug, "Tentar de novo")}</div>`;
  } else {
    const s = an.situacao || {};
    h += `<div class="caixa">
      <p><strong>${esc(an.cod_imovel)}</strong></p>
      <p>${esc(s.tipo || "")} · ${esc(s.status || "situação ?")}${s.situacao_analise ? ` · ${esc(s.situacao_analise)}` : ""}</p>
      <p class="dica">Inscrito em ${esc(s.inscrito_em || "?")}${s.atualizado_em ? ` · atualizado em ${esc(s.atualizado_em)}` : ""} · ${plural(s.retificacoes ?? 0, "retificação", "retificações")} · área declarada ${num(s.area_declarada_ha, 2)} ha · ${num(s.modulos_fiscais, 2)} módulos fiscais</p>
      ${an.mesmo_perimetro ? "" : `<p class="dica">Perímetro diferente do deste processo: a comparação vale para a parte comum.</p>`}
    </div>
    ${chipsSituacao(an.resumo)}
    <div class="caixa conclusao">${esc(an.conclusao)}</div>`;

    h += `<h3>Quadro comparativo</h3>
      <table class="quadro-val"><thead><tr><th>Item</th><th class="num">Declarado</th><th class="num">Referência</th><th class="num">Diferença</th></tr></thead><tbody>
      ${(an.quadro || []).map((q) => {
        const casas = q.unidade === "n" ? 0 : 2;
        return `<tr><td>${esc(q.item)}${q.nota ? `<br><span class="dica">${esc(q.nota)}</span>` : ""}</td>
          <td class="num">${q.declarado == null ? "—" : num(q.declarado, casas)}</td>
          <td class="num">${q.referencia == null ? "—" : num(q.referencia, casas)}</td>
          <td class="num">${fmtDif(q.diferenca, q.unidade)}</td></tr>`;
      }).join("")}
      </tbody></table>
      <p class="dica">Áreas em hectares. Referência: o que o CAR Fluxo calculou com as bases públicas (PRODES, IBGE, Copernicus) e a Lei 12.651/2012. Diferenças abaixo de ${num(an.tolerancias?.area_min_ha, 2)} ha ou ${num(an.tolerancias?.area_min_pct, 1)}% da área não geram apontamento.</p>`;

    h += listaValidacao(an.itens);

    const hist = an.historico || [];
    if (hist.length) {
      h += `<h3>Versões anteriores no SICAR</h3><table><thead><tr><th>Data</th><th class="num">Área (ha)</th><th class="num">Módulos</th><th>Situação</th></tr></thead><tbody>
        ${hist.map((v) => `<tr><td>${esc(v.data || "?")}</td><td class="num">${num(v.area_ha, 2)}</td><td class="num">${num(v.modulos_fiscais, 2)}</td><td>${esc(v.status || "")}</td></tr>`).join("")}
        </tbody></table>`;
    }
    const temas = Object.entries(an.temas_declarados || {});
    h += `<details class="temas"><summary>${plural(temas.length, "tema declarado", "temas declarados")} na consulta pública</summary>
      <ul>${temas.map(([t, n]) => `<li>${esc(t.replace(/_/g, " "))}: ${plural(n, "feição", "feições")}</li>`).join("")}</ul>
      ${(an.falhas || []).length ? `<p class="erro">Não responderam: ${esc(an.falhas.join(", "))}.</p>` : ""}
      <p class="dica">Consulta em ${esc((an.gerada_em || "").replace("T", " ").slice(0, 16))} UTC. As camadas "Declarado no SICAR" e "Divergências da análise" estão na aba Camadas e no pacote (pasta conferencia, prefixo anl_).</p>
    </details>`;
    h += `<details class="refazer"><summary>Analisar outro código</summary>${formAnalise(sug, "Cruzar com o SICAR")}</details>`;
  }

  $("#abaValidacao").innerHTML = h;
  const btn = $("#btnAnalisar");
  if (btn) btn.onclick = analisarCar;
  const campo = $("#codAnalise");
  if (campo) campo.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); analisarCar(); } });
}

async function analisarCar() {
  const btn = $("#btnAnalisar");
  const erro = $("#erroAnalise");
  erro.hidden = true;
  btn.disabled = true;
  btn.textContent = "Conferindo o código no SICAR...";
  try {
    await postJson(`/processos/${encodeURIComponent(estado.id)}/analisar`, { cod_imovel: $("#codAnalise").value.trim() || null });
    estado.abaAtiva = "validacao";
    acompanhar(estado.id);
  } catch (e) {
    erro.textContent = e.message;
    erro.hidden = false;
    btn.disabled = false;
    btn.textContent = "Cruzar com o SICAR";
  }
}

function irParaPendencia(id) {
  estado.filtroPend = "todas";
  renderPendencias();
  trocarAba("pendencias");
  const alvo = $(`#abaPendencias input[data-pend="${CSS.escape(id)}"]`)?.closest(".pend");
  if (alvo) {
    alvo.scrollIntoView({ behavior: "smooth", block: "start" });
    alvo.classList.add("destaque");
    setTimeout(() => alvo.classList.remove("destaque"), 1600);
  }
}

/* ------------------------------------------------------------------ ficha */

function inputCampo(c) {
  const v = c.estado === "informado" ? c.valor ?? "" : "";
  const tipo = TIPO_CAMPO[c.chave] || "text";
  const id = `fc_${c.chave}`;
  if (tipo === "textarea") return `<textarea id="${id}" data-chave="${esc(c.chave)}" rows="2">${esc(v)}</textarea>`;
  if (tipo === "select") {
    const ops = ["", "Sim", "Não", "Ainda não decidido"];
    return `<select id="${id}" data-chave="${esc(c.chave)}">${ops.map((o) => `<option ${o === v ? "selected" : ""} value="${esc(o)}">${o || "—"}</option>`).join("")}</select>`;
  }
  return `<input id="${id}" type="${tipo}" ${tipo === "number" ? 'step="0.0001"' : ""} data-chave="${esc(c.chave)}" value="${esc(v)}">`;
}

function renderFicha() {
  const cad = estado.dados.cadastro || { campos: [], resumo: {} };
  const r = cad.resumo || {};
  let h = `<div class="ficha-topo"><div><strong>${num(r.pct_preenchido, 0)}% preenchido</strong><div class="dica">${r.automatico || 0} automáticos · ${r.informado || 0} informados · ${r.conferir || 0} a conferir · ${r.preencher || 0} a preencher</div></div>
    ${acao("data-sede", "1", ICONE.pino, "Marcar a sede no mapa")}</div>
    <p class="dica">Os campos com caixa são dados que só o analista tem. O que vier das bases públicas aparece com a fonte.</p>`;
  const abas = [...ABAS_FICHA, ...new Set(cad.campos.map((c) => c.aba).filter((a) => !ABAS_FICHA.includes(a)))];
  for (const aba of abas) {
    const campos = cad.campos.filter((c) => c.aba === aba);
    if (!campos.length) continue;
    h += `<div class="ficha-aba" data-fichaaba="${esc(aba)}"><h2>${esc(aba)}</h2>`;
    for (const c of campos) {
      const badge = `<span class="st ${esc(c.estado)}">${esc(ROT_ESTADO[c.estado] || c.estado)}</span>`;
      if (c.chave) {
        h += `<div class="campo"><label class="nome" for="fc_${esc(c.chave)}" style="margin:0;font-weight:400">${esc(c.campo)} ${badge}</label>${inputCampo(c)}${c.obs ? `<div class="obs">${esc(c.obs)}</div>` : ""}</div>`;
      } else {
        const val = c.valor == null || c.valor === "" ? "—" : typeof c.valor === "number" ? numLivre(c.valor) : c.valor;
        h += `<div class="campo"><div class="nome"><span>${esc(c.campo)}</span>${badge}</div><div class="valor">${esc(val)}</div>
          ${c.fonte || c.obs ? `<div class="obs">${c.fonte ? `Fonte: ${esc(c.fonte)}` : ""}${c.fonte && c.obs ? " · " : ""}${c.obs ? esc(c.obs) : ""}</div>` : ""}</div>`;
      }
    }
    h += `</div>`;
  }
  h += `<div class="salvar-barra"><button type="button" class="btn escuro" id="btnSalvarFicha">Salvar dados da ficha</button><span class="msg" id="msgFicha"></span></div>`;
  $("#abaFicha").innerHTML = h;
  $("#btnSalvarFicha").onclick = salvarFicha;
}

async function salvarFicha() {
  const cadastro = {};
  for (const el of $$("#abaFicha [data-chave]")) cadastro[el.dataset.chave] = el.value.trim();
  const msg = $("#msgFicha");
  msg.textContent = "Salvando...";
  try {
    const r = await postJson(`/processos/${encodeURIComponent(estado.id)}/atualizar`, { cadastro });
    estado.dados = r.resultado;
    const rolagem = $("#painel").scrollTop;
    renderTudo();
    $("#painel").scrollTop = rolagem;
    $("#msgFicha").textContent = "Salvo. Ficha, pendências e pacote atualizados.";
  } catch (e) {
    msg.textContent = e.message;
  }
}

function irParaFicha(etapa) {
  trocarAba("ficha");
  const alvo = $(`#abaFicha [data-fichaaba="${CSS.escape(etapa)}"]`);
  if (alvo) alvo.scrollIntoView({ behavior: "smooth", block: "start" });
}

/* ------------------------------------------------------------------ sede */

function iniciarSede() {
  definirModo("sede");
}

async function marcarSede(lnglat) {
  definirModo(null);
  avisoMapa("Gravando a sede...");
  try {
    const r = await postJson(`/processos/${encodeURIComponent(estado.id)}/atualizar`, { sede: lnglat.map((x) => +x.toFixed(7)) });
    estado.dados = r.resultado;
    renderTudo();
    await montarCamadasNoMapa(false);
    avisoMapa("Sede gravada.");
    setTimeout(() => avisoMapa(""), 1800);
  } catch (e) {
    avisoMapa("");
    alert(e.message);
  }
}

/* ------------------------------------------------------------------ camadas */

function renderCamadas() {
  const cams = estado.dados.camadas || [];
  const grupos = [...new Set(cams.map((c) => c.grupo))];
  let h = `<p class="dica">As camadas com nome do SICAR vão para a aba Geo do módulo. As de conferência servem para revisar o cálculo e não são importadas: o SICAR gera a APP sozinho a partir das feições de água.</p>`;
  for (const g of grupos) {
    h += `<div class="grupo-camadas"><h3>${esc(g)}</h3>`;
    for (const c of cams.filter((x) => x.grupo === g)) {
      const vis = estado.visiveis[c.id] ?? visivelPadrao(c);
      const amostra = c.tipo === "LineString" ? "linha" : c.tipo === "Point" ? "ponto" : "";
      const cor = c.id === "area_imovel" ? "#ffd43b" : c.cor;
      const medida = c.tipo === "Polygon" ? `${num(c.area_ha, 4)} ha` : c.tipo === "LineString" ? `${num(c.comprimento_m, 0)} m` : plural(c.n, "ponto", "pontos");
      h += `<div class="camada">
        <input type="checkbox" data-cam="${esc(c.id)}" ${vis ? "checked" : ""} aria-label="Mostrar ${esc(c.titulo)}">
        <span class="amostra ${amostra}" style="background:${esc(cor)}"></span>
        <div class="info">
          <div class="nome">${esc(c.titulo)} <span class="st ${esc(c.status)}">${esc(ROT_STATUS[c.status] || c.status)}</span></div>
          <div class="det">${medida}${c.sicar ? ` · SICAR: ${esc(c.sicar)}` : ""}</div>
          ${c.nota ? `<div class="det">${esc(c.nota)}</div>` : ""}
          <button type="button" class="zoom" data-zoomcam="${esc(c.id)}">aproximar</button>
        </div>
      </div>`;
    }
    h += `</div>`;
  }
  $("#abaCamadas").innerHTML = h;
}

/* ------------------------------------------------------------------ arquivos */

function renderArquivos() {
  const d = estado.dados;
  const base = `${API}/processos/${encodeURIComponent(estado.id)}/arquivos/`;
  const a = d.arquivos || { sicar: [], kml: [], conferencia: [] };
  const link = (rel, nome, desc) => `<a href="${base}${rel.split("/").map(encodeURIComponent).join("/")}" ${rel.endsWith(".html") ? 'target="_blank" rel="noopener"' : "download"}>${esc(nome)}<span>${esc(desc)}</span></a>`;
  let h = `<div class="arquivos">
    <h2 style="margin-top:0">Pacote</h2>
    ${link(`car_fluxo_${estado.id}.zip`, "Pacote completo (.zip)", "tudo abaixo")}
    ${link("ficha.html", "Ficha do cadastro", "abre no navegador; imprima em PDF")}
    ${link("revisao.gpkg", "GeoPackage de revisão", "todas as camadas, para o QGIS")}
    ${link("resultado.json", "Resultado em JSON", "números, fontes e pendências")}
    <h2>Para importar no SICAR (shapefile)</h2>
    <p class="dica">No módulo de cadastro, aba Geo: importe cada arquivo na feição de mesmo nome, na ordem dos números. Todos em SIRGAS 2000 geográfico (EPSG:4674).</p>
    ${a.sicar.map((f) => link(`sicar/${f}`, f, "shapefile")).join("") || '<p class="vazio">Nenhum.</p>'}
    <h2>As mesmas feições em KML</h2>
    ${a.kml.map((f) => link(`kml/${f}`, f, "KML")).join("") || '<p class="vazio">Nenhum.</p>'}
    ${a.imagens?.length ? `<h2>Imagens Landsat de 2008 e atual</h2><p class="dica">GeoTIFF de 30 m, para abrir no QGIS.</p>
    ${a.imagens.map((f) => link(`imagens/${f}`, f, "GeoTIFF")).join("")}` : ""}
    <h2>Só para conferência</h2>
    ${a.conferencia.map((f) => link(`conferencia/${f}`, f, "shapefile")).join("") || '<p class="vazio">Nenhum.</p>'}
  </div>`;
  $("#abaArquivos").innerHTML = h;
}

/* ------------------------------------------------------------------ tema */

function aplicarTema(tema) {
  document.documentElement.setAttribute("data-tema", tema);
  try { localStorage.setItem("carfluxo-tema", tema); } catch { /* armazenamento bloqueado: vale só nesta aba */ }
  const outro = tema === "escuro" ? "claro" : "escuro";
  $("#btnTemaRot").textContent = outro === "escuro" ? "Escuro" : "Claro";
  $("#btnTema").setAttribute("aria-label", `Mudar para o tema ${outro}`);
  $("#btnTema").title = `Mudar para o tema ${outro}`;
}
aplicarTema(document.documentElement.getAttribute("data-tema") === "escuro" ? "escuro" : "claro");
$("#btnTema").onclick = () => aplicarTema(document.documentElement.getAttribute("data-tema") === "escuro" ? "claro" : "escuro");

/* ------------------------------------------------------------------ eventos */

$$(".seletor button").forEach((b) => (b.onclick = () => escolherMetodo(b.dataset.metodo)));
$$(".abas button").forEach((b) => (b.onclick = () => trocarAba(b.dataset.aba)));
$("#btnGerar").onclick = gerar;
$("#legendaCab").onclick = () => { estado.legendaAberta = !estado.legendaAberta; renderLegenda(); };
$("#btnDesfazer").onclick = () => { estado.vertices.pop(); atualizarDesenho(); };
$("#btnLimpar").onclick = () => { estado.vertices = []; atualizarDesenho(); };
$("#btnVoltar").onclick = () => { history.replaceState(null, "", location.pathname); mostrarTela("entrada"); };
$("#btnNovo").onclick = () => {
  clearInterval(estado.timer);
  for (const ids of Object.values(estado.camadasMapa)) for (const id of ids) if (mapa.getLayer(id)) mapa.removeLayer(id);
  estado.camadasMapa = {};
  estado.id = null;
  estado.dados = null;
  estado.visiveis = {};
  estado.abaAtiva = "resumo";
  history.replaceState(null, "", location.pathname);
  mostrarTela("entrada");
};
$("#btnIr").onclick = () => {
  const m = $("#busca").value.match(/-?\d+(?:[.,]\d+)?/g);
  if (!m || m.length < 2) return;
  let [a, b] = m.slice(0, 2).map((x) => parseFloat(x.replace(",", ".")));
  if (a < -35 || a > 6) [a, b] = [b, a]; // veio longitude, latitude
  mapa.flyTo({ center: [b, a], zoom: 15 });
};
$("#busca").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#btnIr").click(); });
$("#txtCodigo").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); gerar(); } });

$("#painel").addEventListener("click", (e) => {
  const t = e.target.closest("button");
  if (!t) return;
  if (t.dataset.filtro) { estado.filtroPend = t.dataset.filtro; renderPendencias(); }
  else if (t.dataset.vercam) alternarCamada(t.dataset.vercam);
  else if (t.dataset.zoomcam) { mostrarCamada(t.dataset.zoomcam, true); aproximarCamada(t.dataset.zoomcam); }
  else if (t.dataset.sede) iniciarSede();
  else if (t.dataset.irficha) irParaFicha(t.dataset.irficha);
  else if (t.dataset.irpend) irParaPendencia(t.dataset.irpend);
});
$("#painel").addEventListener("change", (e) => {
  const t = e.target;
  if (t.dataset.pend) salvarFeitos();
  else if (t.dataset.cam) mostrarCamada(t.dataset.cam, t.checked);
});

(async function iniciar() {
  try {
    const ex = await api("/exemplos");
    $("#exemplos").innerHTML = ex.map((x) => `<button type="button" data-codigo="${esc(x.codigo)}">Exemplo: ${esc(x.rotulo)}</button>`).join("");
    $$("#exemplos button").forEach((b) => (b.onclick = () => { $("#txtCodigo").value = b.dataset.codigo; }));
  } catch { /* sem exemplos */ }
  const p = new URLSearchParams(location.search).get("p");
  if (p) acompanhar(p);
  else mostrarTela("entrada");
})();
