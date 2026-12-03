/**
 * Application entry: globe, company chips, filters and panel data flow.
 * globe.gl is loaded as a UMD global by index.html; this file is an ES module.
 */

import { api } from "./api.js";
import { Panel } from "./panel.js";
import {
  CATEGORY_LABELS,
  KIND_COLORS,
  SENTIMENT_COLORS,
  SENTIMENT_LABELS,
  formatRelative,
  initFilters,
  renderLegend,
  windowStartIso,
} from "./filters.js";

const ALL_TICKERS = "__all__";
const EARTH_TEXTURE = "https://unpkg.com/three-globe/example/img/earth-night.jpg";
const TOPOLOGY_TEXTURE = "https://unpkg.com/three-globe/example/img/earth-topology.png";
const PRICE_REFRESH_MS = 60_000;
const EVENTS_REFRESH_MS = 300_000;

const state = {
  companies: [],
  ticker: null,
  company: null,
  locations: [],
  events: [],
  filters: { category: "", window: "7d" },
  selected: null,
  latest: null,
  history: null,
  sentiment: null,
  feed: null,
  priceRange: "3m",
  impact: null,
  related: [],
  suggestions: [],
  loading: false,
  refreshing: false,
  requestSeq: 0,
  rotationTimer: null,
  autoRotateEnabled: !window.matchMedia("(prefers-reduced-motion: reduce)").matches,
};

let globe = null;
let panel = null;
let filtersControl = null;

const escapeMap = {
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
};

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => escapeMap[character]);
}

function shortLabel(value, maxLength = 23) {
  const text = String(value || "");
  return text.length > maxLength ? `${text.slice(0, maxLength - 1)}…` : text;
}

function colorWithAlpha(hex, alpha) {
  const clean = String(hex || "").replace("#", "");
  if (clean.length !== 6) return `rgba(147, 164, 186, ${alpha})`;
  return `rgba(${parseInt(clean.slice(0, 2), 16)}, ${parseInt(clean.slice(2, 4), 16)}, ${parseInt(clean.slice(4, 6), 16)}, ${alpha})`;
}

/* --------------------------------------------------------------------------
   Boot
   -------------------------------------------------------------------------- */

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}

async function init() {
  try {
    if (typeof window.Globe !== "function") {
      throw new Error(
        "A biblioteca globe.gl não foi carregada. Verifica a ligação à Internet ou o CDN da unpkg."
      );
    }

    setupGlobe();

    panel = new Panel({
      onSelectEvent: selectEvent,
      onRangeChange: handleRangeChange,
      onAddCompany: handleAddCompany,
      onToast: showToast,
    });

    filtersControl = initFilters((active) => {
      state.filters = active;
      refreshEvents();
    });
    state.filters = filtersControl.get();
    renderLegend(document.getElementById("legend"));
    bindUi();

    await loadCompanies();
    startTimers();
  } catch (error) {
    console.error(error);
    showBootError(error);
  }
}

/* --------------------------------------------------------------------------
   Globe
   -------------------------------------------------------------------------- */

function setupGlobe() {
  const container = document.getElementById("globe");
  globe = window.Globe()(container);

  globe
    .globeImageUrl(EARTH_TEXTURE)
    .bumpImageUrl(TOPOLOGY_TEXTURE)
    .backgroundColor("#05070d")
    .showAtmosphere(true)
    .atmosphereColor("#59c7ff")
    .atmosphereAltitude(0.17)
    .pointsMerge(false)
    .pointLat((point) => point.lat)
    .pointLng((point) => point.lng)
    .pointColor((point) => point.color)
    .pointAltitude((point) => point.altitude)
    .pointRadius((point) => point.radius)
    .pointLabel((point) => point.tooltip)
    .onPointClick((point) => {
      const event = point?.event || point;
      if (event?.id) selectEvent(event);
    })
    .labelsData([])
    .labelLat((location) => location.lat)
    .labelLng((location) => location.lon)
    .labelText((location) => location.label)
    .labelSize((location) => (location.kind === "headquarters" ? 0.72 : 0.5))
    .labelDotRadius((location) => (location.kind === "headquarters" ? 0.4 : 0.24))
    .labelColor((location) => location.color)
    .labelResolution(2)
    .labelAltitude(0.007)
    .onLabelClick((location) => selectLocation(location))
    .arcsData([])
    .arcStartLat((arc) => arc.startLat)
    .arcStartLng((arc) => arc.startLng)
    .arcEndLat((arc) => arc.endLat)
    .arcEndLng((arc) => arc.endLng)
    .arcColor((arc) => [colorWithAlpha(arc.color, 0.06), colorWithAlpha(arc.color, 0.62)])
    .arcDashLength(0.3)
    .arcDashGap(1.5)
    .arcDashAnimateTime(4800)
    .arcStroke(0.28)
    .arcAltitudeAutoScale(0.35);

  const controls = globe.controls();
  controls.autoRotate = state.autoRotateEnabled;
  controls.autoRotateSpeed = 0.32;
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;

  globe.pointOfView({ lat: 20, lng: 8, altitude: 2.3 }, 0);
  resizeGlobe();

  container.addEventListener("pointerdown", () => pauseRotation(8000), { passive: true });
  container.addEventListener("wheel", () => pauseRotation(8000), { passive: true });

  if ("ResizeObserver" in window) {
    const observer = new ResizeObserver(() => resizeGlobe());
    observer.observe(container);
  }
  window.addEventListener("resize", resizeGlobe);
}

