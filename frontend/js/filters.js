/** Shared vocabulary, filters and date helpers for the dashboard. */

export const CATEGORY_LABELS = {
  geopolitica: "Geopolítica",
  resultados: "Resultados",
  regulacao: "Regulação",
  cadeia_abastecimento: "Cadeia de abastecimento",
  tecnologia: "Tecnologia",
  macro: "Macro",
  outros: "Outros",
};

export const KIND_LABELS = {
  headquarters: "Sede",
  fab: "Fabrico",
  supplier: "Fornecedor",
  assembly: "Montagem",
  market: "Mercado",
  datacenter: "Datacenter",
};

export const KIND_COLORS = {
  headquarters: "#f6c453",
  fab: "#5b9dff",
  supplier: "#b18cff",
  assembly: "#2dd4bf",
  market: "#ff7ab6",
  datacenter: "#38bdf8",
};

export const SENTIMENT_LABELS = {
  positive: "Positivo",
  negative: "Negativo",
  neutral: "Neutro",
};

export const SENTIMENT_COLORS = {
  positive: "#3ddc97",
  negative: "#ff6b81",
  neutral: "#93a4ba",
};

export const WINDOW_OPTIONS = {
  "24h": "24 horas",
  "7d": "7 dias",
  "30d": "30 dias",
};

export const RANGE_OPTIONS = ["1m", "3m", "6m", "1y"];

const HOURS_BY_WINDOW = { "24h": 24, "7d": 168, "30d": 720 };

export function windowStartIso(key) {
  const hours = HOURS_BY_WINDOW[key] || HOURS_BY_WINDOW["7d"];
  return new Date(Date.now() - hours * 3600 * 1000).toISOString();
}

export function getActiveFilters() {
  return {
    category: document.getElementById("filter-category")?.value || "",
    window: document.getElementById("filter-window")?.value || "7d",
  };
}

export function initFilters(onChange) {
  const categorySelect = document.getElementById("filter-category");
  const windowSelect = document.getElementById("filter-window");
  if (!categorySelect || !windowSelect) {
    throw new Error("Elementos de filtro em falta no HTML");
  }

  categorySelect.innerHTML =
    '<option value="">Todas as categorias</option>' +
    Object.entries(CATEGORY_LABELS)
      .map(([value, label]) => `<option value="${value}">${label}</option>`)
      .join("");

  windowSelect.innerHTML = Object.entries(WINDOW_OPTIONS)
    .map(([value, label]) => `<option value="${value}">${label}</option>`)
    .join("");
  windowSelect.value = "7d";

  const handleChange = () => {
    if (typeof onChange === "function") {
      onChange(getActiveFilters());
    }
  };
  categorySelect.addEventListener("change", handleChange);
  windowSelect.addEventListener("change", handleChange);

  return {
    get: getActiveFilters,
    setWindow(value) {
      if (value in WINDOW_OPTIONS) {
        windowSelect.value = value;
        handleChange();
      }
    },
  };
}

export function renderLegend(container) {
  if (!container) return;
  const kindItems = Object.entries(KIND_LABELS)
    .map(
      ([key, label]) =>
        `<span class="legend-item"><i class="legend-swatch" style="--swatch:${KIND_COLORS[key]}"></i>${label}</span>`
    )
    .join("");
  const sentimentItems = Object.entries(SENTIMENT_LABELS)
    .map(
      ([key, label]) =>
        `<span class="legend-item"><i class="legend-dot" style="--swatch:${SENTIMENT_COLORS[key]}"></i>${label}</span>`
    )
    .join("");
  container.innerHTML = `
    <span class="legend-group"><span class="legend-title">Locais</span>${kindItems}</span>
    <span class="legend-group"><span class="legend-title">Notícias</span>${sentimentItems}</span>
  `;
}

/** Backend datetimes are naive UTC; append Z unless a zone is present. */
export function parseServerDate(value) {
  if (!value) return null;
  if (value instanceof Date) return value;
  const text = String(value);
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) {
    return new Date(`${text}T00:00:00`);
  }
  if (/[zZ]$|[+-]\d{2}:?\d{2}$/.test(text)) {
    return new Date(text);
  }
  return new Date(`${text}Z`);
}

export function formatRelative(value) {
  const date = parseServerDate(value);
  if (!date || Number.isNaN(date.getTime())) return "data desconhecida";
  const diffSeconds = Math.round((Date.now() - date.getTime()) / 1000);
  if (diffSeconds < 60) return "agora";
  if (diffSeconds < 3600) return `há ${Math.floor(diffSeconds / 60)} min`;
  if (diffSeconds < 86400) return `há ${Math.floor(diffSeconds / 3600)} h`;
  if (diffSeconds < 7 * 86400) return `há ${Math.floor(diffSeconds / 86400)} dias`;
  return new Intl.DateTimeFormat("pt-PT", {
    day: "2-digit",
    month: "short",
  }).format(date);
}

export function formatDateTime(value) {
  const date = parseServerDate(value);
  if (!date || Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("pt-PT", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

export function formatDateShort(value) {
  const date = parseServerDate(value);
  if (!date || Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("pt-PT", {
    day: "2-digit",
    month: "short",
  }).format(date);
}
