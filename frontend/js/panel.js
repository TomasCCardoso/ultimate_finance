/**
 * Side panel rendering. Every string that comes from the API (news titles,
 * descriptions, company names) is escaped before it reaches innerHTML.
 */

import {
  CATEGORY_LABELS,
  KIND_COLORS,
  KIND_LABELS,
  RANGE_OPTIONS,
  SENTIMENT_COLORS,
  SENTIMENT_LABELS,
  formatDateShort,
  formatDateTime,
  formatRelative,
} from "./filters.js";

const nf2 = new Intl.NumberFormat("pt-PT", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const nf1 = new Intl.NumberFormat("pt-PT", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

const HTML_ENTITIES = {
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
};

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => HTML_ENTITIES[character]);
}

function safeUrl(value) {
  try {
    const parsed = new URL(value);
    return ["http:", "https:"].includes(parsed.protocol) ? parsed.href : "";
  } catch {
    return "";
  }
}

function hexToRgba(hex, alpha) {
  const clean = String(hex || "").replace("#", "");
  if (clean.length !== 6) return `rgba(147, 164, 186, ${alpha})`;
  const red = parseInt(clean.slice(0, 2), 16);
  const green = parseInt(clean.slice(2, 4), 16);
  const blue = parseInt(clean.slice(4, 6), 16);
  return `rgba(${red}, ${green}, ${blue}, ${alpha})`;
}

function formatPercent(value, signed = true) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  const number = Number(value);
  const sign = signed && number > 0 ? "+" : "";
  return `${sign}${nf2.format(number)}%`;
}

function formatCar(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  const number = Number(value) * 100;
  return `${number > 0 ? "+" : ""}${nf2.format(number)}%`;
}

function windowLabel(code) {
  const parts = String(code || "").split(",");
  const raw = parts.length > 1 ? parts[1] : code;
  const days = String(raw || "").replace("+", "");
  return Number(days) === 1 ? "+1 dia" : `+${days} dias`;
}

function priceDirection(change) {
  if (change === null || change === undefined || Number.isNaN(Number(change))) return "flat";
  if (Number(change) > 0) return "up";
  if (Number(change) < 0) return "down";
  return "flat";
}

export class Panel {
  constructor(callbacks = {}) {
    this.callbacks = callbacks;
    this.root = document.getElementById("panel-content");
    this.allMode = false;
    this.currentCompany = null;
    this.currentPrice = null;
    this.currentEvents = [];
    if (!this.root) throw new Error("Painel lateral não encontrado");
    this.renderLoading("A carregar…", "A preparar dados…");
  }

  _section(id) {
    return this.root.querySelector(`#${id}`);
  }

  _mount() {
    this.root.innerHTML = `
      <section class="company-head" id="p-company"></section>
      <section class="panel-card" id="p-price"></section>
      <section class="panel-card" id="p-sentiment"></section>
      <section class="panel-card" id="p-selection"></section>
      <section class="panel-card" id="p-impact"></section>
      <section class="panel-card" id="p-news"></section>
      <section class="panel-card" id="p-related"></section>
      <footer class="disclaimer">
        <strong>Ferramenta informativa.</strong> Não constitui aconselhamento financeiro.
        Preços e notícias podem estar atrasados. Confirma sempre as fontes antes de decidir.
      </footer>
    `;
  }

  _head(title, tag = "") {
    return `<div class="card-head"><h3>${escapeHtml(title)}</h3>${
      tag ? `<span class="tag">${escapeHtml(tag)}</span>` : ""
    }</div>`;
  }

  _skeletonCard(title, tag = "") {
    return `${this._head(title, tag)}
      <div class="skeletons">
        <div class="skeleton-line"></div>
        <div class="skeleton-line short"></div>
        <div class="skeleton-block"></div>
      </div>`;
  }

  _emptyCard(title, message, tag = "") {
    return `${this._head(title, tag)}<p class="empty-state">${escapeHtml(message)}</p>`;
  }