function resizeGlobe() {
  if (!globe) return;
  const container = document.getElementById("globe");
  if (!container) return;
  globe.width(container.clientWidth).height(container.clientHeight);
}

function pauseRotation(delay = 8000) {
  if (!globe || !state.autoRotateEnabled) return;
  const controls = globe.controls();
  controls.autoRotate = false;
  clearTimeout(state.rotationTimer);
  state.rotationTimer = window.setTimeout(() => {
    if (state.autoRotateEnabled) globe.controls().autoRotate = true;
  }, delay);
}

function applyGlobeData() {
  if (!globe) return;

  const locations = state.locations.map((location) => ({
    ...location,
    color: KIND_COLORS[location.kind] || "#93a4ba",
    label: shortLabel(location.name),
  }));
  globe.labelsData(locations);

  const points = state.events
    .filter(
      (event) =>
        Number.isFinite(Number(event.lat)) && Number.isFinite(Number(event.lon))
    )
    .map((event) => {
      const relevance = Math.max(0, Math.min(1, Number(event.relevance) || 0));
      const sentimentColor =
        SENTIMENT_COLORS[event.sentiment_label] || SENTIMENT_COLORS.neutral;
      return {
        ...event,
        lat: Number(event.lat),
        lng: Number(event.lon),
        color: brightenColor(sentimentColor, relevance),
        altitude: 0.006 + relevance * 0.05,
        radius: 0.15 + relevance * 0.5,
        tooltip: buildEventTooltip(event),
      };
    });
  globe.pointsData(points);
  globe.arcsData(buildArcs());
}

function brightenColor(hex, relevance) {
  const clean = String(hex || "").replace("#", "");
  if (clean.length !== 6) return "#93a4ba";
  const mix = 0.12 + Math.max(0, Math.min(1, relevance)) * 0.3;
  const channels = [0, 2, 4].map((offset) => {
    const value = parseInt(clean.slice(offset, offset + 2), 16);
    return Math.round(value + (255 - value) * mix);
  });
  return `rgb(${channels.join(", ")})`;
}

function buildEventTooltip(event) {
  const color = SENTIMENT_COLORS[event.sentiment_label] || SENTIMENT_COLORS.neutral;
  const relevance = Math.round((Number(event.relevance) || 0) * 100);
  const category = CATEGORY_LABELS[event.category] || "Outros";
  return `<div style="max-width:270px;font:11px Inter,sans-serif;line-height:1.45;color:#e9eff9;padding:2px 3px">
    <strong>${escapeHtml(event.title)}</strong><br>
    <span style="color:${color}">●</span> ${escapeHtml(category)} · ${relevance}% relevância<br>
    <span style="color:#8698b1">${escapeHtml(event.source || "fonte")} · ${escapeHtml(formatRelative(event.published_at))}</span>
  </div>`;
}

function buildArcs() {
  const groups = new Map();
  state.locations.forEach((location) => {
    if (!location.company_ticker) return;
    if (!groups.has(location.company_ticker)) groups.set(location.company_ticker, []);
    groups.get(location.company_ticker).push(location);
  });

  const arcs = [];
  groups.forEach((locations) => {
    const headquarters =
      locations.find((location) => location.kind === "headquarters") || locations[0];
    if (!headquarters) return;
    locations.forEach((location) => {
      if (location === headquarters) return;
      arcs.push({
        startLat: headquarters.lat,
        startLng: headquarters.lon,
        endLat: location.lat,
        endLng: location.lon,
        color: KIND_COLORS[location.kind] || "#6ee7ff",
      });
    });
  });
  return arcs;
}

