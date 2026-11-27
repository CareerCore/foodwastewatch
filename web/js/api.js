/**
 * FoodWasteWatch — API Client Module
 */

const API = {
  baseUrl: "",

  async get(endpoint) {
    const res = await fetch(`${this.baseUrl}${endpoint}`);
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || `Request failed with status ${res.status}`);
    }
    return await res.json();
  },

  async post(endpoint, data) {
    const res = await fetch(`${this.baseUrl}${endpoint}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || `Request failed with status ${res.status}`);
    }
    return await res.json();
  },

  async put(endpoint, data) {
    const res = await fetch(`${this.baseUrl}${endpoint}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || `Request failed with status ${res.status}`);
    }
    return await res.json();
  },

  async postForm(endpoint, formData) {
    const res = await fetch(`${this.baseUrl}${endpoint}`, {
      method: "POST",
      body: formData,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || `Request failed with status ${res.status}`);
    }
    return await res.json();
  },

  async delete(endpoint) {
    const res = await fetch(`${this.baseUrl}${endpoint}`, {
      method: "DELETE",
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || `Request failed with status ${res.status}`);
    }
    return await res.json();
  },

  fetchHealth() {
    return this.get("/api/health");
  },

  fetchMeta() {
    return this.get("/api/meta");
  },

  fetchInsights() {
    return this.get("/api/insights");
  },

  fetchReport() {
    return this.get("/api/report");
  },

  fetchDictionary() {
    return this.get("/api/dictionary");
  },

  postDemandForecast(date, businessType, foodCategory, promotion = "No", client = null) {
    return this.post("/api/demand/forecast", {
      date,
      business_type: businessType,
      food_category: foodCategory,
      promotion,
      client: client || null,
    });
  },

  postDemandPlan(date, businessType, categoryPromotions = {}, client = null) {
    return this.post("/api/demand/plan", {
      date,
      business_type: businessType,
      category_promotions: categoryPromotions,
      client: client || null,
    });
  },

  postDemandBatch(items, client = null) {
    return this.post("/api/demand/batch", {
      items,
      client: client || null,
    });
  },

  postWasteRisk(date, businessType, foodCategory, plannedQuantity, shelfLifeDays = null, promotion = "No", client = null) {
    return this.post("/api/waste/risk", {
      date,
      business_type: businessType,
      food_category: foodCategory,
      planned_quantity: parseInt(plannedQuantity, 10),
      shelf_life_days: shelfLifeDays ? parseFloat(shelfLifeDays) : null,
      promotion,
      client: client || null,
    });
  },

  postWasteReview(data, client = null) {
    return this.post("/api/waste/review", {
      business_type: data.businessType,
      food_category: data.foodCategory,
      purchase_quantity: parseInt(data.purchaseQuantity, 10),
      units_sold: parseInt(data.unitsSold, 10),
      remaining_stock: data.remainingStock ? parseInt(data.remainingStock, 10) : null,
      shelf_life_days: data.shelfLifeDays ? parseFloat(data.shelfLifeDays) : null,
      storage_temperature: data.storageTemperature ? parseFloat(data.storageTemperature) : null,
      daily_demand: data.dailyDemand ? parseFloat(data.dailyDemand) : null,
      promotion: data.promotion || "No",
      weather: data.weather || null,
      client: client || null,
    });
  },

  // Daily Waste Log Endpoints
  postDailyLog(payload) {
    return this.post("/api/log/daily", payload);
  },

  fetchRecentLogs(limit = 50) {
    return this.get(`/api/log/recent?limit=${limit}`);
  },

  deleteDayLog(entryId) {
    return this.delete(`/api/log/day/${encodeURIComponent(entryId)}`);
  },

  fetchYesterdayPurchases(clientSlug, date) {
    return this.get(`/api/log/yesterday-purchases?client_slug=${encodeURIComponent(clientSlug || "unassigned")}&date=${encodeURIComponent(date)}`);
  },

  // Client Management Endpoints
  fetchClients() {
    return this.get("/api/clients");
  },

  fetchClient(slug) {
    return this.get(`/api/client/${slug}`);
  },

  fetchClientSummary(slug) {
    return this.get(`/api/client/${slug}/summary`);
  },

  fetchClientShortfall(slug) {
    return this.get(`/api/client/${slug}/shortfall`);
  },

  applyClientServiceLevel(slug, serviceLevel) {
    return this.put(`/api/client/${slug}/service-level`, { service_level: parseFloat(serviceLevel) });
  },

  fetchLearningCurve() {
    return this.get("/api/learning-curve");
  },

  updateClientFromLogs(slug) {
    return this.post(`/api/client/${slug}/update-from-logs`, {});
  },

  toggleClientAutoUpdate(slug, enabled) {
    return this.post(`/api/client/${slug}/auto-update-toggle`, { enabled });
  },

  onboardClient(formData) {
    return this.postForm("/api/client/onboard", formData);
  },

  refreshClient(slug) {
    return this.post(`/api/client/${slug}/refresh`, {});
  },

  deleteClient(slug) {
    return this.delete(`/api/client/${slug}`);
  },

  fetchActiveClient() {
    return this.get("/api/active-client");
  },

  setActiveClient(clientSlug) {
    return this.put("/api/active-client", { client_slug: clientSlug || null });
  },

  fetchClientInsights(slug) {
    return this.get(`/api/client/${encodeURIComponent(slug)}/insights`);
  },

  fetchClientUpdateCheck(slug) {
    return this.get(`/api/client/${encodeURIComponent(slug)}/update-check`);
  },
};