  renderLoading(name = "A carregar…", detail = "A preparar dados…") {
    this._mount();
    const company = this._section("p-company");
    company.innerHTML = `
      <p class="eyebrow">A carregar</p>
      <div class="company-title-row"><h2>${escapeHtml(name)}</h2></div>
      <p class="company-meta">${escapeHtml(detail)}</p>
    `;
    this._section("p-price").innerHTML = this._skeletonCard("Preço", "com atraso");
    this._section("p-sentiment").innerHTML = this._skeletonCard("Sentimento");
    this._section("p-selection").innerHTML = this._emptyCard("Seleção", "Os detalhes aparecem aqui depois de escolheres um ponto.");
    this._section("p-impact").innerHTML = this._skeletonCard("Impacto histórico", "estudo de evento");
    this._section("p-news").innerHTML = this._skeletonCard("Notícias");
    this._section("p-related").innerHTML = this._skeletonCard("Empresas relacionadas", "grafo");
    this.currentPrice = null;
    this.currentEvents = [];
  }

  renderAllMode(companies = [], events = []) {
    this.allMode = true;
    this.currentCompany = null;
    this.currentPrice = null;
    this._mount();

    const tickers = companies.map((company) => company.ticker).join(" · ");
    this._section("p-company").innerHTML = `
      <p class="eyebrow">Visão global</p>
      <div class="company-title-row">
        <h2>Todas as empresas</h2>
        <span class="ticker-badge">${companies.length}</span>
      </div>
      <p class="company-meta">${escapeHtml(tickers) || "Nenhuma empresa acompanhada"} · ${events.length} eventos</p>
      <p class="company-desc">Pontos fixos de todas as empresas e notícias geolocalizadas na janela escolhida. Seleciona uma empresa na barra superior para ver preço, sentimento e impacto.</p>
    `;
    this._section("p-price").innerHTML = this._emptyCard(
      "Preço",
      "Seleciona NVDA, AAPL ou outra empresa na barra superior para ver a cotação e o gráfico."
    );
    this._section("p-sentiment").innerHTML = "";
    this._section("p-selection").innerHTML = this._emptyCard(
      "Seleção",
      "Clica num local ou numa notícia do globo para ver os detalhes."
    );
    this._section("p-impact").innerHTML = "";
    this.renderNews(events, null);
    this._section("p-related").innerHTML = "";
  }

  renderCompanyMode(company, payload = {}) {
    this.allMode = false;
    this.currentCompany = company;
    this._mount();

    this._section("p-company").innerHTML = `
      <p class="eyebrow">Empresa acompanhada</p>
      <div class="company-title-row">
        <h2>${escapeHtml(company.name)}</h2>
        <span class="ticker-badge">${escapeHtml(company.ticker)}</span>
      </div>
      <p class="company-meta">${escapeHtml([company.sector, company.hq_country].filter(Boolean).join(" · "))}</p>
      ${company.description ? `<p class="company-desc">${escapeHtml(company.description)}</p>` : ""}
    `;
    this.renderPrice({
      latest: payload.latest ?? null,
      history: payload.history ?? null,
      range: payload.range || "3m",
    });
    this.renderSentiment(payload.sentiment ?? null);
    this.renderSelection(null);
    this.renderNews(payload.events || [], null, payload.feed ?? null);
    this.updateImpact(payload.impact ?? null);
    this.updateRelated(payload.related || [], payload.suggestions || []);
  }

  renderError(message) {
    this.allMode = false;
    this._mount();
    this._section("p-company").innerHTML = `
      <p class="eyebrow">Sem ligação</p>
      <h2>Dados indisponíveis</h2>
      <p class="company-meta">A API não respondeu como esperado.</p>
    `;
    this._section("p-price").innerHTML = this._emptyCard(
      "Não foi possível carregar",
      message || "Verifica se o backend está a correr e tenta novamente."
    );
  }