function flyTo(lat, lng, altitude = 1.5) {
  if (!globe || !Number.isFinite(Number(lat)) || !Number.isFinite(Number(lng))) return;
  globe.pointOfView({ lat: Number(lat), lng: Number(lng), altitude }, 950);
  pauseRotation(15000);
}

/* --------------------------------------------------------------------------
   Companies and panel
   -------------------------------------------------------------------------- */

async function loadCompanies() {
  const companies = await api.getCompanies();
  state.companies = Array.isArray(companies) ? companies : [];
  renderChips();
  hideBoot();

  if (!state.companies.length) {
    await chooseTicker(ALL_TICKERS, true);
    return;
  }
  const preferred =
    state.companies.find((company) => company.ticker === "NVDA") || state.companies[0];
  await chooseTicker(preferred.ticker, true);
}

function renderChips() {
  const container = document.getElementById("company-chips");
  if (!container) return;
  container.replaceChildren();

  const entries = [
    { ticker: ALL_TICKERS, label: "Todas", title: "Todas as empresas", all: true },
    ...state.companies.map((company) => ({
      ticker: company.ticker,
      label: company.ticker,
      title: company.name,
      all: false,
    })),
  ];

  entries.forEach((entry) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `chip${entry.all ? " chip-all" : ""}`;
    button.dataset.ticker = entry.ticker;
    button.textContent = entry.label;
    button.title = entry.title;
    button.setAttribute("aria-pressed", "false");
    button.addEventListener("click", () => chooseTicker(entry.ticker));
    container.appendChild(button);
  });
  updateChipState();
}

function updateChipState() {
  const active = state.ticker || ALL_TICKERS;
  document.querySelectorAll("#company-chips .chip").forEach((chip) => {
    chip.setAttribute("aria-pressed", String(chip.dataset.ticker === active));
  });
}

async function chooseTicker(ticker, force = false) {
  const nextTicker = ticker === ALL_TICKERS ? null : ticker;
  if (!force && state.ticker === nextTicker && (state.company || state.loading)) {
    return;
  }
  state.ticker = nextTicker;
  state.selected = null;
  updateChipState();

  if (nextTicker === null) {
    await loadAllMode();
  } else {
    await loadCompany(nextTicker);
  }
}

async function loadCompany(ticker) {
  const seq = ++state.requestSeq;
  state.loading = true;
  state.company = null;
  state.locations = [];
  state.events = [];
  state.latest = null;
  state.history = null;
  state.sentiment = null;
  state.feed = null;
  state.impact = null;
  state.related = [];
  state.suggestions = [];
  // Remove the previous company's points immediately so a slow request cannot
  // leave stale labels/news floating over the new selection.
  applyGlobeData();

  const meta = state.companies.find((company) => company.ticker === ticker);
  panel.renderLoading(meta?.name || ticker, "A carregar preços, notícias e locais…");
  setFeedStatus("A carregar dados da empresa…", "loading");

  try {
    const detail = await api.getCompany(ticker);
    if (seq !== state.requestSeq) return;
    state.company = detail;
    state.locations = (detail.locations || []).map((location) => ({
      ...location,
      company_ticker: detail.ticker,
      company_name: detail.name,
    }));

    const [eventsResult, sentimentResult] = await Promise.allSettled([
      fetchEventList(),
      api.getSentiment(ticker),
    ]);
    if (seq !== state.requestSeq) return;

    state.events =
      eventsResult.status === "fulfilled" && Array.isArray(eventsResult.value?.items)
        ? eventsResult.value.items
        : [];
    state.sentiment =
      sentimentResult.status === "fulfilled" ? sentimentResult.value : null;
    state.feed =
      eventsResult.status === "fulfilled"
        ? eventsResult.value?.feed || null
        : null;

    panel.renderCompanyMode(detail, {
      latest: null,
      history: null,
      range: state.priceRange,
      sentiment: state.sentiment,
      events: state.events,
      impact: null,
      feed: state.feed,
    });
    applyGlobeData();
    setFeedStatus(
      feedStatusLabel(state.events.length, detail.ticker, state.feed),
      feedStatusTone(state.feed)
    );

    void loadPrices(ticker, seq);
    void loadImpact(ticker, seq);
    void loadRelated(ticker, seq);

    if (eventsResult.status === "rejected") {
      showToast("Não foi possível carregar as notícias agora.", "error");
    }
  } catch (error) {
    if (seq === state.requestSeq) {
      panel.renderError(error.message);
      setFeedStatus("Falha ao carregar a empresa", "error");
      showToast(error.message, "error");
    }
  } finally {
    if (seq === state.requestSeq) state.loading = false;
  }
}

