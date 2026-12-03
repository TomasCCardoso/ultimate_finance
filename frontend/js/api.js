/**
 * Thin API client. All endpoints live under the same origin; the backend
 * serves this frontend, so no base URL or API key is needed in the browser.
 */

async function request(path, options = {}) {
  const headers = { Accept: "application/json", ...(options.headers || {}) };
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  const response = await fetch(path, {
    ...options,
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });

  const text = await response.text();
  let payload = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }

  if (!response.ok) {
    let detail = payload && payload.detail;
    if (Array.isArray(detail)) {
      detail = detail.map((item) => item.msg || JSON.stringify(item)).join("; ");
    }
    const message = detail || `Pedido falhou (${response.status})`;
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return payload;
}

function query(params) {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  });
  const suffix = search.toString();
  return suffix ? `?${suffix}` : "";
}

export const api = {
  getCompanies() {
    return request("/api/companies");
  },

  getCompany(ticker) {
    return request(`/api/companies/${encodeURIComponent(ticker)}`);
  },

  getLocations(ticker) {
    return request(`/api/companies/${encodeURIComponent(ticker)}/locations`);
  },

  getSentiment(ticker) {
    return request(`/api/companies/${encodeURIComponent(ticker)}/sentiment`);
  },

  getRelated(ticker) {
    return request(`/api/companies/${encodeURIComponent(ticker)}/related`);
  },

  getSuggestions(ticker) {
    return request(`/api/companies/${encodeURIComponent(ticker)}/suggestions`);
  },

  addCompany(payload) {
    return request("/api/companies", { method: "POST", body: payload });
  },

  getEvents({ ticker, category, from, to, limit = 300, minRelevance } = {}) {
    return request(
      `/api/events${query({
        ticker,
        category,
        from,
        to,
        limit,
        min_relevance: minRelevance,
      })}`
    );
  },

  getLatestPrice(ticker) {
    return request(`/api/prices/${encodeURIComponent(ticker)}/latest`);
  },

  getPriceHistory(ticker, range = "3m") {
    return request(
      `/api/prices/${encodeURIComponent(ticker)}${query({ range })}`
    );
  },

  getImpact(ticker, minRelevance = 0.4) {
    return request(
      `/api/analysis/${encodeURIComponent(ticker)}/impact${query({
        min_relevance: minRelevance,
      })}`
    );
  },

  refreshNews(ticker) {
    return request(`/api/events/refresh${query({ ticker })}`, { method: "POST" });
  },

  health() {
    return request("/api/health");
  },
};