  renderPrice({ latest = null, history = null, range = "3m" } = {}) {
    const section = this._section("p-price");
    if (!section) return;
    this.currentPrice = { latest, history, range };

    if (this.allMode || !this.currentCompany) {
      section.innerHTML = this._emptyCard("Preço", "Seleciona uma empresa para ver a cotação.");
      return;
    }

    if (!latest && !history) {
      section.innerHTML = this._skeletonCard("Preço", "com atraso");
      return;
    }

    const price = latest && latest.price !== null ? Number(latest.price) : null;
    const change = latest && latest.change !== null ? Number(latest.change) : null;
    const changePercent =
      latest && latest.change_percent !== null ? Number(latest.change_percent) : null;
    const direction = priceDirection(change);
    const currency = latest?.currency || "USD";
    const prefix = currency === "USD" ? "$" : "";
    const when = latest?.as_of ? formatDateTime(latest.as_of) : "—";
    const source = latest?.source || "yfinance";
    const error = latest?.error || history?.error;
    const bars = Array.isArray(history?.bars) ? history.bars : [];
    const rangeTabs = RANGE_OPTIONS.map(
      (option) =>
        `<button type="button" class="range-tab${option === range ? " active" : ""}" data-range="${option}" aria-pressed="${option === range}">${option}</button>`
    ).join("");

    const deltaText =
      change !== null || changePercent !== null
        ? `${change !== null ? `${change > 0 ? "+" : ""}${nf2.format(change)}` : "—"} (${formatPercent(changePercent)})`
        : "—";

    section.innerHTML = `
      <div class="card-head">
        <h3>Preço</h3>
        <span class="tag">com atraso</span>
      </div>
      <div class="price-main">
        <span class="price-value">${prefix}${price === null ? "—" : nf2.format(price)}${
          currency !== "USD" ? `<span class="price-currency">${escapeHtml(currency)}</span>` : ""
        }</span>
        <span class="delta ${direction}">${escapeHtml(deltaText)}</span>
      </div>
      <p class="price-when">${escapeHtml(when)} · ${escapeHtml(source)}</p>
      <div class="range-tabs" role="group" aria-label="Intervalo do gráfico">${rangeTabs}</div>
      <div class="chart-wrap"><canvas id="price-chart" aria-label="Histórico de preços"></canvas></div>
      ${error ? `<p class="price-error">${escapeHtml(error)}</p>` : ""}
      <p class="disclaimer-inline">Cotações diárias/diferidas do yfinance. Podem não refletir o preço atual de mercado; não uses para executar ordens.</p>
    `;

    section.querySelectorAll("[data-range]").forEach((button) => {
      button.addEventListener("click", () => {
        this.callbacks.onRangeChange?.(button.dataset.range);
      });
    });

    this._scheduleChart();
  }

  updatePrice(payload) {
    this.renderPrice(payload);
  }

  _scheduleChart() {
    requestAnimationFrame(() => this._drawSparkline());
    setTimeout(() => this._drawSparkline(), 90);
  }

  redrawChart() {
    this._drawSparkline();
  }

  _drawSparkline() {
    const canvas = this.root.querySelector("#price-chart");
    if (!canvas) return;
    const bars = Array.isArray(this.currentPrice?.history?.bars)
      ? this.currentPrice.history.bars.filter((bar) => Number.isFinite(Number(bar.close)))
      : [];
    const parentWidth = canvas.parentElement?.clientWidth || 0;
    if (parentWidth < 40) return;

    const width = parentWidth;
    const height = 126;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);

    if (bars.length < 2) {
      ctx.fillStyle = "rgba(134, 152, 177, 0.7)";
      ctx.font = "10px Inter, sans-serif";
      ctx.fillText("Sem histórico suficiente para este intervalo.", 4, height / 2);
      return;
    }

    const left = 4;
    const right = width - 47;
    const top = 8;
    const bottom = height - 20;
    const closes = bars.map((bar) => Number(bar.close));
    let min = Math.min(...closes);
    let max = Math.max(...closes);
    if (min === max) {
      min -= 0.01;
      max += 0.01;
    }
    const padding = (max - min) * 0.08;
    min -= padding;
    max += padding;
    const span = max - min;

    const xFor = (index) => left + (index / (bars.length - 1)) * (right - left);
    const yFor = (value) => top + (1 - (value - min) / span) * (bottom - top);

    ctx.strokeStyle = "rgba(137, 174, 220, 0.1)";
    ctx.lineWidth = 1;
    ctx.font = "8px Inter, sans-serif";
    ctx.fillStyle = "rgba(134, 152, 177, 0.66)";
    ctx.textAlign = "left";
    for (let index = 0; index <= 2; index += 1) {
      const y = top + (index / 2) * (bottom - top);
      ctx.beginPath();
      ctx.moveTo(left, y);
      ctx.lineTo(right, y);
      ctx.stroke();
      const value = max - (index / 2) * span;
      ctx.fillText(nf2.format(value), right + 5, y + 3);
    }

    const first = closes[0];
    const last = closes[closes.length - 1];
    const lineColor = last >= first ? "#3ddc97" : "#ff6b81";