async function loadAllMode() {
  const seq = ++state.requestSeq;
  state.loading = true;
  state.company = null;
  state.locations = [];
  state.events = [];
  state.latest = null;
  state.history = null;
  state.sentiment = null;
  state.feed = null;
  state.impact = null;
  state.related = [];
  state.suggestions = [];
  state.selected = null;
  applyGlobeData();

  panel.renderLoading("Todas as empresas", "A carregar locais e notícias…");
  setFeedStatus("A carregar a visão global…", "loading");

  try {
    const [eventsResult, locationResults] = await Promise.all([
      fetchEventList().catch(() => null),
      Promise.allSettled(
        state.companies.map(async (company) => {
          const locations = await api.getLocations(company.ticker);
          return (locations || []).map((location) => ({
            ...location,
            company_ticker: company.ticker,
            company_name: company.name,
          }));
        })
      ),
    ]);
    if (seq !== state.requestSeq) return;

    state.locations = locationResults
      .filter((result) => result.status === "fulfilled")
      .flatMap((result) => result.value);
    state.events = eventsResult?.items || [];

    panel.renderAllMode(state.companies, state.events);
    applyGlobeData();
    setFeedStatus(
      `${state.companies.length} empresas · ${state.events.length} eventos`,
      "ok"
    );
  } catch (error) {
    if (seq === state.requestSeq) {
      panel.renderError(error.message);
      setFeedStatus("Falha ao carregar a visão global", "error");
    }
  } finally {
    if (seq === state.requestSeq) state.loading = false;
  }
}

async function loadPrices(ticker, seq) {
  const requestedRange = state.priceRange;
  const [latestResult, historyResult] = await Promise.allSettled([
    api.getLatestPrice(ticker),
    api.getPriceHistory(ticker, state.priceRange),
  ]);
  if (seq !== state.requestSeq || state.ticker !== ticker) return;

  state.latest =
    latestResult.status === "fulfilled"
      ? latestResult.value
      : {
          ticker,
          price: null,
          error: "Não foi possível obter a cotação neste momento.",
        };
  if (state.priceRange !== requestedRange) {
    // A range change started while this request was in flight. Keep the new
    // quote visible, but only reuse history that belongs to the active range;
    // the range handler owns the chart response for the new interval.
    const activeHistory =
      state.history?.range === state.priceRange ? state.history : null;
    panel.updatePrice({
      latest: state.latest,
      history: activeHistory,
      range: state.priceRange,
    });
    return;
  }
  state.history = historyResult.status === "fulfilled" ? historyResult.value : null;
  panel.updatePrice({
    latest: state.latest,
    history: state.history,
    range: state.priceRange,
  });

  const errors = [latestResult, historyResult]
    .filter((result) => result.status === "rejected")
    .map((result) => result.reason?.message)
    .filter(Boolean);
  if (errors.length) showToast(`Preços: ${errors[0]}`, "info");
}

async function loadImpact(ticker, seq) {
  try {
    const impact = await api.getImpact(ticker);
    if (seq !== state.requestSeq) return;
    state.impact = impact;
    panel.updateImpact(impact);
  } catch (error) {
    if (seq !== state.requestSeq) return;
    panel.updateImpact({
      results: [],
      message: "Não foi possível calcular o impacto histórico agora.",
      benchmark: "^GSPC",
      limitations: [],
    });
    console.warn("Impact endpoint failed", error);
  }
}

async function loadRelated(ticker, seq) {
  const [relatedResult, suggestionsResult] = await Promise.allSettled([
    api.getRelated(ticker),
    api.getSuggestions(ticker),
  ]);
  if (seq !== state.requestSeq) return;
  state.related =
    relatedResult.status === "fulfilled" ? relatedResult.value?.items || [] : [];
  state.suggestions =
    suggestionsResult.status === "fulfilled"
      ? suggestionsResult.value?.items || []
      : [];
  panel.updateRelated(state.related, state.suggestions);
}

/* --------------------------------------------------------------------------
   Selection
   -------------------------------------------------------------------------- */

function revealPanelForSelection() {
  if (!window.matchMedia("(max-width: 860px)").matches) return;
  setPanelCollapsed(false);
}

function selectEvent(event) {
  if (!event) return;
  state.selected = { type: "event", data: event };
  panel.renderSelection(state.selected);
  revealPanelForSelection();
  panel.scrollToSelection();
  if (Number.isFinite(Number(event.lon))) {
    flyTo(event.lat, event.lon);
  }
}

function selectLocation(location) {
  if (!location) return;
  state.selected = { type: "location", data: location };
  panel.renderSelection(state.selected);
  panel.markSelectedEvent(null);
  revealPanelForSelection();
  panel.scrollToSelection();
  flyTo(location.lat, location.lon, 1.35);
}

/* --------------------------------------------------------------------------
   Events filter / refresh
   -------------------------------------------------------------------------- */

async function fetchEventList() {
  const params = {
    limit: 300,
    from: windowStartIso(state.filters.window),
  };
  if (state.ticker) params.ticker = state.ticker;
  if (state.filters.category) params.category = state.filters.category;
  return api.getEvents(params);
}

async function refreshEvents() {
  if (state.loading) return;
  setFeedStatus("A atualizar notícias…", "loading");
  try {
    const response = await fetchEventList();
    state.events = response?.items || [];
    state.feed = response?.feed || null;

    if (
      state.selected?.type === "event" &&
      !state.events.some(
        (event) => String(event.id) === String(state.selected.data.id)
      )
    ) {
      state.selected = null;
      panel.renderSelection(null);
    }

    if (!state.ticker) {
      const selected = state.selected;
      panel.renderAllMode(state.companies, state.events);
      if (selected) panel.renderSelection(selected);
      setFeedStatus(
        `${state.companies.length} empresas · ${state.events.length} eventos`,
        "ok"
      );
    } else {
      panel.renderNews(
        state.events,
        state.selected?.type === "event" ? state.selected.data.id : null,
        state.feed
      );
      if (state.selected) panel.renderSelection(state.selected);
      setFeedStatus(
        feedStatusLabel(state.events.length, state.ticker, state.feed),
        feedStatusTone(state.feed)
      );
    }
    applyGlobeData();
  } catch (error) {
    setFeedStatus("Falha ao atualizar notícias", "error");
    showToast(error.message, "error");
  }
}

async function refreshLatest() {
  if (!state.ticker || state.loading || document.visibilityState !== "visible") return;
  const ticker = state.ticker;
  try {
    const latest = await api.getLatestPrice(ticker);
    if (state.ticker !== ticker) return;
    state.latest = latest;
    panel.updatePrice({
      latest,
      history: state.history,
      range: state.priceRange,
    });
  } catch {
    /* Keep the last known price silently; the UI already flags delays. */
  }
}

async function handleRangeChange(range) {
  if (!state.ticker) return;
  const ticker = state.ticker;
  state.priceRange = range;
  try {
    const history = await api.getPriceHistory(ticker, range);
    if (state.ticker !== ticker) return;
    state.history = history;
    panel.updatePrice({ latest: state.latest, history, range });
  } catch (error) {
    showToast(`Histórico: ${error.message}`, "error");
  }
}

async function handleRefreshNews() {
  const button = document.getElementById("refresh-news");
  if (!button || state.refreshing) return;
  state.refreshing = true;
  button.disabled = true;
  button.classList.add("is-busy");
  setFeedStatus("A recolher notícias…", "loading");
  try {
    await api.refreshNews(state.ticker || undefined);
    showToast(
      "Recolha iniciada. Os novos pontos aparecem quando o servidor terminar.",
      "success"
    );

    const requestedTicker = state.ticker;
    window.setTimeout(async () => {
      if (requestedTicker && state.ticker === requestedTicker) {
        try {
          const sentiment = await api.getSentiment(requestedTicker);
          if (state.ticker === requestedTicker) {
            state.sentiment = sentiment;
            panel.updateSentiment(sentiment);
          }
        } catch {
          /* The next refresh will catch up. */
        }
        void loadImpact(requestedTicker, state.requestSeq);
      }
      await refreshEvents();
    }, 16000);
  } catch (error) {
    setFeedStatus("Falha ao pedir notícias", "error");
    showToast(error.message, "error");
  } finally {
    state.refreshing = false;
    window.setTimeout(() => {
      button.disabled = false;
      button.classList.remove("is-busy");
    }, 3000);
  }
}