    const fillGradient = ctx.createLinearGradient(0, top, 0, bottom);
    fillGradient.addColorStop(0, hexToRgba(lineColor, 0.2));
    fillGradient.addColorStop(1, hexToRgba(lineColor, 0.005));

    ctx.beginPath();
    closes.forEach((value, index) => {
      const x = xFor(index);
      const y = yFor(value);
      if (index === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.lineWidth = 1.8;
    ctx.strokeStyle = lineColor;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    ctx.stroke();

    ctx.lineTo(right, bottom);
    ctx.lineTo(left, bottom);
    ctx.closePath();
    ctx.fillStyle = fillGradient;
    ctx.fill();

    ctx.beginPath();
    ctx.arc(right, yFor(last), 2.6, 0, Math.PI * 2);
    ctx.fillStyle = lineColor;
    ctx.fill();
    ctx.beginPath();
    ctx.arc(right, yFor(last), 4.8, 0, Math.PI * 2);
    ctx.strokeStyle = hexToRgba(lineColor, 0.3);
    ctx.lineWidth = 1;
    ctx.stroke();

    ctx.fillStyle = "rgba(134, 152, 177, 0.62)";
    ctx.font = "8px Inter, sans-serif";
    ctx.textAlign = "left";
    ctx.fillText(formatDateShort(bars[0].date), left, height - 4);
    ctx.textAlign = "right";
    ctx.fillText(formatDateShort(bars[bars.length - 1].date), right, height - 4);
  }

  renderSentiment(sentiment) {
    const section = this._section("p-sentiment");
    if (!section) return;
    const windows = sentiment?.windows || [];
    if (this.allMode || !windows.length) {
      section.innerHTML = this._emptyCard(
        "Sentimento",
        sentiment ? "Ainda não há notícias suficientes." : "Sentimento indisponível neste momento."
      );
      return;
    }

    const rows = windows
      .map((window) => {
        const avg =
          window.avg_score === null || window.avg_score === undefined
            ? null
            : Math.max(-1, Math.min(1, Number(window.avg_score)));
        const markerPosition = avg === null ? 50 : 4 + ((avg + 1) / 2) * 92;
        const color = SENTIMENT_COLORS[window.label] || SENTIMENT_COLORS.neutral;
        const label = SENTIMENT_LABELS[window.label] || "Neutro";
        const value = avg === null ? "—" : `${avg > 0 ? "+" : ""}${avg.toFixed(2)}`;
        return `
          <div class="sentiment-row">
            <span class="sentiment-window">${window.window === "24h" ? "24 horas" : "7 dias"}</span>
            <span class="sentiment-track">
              <i class="sentiment-marker" style="left:${markerPosition}%;--marker:${color}"></i>
            </span>
            <span class="sentiment-value">
              <strong style="color:${color}">${escapeHtml(label)}</strong>
              <small>${escapeHtml(value)} · ${window.count} notícia${window.count === 1 ? "" : "s"}</small>
            </span>
          </div>
        `;
      })
      .join("");

    section.innerHTML = `
      <div class="card-head">
        <h3>Sentimento</h3>
        <span class="tag">média ponderada</span>
      </div>
      <div class="sentiment-rows">${rows}</div>
      <p class="disclaimer-inline">Média dos eventos ponderada pela relevância. Notícias negativas não implicam uma queda de preço.</p>
    `;
  }

  updateSentiment(sentiment) {
    this.renderSentiment(sentiment);
  }

  renderSelection(selection) {
    const section = this._section("p-selection");
    if (!section) return;

    if (!selection) {
      section.innerHTML = this._emptyCard(
        "Seleção",
        "Clica num ponto do globo ou numa notícia para ver o contexto e o possível impacto."
      );
      return;
    }

    if (selection.type === "location") {
      const location = selection.data;
      const color = KIND_COLORS[location.kind] || "#93a4ba";
      const kind = KIND_LABELS[location.kind] || location.kind;
      section.innerHTML = `
        <div class="card-head">
          <h3>Local da cadeia</h3>
          <span class="tag">${escapeHtml(location.company_ticker || "local")}</span>
        </div>
        <span class="kind-badge" style="--kind-color:${color}">${escapeHtml(kind)}</span>
        <h4 class="selection-title">${escapeHtml(location.name)}</h4>
        <p class="company-meta">${escapeHtml(location.country || "País não indicado")}${
          location.company_name ? ` · ${escapeHtml(location.company_name)}` : ""
        }</p>
        <p class="selection-desc">${escapeHtml(location.description || "Sem descrição para este local.")}</p>
      `;
      return;
    }

    const event = selection.data;
    const sentiment = event.sentiment_label || "neutral";
    const sentimentColor = SENTIMENT_COLORS[sentiment] || SENTIMENT_COLORS.neutral;
    const sentimentLabel = SENTIMENT_LABELS[sentiment] || "Neutro";
    const relevance = Math.max(0, Math.min(1, Number(event.relevance) || 0));
    const category = CATEGORY_LABELS[event.category] || event.category || "Outros";
    const ticker = event.company_ticker ? `${event.company_ticker} · ` : "";
    const url = safeUrl(event.url);
    const source = event.source || "fonte desconhecida";
    const country = event.country || "localização não indicada";

    section.innerHTML = `
      <div class="card-head">
        <h3>Evento selecionado</h3>
        <span class="tag">${escapeHtml(category)}</span>
      </div>
      <p class="selection-kicker">${escapeHtml(ticker)}${escapeHtml(category)}</p>
      <h4 class="selection-title">${escapeHtml(event.title)}</h4>
      <p class="company-meta">${escapeHtml(source)} · ${escapeHtml(formatRelative(event.published_at))} · ${escapeHtml(country)}</p>
      <div class="selection-badges">
        <span class="badge badge-${sentiment}">${escapeHtml(sentimentLabel)} · ${Math.round(Number(event.sentiment_score || 0) * 100)}%</span>
        ${event.location_inferred ? '<span class="badge badge-neutral">localização inferida</span>' : ""}
      </div>
      <div class="relevance-row"><span>Relevância estimada</span><strong>${Math.round(relevance * 100)}%</strong></div>
      <div class="relevance-track"><span class="relevance-fill" style="width:${relevance * 100}%;background:linear-gradient(90deg, ${sentimentColor}, #6ee7ff)"></span></div>
      <p class="explanation">${escapeHtml(
        event.relevance_explanation || "A relevância combina menção à empresa, proximidade à cadeia, categoria e frescura."
      )}</p>
      ${event.summary ? `<p class="selection-desc">${escapeHtml(event.summary)}</p>` : ""}
      ${url ? `<a class="text-link" href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">Abrir notícia ↗</a>` : ""}
    `;

    this.markSelectedEvent(event.id);
  }

  renderNews(events = [], selectedId = null, feed = null) {
    const section = this._section("p-news");
    if (!section) return;
    this.currentEvents = Array.isArray(events) ? events : [];
    const visible = this.currentEvents.slice(0, 40);
    const staleNote = feed?.stale
      ? `<p class="data-stale">${escapeHtml(
          feed.message || "A mostrar notícias já recolhidas."
        )}${
          feed.last_success_at
            ? ` Última recolha: ${escapeHtml(formatRelative(feed.last_success_at))}.`
            : ""
        }</p>`
      : "";

    if (!visible.length) {
      section.innerHTML = `${this._head("Notícias", "0")}
        ${staleNote}
        <p class="news-empty">${
          feed?.stale
            ? "Não há notícias em cache para esta empresa. A recolha volta a ser tentada quando o limite terminar."
            : "Sem notícias nesta janela. Usa <strong>Atualizar notícias</strong> ou aumenta a janela temporal. A primeira recolha pode demorar alguns segundos."
        }</p>`;
      return;
    }

    const items = visible
      .map((event) => {
        const color = SENTIMENT_COLORS[event.sentiment_label] || SENTIMENT_COLORS.neutral;
        const category = CATEGORY_LABELS[event.category] || event.category || "Outros";
        const selected = selectedId !== null && String(event.id) === String(selectedId);
        return `
          <button type="button" class="news-item${selected ? " is-selected" : ""}" data-event-id="${event.id}" title="${escapeHtml(event.title)}">
            <i class="news-dot" style="--dot:${color}"></i>
            <span class="news-body">
              <span class="news-title">${escapeHtml(event.title)}</span>
              <span class="news-meta">${escapeHtml(event.source || "fonte")} · ${escapeHtml(formatRelative(event.published_at))} · ${escapeHtml(category)}</span>
            </span>
          </button>
        `;
      })
      .join("");

    section.innerHTML = `
      <div class="card-head">
        <h3>Notícias</h3>
        <span class="news-count">${this.currentEvents.length}</span>
      </div>
      ${staleNote}
      <div class="news-list">${items}</div>
      ${
        this.currentEvents.length > visible.length
          ? `<p class="micro" style="margin-top:8px">A mostrar ${visible.length} de ${this.currentEvents.length} eventos.</p>`
          : ""
      }
    `;

    section.querySelectorAll("[data-event-id]").forEach((button) => {
      button.addEventListener("click", () => {
        const event = this.currentEvents.find(
          (candidate) => String(candidate.id) === String(button.dataset.eventId)
        );
        if (event) this.callbacks.onSelectEvent?.(event);
      });
    });
  }

  markSelectedEvent(eventId) {
    this.root.querySelectorAll("[data-event-id]").forEach((button) => {
      button.classList.toggle(
        "is-selected",
        String(button.dataset.eventId) === String(eventId)
      );
    });
  }

  scrollToSelection() {
    window.setTimeout(() => {
      this._section("p-selection")?.scrollIntoView({
        block: "start",
        behavior: "smooth",
      });
    }, 320);
  }

  updateImpact(impact) {
    const section = this._section("p-impact");
    if (!section) return;
    if (this.allMode || !this.currentCompany) {
      section.innerHTML = "";
      return;
    }
    if (impact === null || impact === undefined) {
      section.innerHTML = this._skeletonCard("Impacto histórico", "estudo de evento");
      return;
    }

    const results = Array.isArray(impact.results) ? impact.results : [];
    if (!results.length) {
      section.innerHTML = `${this._head("Impacto histórico", "estudo de evento")}
        <p class="empty-state">${escapeHtml(
          impact.message || "Ainda não há eventos suficientes para estimar o impacto."
        )}</p>
        <div class="warning-box"><strong>Correlação não é causalidade.</strong> Esta análise não prova que uma notícia causou um movimento de preço.</div>`;
      return;
    }

    const hasObservations = results.some((category) =>
      (category.windows || []).some((window) => Number(window.n) > 0)
    );
    if (!hasObservations) {
      section.innerHTML = `${this._head("Impacto histórico", "estudo de evento")}
        <p class="empty-state">${results.reduce(
          (total, category) => total + Number(category.n_events || 0),
          0
        )} eventos relevantes, mas ainda sem janelas completas de sessões após as notícias. O CAR será calculado quando existirem +1 e +5 sessões de bolsa.</p>
        <div class="warning-box"><strong>Correlação não é causalidade.</strong> Esta análise não prova que uma notícia causou um movimento de preço.</div>`;
      return;
    }

    const codes =
      Array.isArray(impact.event_windows) && impact.event_windows.length
        ? impact.event_windows
        : results[0].windows.map((window) => window.window);

    const headers = codes.map((code) => `<th>${escapeHtml(windowLabel(code))}</th>`).join("");
    const rows = results
      .map((category) => {
        const cells = codes
          .map((code) => {
            const win = category.windows?.find((window) => window.window === code);
            const value = win?.mean_car;
            const carClass =
              value === null || value === undefined
                ? "flat"
                : value > 0
                  ? "up"
                  : value < 0
                    ? "down"
                    : "flat";
            const t =
              win && win.t_stat !== null && win.t_stat !== undefined
                ? `t=${nf2.format(win.t_stat)}${win.significant ? " · sig." : ""}`
                : "t=—";
            return `<td><span class="impact-value ${carClass}">${formatCar(value)}</span><span class="impact-t">${escapeHtml(t)}</span></td>`;
          })
          .join("");
        return `<tr><td>${escapeHtml(category.label || CATEGORY_LABELS[category.category] || category.category)}</td><td><span class="impact-n">${category.n_events}</span></td>${cells}</tr>`;
      })
      .join("");

    const limitations = Array.isArray(impact.limitations) ? impact.limitations : [];
    section.innerHTML = `
      <div class="card-head">
        <h3>Impacto histórico</h3>
        <span class="tag">CAR</span>
      </div>
      <p class="micro">Retorno anormal acumulado vs. ${escapeHtml(impact.benchmark || "^GSPC")} · janelas de 1 e 5 dias · 120 sessões de estimação.</p>
      ${impact.message ? `<p class="price-error">${escapeHtml(impact.message)}</p>` : ""}
      <table class="impact-table">
        <thead><tr><th>Categoria</th><th>N</th>${headers}</tr></thead>
        <tbody>${rows}</tbody>
      </table>
      <div class="warning-box">
        <strong>Leitura cautelosa.</strong> Correlação não implica causalidade. Amostra pequena, eventos sobrepostos e notícias já refletidas no preço limitam a interpretação.
      </div>
      ${
        limitations.length
          ? `<details class="limitations"><summary>Ver todas as limitações</summary><ul>${limitations
              .map((item) => `<li>${escapeHtml(item)}</li>`)
              .join("")}</ul></details>`
          : ""
      }
    `;
  }

  updateRelated(related = [], suggestions = []) {
    const section = this._section("p-related");
    if (!section) return;
    if (this.allMode || !this.currentCompany) {
      section.innerHTML = "";
      return;
    }

    const trackedRelated = (Array.isArray(related) ? related : []).filter(
      (item) => item.tracked
    );
    const suggestionList = Array.isArray(suggestions) ? suggestions.slice(0, 6) : [];

    if (!trackedRelated.length && !suggestionList.length) {
      section.innerHTML = this._emptyCard(
        "Empresas relacionadas",
        "Sem relações declaradas para esta empresa. Podes acrescentar empresas ao catálogo em backend/app/data/companies.json."
      );
      return;
    }

    const relatedMarkup = trackedRelated
      .map((item) => {
        const rho =
          item.correlation_12m === null || item.correlation_12m === undefined
            ? ""
            : `<span class="pill pill-rho">ρ ${nf2.format(item.correlation_12m)}</span>`;
        const countries = (item.common_locations || [])
          .slice(0, 2)
          .map((country) => `<span class="pill">${escapeHtml(country)}</span>`)
          .join("");
        return `
          <div class="related-item">
            <div class="related-main">
              <span class="ticker-badge">${escapeHtml(item.ticker)}</span>
              <div>
                <strong>${escapeHtml(item.name)}</strong>
                <p>${escapeHtml(item.relation_label)} · ${escapeHtml(item.hq_country || "—")}</p>
              </div>
            </div>
            <div class="related-metrics">${rho}${countries}</div>
          </div>
        `;
      })
      .join("");

    const suggestionMarkup = suggestionList
      .map(
        (item) => `
        <div class="suggestion">
          <div class="suggestion-top">
            <div>
              <div class="suggestion-title">
                <span class="ticker-badge">${escapeHtml(item.ticker)}</span>
                ${escapeHtml(item.name)}
              </div>
              <p class="suggestion-relation">${escapeHtml(item.relation_label)} · ${
                item.common_locations?.length
                  ? escapeHtml(item.common_locations.slice(0, 2).join(", "))
                  : escapeHtml(item.hq_country || "")
              }</p>
            </div>
            <button type="button" class="add-btn" data-add-ticker="${escapeHtml(item.ticker)}">Adicionar</button>
          </div>
          <p class="suggestion-reason">${escapeHtml(item.reason || "")}</p>
        </div>
      `
      )
      .join("");

    section.innerHTML = `
      <div class="card-head">
        <h3>Empresas relacionadas</h3>
        <span class="tag">grafo</span>
      </div>
      ${relatedMarkup ? `<div class="related-list">${relatedMarkup}</div>` : ""}
      ${
        suggestionList.length
          ? `<p class="subhead">Sugestões a acompanhar</p><div class="related-list">${suggestionMarkup}</div>
             <p class="disclaimer-inline">Sugestões informativas baseadas em relações, regiões e notícias recentes. Não são recomendações de investimento.</p>`
          : ""
      }
    `;

    section.querySelectorAll("[data-add-ticker]").forEach((button) => {
      button.addEventListener("click", async () => {
        const ticker = button.dataset.addTicker;
        button.disabled = true;
        button.textContent = "A adicionar…";
        try {
          await this.callbacks.onAddCompany?.(ticker);
        } catch (error) {
          button.disabled = false;
          button.textContent = "Adicionar";
          this.callbacks.onToast?.(error.message || "Não foi possível adicionar a empresa.", "error");
        }
      });
    });
  }
}