async function handleAddCompany(ticker) {
  const added = await api.addCompany({ ticker, use_catalog: true });
  const companies = await api.getCompanies();
  state.companies = Array.isArray(companies) ? companies : [];
  renderChips();
  showToast(`${added.ticker} adicionada. A recolher notícias em segundo plano.`, "success");
  await chooseTicker(added.ticker, true);
  api.refreshNews(added.ticker).catch(() => {
    showToast("Empresa adicionada, mas o pedido de notícias falhou.", "info");
  });
  window.setTimeout(() => {
    if (state.ticker === added.ticker) refreshEvents();
  }, 16000);
}

/* --------------------------------------------------------------------------
   UI helpers
   -------------------------------------------------------------------------- */

function bindUi() {
  document.getElementById("refresh-news")?.addEventListener("click", handleRefreshNews);
  document.getElementById("toggle-panel")?.addEventListener("click", () => {
    const panelElement = document.getElementById("panel");
    const willCollapse = !panelElement.classList.contains("collapsed");
    setPanelCollapsed(willCollapse);
  });

  const compactLayout = window.matchMedia("(max-width: 860px)");
  if (compactLayout.matches) {
    setPanelCollapsed(true);
  }
  compactLayout.addEventListener("change", (event) => {
    if (event.matches) setPanelCollapsed(true);
  });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      refreshLatest();
    }
  });
}

function setPanelCollapsed(collapsed) {
  const panelElement = document.getElementById("panel");
  const button = document.getElementById("toggle-panel");
  const icon = document.getElementById("toggle-panel-icon");
  if (!panelElement || !button) return;
  panelElement.classList.toggle("collapsed", collapsed);
  button.setAttribute("aria-expanded", String(!collapsed));
  if (icon) icon.textContent = collapsed ? "‹" : "›";
  window.setTimeout(() => {
    resizeGlobe();
    panel?.redrawChart();
  }, 320);
}

function startTimers() {
  window.setInterval(refreshLatest, PRICE_REFRESH_MS);
  window.setInterval(() => {
    if (document.visibilityState === "visible" && !state.refreshing) {
      refreshEvents();
    }
  }, EVENTS_REFRESH_MS);
}

function feedStatusLabel(count, ticker, feed) {
  const noun = count === 1 ? "evento" : "eventos";
  const base = `${count} ${noun} · ${ticker || "Todas"}`;
  if (!feed?.stale) return base;
  const cache = feed.last_success_at
    ? `dados de ${formatRelative(feed.last_success_at)}`
    : "dados já recolhidos";
  return `${base} · ${cache}`;
}

function feedStatusTone(feed) {
  return feed?.stale ? "stale" : "ok";
}

function setFeedStatus(message, tone = "ok") {
  const dot = document.getElementById("feed-dot");
  const text = document.getElementById("feed-status");
  if (text) text.textContent = message;
  if (!dot) return;
  dot.classList.toggle("is-loading", tone === "loading");
  dot.classList.toggle("is-error", tone === "error");
  dot.classList.toggle("is-stale", tone === "stale");
}

let toastTimer = null;
function showToast(message, tone = "info") {
  const toast = document.getElementById("toast");
  if (!toast) return;
  toast.textContent = message;
  toast.className = `toast show ${tone}`;
  clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    toast.className = "toast";
  }, 4600);
}

function hideBoot() {
  document.getElementById("boot")?.classList.add("hidden");
}

function showBootError(error) {
  const boot = document.getElementById("boot");
  if (!boot) return;
  boot.classList.remove("hidden");
  boot.innerHTML = `
    <div class="boot-inner">
      <p class="eyebrow">Erro de arranque</p>
      <h1>Não foi possível abrir o globo</h1>
      <p class="boot-error">${escapeHtml(error?.message || error || "Erro desconhecido")}</p>
      <p class="boot-note">
        Confirma que o backend está a correr em <strong>http://127.0.0.1:8000</strong>
        e abre a aplicação por esse endereço.
      </p>
    </div>
  `;
}
