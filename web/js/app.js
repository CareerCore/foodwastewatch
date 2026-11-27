/**
 * FoodWasteWatch — Single-Page Application Logic
 * Prepared for Saffron & Cedar Kitchens
 */

document.addEventListener("DOMContentLoaded", async () => {
  App.init();
});

const App = {
  metadata: null,
  metrics: null,
  insights: null,
  dictionary: null,
  clients: [],
  activeClient: localStorage.getItem("fww-client") || "",
  activeClientSlug: null,
  activeClientName: null,
  currentViewMode: localStorage.getItem("foodwastewatch_view_mode") || "client",
  weeklyData: null,
  weeklyActiveView: "summary-grid",
  pendingReplacePayload: null,

  async init() {
    this.initTheme();
    this.initTabs();
    this.initViewMode();
    this.initAboutModal();
    this.initConflictModal();
    this.initForms();
    this.initModelSelector();

    try {
      await this.loadInitialData();
      this.populateDropdowns();
      await this.initActiveClient();
      await this.loadClients();
      this.renderOverview();
      this.initDailySheetTable();
      await this.loadRecentLogs();

      // Check URL parameters and hash for automated testing / navigation
      const urlParams = new URLSearchParams(window.location.search);
      if (urlParams.get("theme") === "dark") {
        this.setTheme("dark");
      }
      const hash = window.location.hash.replace("#", "");
      if (hash) {
        const targetBtn = document.querySelector(`.tab-btn[data-tab="${hash}"]`);
        if (targetBtn) {
          targetBtn.click();
          if (hash === "tab-weekly") {
            await this.handleUseSamplePlan();
          }
        }
      }
    } catch (err) {
      console.error("Initialization error:", err);
      this.showGlobalError("Failed to load backend operational data. Ensure the server is running and models are trained.");
    }
  },

  /* -------------------------------------------------------------
     TOAST NOTIFICATIONS
  ------------------------------------------------------------- */
  showToast(message, type = "info", duration = 4000) {
    const container = document.getElementById("toast-container");
    if (!container) return;

    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    let icon = "ℹ️";
    if (type === "success") icon = "✅";
    if (type === "warning") icon = "⚠️";
    if (type === "danger") icon = "❌";

    toast.innerHTML = `<span>${icon}</span><span>${message}</span>`;
    container.appendChild(toast);

    setTimeout(() => {
      toast.style.animation = "toastSlideOut 0.25s ease-in forwards";
      setTimeout(() => toast.remove(), 250);
    }, duration);
  },

  showGlobalError(msg) {
    const banner = document.getElementById("global-error");
    if (banner) {
      banner.textContent = msg;
      banner.style.display = "block";
    }
  },

  hideGlobalError() {
    const banner = document.getElementById("global-error");
    if (banner) {
      banner.style.display = "none";
    }
  },

  /* -------------------------------------------------------------
     THEME MANAGEMENT
  ------------------------------------------------------------- */
  initTheme() {
    const saved = localStorage.getItem("fww-theme");
    const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    const initial = saved || (prefersDark ? "dark" : "light");
    this.setTheme(initial);

    const toggleBtn = document.getElementById("theme-toggle");
    if (toggleBtn) {
      toggleBtn.addEventListener("click", () => {
        const current = document.documentElement.getAttribute("data-theme");
        const next = current === "dark" ? "light" : "dark";
        this.setTheme(next);
      });
    }
  },

  setTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("fww-theme", theme);
    const btn = document.getElementById("theme-toggle");
    if (btn) {
      btn.innerHTML = theme === "dark" ? "☀️ Light Mode" : "🌙 Dark Mode";
    }
    if (window.Charts && typeof Charts.retheme === "function") {
      Charts.retheme();
    }
  },

  /* -------------------------------------------------------------
     TAB NAVIGATION & CHART VISIBILITY
  ------------------------------------------------------------- */
  initTabs() {
    const tabBtns = document.querySelectorAll(".tab-btn");
    tabBtns.forEach((btn) => {
      btn.addEventListener("click", () => {
        const targetId = btn.getAttribute("data-tab");
        tabBtns.forEach((b) => b.classList.remove("active"));
        document.querySelectorAll(".tab-pane").forEach((p) => p.classList.remove("active"));

        btn.classList.add("active");
        const targetPane = document.getElementById(targetId);
        if (targetPane) {
          targetPane.classList.add("active");
          this.onTabVisible(targetId);
        }
      });
    });

    // Handle in-page tab link buttons
    document.addEventListener("click", (e) => {
      const link = e.target.closest(".tab-link-btn");
      if (link) {
        e.preventDefault();
        const tabTarget = link.getAttribute("href") ? link.getAttribute("href").replace("#", "") : link.getAttribute("data-tab");
        const btn = document.querySelector(`.tab-btn[data-tab="${tabTarget}"]`);
        if (btn) btn.click();
      }
    });
  },

  onTabVisible(tabId) {
    if (tabId === "tab-overview") {
      this.renderOverview();
    } else if (tabId === "tab-insights") {
      this.renderInsights();
    }
  },

  /* -------------------------------------------------------------
     VIEW MODE (CLIENT VIEW VS ADMIN VIEW)
  ------------------------------------------------------------- */
  initViewMode() {
    const btnClient = document.getElementById("btn-view-client");
    const btnAdmin = document.getElementById("btn-view-admin");
    if (btnClient) {
      btnClient.addEventListener("click", () => this.setViewMode("client"));
    }
    if (btnAdmin) {
      btnAdmin.addEventListener("click", () => this.setViewMode("admin"));
    }
    this.setViewMode(this.currentViewMode || "client");
  },

  setViewMode(mode) {
    this.currentViewMode = mode;
    localStorage.setItem("foodwastewatch_view_mode", mode);

    document.body.classList.remove("mode-client", "mode-admin");
    document.body.classList.add(`mode-${mode}`);

    const btnClient = document.getElementById("btn-view-client");
    const btnAdmin = document.getElementById("btn-view-admin");
    if (btnClient && btnAdmin) {
      if (mode === "client") {
        btnClient.classList.add("active");
        btnAdmin.classList.remove("active");
      } else {
        btnAdmin.classList.add("active");
        btnClient.classList.remove("active");
      }
    }

    this.updateHeaderBrandSubtitle();
    this.updateModelBadge();

    // Re-render overview or insights if on those tabs
    const activePane = document.querySelector(".tab-pane.active");
    if (activePane) {
      if (activePane.id === "tab-overview") {
        this.renderOverview();
      } else if (activePane.id === "tab-insights") {
        this.renderInsights();
      }
    }
  },

  updateHeaderBrandSubtitle() {
    const sub = document.getElementById("header-brand-subtitle");
    if (!sub) return;
    if (this.currentViewMode === "client") {
      sub.textContent = this.activeClientName || "Perishable Demand & Waste Planning";
    } else {
      sub.textContent = "Perishable Demand & Waste Planning";
    }
  },

  async initActiveClient() {
    try {
      const res = await API.fetchActiveClient();
      this.activeClientSlug = res.active_client_slug || null;
      this.activeClientName = res.active_client_name || null;
      if (this.currentViewMode === "client" && this.activeClientSlug) {
        this.activeClient = this.activeClientSlug;
      }
      this.updateHeaderBrandSubtitle();
      this.updateModelBadge();
    } catch (err) {
      console.warn("Could not fetch active client:", err);
      this.activeClientSlug = null;
      this.activeClientName = null;
    }
  },

  getClientParam() {
    if (this.currentViewMode === "client") {
      return this.activeClientSlug || null;
    }
    return this.activeClient ? this.activeClient : "standard";
  },

  /* -------------------------------------------------------------
     SAFE DOM HELPER & REUSABLE LOADING STATE COMPONENT
  ------------------------------------------------------------- */
  setHTML(id, html) {
    const el = document.getElementById(id);
    if (!el) {
      console.warn(`[FWW] Missing element id: #${id}`);
      return false;
    }
    el.innerHTML = html;
    return true;
  },

  setLoading(container, button, message = "Processing...", stepText = "", noteText = "") {
    if (button) {
      button.disabled = true;
      button.setAttribute("aria-busy", "true");
      button._origText = button.innerHTML;
      button.innerHTML = `<span class="spinner" style="margin-right:0.4rem;"></span> Processing...`;
    }
    if (container) {
      container._origDisplay = container.style.display;
      container.style.display = "block";
      container.setAttribute("aria-busy", "true");
      const stepHtml = stepText ? `<div class="loading-step-text" style="margin-top:0.35rem;">${stepText}</div>` : "";
      const noteHtml = noteText ? `<div class="loading-note-text" style="margin-top:0.5rem; font-size:0.85rem; color:var(--text-secondary);">${noteText}</div>` : "";
      container.innerHTML = `
        <div class="loading-overlay">
          <div class="loading-spinner"></div>
          <div class="loading-message" style="margin-top:0.75rem;">${message}</div>
          ${stepHtml}
          ${noteHtml}
        </div>
      `;
    }
  },

  updateLoadingStep(container, stepText) {
    if (container) {
      const stepEl = container.querySelector(".loading-step-text");
      if (stepEl) {
        stepEl.textContent = stepText;
      }
    }
  },

  clearLoading(container, button) {
    if (button) {
      button.disabled = false;
      button.removeAttribute("aria-busy");
      if (button._origText !== undefined) {
        button.innerHTML = button._origText;
        delete button._origText;
      }
    }
    if (container) {
      container.removeAttribute("aria-busy");
    }
  },

  /* -------------------------------------------------------------
     ABOUT MODAL
  ------------------------------------------------------------- */
  initAboutModal() {
    const openBtn = document.getElementById("btn-open-about");
    const closeBtn = document.getElementById("btn-close-about");
    const modal = document.getElementById("about-modal");

    if (openBtn && modal) {
      openBtn.addEventListener("click", () => {
        this.populateAboutModal();
        modal.style.display = "flex";
      });
    }
    if (closeBtn && modal) {
      closeBtn.addEventListener("click", () => {
        modal.style.display = "none";
      });
    }
    if (modal) {
      modal.addEventListener("click", (e) => {
        if (e.target === modal) modal.style.display = "none";
      });
    }
  },

  populateAboutModal() {
    // Client view about modal: Estimates last refreshed <date>
    const clientRefreshedEl = document.getElementById("about-client-refreshed-date");
    if (clientRefreshedEl) {
      if (this.activeClientSlug) {
        const clientObj = this.clients.find((c) => c.client_slug === this.activeClientSlug);
        clientRefreshedEl.textContent = clientObj?.last_updated_date || clientObj?.measured_date || clientObj?.data_period?.end || "2026-11-23";
      } else {
        const meta = this.metrics?.metadata || {};
        clientRefreshedEl.textContent = meta.training_timestamp ? meta.training_timestamp.slice(0, 10) : "2026-03-01";
      }
    }

    // Admin view about modal: 2025 records details
    if (!this.metrics) return;
    const meta = this.metrics.metadata || {};
    const d = this.metrics.demand_forecaster?.test_metrics || {};
    const pre = this.metrics.pre_purchase_risk_classifier?.test_metrics || {};
    const eod = this.metrics.end_of_day_classifier?.test_metrics || {};

    const trainedDate = meta.training_timestamp ? meta.training_timestamp.slice(0, 10) : "2026-03-01";
    document.getElementById("about-last-trained").textContent = trainedDate;
    document.getElementById("about-demand-mae").textContent = d.MAE ? `${d.MAE.toFixed(1)} u` : "16.1 u";
    document.getElementById("about-demand-r2").textContent = d.R2 !== undefined ? d.R2.toFixed(3) : "0.551";
    document.getElementById("about-risk-f1").textContent = pre.Macro_F1 ? pre.Macro_F1.toFixed(2) : "0.45";
    document.getElementById("about-eod-f1").textContent = eod.Macro_F1 ? eod.Macro_F1.toFixed(2) : "0.59";
  },

  /* -------------------------------------------------------------
     CONFLICT MODAL
  ------------------------------------------------------------- */
  initConflictModal() {
    const modal = document.getElementById("conflict-modal");
    const closeBtn = document.getElementById("btn-close-conflict");
    const cancelBtn = document.getElementById("btn-cancel-conflict");
    const confirmBtn = document.getElementById("btn-confirm-conflict");

    const hideModal = () => {
      if (modal) modal.style.display = "none";
      this.pendingReplacePayload = null;
    };

    if (closeBtn) closeBtn.addEventListener("click", hideModal);
    if (cancelBtn) cancelBtn.addEventListener("click", hideModal);
    if (modal) {
      modal.addEventListener("click", (e) => {
        if (e.target === modal) hideModal();
      });
    }

    if (confirmBtn) {
      confirmBtn.addEventListener("click", async () => {
        if (!this.pendingReplacePayload) return;
        const payload = { ...this.pendingReplacePayload, replace: true };
        hideModal();
        await this.submitDailyLogPayload(payload);
      });
    }
  },

  showConflictModal(message, payload) {
    this.pendingReplacePayload = payload;
    const modal = document.getElementById("conflict-modal");
    const msgEl = document.getElementById("conflict-modal-message");
    if (msgEl) msgEl.textContent = message;
    if (modal) modal.style.display = "flex";
  },

  /* -------------------------------------------------------------
     MODEL SELECTOR & CLEARING STALE RESULTS
  ------------------------------------------------------------- */
  initModelSelector() {
    const select = document.getElementById("global-model-select");
    if (select) {
      select.addEventListener("change", () => {
        this.switchActiveModel(select.value);
      });
    }
  },

  switchActiveModel(newSlug, isFromOnboard = false) {
    const oldSlug = this.activeClient;
    this.activeClient = newSlug;
    if (newSlug) {
      localStorage.setItem("fww-client", newSlug);
    } else {
      localStorage.removeItem("fww-client");
    }

    this.updateModelBadge();

    // Clear every result panel across all tabs
    this.clearAllResults();

    const clientObj = this.clients.find((c) => c.client_slug === newSlug);
    const clientName = clientObj ? clientObj.client_name : newSlug;
    const modelLabel = newSlug ? `Tuned to ${clientName}` : "Standard";

    if (isFromOnboard) {
      this.showToast(`Now using models tuned to ${clientName}.`, "success");
    } else {
      this.showToast(`Switched to ${modelLabel}. Previous results cleared. Run again.`, "info");
    }

    // Refresh Overview and Insights for the active model
    this.renderOverview();
    this.renderInsights();

    // Update Daily Waste Log UI state based on active client
    this.updateDailySheetClientState();
  },

  clearAllResults() {
    // 1. Daily Purchase Sheet
    const dailyResults = document.getElementById("daily-plan-results");
    if (dailyResults) dailyResults.style.display = "none";
    const dailyTbody = document.getElementById("daily-plan-tbody");
    if (dailyTbody) dailyTbody.innerHTML = "";

    // 2. Weekly Purchase Sheet
    this.weeklyData = null;
    const weeklyKpi = document.getElementById("weekly-kpi-summary");
    if (weeklyKpi) weeklyKpi.style.display = "none";
    const weeklyControls = document.getElementById("weekly-view-controls");
    if (weeklyControls) weeklyControls.style.display = "none";
    const weeklyGrid = document.getElementById("weekly-grid-card");
    if (weeklyGrid) weeklyGrid.style.display = "none";
    const weeklyDetailed = document.getElementById("weekly-detailed-card");
    if (weeklyDetailed) weeklyDetailed.style.display = "none";
    const weeklyErrors = document.getElementById("weekly-batch-errors");
    if (weeklyErrors) weeklyErrors.style.display = "none";
    const batchFileInput = document.getElementById("batch-file-input");
    if (batchFileInput) batchFileInput.value = "";

    // 3. Pre-Purchase Waste Risk Screening
    const riskResult = document.getElementById("risk-result-card");
    if (riskResult) riskResult.style.display = "none";

    // 4. End-of-Day Review
    const eodResult = document.getElementById("eod-result-card");
    if (eodResult) eodResult.style.display = "none";
  },

  updateModelBadge() {
    const badge = document.getElementById("active-model-badge");
    const select = document.getElementById("global-model-select");

    const activeSlug = this.currentViewMode === "client" ? this.activeClientSlug : this.activeClient;
    const clientObj = this.clients.find((c) => c.client_slug === activeSlug);
    const clientName = clientObj ? clientObj.client_name : (this.activeClientName || "Standard");

    if (badge) {
      if (!this.activeClient) {
        badge.textContent = "Active: Standard";
        badge.className = "badge badge-primary";
        if (select) select.value = "";
      } else {
        badge.textContent = `Active: Tuned to ${this.getActiveClientName()}`;
        badge.className = "badge";
        badge.style.backgroundColor = "var(--success-subtle)";
        badge.style.color = "var(--success)";
        badge.style.border = "1px solid var(--success)";
        if (select) select.value = this.activeClient;
      }
    }

    // Update badges on result cards
    const dailyBadge = document.getElementById("daily-model-used-badge");
    const weeklyBadge = document.getElementById("weekly-model-used-badge");
    const riskBadge = document.getElementById("risk-model-badge");
    const eodBadge = document.getElementById("eod-model-badge");

    const getBadgeLabel = () => {
      if (this.currentViewMode === "client") {
        return activeSlug ? `Personalised for ${clientName}` : "Standard Plan";
      } else {
        return this.activeClient ? `Model: Tuned to ${this.getActiveClientName()}` : "Model: Standard";
      }
    };

    const label = getBadgeLabel();
    if (dailyBadge) dailyBadge.textContent = label;
    if (weeklyBadge) weeklyBadge.textContent = label;
    if (riskBadge) riskBadge.textContent = label;
    if (eodBadge) eodBadge.textContent = label;
  },

  getActiveClientName() {
    if (!this.activeClient) return "Standard";
    const found = this.clients.find((c) => c.client_slug === this.activeClient);
    return found ? found.client_name : this.activeClient;
  },

  async loadClients() {
    try {
      const res = await API.fetchClients();
      this.clients = res.clients || [];

      // Verify if saved activeClient still exists. If not, reset to Standard!
      if (this.activeClient && !this.clients.some((c) => c.client_slug === this.activeClient)) {
        console.warn(`Saved client '${this.activeClient}' no longer exists. Resetting to Standard.`);
        this.activeClient = "";
        localStorage.removeItem("fww-client");
      }

      const select = document.getElementById("global-model-select");
      if (select) {
        select.innerHTML = '<option value="">Standard (Base Models)</option>';
        this.clients.forEach((c) => {
          const opt = document.createElement("option");
          opt.value = c.client_slug;
          opt.textContent = `Tuned: ${c.client_name}`;
          select.appendChild(opt);
        });
        select.value = this.activeClient;
      }

      this.updateModelBadge();
      this.renderSavedClients();
      this.updateClientEmptyBanner();
    } catch (err) {
      console.warn("Failed to load clients:", err);
    }
  },

  updateClientEmptyBanner() {
    const banner = document.getElementById("client-empty-banner");
    if (banner) {
      banner.style.display = this.clients.length === 0 ? "block" : "none";
    }
  },

  /* -------------------------------------------------------------
     DATA INGESTION & DROPDOWNS
  ------------------------------------------------------------- */
  async loadInitialData() {
    const [meta, metrics, insights, dict] = await Promise.all([
      API.fetchMeta(),
      API.fetchReport(),
      API.fetchInsights(),
      API.fetchDictionary(),
    ]);
    this.metadata = meta;
    this.metrics = metrics;
    this.insights = insights;
    this.dictionary = dict;
  },

  populateDropdowns() {
    if (!this.metadata) return;

    const today = new Date().toISOString().split("T")[0];
    document.querySelectorAll(".input-date-default").forEach((el) => {
      el.value = today;
    });

    document.querySelectorAll(".select-business-type").forEach((el) => {
      el.innerHTML = "";
      this.metadata.business_types.forEach((bt) => {
        const opt = document.createElement("option");
        opt.value = bt;
        opt.textContent = bt;
        el.appendChild(opt);
      });
    });

    document.querySelectorAll(".select-food-category").forEach((el) => {
      el.innerHTML = "";
      this.metadata.food_categories.forEach((fc) => {
        const opt = document.createElement("option");
        opt.value = fc;
        opt.textContent = fc;
        el.appendChild(opt);
      });
    });

    document.querySelectorAll(".select-weather").forEach((el) => {
      el.innerHTML = '<option value="">Unspecified (Average conditions)</option>';
      this.metadata.weather_types.forEach((w) => {
        const opt = document.createElement("option");
        opt.value = w;
        opt.textContent = w;
        el.appendChild(opt);
      });
    });
  },

  /* -------------------------------------------------------------
     OVERVIEW & CLIENT OUTLET RENDERING
  ------------------------------------------------------------- */
  async renderOverview() {
    await this.renderClientOverview();
    await this.renderAdminOverview();
  },

  async renderClientOverview() {
    const clientNameEl = document.getElementById("client-overview-name");
    const activeSlug = this.activeClientSlug;

    if (!activeSlug) {
      if (clientNameEl) clientNameEl.textContent = "No client set";
      const cards = document.getElementById("client-reliability-cards");
      if (cards) cards.innerHTML = `<p style="color:var(--text-secondary); font-size:0.9rem;">No client data uploaded yet. All results use the base models. Upload about 8 weeks of your records to get personalised estimates.</p>`;
      const accTrendBox = document.getElementById("client-accuracy-summary-text");
      if (accTrendBox) accTrendBox.textContent = "";
      return;
    }

    try {
      const summary = await API.fetchClientSummary(activeSlug);
      if (clientNameEl) clientNameEl.textContent = summary.client_name;

      // ---- (a) Three plain-language reliability cards ----
      const rel = summary.client_reliability || null;
      if (!rel || Object.keys(rel).length === 0) {
        console.warn("[FWW] client_reliability missing from summary response — no reliability data to display.");
      }
      const dem = rel?.demand || null;
      const cov = rel?.coverage || null;
      const warn = rel?.waste_warning || null;
      const perCat = rel?.per_category || [];
      const measDate = rel?.measured_on_date || summary.measured_date || "—";

      // Chip helper
      // Demand: >= 90% Reliable, >= 80% Fair, else Guide only
      // Coverage: >= 88% Reliable, >= 80% Fair, else Guide only
      // Waste warning: always Guide only
      function chip(label, cls) {
        return `<span class="rel-card-chip rel-chip-${cls}">${label}</span>`;
      }

      function fmtPct(val, key) {
        if (val == null) { console.warn(`[FWW] Missing reliability key: ${key}`); return "Not measured yet"; }
        return val.toFixed(1) + "%";
      }
      function fmtNum(val, key) {
        if (val == null) { console.warn(`[FWW] Missing reliability key: ${key}`); return "?"; }
        return val.toFixed(1);
      }

      const accPctRaw = dem?.demand_accuracy_pct ?? null;
      const accPct = accPctRaw ?? 0;
      const demChipCls = accPctRaw == null ? "guide" : accPct >= 90 ? "reliable" : accPct >= 80 ? "fair" : "guide";
      const demChipLabel = accPctRaw == null ? "Guide only" : accPct >= 90 ? "Reliable" : accPct >= 80 ? "Fair" : "Guide only";

      const slPct = rel?.service_level_pct ?? Math.round((summary.service_level ?? 0.80) * 100);
      const covPctRaw = cov?.coverage_pct ?? null;
      const covPct = covPctRaw ?? 0;
      const covDiff = Math.abs(covPct - slPct);
      const covChipCls = covPctRaw == null ? "guide" : covDiff <= 5 ? "reliable" : covDiff <= 10 ? "fair" : "guide";
      const covChipLabel = covPctRaw == null ? "Guide only" : covDiff <= 5 ? "Reliable" : covDiff <= 10 ? "Fair" : "Guide only";

      const demBig = accPctRaw != null ? `${accPct.toFixed(1)}% accurate` : "Not measured yet";
      const covBig = covPctRaw != null ? `${covPct.toFixed(1)}% of days` : "Not measured yet";
      const demLine = dem
        ? `Typically off by about ${fmtNum(dem.tuned_mae, "tuned_mae")} units a day (about ${fmtNum(dem.demand_err_pct, "demand_err_pct")}% of your average daily demand). A simple average would be off by about ${fmtNum(dem.naive_mae, "naive_mae")} units.`
        : "No measurement available yet.";
      const covLine = cov
        ? `You chose to cover about ${slPct}% of days; the order was enough on ${fmtPct(cov.coverage_pct, "coverage_pct")} of days, with about ${fmtNum(cov.avg_extra_units, "avg_extra_units")} extra units (${fmtNum(cov.extra_pct_of_demand, "extra_pct_of_demand")}% of demand).`
        : "No measurement available yet.";

      let warnLine;
      if (!warn) {
        warnLine = "No measurement available yet.";
      } else {
        const P = warn.num_flagged_high ?? 0;
        const Q = warn.num_actual_high ?? 0;
        const R = warn.high_precision_pct ?? 0;
        const G = warn.mode_accuracy_pct ?? 0;
        const modeLevel = warn.mode_level ?? "most common level";
        if (warn.too_few_high_cases) {
          warnLine = `Too few high-waste days in the records (${Q} actual High; caught ${P} of ${Q}) to give a reliable percentage. Always guessing ${modeLevel} would be right ${G.toFixed(1)}% of the time. Treat this as a rough guide only.`;
        } else {
          warnLine = `Caught ${P} of ${Q} high-waste days; when it warned High it was right ${R.toFixed(1)}% of the time. Always guessing ${modeLevel} would be right ${G.toFixed(1)}% of the time.`;
        }
      }

      const cardsEl = document.getElementById("client-reliability-cards");
      if (cardsEl) {
        cardsEl.innerHTML = `
          <div class="reliability-card-new">
            <div class="rel-card-title">Daily demand</div>
            <div class="rel-card-big">${demBig}</div>
            ${chip(demChipLabel, demChipCls)}
            <div class="rel-card-line">${demLine}</div>
          </div>
          <div class="reliability-card-new">
            <div class="rel-card-title">Orders that covered demand</div>
            <div class="rel-card-big">${covBig}</div>
            ${chip(covChipLabel, covChipCls)}
            <div class="rel-card-line">${covLine}</div>
          </div>
          <div class="reliability-card-new">
            <div class="rel-card-title">Early waste warning</div>
            <div class="rel-card-big">—</div>
            ${chip("Guide only", "guide")}
            <div class="rel-card-line">${warnLine}</div>
          </div>
        `;
      }

      // Category table
      const catWrap = document.getElementById("client-category-table-wrap");
      const catTbody = document.getElementById("client-category-tbody");
      if (catTbody && perCat.length > 0) {
        catTbody.innerHTML = perCat.map((c) => `
          <tr>
            <td><strong>${c.category}</strong></td>
            <td style="text-align:right;">${c.avg_daily_demand} units</td>
            <td style="text-align:right;">${c.typical_demand_error} units</td>
            <td style="text-align:right;">${c.demand_accuracy_pct}%</td>
            <td style="text-align:right;">~${c.avg_waste_units} units</td>
            <td style="text-align:right;">${c.typical_waste_error} units</td>
          </tr>
        `).join("");
        if (catWrap) catWrap.style.display = "";
      }

      const measLine = document.getElementById("client-reliability-measured-line");
      if (measLine) measLine.textContent = `Measured on your most recent records on ${measDate}.`;

      // Running short? 28-day card
      this.renderClientShortfall28d(activeSlug);

      // ---- (b) Live outlet facts ----
      const factDays = document.getElementById("client-fact-days");
      const factRecs = document.getElementById("client-fact-records");
      const factWaste = document.getElementById("client-fact-wasterate");
      const factSell = document.getElementById("client-fact-sellthrough");
      const factComp = document.getElementById("client-fact-14d-comp");
      const factSub = document.getElementById("client-fact-14d-sub");
      const factTop = document.getElementById("client-fact-topcategory");

      if (factDays) factDays.textContent = summary.total_days || summary.distinct_days || "—";
      if (factRecs) factRecs.textContent = summary.total_records ? summary.total_records.toLocaleString() : "—";
      if (factWaste) factWaste.textContent = `${(summary.average_waste_rate_pct || 0).toFixed(1)}%`;
      if (factSell) factSell.textContent = `${(summary.average_sell_through_pct || 0).toFixed(1)}%`;

      const pts = summary.waste_rate_change_pts !== undefined ? summary.waste_rate_change_pts : 0;
      const compSign = pts >= 0 ? "+" : "";
      if (factComp) factComp.textContent = `${compSign}${pts.toFixed(1)} pp`;
      if (factSub) factSub.textContent = `Recent: ${(summary.last_14d_waste_rate_pct || 0).toFixed(1)}% vs Prior: ${(summary.prev_14d_waste_rate_pct || 0).toFixed(1)}%`;
      if (factTop) factTop.textContent = summary.top_waste_category || "—";

      // Weekly waste chart
      if (window.Charts) Charts.renderClientWeeklyWaste(summary.weekly_waste_trend || []);

      // ---- (c) Your waste over time ----
      const wotCard = document.getElementById("client-waste-over-time-card");
      const wotContent = document.getElementById("client-waste-over-time-content");
      const wot = rel.waste_over_time || {};
      if (wotCard && wotContent && wot.has_8_weeks && wot.first_4w_waste_rate_pct != null && wot.latest_4w_waste_rate_pct != null) {
        const diff = wot.change_pp ?? (wot.latest_4w_waste_rate_pct - wot.first_4w_waste_rate_pct);
        const sign = diff >= 0 ? "+" : "";
        wotContent.innerHTML = `First 4 weeks: <strong>${wot.first_4w_waste_rate_pct.toFixed(1)}%</strong> waste rate &nbsp;→&nbsp; Latest 4 weeks: <strong>${wot.latest_4w_waste_rate_pct.toFixed(1)}%</strong> &nbsp;(<strong>${sign}${diff.toFixed(1)} percentage points</strong>)`;
        wotCard.style.display = "";
      } else if (wotCard) {
        wotCard.style.display = "none";
      }

      // ---- (d) How estimates improve with each refresh ----
      const hist = summary.update_history || [];
      const accText = document.getElementById("client-accuracy-summary-text");
      const trendBox = document.getElementById("client-accuracy-trend-box");

      if (hist.length >= 2) {
        if (window.Charts) Charts.renderClientAccuracyTrend(hist);
        if (trendBox) trendBox.style.display = "";
        if (accText) accText.textContent = `Each point is measured on the latest records at that refresh. ${hist.length} refreshes recorded.`;
      } else {
        if (trendBox) trendBox.style.display = "none";
        const firstDate = measDate;
        const firstAcc = accPct.toFixed(1);
        if (accText) accText.textContent = `First measurement ${firstDate}: demand accuracy about ${firstAcc}%. The next measurement appears after the monthly refresh.`;
      }
    } catch (err) {
      console.warn("Could not load client overview:", err);
    }
  },

  async renderAdminOverview() {
    if (!this.metrics) return;

    // Standard KPI cards and charts
    const meta = this.metrics.metadata || {};
    const d = this.metrics.demand_forecaster || {};
    const plan = this.metrics.purchase_planning || {};
    const eod = this.metrics.end_of_day_classifier?.test_metrics || {};

    const elRecords = document.getElementById("kpi-records");
    if (elRecords) elRecords.textContent = (meta.total_records || 8000).toLocaleString();

    const elDemandMae = document.getElementById("kpi-demand-mae");
    if (elDemandMae) elDemandMae.textContent = d.test_metrics ? `${d.test_metrics.MAE.toFixed(1)} u` : "—";

    const elImprovement = document.getElementById("kpi-demand-improvement");
    if (elImprovement) elImprovement.textContent = d.mae_improvement_pct ? `+${d.mae_improvement_pct.toFixed(1)}%` : "—";

    const elCoverage = document.getElementById("kpi-coverage");
    if (elCoverage) elCoverage.textContent = plan.test_coverage_pct ? `${plan.test_coverage_pct.toFixed(1)}%` : "—";

    const elEodAcc = document.getElementById("kpi-eod-acc");
    if (elEodAcc) elEodAcc.textContent = eod.Accuracy ? `${(eod.Accuracy * 100).toFixed(1)}%` : "—";

    if (window.Charts) {
      Charts.renderDemandBenchmark(d);
      if (this.insights && this.insights.waste_level_distribution) {
        Charts.renderWasteLevelDistribution(this.insights.waste_level_distribution);
      }
    }

    // Admin Client Accuracy Table (When client selected)
    const adminClientCard = document.getElementById("admin-client-accuracy-card");
    const adminBanner = document.getElementById("admin-update-banner");

    if (!this.activeClient) {
      if (adminClientCard) adminClientCard.style.display = "none";
      if (adminBanner) adminBanner.style.display = "none";
      return;
    }

    try {
      const summary = await API.fetchClientSummary(this.activeClient);
      if (adminClientCard) {
        adminClientCard.style.display = "block";
        document.getElementById("admin-client-card-name").textContent = summary.client_name;
        document.getElementById("client-measured-date").textContent = summary.measured_date || summary.last_updated_date || "—";
        document.getElementById("client-heldout-rows").textContent = summary.held_out_rows || 0;

        const m = summary.held_out_metrics || {};
        const accTbody = document.getElementById("client-overview-accuracy-tbody");
        if (accTbody) {
          accTbody.innerHTML = `
            <tr>
              <td><strong>Daily Demand Forecaster</strong></td>
              <td><span class="badge ${m.demand?.decision === 'tuned' ? 'badge-low' : 'badge-medium'}">${m.demand?.decision || "standard"}</span></td>
              <td>MAE = ${m.demand?.held_out_metrics?.standard?.mae?.toFixed(2) || "—"} u</td>
              <td><strong>MAE = ${m.demand?.held_out_metrics?.tuned?.mae?.toFixed(2) || "—"} u</strong></td>
              <td><strong style="color:var(--success);">${((1 - (m.demand?.held_out_metrics?.tuned?.mae || 1) / (m.demand?.held_out_metrics?.standard?.mae || 1)) * 100).toFixed(1)}% error reduction</strong></td>
            </tr>
            <tr>
              <td><strong>Pre-Purchase Risk Classifier</strong></td>
              <td><span class="badge ${m.risk?.decision === 'tuned' ? 'badge-low' : 'badge-medium'}">${m.risk?.decision || "standard"}</span></td>
              <td>Macro F1 = ${m.risk?.held_out_metrics?.standard?.macro_f1?.toFixed(2) || "—"}</td>
              <td><strong>Macro F1 = ${m.risk?.held_out_metrics?.tuned?.macro_f1?.toFixed(2) || "—"}</strong></td>
              <td><strong style="color:var(--success);">+${(((m.risk?.held_out_metrics?.tuned?.macro_f1 || 0) - (m.risk?.held_out_metrics?.standard?.macro_f1 || 0)) * 100).toFixed(1)} pts F1 gain</strong></td>
            </tr>
            <tr>
              <td><strong>Pre-Purchase Waste Units</strong></td>
              <td><span class="badge ${m.waste?.decision === 'tuned' ? 'badge-low' : 'badge-medium'}">${m.waste?.decision || "standard"}</span></td>
              <td>MAE = ${m.waste?.held_out_metrics?.standard?.mae?.toFixed(2) || "—"} u</td>
              <td><strong>MAE = ${m.waste?.held_out_metrics?.tuned?.mae?.toFixed(2) || "—"} u</strong></td>
              <td><strong style="color:var(--success);">${((1 - (m.waste?.held_out_metrics?.tuned?.mae || 1) / (m.waste?.held_out_metrics?.standard?.mae || 1)) * 100).toFixed(1)}% error reduction</strong></td>
            </tr>
          `;
        }
      }

      // Check monthly update rule (>=28 days elapsed and >=7 new logged days)
      if (adminBanner) {
        try {
          const updateCheck = await API.fetchClientUpdateCheck(this.activeClient);
          if (updateCheck.update_available) {
            adminBanner.style.display = "block";
            const reasonEl = document.getElementById("admin-update-reason");
            if (reasonEl) reasonEl.textContent = updateCheck.reason;
          } else {
            adminBanner.style.display = "none";
          }
        } catch {
          adminBanner.style.display = "none";
        }
      }
    } catch (err) {
      console.warn("Could not load admin client accuracy:", err);
      if (adminClientCard) adminClientCard.style.display = "none";
    }
  },

  async handleAdminMonthlyRefresh() {
    if (!this.activeClient) return;
    const btn = document.getElementById("btn-admin-refresh-client");
    this.setLoading(null, btn, "Running monthly model refresh...");
    try {
      const res = await API.refreshClient(this.activeClient);
      this.showToast(`Monthly refresh complete for '${res.profile.client_name}'.`, "success");
      await this.loadClients();
      await this.renderOverview();
      await this.renderInsights();
    } catch (err) {
      this.showGlobalError(`Monthly refresh failed: ${err.message}`);
    } finally {
      this.clearLoading(null, btn);
      if (btn) btn.textContent = "⚡ Run Monthly Refresh Now";
    }
  },

  /* -------------------------------------------------------------
     INSIGHTS RENDERING (CLIENT VIEW VS ADMIN VIEW)
  ------------------------------------------------------------- */
  renderInsights() {
    this.renderClientInsights();
    this.renderAdminInsights();
  },

  async renderClientInsights() {
    const nameEl = document.getElementById("insights-client-name");
    const activeSlug = this.activeClientSlug;

    if (!activeSlug) {
      if (nameEl) nameEl.textContent = "Standard Models (No Client Set)";
      return;
    }

    try {
      const data = await API.fetchClientInsights(activeSlug);
      if (nameEl) nameEl.textContent = data.summary?.client_name || activeSlug;

      if (window.Charts) {
        Charts.renderClientFormatWaste(data.format_waste_rates || []);
        Charts.renderClientCategoryWaste(data.category_waste_rates || []);
        Charts.renderClientWeekdayDemand(data.weekday_demand || []);
        Charts.renderClientWeeklyTrend(data.weekly_trend || []);
      }
    } catch (err) {
      console.warn("Failed to load client insights:", err);
    }
  },

  renderAdminInsights() {
    if (!this.insights || !window.Charts) return;
    const ins = this.insights;
    Charts.renderWasteByOutlet(ins.by_business_type || ins.waste_by_outlet);
    Charts.renderWasteByCategory(ins.by_food_category || ins.waste_by_category);
    Charts.renderWeekdayTrends(ins.by_day_of_week || ins.weekday_trends);
    Charts.renderMonthlyTrends(ins.by_month || ins.monthly_trends);
  },

  /* -------------------------------------------------------------
     FORMS & INTERACTION HANDLERS
  ------------------------------------------------------------- */
  initForms() {
    // 1. Daily Purchase Sheet
    const btnDaily = document.getElementById("btn-generate-daily-plan");
    if (btnDaily) btnDaily.addEventListener("click", () => this.handleGenerateDailyPlan());
    const btnDailyCsv = document.getElementById("btn-download-daily-csv");
    if (btnDailyCsv) btnDailyCsv.addEventListener("click", () => this.downloadDailySheetCsv());

    // 2. Weekly Purchase Sheet (Batch + Shopping Grid + Detailed Records)
    const fileInput = document.getElementById("batch-file-input");
    if (fileInput) fileInput.addEventListener("change", (e) => this.handleBatchFileUpload(e));
    const btnSamplePlan = document.getElementById("btn-use-sample-plan");
    if (btnSamplePlan) btnSamplePlan.addEventListener("click", () => this.handleUseSamplePlan());
    const outletFilter = document.getElementById("weekly-outlet-filter");
    if (outletFilter) {
      outletFilter.addEventListener("change", () => {
        this.renderWeeklyShoppingGrid();
        this.renderWeeklyDetailedRecords();
      });
    }
    const btnViewGrid = document.getElementById("btn-view-summary-grid");
    if (btnViewGrid) {
      btnViewGrid.addEventListener("click", () => this.switchWeeklyView("summary-grid"));
    }
    const btnViewDetailed = document.getElementById("btn-view-detailed-records");
    if (btnViewDetailed) {
      btnViewDetailed.addEventListener("click", () => this.switchWeeklyView("detailed-records"));
    }
    const btnExpandAll = document.getElementById("btn-expand-all-dates");
    if (btnExpandAll) {
      btnExpandAll.addEventListener("click", () => {
        document.querySelectorAll("#weekly-detailed-date-sections .weekly-date-card").forEach((el) => (el.open = true));
      });
    }
    const btnCollapseAll = document.getElementById("btn-collapse-all-dates");
    if (btnCollapseAll) {
      btnCollapseAll.addEventListener("click", () => {
        document.querySelectorAll("#weekly-detailed-date-sections .weekly-date-card").forEach((el) => (el.open = false));
      });
    }
    const btnGridCsv = document.getElementById("btn-download-grid-csv");
    if (btnGridCsv) btnGridCsv.addEventListener("click", () => this.downloadShoppingGridCsv());
    const btnFlatCsv = document.getElementById("btn-download-flat-csv");
    if (btnFlatCsv) btnFlatCsv.addEventListener("click", () => this.downloadDetailedRecordsCsv());

    // 3. Pre-Purchase Waste Risk Screening
    const btnRisk = document.getElementById("btn-check-risk");
    if (btnRisk) btnRisk.addEventListener("click", () => this.handleCheckRisk());

    // 4. End-of-Day Review
    const eodPurch = document.getElementById("eod-purchase-qty");
    const eodSold = document.getElementById("eod-sold-qty");
    const eodRem = document.getElementById("eod-rem-qty");
    const eodErr = document.getElementById("eod-validation-error");

    const updateEodRemaining = () => {
      const p = parseInt(eodPurch.value, 10) || 0;
      const s = parseInt(eodSold.value, 10) || 0;
      const rem = Math.max(0, p - s);
      eodRem.value = rem;
      if (s > p) {
        eodErr.style.display = "block";
        eodErr.textContent = `⚠️ Units Sold (${s}) cannot exceed Purchased Units (${p}).`;
      } else {
        eodErr.style.display = "none";
      }
    };
    if (eodPurch && eodSold) {
      eodPurch.addEventListener("input", updateEodRemaining);
      eodSold.addEventListener("input", updateEodRemaining);
    }
    const btnEod = document.getElementById("btn-submit-review");
    if (btnEod) btnEod.addEventListener("click", () => this.handleSubmitReview());

    // 5. Daily Waste Log (One Form)
    const btnSaveSheet = document.getElementById("btn-save-daily-sheet");
    if (btnSaveSheet) btnSaveSheet.addEventListener("click", () => this.handleSaveDailySheet());

    const btnCopyYesterday = document.getElementById("btn-copy-yesterday-purchases");
    if (btnCopyYesterday) btnCopyYesterday.addEventListener("click", () => this.handleCopyYesterdayPurchases());

    const btnRefreshLogs = document.getElementById("btn-refresh-logs");
    if (btnRefreshLogs) btnRefreshLogs.addEventListener("click", () => this.loadRecentLogs());

    // 6. Client Setup
    const btnOnboard = document.getElementById("btn-run-client-onboard");
    if (btnOnboard) btnOnboard.addEventListener("click", () => this.handleClientOnboard());

    const btnRefreshClients = document.getElementById("btn-refresh-clients-list");
    if (btnRefreshClients) btnRefreshClients.addEventListener("click", () => this.loadClients());

    // Client Learning from Logs handlers
    const btnUpdateNow = document.getElementById("btn-client-update-now");
    if (btnUpdateNow) {
      btnUpdateNow.addEventListener("click", async () => {
        if (!this.activeClient) return;
        btnUpdateNow.disabled = true;
        btnUpdateNow.textContent = "⏳ Updating...";
        try {
          const res = await API.updateClientFromLogs(this.activeClient);
          this.showToast(res.message, "success");
          await this.renderOverview();
          await this.loadClients();
        } catch (err) {
          this.showToast(`Update failed: ${err.message}`, "danger");
        } finally {
          btnUpdateNow.disabled = false;
          btnUpdateNow.textContent = "⚡ Update model with new data";
        }
      });
    }

    const autoToggle = document.getElementById("toggle-client-auto-update");
    if (autoToggle) {
      autoToggle.addEventListener("change", async () => {
        if (!this.activeClient) return;
        try {
          await API.toggleClientAutoUpdate(this.activeClient, autoToggle.checked);
          this.showToast(`Auto-update set to ${autoToggle.checked ? "Enabled" : "Disabled"}.`, "info");
        } catch (err) {
          this.showToast(`Failed to toggle auto-update: ${err.message}`, "danger");
        }
      });
    }

    // Monthly refresh in Admin banner
    const btnAdminRefresh = document.getElementById("btn-admin-refresh-client");
    if (btnAdminRefresh) {
      btnAdminRefresh.addEventListener("click", () => this.handleAdminMonthlyRefresh());
    }
  },

  /* -------------------------------------------------------------
     DAILY PURCHASE PLAN
  ------------------------------------------------------------- */
  async handleGenerateDailyPlan() {
    const date = document.getElementById("daily-plan-date").value;
    const biz = document.getElementById("daily-plan-biz").value;
    const btn = document.getElementById("btn-generate-daily-plan");
    const resultsCard = document.getElementById("daily-plan-results");

    const categoryPromos = {};
    if (this.metadata) {
      this.metadata.food_categories.forEach((cat) => {
        const cleanId = cat.replace(/\s+/g, "_");
        const cb = document.getElementById(`promo-${cleanId}`);
        categoryPromos[cat] = cb && cb.checked ? "Yes" : "No";
      });
    }

    this.setLoading(resultsCard, btn, "Calculating calibrated purchase quantities...");
    this.hideGlobalError();

    try {
      const res = await API.postDemandPlan(date, biz, categoryPromos, this.getClientParam());
      resultsCard.innerHTML = `
        <div class="card-title">
          <span>Suggested Purchase Quantities (Suggested quantities include a safety buffer)</span>
          <div style="display:flex; gap:0.5rem; align-items:center;">
            <span id="daily-model-used-badge" class="badge badge-primary">Model: Standard</span>
            <button id="btn-download-daily-csv" class="btn btn-secondary"
              style="font-size:0.8rem; padding:0.4rem 0.8rem;">Download CSV</button>
          </div>
        </div>
        <div id="daily-stale-alert" class="notice-box warning" style="display:none; margin-bottom:1rem;">
          ⚠️ <strong>Notice:</strong> Target order date is over 14 days newer than latest client history record.
          Predictions rely on base seasonality. Log recent days to keep tuned estimates current.
        </div>
        <div class="table-responsive">
          <table class="data-table">
            <thead>
              <tr>
                <th>Food Category</th>
                <th>Promotion</th>
                <th>Demand Forecast</th>
                <th>Safety Buffer (%)</th>
                <th>Suggested Order</th>
              </tr>
            </thead>
            <tbody id="daily-plan-tbody"></tbody>
            <tfoot>
              <tr style="font-weight: 700; background-color: var(--bg-subtle);">
                <td colspan="2">Total Units Across All Categories</td>
                <td id="daily-plan-total-forecast">—</td>
                <td>Weighted Buffer</td>
                <td id="daily-plan-total-suggested" style="color: var(--primary); font-size: 1.15rem;">—</td>
              </tr>
            </tfoot>
          </table>
        </div>
      `;
      // Reattach CSV download listener
      const btnCsv = document.getElementById("btn-download-daily-csv");
      if (btnCsv) btnCsv.addEventListener("click", () => this.downloadDailySheetCsv());

      const tbody = document.getElementById("daily-plan-tbody");
      res.items.forEach((item) => {
        const tr = document.createElement("tr");
        const cushion = item.suggested_quantity - Math.round(item.forecast);
        const leftoverStr = item.expected_waste_units != null ? `~${Math.round(item.expected_waste_units)} units` : "—";
        const noteHtml = item.cushion_note ? `<div style="font-size:0.76rem; color:var(--text-muted); margin-top:0.15rem;">${item.cushion_note}</div>` : "";
        tr.innerHTML = `
          <td><strong>${item.food_category}</strong>${noteHtml}</td>
          <td>${item.promotion === "Yes" ? '<span class="badge" style="background:var(--primary-subtle); color:var(--primary);">Promotion</span>' : "Regular"}</td>
          <td>${item.forecast.toFixed(1)} units</td>
          <td>+${item.buffer_pct.toFixed(1)}%</td>
          <td><strong style="color:var(--primary); font-size:1.05rem;">${item.suggested_quantity}</strong> units</td>
          <td style="color:var(--text-secondary);">+${cushion} units</td>
          <td style="color:var(--warning, #d97706);">${leftoverStr}</td>
        `;
        tbody.appendChild(tr);
      });

      document.getElementById("daily-plan-total-forecast").textContent = `${res.total_forecast.toFixed(1)} units`;
      document.getElementById("daily-plan-total-suggested").textContent = `${res.total_suggested_quantity} units`;
      const totalCushionEl = document.getElementById("daily-plan-total-cushion");
      const totalLeftoverEl = document.getElementById("daily-plan-total-leftover");
      if (totalCushionEl) {
        const totCushion = res.items.reduce((s, it) => s + (it.suggested_quantity - Math.round(it.forecast)), 0);
        totalCushionEl.textContent = `+${totCushion} units`;
      }
      if (totalLeftoverEl) {
        const hasWaste = res.items.some((it) => it.expected_waste_units != null);
        const totLeftover = res.items.reduce((s, it) => s + (it.expected_waste_units != null ? it.expected_waste_units : 0), 0);
        totalLeftoverEl.textContent = hasWaste ? `~${Math.round(totLeftover)} units` : "—";
      }

      const badge = document.getElementById("daily-model-used-badge");
      if (badge) {
        if (this.currentViewMode === "client") {
          badge.textContent = `Personalised for ${this.activeClientName || "your outlet"}`;
          badge.className = "client-badge-neutral";
        } else {
          badge.textContent = `Model: ${res.model_used || "Standard"}`;
        }
      }
      const staleAlert = document.getElementById("daily-stale-alert");
      if (staleAlert) {
        staleAlert.style.display = res.history_stale_warning ? "block" : "none";
      }

      this.currentDailyPlan = res;
      resultsCard.style.display = "block";
    } catch (err) {
      this.showGlobalError(`Daily planning calculation failed: ${err.message}`);
      resultsCard.style.display = "none";
    } finally {
      this.clearLoading(resultsCard, btn);
      if (btn) btn.textContent = "Calculate Purchase Sheet";
    }
  },

  downloadDailySheetCsv() {
    if (!this.currentDailyPlan) return;
    const date = document.getElementById("daily-plan-date").value;
    const biz = document.getElementById("daily-plan-biz").value;

    let csv = "Date,Business_Type,Food_Category,Promotion,Expected_Demand,Buffer_Pct,Suggested_Order,Extra_Cushion,Likely_Leftover\n";
    this.currentDailyPlan.items.forEach((item) => {
      const cushion = item.suggested_quantity - Math.round(item.forecast);
      const leftover = item.expected_waste_units != null ? Math.round(item.expected_waste_units) : "";
      csv += `${date},${biz},${item.food_category},${item.promotion},${item.forecast.toFixed(1)},${item.buffer_pct.toFixed(1)},${item.suggested_quantity},${cushion},${leftover}\n`;
    });
    this._triggerCsvDownload(csv, `daily_purchase_sheet_${date}_${biz.toLowerCase()}.csv`);
  },

  /* -------------------------------------------------------------
     WEEKLY BATCH & SHOPPING GRID
  ------------------------------------------------------------- */
  async handleUseSamplePlan() {
    this.hideGlobalError();
    try {
      const res = await fetch("/samples/upcoming_week_plan.csv");
      if (!res.ok) throw new Error("Could not load sample plan CSV.");
      const csvText = await res.text();
      this.processWeeklyCsvText(csvText);
    } catch (err) {
      this.showGlobalError(`Failed to load sample plan: ${err.message}`);
    }
  },

  handleBatchFileUpload(event) {
    const file = event.target.files[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (e) => {
      this.processWeeklyCsvText(e.target.result);
    };
    reader.readAsText(file);
  },

  async processWeeklyCsvText(csvText) {
    const errorBox = document.getElementById("weekly-batch-errors");
    if (errorBox) {
      errorBox.style.display = "none";
      errorBox.innerHTML = "";
    }
    this.hideGlobalError();

    const lines = csvText.trim().split("\n");
    if (lines.length < 2) {
      this.showWeeklyError("The CSV file is empty or missing data rows.");
      return;
    }

    const header = lines[0].split(",").map((c) => c.trim().toLowerCase());
    const dateIdx = header.indexOf("date");
    const bizIdx = header.indexOf("business_type");
    const catIdx = header.indexOf("food_category");
    const promoIdx = header.indexOf("promotion");

    if (dateIdx === -1 || bizIdx === -1 || catIdx === -1) {
      this.showWeeklyError("CSV must contain columns: 'date', 'business_type', 'food_category'.");
      return;
    }

    const items = [];
    for (let i = 1; i < lines.length; i++) {
      const parts = lines[i].split(",").map((p) => p.trim());
      if (parts.length >= 3 && parts[dateIdx]) {
        items.push({
          date: parts[dateIdx],
          business_type: parts[bizIdx],
          food_category: parts[catIdx],
          promotion: promoIdx !== -1 && parts[promoIdx] ? parts[promoIdx] : "No",
        });
      }
    }

    if (items.length === 0) {
      this.showWeeklyError("No valid rows parsed from weekly plan CSV.");
      return;
    }

    const btnSample = document.getElementById("btn-use-sample-plan");
    this.setLoading(null, btnSample, "Calculating 7-day batch purchase plan...");

    try {
      const res = await API.postDemandBatch(items, this.getClientParam());
      if (!res.success) {
        const errList = (res.errors || [])
          .map((e) => `Row ${e.row_index + 1}: ${e.errors.join(", ")}`)
          .slice(0, 5)
          .join("<br>");
        this.showWeeklyError(`Batch validation failed on ${res.error_count} row(s):<br>${errList}`);
        return;
      }
      this.weeklyData = res.results;
      this.renderWeeklyShoppingGrid();
      this.renderWeeklyDetailedRecords();

      const viewControls = document.getElementById("weekly-view-controls");
      if (viewControls) viewControls.style.display = "block";
      this.switchWeeklyView(this.weeklyActiveView || "summary-grid");
    } catch (err) {
      this.showWeeklyError(`Batch planning submission error: ${err.message}`);
    } finally {
      this.clearLoading(null, btnSample);
      if (btnSample) btnSample.textContent = "📋 Use sample plan";
    }
  },

  showWeeklyError(msg) {
    const errorBox = document.getElementById("weekly-batch-errors");
    if (errorBox) {
      errorBox.innerHTML = `⚠️ <strong>Upload Error:</strong> ${msg}`;
      errorBox.style.display = "block";
    } else {
      this.showGlobalError(msg);
    }
  },

  switchWeeklyView(view) {
    this.weeklyActiveView = view;
    const btnGrid = document.getElementById("btn-view-summary-grid");
    const btnDetailed = document.getElementById("btn-view-detailed-records");
    const cardGrid = document.getElementById("weekly-grid-card");
    const cardDetailed = document.getElementById("weekly-detailed-card");

    if (view === "summary-grid") {
      if (btnGrid) btnGrid.classList.add("active");
      if (btnDetailed) btnDetailed.classList.remove("active");
      if (this.weeklyData) {
        if (cardGrid) cardGrid.style.display = "block";
        if (cardDetailed) cardDetailed.style.display = "none";
      }
    } else {
      if (btnDetailed) btnDetailed.classList.add("active");
      if (btnGrid) btnGrid.classList.remove("active");
      if (this.weeklyData) {
        if (cardDetailed) cardDetailed.style.display = "block";
        if (cardGrid) cardGrid.style.display = "none";
      }
    }
  },

  renderWeeklyShoppingGrid() {
    if (!this.weeklyData || this.weeklyData.length === 0) return;

    const filterOutlet = document.getElementById("weekly-outlet-filter").value;
    const filteredRows = filterOutlet === "ALL" ? this.weeklyData : this.weeklyData.filter((r) => r.business_type === filterOutlet);

    const dates = Array.from(new Set(filteredRows.map((r) => r.date))).sort();
    const categories = this.metadata?.food_categories || ["Bakery", "Dairy", "Fruits", "Meat", "Prepared Food", "Vegetables"];

    const matrix = {};
    const demandMatrix = {};
    categories.forEach((cat) => {
      matrix[cat] = {};
      demandMatrix[cat] = {};
      dates.forEach((d) => {
        matrix[cat][d] = 0;
        demandMatrix[cat][d] = 0;
      });
    });

    let totalPlannedUnits = 0;
    let totalForecastDemand = 0;
    let totalEstWaste = 0;

    filteredRows.forEach((r) => {
      const wasteQty = r.expected_waste_units != null ? Math.round(r.expected_waste_units) : 0;
      if (matrix[r.food_category] && matrix[r.food_category][r.date] !== undefined) {
        matrix[r.food_category][r.date] += r.suggested_quantity;
        demandMatrix[r.food_category][r.date] += r.forecast;
        totalPlannedUnits += r.suggested_quantity;
        totalForecastDemand += r.forecast;
        totalEstWaste += wasteQty;
      }
    });

    const totalBufferUnits = Math.max(0, totalPlannedUnits - Math.round(totalForecastDemand));

    // Render KPI Cards
    const kpiSummary = document.getElementById("weekly-kpi-summary");
    if (kpiSummary) kpiSummary.style.display = "grid";
    document.getElementById("kpi-weekly-planned-units").textContent = totalPlannedUnits.toLocaleString();
    document.getElementById("kpi-weekly-forecast-demand").textContent = Math.round(totalForecastDemand).toLocaleString();
    document.getElementById("kpi-weekly-buffer-units").textContent = totalBufferUnits.toLocaleString();
    document.getElementById("kpi-weekly-estimated-waste").textContent = totalEstWaste.toLocaleString();

    // Model used badge
    const badge = document.getElementById("weekly-model-used-badge");
    if (badge && filteredRows.length > 0) {
      if (this.currentViewMode === "client") {
        badge.textContent = `Personalised for ${this.activeClientName || "your outlet"}`;
        badge.className = "client-badge-neutral";
      } else {
        badge.textContent = `Model: ${filteredRows[0].model_used || "Standard"}`;
        badge.className = "badge badge-primary";
      }
    }

    // Render Shopping Grid Matrix Table
    const thead = document.getElementById("shopping-grid-thead");
    const tbody = document.getElementById("shopping-grid-tbody");
    const tfoot = document.getElementById("shopping-grid-tfoot");

    let headerHtml = "<tr><th>Food Category</th>";
    dates.forEach((d) => {
      const dt = new Date(d + "T00:00:00Z");
      const dayName = dt.toLocaleDateString("en-US", { weekday: "short", timeZone: "UTC" });
      headerHtml += `<th>${dayName}<br><span style="font-size:0.75rem; font-weight:normal; color:var(--text-muted);">${d.slice(5)}</span></th>`;
    });
    headerHtml += "<th>Total Order</th></tr>";
    thead.innerHTML = headerHtml;

    tbody.innerHTML = "";
    const colTotals = {};
    dates.forEach((d) => (colTotals[d] = 0));
    let grandTotal = 0;

    categories.forEach((cat) => {
      let rowTotal = 0;
      let rowHtml = `<tr><td><strong>${cat}</strong></td>`;
      dates.forEach((d) => {
        const val = matrix[cat][d] || 0;
        rowTotal += val;
        colTotals[d] += val;
        rowHtml += `<td><strong>${val > 0 ? val : "—"}</strong></td>`;
      });
      grandTotal += rowTotal;
      rowHtml += `<td><strong style="color:var(--primary); font-size:1.05rem;">${rowTotal}</strong></td></tr>`;
      tbody.innerHTML += rowHtml;
    });

    let footerHtml = "<tr><td>Total Daily Order</td>";
    dates.forEach((d) => {
      footerHtml += `<td><strong>${colTotals[d]}</strong></td>`;
    });
    footerHtml += `<td><strong style="color:var(--primary); font-size:1.15rem;">${grandTotal}</strong></td></tr>`;
    tfoot.innerHTML = footerHtml;
  },

  renderWeeklyDetailedRecords() {
    if (!this.weeklyData || this.weeklyData.length === 0) return;

    const filterOutlet = document.getElementById("weekly-outlet-filter").value;
    const filteredRows = filterOutlet === "ALL" ? this.weeklyData : this.weeklyData.filter((r) => r.business_type === filterOutlet);

    const distinctOutlets = Array.from(new Set(filteredRows.map((r) => r.business_type)));
    const showOutlet = distinctOutlets.length > 1;

    // Group rows by date
    const dates = Array.from(new Set(filteredRows.map((r) => r.date))).sort();
    const rowsByDate = {};
    dates.forEach((d) => (rowsByDate[d] = []));
    filteredRows.forEach((r) => {
      if (rowsByDate[r.date]) rowsByDate[r.date].push(r);
    });

    const container = document.getElementById("weekly-detailed-date-sections");
    if (!container) return;
    container.innerHTML = "";

    let totalForecastAll = 0;
    let totalSuggestedAll = 0;
    let totalEstWasteAll = 0;

    dates.forEach((d, idx) => {
      const items = rowsByDate[d] || [];
      const dt = new Date(d + "T00:00:00Z");
      const dateHeading = dt.toLocaleDateString("en-US", {
        weekday: "long",
        day: "2-digit",
        month: "short",
        year: "numeric",
        timeZone: "UTC",
      });

      let dForecast = 0;
      let dSuggested = 0;
      let dWaste = 0;

      items.forEach((item) => {
        dForecast += item.forecast;
        dSuggested += item.suggested_quantity;
        dWaste += item.expected_waste_units != null ? Math.round(item.expected_waste_units) : 0;
      });
      const dCushion = dSuggested - Math.round(dForecast);

      totalForecastAll += dForecast;
      totalSuggestedAll += dSuggested;
      totalEstWasteAll += dWaste;

      const isFirst = idx === 0;
      const details = document.createElement("details");
      details.className = "weekly-date-card";
      if (isFirst) details.open = true;

      let tableHtml = `
        <div class="table-responsive" style="border:none; border-radius:0;">
          <table class="data-table" style="margin:0;">
            <thead>
              <tr>
                ${showOutlet ? "<th>Outlet format</th>" : ""}
                <th>Food category</th>
                <th>Promotion</th>
                <th style="text-align:right;">Forecast demand</th>
                <th style="text-align:right;">Safety buffer %</th>
                <th style="text-align:right;">Suggested order</th>
                <th title="Extra cushion: added on top of expected demand so you rarely run out." style="text-align:right;">Extra cushion</th>
                <th title="Likely leftover: estimated units that may go unsold." style="text-align:right;">Likely leftover</th>
              </tr>
            </thead>
            <tbody>
      `;

      items.forEach((item) => {
        const itemWaste = item.expected_waste_units != null ? `~${Math.round(item.expected_waste_units)} u` : "—";
        const itemCushion = item.suggested_quantity - Math.round(item.forecast);
        const noteHtml = item.cushion_note ? `<div style="font-size:0.74rem; color:var(--text-muted); margin-top:0.12rem;">${item.cushion_note}</div>` : "";
        tableHtml += `
          <tr>
            ${showOutlet ? `<td>${item.business_type}</td>` : ""}
            <td><strong>${item.food_category}</strong>${noteHtml}</td>
            <td>${item.promotion === "Yes" ? '<span class="badge" style="background:var(--primary-subtle); color:var(--primary);">Promotion</span>' : "Regular"}</td>
            <td style="text-align:right;">${item.forecast.toFixed(1)} u</td>
            <td style="text-align:right;">+${item.buffer_pct.toFixed(1)}%</td>
            <td style="text-align:right;"><strong style="color:var(--primary); font-size:1.05rem;">${item.suggested_quantity}</strong> u</td>
            <td style="text-align:right; color:var(--text-secondary);">+${itemCushion} u</td>
            <td style="text-align:right; color:var(--warning, #d97706);">${itemWaste}</td>
          </tr>
        `;
      });

      tableHtml += `
            </tbody>
            <tfoot>
              <tr style="font-weight:700; background:var(--bg-subtle);">
                <td colspan="${showOutlet ? 3 : 2}">Date Subtotal</td>
                <td style="text-align:right;">${dForecast.toFixed(1)} u</td>
                <td style="text-align:right;">—</td>
                <td style="text-align:right; color:var(--primary);">${dSuggested} u</td>
                <td style="text-align:right; color:var(--text-secondary);">+${dCushion} u</td>
                <td style="text-align:right; color:var(--warning, #d97706);">~${dWaste} u</td>
              </tr>
            </tfoot>
          </table>
        </div>
      `;

      details.innerHTML = `
        <summary class="weekly-date-summary">
          <div>📅 ${dateHeading}</div>
          <div style="font-size:0.85rem; color:var(--text-secondary); font-weight:normal;">
            Forecast: <strong>${dForecast.toFixed(1)} u</strong> &nbsp;|&nbsp;
            Suggested: <strong>${dSuggested} u</strong> &nbsp;|&nbsp;
            Est. Waste: <strong>${dWaste} u</strong>
          </div>
        </summary>
        ${tableHtml}
      `;

      container.appendChild(details);
    });

    const grandTotalBox = document.getElementById("weekly-detailed-grand-total");
    if (grandTotalBox) {
      grandTotalBox.innerHTML = `
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:1rem; width:100%;">
          <div>🏆 <strong>Grand Total Across All Dates:</strong></div>
          <div>
            Forecast Demand: <strong>${totalForecastAll.toFixed(1)} u</strong> &nbsp;|&nbsp;
            Suggested Order: <strong style="color:var(--primary); font-size:1.05rem;">${totalSuggestedAll} u</strong> &nbsp;|&nbsp;
            Estimated Waste: <strong>${totalEstWasteAll} u</strong>
          </div>
        </div>
      `;
    }
  },

  downloadShoppingGridCsv() {
    if (!this.weeklyData) return;
    const filterOutlet = document.getElementById("weekly-outlet-filter").value;
    const filteredRows = filterOutlet === "ALL" ? this.weeklyData : this.weeklyData.filter((r) => r.business_type === filterOutlet);
    const dates = Array.from(new Set(filteredRows.map((r) => r.date))).sort();
    const categories = this.metadata?.food_categories || ["Bakery", "Dairy", "Fruits", "Meat", "Prepared Food", "Vegetables"];

    const matrix = {};
    categories.forEach((cat) => {
      matrix[cat] = {};
      dates.forEach((d) => (matrix[cat][d] = 0));
    });
    filteredRows.forEach((r) => {
      if (matrix[r.food_category] && matrix[r.food_category][r.date] !== undefined) {
        matrix[r.food_category][r.date] += r.suggested_quantity;
      }
    });

    let csv = "Food_Category," + dates.join(",") + ",Total_Order\n";
    categories.forEach((cat) => {
      let rowTotal = 0;
      const rowVals = dates.map((d) => {
        const v = matrix[cat][d] || 0;
        rowTotal += v;
        return v;
      });
      csv += `${cat},${rowVals.join(",")},${rowTotal}\n`;
    });

    this._triggerCsvDownload(csv, `weekly_shopping_grid_${filterOutlet.toLowerCase()}.csv`);
  },

  downloadDetailedRecordsCsv() {
    if (!this.weeklyData) return;
    const filterOutlet = document.getElementById("weekly-outlet-filter").value;
    const filteredRows = filterOutlet === "ALL" ? this.weeklyData : this.weeklyData.filter((r) => r.business_type === filterOutlet);

    let csv = "Date,Outlet_Format,Food_Category,Promotion,Forecast_Demand,Safety_Buffer_Pct,Suggested_Order,Extra_Cushion,Likely_Leftover\n";
    filteredRows.forEach((r) => {
      const cushion = r.suggested_quantity - Math.round(r.forecast);
      const leftover = r.expected_waste_units != null ? Math.round(r.expected_waste_units) : "";
      csv += `${r.date},${r.business_type},${r.food_category},${r.promotion},${r.forecast},${r.buffer_pct},${r.suggested_quantity},${cushion},${leftover}\n`;
    });

    this._triggerCsvDownload(csv, `weekly_detailed_records_${filterOutlet.toLowerCase()}.csv`);
  },

  downloadFlatRecordsCsv() {
    this.downloadDetailedRecordsCsv();
  },

  _triggerCsvDownload(csvContent, filename) {
    const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  },

  /* -------------------------------------------------------------
     WASTE RISK SCREENING
  ------------------------------------------------------------- */
  async handleCheckRisk() {
    const date = document.getElementById("risk-date").value;
    const biz = document.getElementById("risk-biz").value;
    const cat = document.getElementById("risk-cat").value;
    const qty = document.getElementById("risk-qty").value;
    const shelflife = document.getElementById("risk-shelflife").value;
    const promo = document.getElementById("risk-promo").value;
    const btn = document.getElementById("btn-check-risk");
    const card = document.getElementById("risk-result-card");

    this.setLoading(card, btn, "Screening purchase risk...");
    this.hideGlobalError();

    try {
      const res = await API.postWasteRisk(date, biz, cat, qty, shelflife, promo, this.getClientParam());

      card.innerHTML = `
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 1rem;">
          <div>
            <span class="form-label" style="display:block;">Assessed Risk Tier:</span>
            <span id="risk-level-badge" class="badge" style="font-size: 1rem; padding: 0.35rem 0.8rem;">—</span>
            <span id="risk-model-badge" class="badge badge-primary"
              style="margin-left:0.5rem; font-size:0.75rem;">Model: Standard</span>
          </div>
          <div style="text-align: right;">
            <span class="form-label" style="display:block;">Expected Waste Units:</span>
            <span id="risk-expected-units" style="font-size: 1.4rem; font-weight: 700; color: var(--danger);">—</span>
          </div>
        </div>

        <div class="prob-bar-container">
          <div class="prob-row">
            <span class="prob-label">Low:</span>
            <div class="prob-track">
              <div id="risk-prob-bar-low" class="prob-fill low" style="width: 0%;"></div>
            </div>
            <span id="risk-prob-val-low" class="prob-value">0%</span>
          </div>
          <div class="prob-row">
            <span class="prob-label">Medium:</span>
            <div class="prob-track">
              <div id="risk-prob-bar-medium" class="prob-fill medium" style="width: 0%;"></div>
            </div>
            <span id="risk-prob-val-medium" class="prob-value">0%</span>
          </div>
          <div class="prob-row">
            <span class="prob-label">High:</span>
            <div class="prob-track">
              <div id="risk-prob-bar-high" class="prob-fill high" style="width: 0%;"></div>
            </div>
            <span id="risk-prob-val-high" class="prob-value">0%</span>
          </div>
        </div>

        <div id="risk-stale-alert" class="notice-box warning" style="display:none; margin-top:1rem;">
          ⚠️ Target purchase date is over 14 days newer than latest client history record. Log recent days to keep
          tuned estimates current.
        </div>

        <div class="notice-box" style="margin-top:1rem;">
          ℹ️ <strong>Guidance:</strong> Estimate: use as a guide, not an exact figure. <span
            id="risk-reliability-note"></span>
        </div>
      `;

      const badge = document.getElementById("risk-level-badge");
      badge.textContent = res.risk_level;
      badge.className = `badge badge-${res.risk_level.toLowerCase()}`;
      document.getElementById("risk-expected-units").textContent = `${res.expected_waste_units.toFixed(1)} units`;

      const probs = res.class_probabilities || {};
      const lowPct = probs.Low || 0;
      const medPct = probs.Medium || 0;
      const highPct = probs.High || 0;

      document.getElementById("risk-prob-bar-low").style.width = `${lowPct}%`;
      document.getElementById("risk-prob-val-low").textContent = `${lowPct.toFixed(1)}%`;
      document.getElementById("risk-prob-bar-medium").style.width = `${medPct}%`;
      document.getElementById("risk-prob-val-medium").textContent = `${medPct.toFixed(1)}%`;
      document.getElementById("risk-prob-bar-high").style.width = `${highPct}%`;
      document.getElementById("risk-prob-val-high").textContent = `${highPct.toFixed(1)}%`;

      document.getElementById("risk-reliability-note").textContent = res.reliability_note;

      const staleAlert = document.getElementById("risk-stale-alert");
      if (staleAlert) {
        staleAlert.style.display = res.history_stale_warning ? "block" : "none";
      }

      const modelBadge = document.getElementById("risk-model-badge");
      if (modelBadge) {
        if (this.currentViewMode === "client") {
          modelBadge.textContent = `Personalised for ${this.activeClientName || "your outlet"}`;
          modelBadge.className = "client-badge-neutral";
        } else {
          modelBadge.textContent = `Model: ${res.model_used || "Standard"}`;
        }
      }

      card.style.display = "block";
    } catch (err) {
      this.showGlobalError(`Risk screening failed: ${err.message}`);
      card.style.display = "none";
    } finally {
      this.clearLoading(card, btn);
      if (btn) btn.textContent = "Screen Purchase Risk";
    }
  },

  /* -------------------------------------------------------------
     END-OF-DAY REVIEW
  ------------------------------------------------------------- */
  async handleSubmitReview() {
    const p = parseInt(document.getElementById("eod-purchase-qty").value, 10);
    const s = parseInt(document.getElementById("eod-sold-qty").value, 10);

    if (s > p) {
      const eodErr = document.getElementById("eod-validation-error");
      eodErr.style.display = "block";
      eodErr.textContent = `⚠️ Units Sold (${s}) cannot exceed Purchased Units (${p}).`;
      return;
    }

    const data = {
      businessType: document.getElementById("eod-biz").value,
      foodCategory: document.getElementById("eod-cat").value,
      purchaseQuantity: p,
      unitsSold: s,
      remainingStock: Math.max(0, p - s),
      shelfLifeDays: document.getElementById("eod-shelflife").value,
      storageTemperature: document.getElementById("eod-temp").value,
      dailyDemand: document.getElementById("eod-demand").value,
      promotion: document.getElementById("eod-promo").value,
      weather: document.getElementById("eod-weather").value,
    };

    const btn = document.getElementById("btn-submit-review");
    const card = document.getElementById("eod-result-card");

    this.setLoading(card, btn, "Evaluating shift performance and diagnosing waste...");
    this.hideGlobalError();

    try {
      const res = await API.postWasteReview(data, this.getClientParam());

      card.innerHTML = `
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 1rem;">
          <div>
            <span class="form-label" style="display:block;">Shift Waste Classification:</span>
            <span id="eod-level-badge" class="badge" style="font-size: 1rem; padding: 0.35rem 0.8rem;">—</span>
            <span id="eod-model-badge" class="badge badge-primary"
              style="margin-left:0.5rem; font-size:0.75rem;">Model: Standard</span>
          </div>
          <div style="text-align: right;">
            <span class="form-label" style="display:block;">Sell-Through Capture Rate:</span>
            <span id="eod-sell-through"
              style="font-size: 1.4rem; font-weight: 700; color: var(--primary);">—</span>
          </div>
        </div>

        <div class="kpi-grid" style="grid-template-columns: 1fr 1fr; margin-bottom: 1rem;">
          <div class="kpi-card" style="padding: 0.75rem;">
            <div class="kpi-label">Remaining Stock Unsold</div>
            <div id="eod-remaining-stock" class="kpi-value" style="font-size: 1.25rem;">—</div>
          </div>
          <div class="kpi-card" style="padding: 0.75rem;">
            <div class="kpi-label">Estimated Unsalable Spoilage</div>
            <div id="eod-estimated-units" class="kpi-value" style="font-size: 1.25rem; color: var(--danger);">—
            </div>
          </div>
        </div>

        <div class="prob-bar-container">
          <div class="prob-row">
            <span class="prob-label">Low Spoilage:</span>
            <div class="prob-track">
              <div id="eod-prob-bar-low" class="prob-fill low" style="width: 0%;"></div>
            </div>
            <span id="eod-prob-val-low" class="prob-value">0%</span>
          </div>
          <div class="prob-row">
            <span class="prob-label">Medium Spoilage:</span>
            <div class="prob-track">
              <div id="eod-prob-bar-medium" class="prob-fill medium" style="width: 0%;"></div>
            </div>
            <span id="eod-prob-val-medium" class="prob-value">0%</span>
          </div>
          <div class="prob-row">
            <span class="prob-label">High Spoilage:</span>
            <div class="prob-track">
              <div id="eod-prob-bar-high" class="prob-fill high" style="width: 0%;"></div>
            </div>
            <span id="eod-prob-val-high" class="prob-value">0%</span>
          </div>
        </div>

        <div class="notice-box" style="margin-top:1rem;">
          💡 <strong>Shift Diagnosis:</strong> Remaining inventory evaluated against historical perishable decay patterns. High waste shifts should trigger batch recipe adjustments.
        </div>
      `;

      const badge = document.getElementById("eod-level-badge");
      badge.textContent = res.waste_level;
      badge.className = `badge badge-${res.waste_level.toLowerCase()}`;
      document.getElementById("eod-sell-through").textContent = `${res.sell_through_rate_pct.toFixed(1)}%`;
      document.getElementById("eod-remaining-stock").textContent = `${res.remaining_stock} units`;
      document.getElementById("eod-estimated-units").textContent = `${res.estimated_waste_units.toFixed(1)} units`;

      const probs = res.class_probabilities || {};
      const lowPct = probs.Low || 0;
      const medPct = probs.Medium || 0;
      const highPct = probs.High || 0;

      document.getElementById("eod-prob-bar-low").style.width = `${lowPct}%`;
      document.getElementById("eod-prob-val-low").textContent = `${lowPct.toFixed(1)}%`;
      document.getElementById("eod-prob-bar-medium").style.width = `${medPct}%`;
      document.getElementById("eod-prob-val-medium").textContent = `${medPct.toFixed(1)}%`;
      document.getElementById("eod-prob-bar-high").style.width = `${highPct}%`;
      document.getElementById("eod-prob-val-high").textContent = `${highPct.toFixed(1)}%`;

      const modelBadge = document.getElementById("eod-model-badge");
      if (modelBadge) {
        if (this.currentViewMode === "client") {
          modelBadge.textContent = `Personalised for ${this.activeClientName || "your outlet"}`;
          modelBadge.className = "client-badge-neutral";
        } else {
          modelBadge.textContent = `Model: ${res.model_used || "Standard"}`;
        }
      }

      card.style.display = "block";
    } catch (err) {
      this.showGlobalError(`End-of-day review failed: ${err.message}`);
      card.style.display = "none";
    } finally {
      this.clearLoading(card, btn);
      if (btn) btn.textContent = "Run End-of-Day Review";
    }
  },

  /* -------------------------------------------------------------
     DAILY WASTE LOG (ONE FORM FOR ALL 6 CATEGORIES)
  ------------------------------------------------------------- */
  initDailySheetTable() {
    const tbody = document.getElementById("daily-sheet-tbody");
    if (!tbody) return;

    const categories = ["Bakery", "Dairy", "Fruits", "Meat", "Prepared Food", "Vegetables"];
    tbody.innerHTML = "";

    categories.forEach((cat) => {
      const rowId = cat.replace(/\s+/g, "_");
      const tr = document.createElement("tr");
      tr.id = `row-${rowId}`;
      tr.innerHTML = `
        <td><strong>${cat}</strong></td>
        <td><input type="number" class="cell-input input-purchased" min="0" value="0" data-cat="${cat}"></td>
        <td><input type="number" class="cell-input input-sold" min="0" value="0" data-cat="${cat}"></td>
        <td><input type="number" class="cell-input cell-readonly input-remaining" readonly value="0" data-cat="${cat}"></td>
        <td><input type="number" class="cell-input input-wasted" min="0" value="0" data-cat="${cat}"></td>
        <td><input type="number" class="cell-input input-short" min="0" value="0" title="Demand you could not serve from your planned order, lost or bought on the spot" data-cat="${cat}"></td>
        <td>
          <select class="cell-input select-reason" data-cat="${cat}">
            <option value="No Waste">No Waste</option>
            <option value="Expired">Expired</option>
            <option value="Over-Prepared">Over-Prepared</option>
            <option value="Quality / Spoilage">Quality / Spoilage</option>
            <option value="Customer Leftover">Customer Leftover</option>
            <option value="Storage Issue">Storage Issue</option>
            <option value="Other">Other</option>
          </select>
        </td>
        <td>
          <select class="cell-input select-promo" data-cat="${cat}">
            <option value="No">No</option>
            <option value="Yes">Yes</option>
          </select>
        </td>
        <td><input type="number" class="cell-input input-demand" placeholder="Opt" data-cat="${cat}"></td>
        <td><input type="number" class="cell-input input-shelflife" step="0.5" placeholder="Opt" data-cat="${cat}"></td>
      `;
      tbody.appendChild(tr);
    });

    // Attach real-time input event listeners across the table
    tbody.addEventListener("input", (e) => {
      if (
        e.target.classList.contains("input-purchased") ||
        e.target.classList.contains("input-sold") ||
        e.target.classList.contains("input-wasted") ||
        e.target.classList.contains("input-short")
      ) {
        this.updateDailySheetRowCalculations(e.target.closest("tr"));
        this.updateDailySheetRunningTotals();
      }
    });

    this.updateDailySheetClientState();
    this.updateDailySheetRunningTotals();
    this.loadShortfallReport();
  },

  updateDailySheetClientState() {
    const clientInput = document.getElementById("sheet-log-client");
    const bizSelect = document.getElementById("sheet-log-biz");
    const standardNotice = document.getElementById("log-standard-notice");

    if (this.activeClient) {
      const clientObj = this.clients.find((c) => c.client_slug === this.activeClient);
      if (clientInput) clientInput.value = clientObj ? clientObj.client_name : this.activeClient;
      if (bizSelect && clientObj) bizSelect.value = clientObj.outlet_format;
      if (standardNotice) standardNotice.style.display = "none";
    } else {
      if (clientInput) clientInput.value = "Unassigned Outlet";
      if (standardNotice) standardNotice.style.display = "block";
    }
  },

  updateDailySheetRowCalculations(tr) {
    if (!tr) return;
    const pInput = tr.querySelector(".input-purchased");
    const sInput = tr.querySelector(".input-sold");
    const rInput = tr.querySelector(".input-remaining");
    const wInput = tr.querySelector(".input-wasted");
    const shInput = tr.querySelector(".input-short");

    const p = parseInt(pInput.value, 10) || 0;
    const s = parseInt(sInput.value, 10) || 0;
    const w = parseInt(wInput.value, 10) || 0;
    const sh = shInput ? (parseFloat(shInput.value) || 0) : 0;
    const rem = Math.max(0, p - s);
    rInput.value = rem;

    let hasError = false;
    if (s > p || w > rem || p < 0 || s < 0 || w < 0 || sh < 0 || (sh > 0 && s !== p)) {
      hasError = true;
    }
    if (hasError) {
      tr.classList.add("has-error");
    } else {
      tr.classList.remove("has-error");
    }
  },

  updateDailySheetRunningTotals() {
    const tbody = document.getElementById("daily-sheet-tbody");
    if (!tbody) return;

    let totalP = 0;
    let totalS = 0;
    let totalW = 0;

    tbody.querySelectorAll("tr").forEach((tr) => {
      const p = parseInt(tr.querySelector(".input-purchased").value, 10) || 0;
      const s = parseInt(tr.querySelector(".input-sold").value, 10) || 0;
      const w = parseInt(tr.querySelector(".input-wasted").value, 10) || 0;
      totalP += p;
      totalS += s;
      totalW += w;
    });

    const wasteRate = totalP > 0 ? ((totalW / totalP) * 100).toFixed(1) : "0.0";

    document.getElementById("summary-total-purchased").textContent = totalP.toLocaleString();
    document.getElementById("summary-total-sold").textContent = totalS.toLocaleString();
    document.getElementById("summary-total-wasted").textContent = totalW.toLocaleString();
    document.getElementById("summary-waste-rate").textContent = `${wasteRate}%`;
  },

  async handleCopyYesterdayPurchases() {
    const date = document.getElementById("sheet-log-date").value;
    const clientSlug = this.activeClient || "unassigned";

    try {
      const res = await API.fetchYesterdayPurchases(clientSlug, date);
      if (!res.found || !res.purchases || Object.keys(res.purchases).length === 0) {
        this.showToast("No earlier purchase records found for this outlet.", "warning");
        return;
      }

      const tbody = document.getElementById("daily-sheet-tbody");
      tbody.querySelectorAll("tr").forEach((tr) => {
        const pInput = tr.querySelector(".input-purchased");
        const cat = pInput.getAttribute("data-cat");
        if (res.purchases[cat] !== undefined) {
          pInput.value = res.purchases[cat];
          this.updateDailySheetRowCalculations(tr);
        }
      });
      this.updateDailySheetRunningTotals();
      this.showToast(`Copied yesterday's purchases from ${res.date}.`, "success");
    } catch (err) {
      this.showToast(`Could not fetch prior purchases: ${err.message}`, "danger");
    }
  },

  async handleSaveDailySheet() {
    const date = document.getElementById("sheet-log-date").value;
    const client = this.activeClient || (document.getElementById("sheet-log-client").value.trim() ? "unassigned" : "unassigned");
    const outletName = document.getElementById("sheet-log-client").value.trim() || client;
    const biz = document.getElementById("sheet-log-biz").value;

    const tbody = document.getElementById("daily-sheet-tbody");
    const rows = [];
    let rowError = null;

    tbody.querySelectorAll("tr").forEach((tr) => {
      const p = parseInt(tr.querySelector(".input-purchased").value, 10) || 0;
      const s = parseInt(tr.querySelector(".input-sold").value, 10) || 0;
      const w = parseInt(tr.querySelector(".input-wasted").value, 10) || 0;
      const shEl = tr.querySelector(".input-short");
      const sh = shEl ? (parseFloat(shEl.value) || 0) : 0;
      const cat = tr.querySelector(".input-purchased").getAttribute("data-cat");

      // Skip completely empty rows where p=0, s=0, w=0, sh=0
      if (p === 0 && s === 0 && w === 0 && sh === 0) {
        return;
      }

      if (p < 0 || s < 0 || w < 0 || sh < 0) {
        rowError = `Row '${cat}' has negative quantities.`;
        return;
      }
      if (s > p) {
        rowError = `In '${cat}', Sold units (${s}) exceed Purchased units (${p}).`;
        return;
      }
      if (sh > 0 && s !== p) {
        rowError = `In '${cat}', Units short (${sh}) > 0 requires Sold (${s}) to equal Purchased (${p}).`;
        return;
      }
      const rem = p - s;
      if (w > rem) {
        rowError = `In '${cat}', Wasted units (${w}) exceed Remaining stock (${rem}).`;
        return;
      }

      const reason = tr.querySelector(".select-reason").value;
      const promo = tr.querySelector(".select-promo").value;
      const demandVal = tr.querySelector(".input-demand").value;
      const shelfVal = tr.querySelector(".input-shelflife").value;

      rows.push({
        food_category: cat,
        purchase_quantity: p,
        units_sold: s,
        waste_quantity: w,
        units_short: sh,
        waste_reason: reason,
        promotion: promo,
        daily_demand: demandVal ? parseFloat(demandVal) : null,
        shelf_life_days: shelfVal ? parseFloat(shelfVal) : null,
      });
    });

    const errBox = document.getElementById("sheet-validation-error");
    const succBox = document.getElementById("sheet-validation-success");
    errBox.style.display = "none";
    succBox.style.display = "none";

    if (rowError) {
      errBox.textContent = `⚠️ Validation error: ${rowError}`;
      errBox.style.display = "block";
      return;
    }

    if (rows.length === 0) {
      errBox.textContent = "⚠️ Please fill in at least one food category row before saving.";
      errBox.style.display = "block";
      return;
    }

    const payload = {
      date,
      client,
      outlet_name: outletName,
      business_type: biz,
      rows,
      replace: false,
    };

    await this.submitDailyLogPayload(payload);
  },

  async submitDailyLogPayload(payload) {
    const btn = document.getElementById("btn-save-daily-sheet");
    this.setLoading(null, btn, "Saving shift records...");

    const errBox = document.getElementById("sheet-validation-error");
    const succBox = document.getElementById("sheet-validation-success");
    errBox.style.display = "none";
    succBox.style.display = "none";

    try {
      const res = await API.postDailyLog(payload);

      if ((res.conflict || res.conflict_detected) && !payload.replace) {
        const catList = (res.existing_categories || res.conflicting_categories || []).join(", ");
        this.showConflictModal(
          res.message || `A record for ${payload.date} already exists for categories: ${catList}. Replace them?`,
          payload
        );
        return;
      }

      succBox.textContent = `✅ ${res.message} (${res.total_logged} records logged).`;
      succBox.style.display = "block";
      this.showToast("Daily shift waste sheet saved successfully.", "success");

      if (res.auto_updated) {
        this.showToast("Model automatically updated with recent logs!", "success", 6000);
        await this.loadClients();
      }

      await this.loadRecentLogs();
      await this.loadShortfallReport();
      if (this.activeClient) {
        await this.renderOverview();
      }
    } catch (err) {
      errBox.textContent = `Failed to save daily sheet: ${err.message}`;
      errBox.style.display = "block";
      this.showToast(`Error: ${err.message}`, "danger");
    } finally {
      this.clearLoading(null, btn);
      if (btn) btn.textContent = "💾 Save day";
    }
  },

  async loadRecentLogs() {
    try {
      const res = await API.fetchRecentLogs(100);
      const tbody = document.getElementById("recent-days-tbody");
      const countDays = document.getElementById("recent-logs-days-count");
      const countRecords = document.getElementById("recent-logs-total-records");

      if (countDays) countDays.textContent = res.total_days || 0;
      if (countRecords) countRecords.textContent = res.total || 0;
      if (!tbody) return;

      tbody.innerHTML = "";
      if (!res.entries || res.entries.length === 0) {
        tbody.innerHTML = '<tr><td colspan="9" style="text-align:center; color:var(--text-muted);">No operational days recorded yet.</td></tr>';
        return;
      }

      res.entries.forEach((entry) => {
        const tr = document.createElement("tr");
        const clientDisplay = entry.outlet_name || entry.client_slug;
        const savedTime = entry.saved_at ? entry.saved_at.slice(0, 16).replace("T", " ") : "—";

        tr.innerHTML = `
          <td><strong>${entry.date}</strong></td>
          <td>${clientDisplay}</td>
          <td>${entry.business_type}</td>
          <td>${entry.total_purchased}</td>
          <td>${entry.total_sold}</td>
          <td><strong style="color:var(--danger);">${entry.total_wasted}</strong></td>
          <td><strong>${entry.waste_rate_pct.toFixed(1)}%</strong></td>
          <td style="font-size:0.8rem; color:var(--text-muted);">${savedTime}</td>
          <td>
            <button class="btn btn-secondary btn-toggle-detail" data-id="${entry.entry_id}" style="font-size:0.75rem; padding:0.25rem 0.5rem;">Details</button>
            <button class="btn btn-secondary btn-edit-entry" data-id="${entry.entry_id}" style="font-size:0.75rem; padding:0.25rem 0.5rem;">Edit</button>
            <button class="btn btn-secondary btn-delete-entry" data-id="${entry.entry_id}" style="font-size:0.75rem; padding:0.25rem 0.5rem; color:var(--danger);">Delete</button>
          </td>
        `;
        tbody.appendChild(tr);

        // Collapsible detail row with category breakdown
        const detailTr = document.createElement("tr");
        detailTr.id = `detail-${entry.entry_id}`;
        detailTr.className = "log-row-detail";
        detailTr.style.display = "none";

        let catTableHtml = `
          <td colspan="9">
            <div style="padding:0.5rem;">
              <table style="width:100%; border-collapse:collapse; font-size:0.8rem;">
                <thead>
                  <tr style="border-bottom:1px solid var(--border-color); color:var(--text-secondary);">
                    <th>Category</th><th>Purchased</th><th>Sold</th><th>Remaining</th><th>Wasted</th><th>Reason</th><th>Promo</th>
                  </tr>
                </thead>
                <tbody>
        `;
        entry.rows.forEach((r) => {
          catTableHtml += `
            <tr>
              <td><strong>${r.Food_Category}</strong></td>
              <td>${r.Purchase_Quantity}</td>
              <td>${r.Units_Sold}</td>
              <td>${r.Remaining_Stock}</td>
              <td style="color:var(--danger); font-weight:600;">${r.Waste_Quantity}</td>
              <td>${r.Waste_Reason}</td>
              <td>${r.Promotion}</td>
            </tr>
          `;
        });
        catTableHtml += "</tbody></table></div></td>";
        detailTr.innerHTML = catTableHtml;
        tbody.appendChild(detailTr);
      });

      // Attach button event handlers
      tbody.querySelectorAll(".btn-toggle-detail").forEach((btn) => {
        btn.addEventListener("click", () => {
          const id = btn.getAttribute("data-id");
          const row = document.getElementById(`detail-${id}`);
          if (row) {
            row.style.display = row.style.display === "none" ? "table-row" : "none";
          }
        });
      });

      tbody.querySelectorAll(".btn-delete-entry").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const id = btn.getAttribute("data-id");
          if (confirm(`Delete logged records for entry '${id}'?`)) {
            try {
              await API.deleteDayLog(id);
              this.showToast("Logged day deleted.", "info");
              await this.loadRecentLogs();
              if (this.activeClient) {
                await this.renderOverview();
              }
            } catch (err) {
              this.showToast(`Delete failed: ${err.message}`, "danger");
            }
          }
        });
      });

      tbody.querySelectorAll(".btn-edit-entry").forEach((btn) => {
        btn.addEventListener("click", () => {
          const id = btn.getAttribute("data-id");
          const entry = res.entries.find((e) => e.entry_id === id);
          if (!entry) return;

          document.getElementById("sheet-log-date").value = entry.date;
          document.getElementById("sheet-log-client").value = entry.outlet_name || entry.client_slug;
          document.getElementById("sheet-log-biz").value = entry.business_type;

          const tbodySheet = document.getElementById("daily-sheet-tbody");
          entry.rows.forEach((r) => {
            const rowId = r.Food_Category.replace(/\s+/g, "_");
            const tr = document.getElementById(`row-${rowId}`);
            if (tr) {
              tr.querySelector(".input-purchased").value = r.Purchase_Quantity;
              tr.querySelector(".input-sold").value = r.Units_Sold;
              tr.querySelector(".input-remaining").value = r.Remaining_Stock;
              tr.querySelector(".input-wasted").value = r.Waste_Quantity;
              tr.querySelector(".select-reason").value = r.Waste_Reason || "No Waste";
              tr.querySelector(".select-promo").value = r.Promotion || "No";
              tr.querySelector(".input-demand").value = r.Daily_Demand || "";
              tr.querySelector(".input-shelflife").value = r.Shelf_Life_Days || "";
              this.updateDailySheetRowCalculations(tr);
            }
          });
          this.updateDailySheetRunningTotals();
          window.scrollTo({ top: document.getElementById("tab-log").offsetTop - 80, behavior: "smooth" });
          this.showToast(`Opened day '${entry.date}' in sheet for editing.`, "info");
        });
      });
    } catch (err) {
      console.warn("Could not load recent logs:", err);
    }
  },

  /* -------------------------------------------------------------
     CLIENT SETUP & FINE-TUNING
  ------------------------------------------------------------- */
  async handleClientOnboard() {
    const name = document.getElementById("client-name-input").value.trim();
    const format = document.getElementById("client-format-select").value;
    const fileInput = document.getElementById("client-file-input");
    const file = fileInput.files[0];

    if (!name) {
      this.showGlobalError("Please provide a client display name.");
      return;
    }
    if (!file) {
      this.showGlobalError("Please select an 8-week client history CSV file.");
      return;
    }

    const btn = document.getElementById("btn-run-client-onboard");
    const loadingBox = document.getElementById("client-onboard-loading") || document.getElementById("client-results-wrapper");
    this.hideGlobalError();

    this.setLoading(
      loadingBox,
      btn,
      "Adapting models to client records...",
      "Checking your file",
      "Large files can take several minutes. A full year of records usually takes about 5 to 6 minutes. Please keep this page open."
    );

    const t1 = setTimeout(() => {
      this.updateLoadingStep(loadingBox, "Tuning to your records");
    }, 1500);
    const t2 = setTimeout(() => {
      this.updateLoadingStep(loadingBox, "Measuring results");
    }, 3500);

    const formData = new FormData();
    formData.append("client_name", name);
    formData.append("outlet_format", format);
    formData.append("file", file);

    let res;
    try {
      res = await API.onboardClient(formData);
    } catch (err) {
      clearTimeout(t1);
      clearTimeout(t2);
      this.clearLoading(loadingBox, btn);
      if (loadingBox) loadingBox.style.display = "none";
      this.showGlobalError(`Client onboarding failed: ${err.message}`);
      if (btn) btn.textContent = "Fine-tune to my data";
      return;
    }

    clearTimeout(t1);
    clearTimeout(t2);
    this.clearLoading(loadingBox, btn);
    if (loadingBox && loadingBox.id === "client-onboard-loading") {
      loadingBox.style.display = "none";
      loadingBox.innerHTML = "";
    }

    try {
      this.renderClientResults(res.validation, res.profile);
    } catch (renderErr) {
      console.warn("[FWW] Failed to render onboarding result:", renderErr);
      this.showGlobalError("Client saved, but part of the result could not be displayed. Reload the page.");
    }

    try {
      await this.loadClients();
      this.switchActiveModel(res.profile.client_slug, true);
    } catch (refreshErr) {
      console.warn("[FWW] Failed to refresh client list after onboarding:", refreshErr);
    } finally {
      if (btn) btn.textContent = "Fine-tune to my data";
    }
  },

  renderClientResults(val, prof) {
    const wrapper = document.getElementById("client-results-wrapper");
    if (!wrapper) {
      console.warn("[FWW] Missing element id: #client-results-wrapper");
      return;
    }
    wrapper.style.display = "block";

    // Step 2: Checks Summary
    this.setHTML("client-checks-summary", `
      <div class="kpi-card">
        <div class="kpi-label">Records Cleaned</div>
        <div class="kpi-value">${val.total_rows}</div>
        <div class="kpi-subtext">Across ${val.distinct_days} operating days</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Date Span</div>
        <div class="kpi-value" style="font-size:1.1rem; padding-top:0.3rem;">${val.date_range.start} → ${val.date_range.end}</div>
        <div class="kpi-subtext">${val.recommended_span_met ? "✅ Recommended span met (56d)" : "⚠️ Minimum span (28d)"}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Outlet Format</div>
        <div class="kpi-value" style="font-size:1.3rem;">${val.outlet_format}</div>
        <div class="kpi-subtext">Labels: ${val.derived_labels ? "Empirically Derived" : "Recorded"}</div>
      </div>
    `);

    // Step 3: Decisions Summary
    const m = prof.models_adapted;
    this.setHTML("client-decisions-summary", `
      <table class="data-table">
        <thead>
          <tr>
            <th>Modeling Task</th>
            <th>Layer Decision</th>
            <th>Selection Criterion</th>
            <th>CV Baseline</th>
            <th>CV Tuned Layer</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td><strong>Demand Forecaster (Residual Regressor)</strong></td>
            <td><span class="badge ${m.demand.decision === 'tuned' ? 'badge-low' : 'badge-medium'}">${m.demand.decision.toUpperCase()}</span></td>
            <td>${m.demand.reason}</td>
            <td>MAE ${m.demand.cv_scores.base_cv_mae.toFixed(2)}</td>
            <td><strong>MAE ${m.demand.cv_scores.tuned_cv_mae.toFixed(2)}</strong></td>
          </tr>
          <tr>
            <td><strong>Pre-Purchase Risk Classifier</strong></td>
            <td><span class="badge ${m.risk.decision === 'tuned' ? 'badge-low' : 'badge-medium'}">${m.risk.decision.toUpperCase()}</span></td>
            <td>${m.risk.reason}</td>
            <td>Macro F1 ${m.risk.cv_scores.base_cv_macro_f1.toFixed(2)}</td>
            <td><strong>Macro F1 ${m.risk.cv_scores.tuned_cv_macro_f1.toFixed(2)}</strong></td>
          </tr>
          <tr>
            <td><strong>Pre-Purchase Waste Quantity</strong></td>
            <td><span class="badge ${m.waste.decision === 'tuned' ? 'badge-low' : 'badge-medium'}">${m.waste.decision.toUpperCase()}</span></td>
            <td>${m.waste.reason}</td>
            <td>MAE ${m.waste.cv_scores.base_cv_mae.toFixed(2)}</td>
            <td><strong>MAE ${m.waste.cv_scores.tuned_cv_mae.toFixed(2)}</strong></td>
          </tr>
        </tbody>
      </table>
    `);

    // Step 4: Held-out Comparison Table
    this.setHTML("held-out-days-count", String(prof.held_out_days));
    this.setHTML("held-out-rows-count", String(prof.held_out_rows));

    const demandReductionPct = ((1 - m.demand.held_out_metrics.tuned.mae / m.demand.held_out_metrics.standard.mae) * 100).toFixed(1);
    const riskF1Gain = ((m.risk.held_out_metrics.tuned.macro_f1 - m.risk.held_out_metrics.standard.macro_f1) * 100).toFixed(1);

    this.setHTML("client-comparison-tbody", `
      <tr>
        <td><strong>Daily Demand Forecaster</strong></td>
        <td><span class="badge ${m.demand.decision === 'tuned' ? 'badge-low' : 'badge-medium'}">${m.demand.decision}</span></td>
        <td>MAE = ${m.demand.held_out_metrics.standard.mae.toFixed(2)} u (RMSE=${m.demand.held_out_metrics.standard.rmse.toFixed(2)}, R²=${m.demand.held_out_metrics.standard.r2.toFixed(3)})</td>
        <td><strong>MAE = ${m.demand.held_out_metrics.tuned.mae.toFixed(2)} u</strong> (RMSE=${m.demand.held_out_metrics.tuned.rmse.toFixed(2)}, R²=${m.demand.held_out_metrics.tuned.r2.toFixed(3)})</td>
        <td><strong style="color:var(--success);">${demandReductionPct}% error reduction</strong></td>
      </tr>
      <tr>
        <td><strong>Pre-Purchase Risk Classifier</strong></td>
        <td><span class="badge ${m.risk.decision === 'tuned' ? 'badge-low' : 'badge-medium'}">${m.risk.decision}</span></td>
        <td>Macro F1 = ${m.risk.held_out_metrics.standard.macro_f1.toFixed(2)} (Acc = ${(m.risk.held_out_metrics.standard.accuracy * 100).toFixed(1)}%)</td>
        <td><strong>Macro F1 = ${m.risk.held_out_metrics.tuned.macro_f1.toFixed(2)}</strong> (Acc = ${(m.risk.held_out_metrics.tuned.accuracy * 100).toFixed(1)}%)</td>
        <td><strong style="color:var(--success);">+${riskF1Gain} pts F1 gain</strong></td>
      </tr>
      <tr>
        <td><strong>Pre-Purchase Waste Units</strong></td>
        <td><span class="badge ${m.waste.decision === 'tuned' ? 'badge-low' : 'badge-medium'}">${m.waste.decision}</span></td>
        <td>MAE = ${m.waste.held_out_metrics.standard.mae.toFixed(2)} u (R²=${m.waste.held_out_metrics.standard.r2.toFixed(3)})</td>
        <td><strong>MAE = ${m.waste.held_out_metrics.tuned.mae.toFixed(2)} u</strong> (R²=${m.waste.held_out_metrics.tuned.r2.toFixed(3)})</td>
        <td><strong style="color:var(--success);">${((1 - m.waste.held_out_metrics.tuned.mae / m.waste.held_out_metrics.standard.mae) * 100).toFixed(1)}% error reduction</strong></td>
      </tr>
    `);

    // Plain sentence summary
    this.setHTML("client-plain-sentence-card", `
      🎯 <strong>Summary:</strong> Fine-tuning on ${prof.client_name}'s records achieved a <strong>${demandReductionPct}% reduction</strong> in demand forecast error and a <strong>+${riskF1Gain} pts F1 gain</strong> in risk classification on held-out weeks.
    `);
  },

  renderSavedClients() {
    const tbody = document.getElementById("saved-clients-tbody");
    if (!tbody) return;
    tbody.innerHTML = "";

    if (!this.clients || this.clients.length === 0) {
      tbody.innerHTML = '<tr><td colspan="7" style="text-align:center; color:var(--text-muted);">No configured clients yet.</td></tr>';
      this.loadLearningCurve();
      return;
    }

    const slOpts = [0.70, 0.75, 0.80, 0.85, 0.90, 0.95];

    this.clients.forEach((c) => {
      const tr = document.createElement("tr");
      const isSelected = this.activeClient === c.client_slug;
      const isActiveInClientView = this.activeClientSlug === c.client_slug;
      const period = c.data_period ? `${c.data_period.start} to ${c.data_period.end}` : "—";
      const tunedList = c.models_tuned && c.models_tuned.length > 0 ? c.models_tuned.join(", ") : "Base Kept";
      const curSl = c.service_level != null ? Number(c.service_level).toFixed(2) : "0.80";
      const slSelectHtml = slOpts.map((v) => {
        const valStr = v.toFixed(2);
        return `<option value="${valStr}" ${curSl === valStr ? "selected" : ""}>${Math.round(v * 100)}%</option>`;
      }).join("");

      tr.innerHTML = `
        <td>
          <strong>${c.client_name}</strong>
          ${isSelected ? '<span class="badge badge-low" style="font-size:0.7rem; margin-left:0.25rem;">ADMIN SELECTED</span>' : ""}
          ${isActiveInClientView ? '<span class="badge badge-primary" style="font-size:0.7rem; margin-left:0.25rem;">ACTIVE IN CLIENT VIEW</span>' : ""}
        </td>
        <td>${c.outlet_format}</td>
        <td style="font-size:0.85rem;">${period}</td>
        <td>${c.total_rows || "—"}</td>
        <td><span class="badge badge-primary" style="font-size:0.75rem;">${tunedList}</span></td>
        <td style="white-space:nowrap;">
          <select class="form-control select-client-sl" data-slug="${c.client_slug}" style="display:inline-block; width:auto; padding:0.2rem 0.4rem; font-size:0.8rem;">
            ${slSelectHtml}
          </select>
          <button class="btn btn-secondary btn-apply-sl" data-slug="${c.client_slug}" style="font-size:0.75rem; padding:0.25rem 0.5rem; margin-left:0.25rem;">Apply</button>
        </td>
        <td style="white-space:nowrap;">
          <button class="btn btn-secondary btn-set-for-client" data-slug="${c.client_slug}" style="font-size:0.75rem; padding:0.25rem 0.5rem; margin-right:0.25rem;">
            ${isActiveInClientView ? "✓ Active for Client" : "Use for client view"}
          </button>
          <button class="btn btn-secondary btn-set-active" data-slug="${c.client_slug}" style="font-size:0.75rem; padding:0.25rem 0.5rem; margin-right:0.25rem;">
            ${isSelected ? "✓ Admin Selected" : "Select in Admin"}
          </button>
          <button class="btn btn-secondary btn-delete-client" data-slug="${c.client_slug}" style="font-size:0.75rem; padding:0.25rem 0.5rem; color:var(--danger);">Delete</button>
        </td>
      `;
      tbody.appendChild(tr);
    });

    tbody.querySelectorAll(".btn-apply-sl").forEach((b) => {
      b.addEventListener("click", async () => {
        const slug = b.getAttribute("data-slug");
        const sel = tbody.querySelector(`.select-client-sl[data-slug="${slug}"]`);
        const sl = sel ? sel.value : "0.80";
        this.setLoading(null, b, "Applying...");
        try {
          const res = await API.applyClientServiceLevel(slug, sl);
          await this.loadClients();
          await this.renderOverview();
          this.showToast(res.message || "Service level updated.", "success");
        } catch (err) {
          this.showGlobalError(`Failed to update service level: ${err.message}`);
        } finally {
          this.clearLoading(null, b);
          b.textContent = "Apply";
        }
      });
    });

    this.loadLearningCurve();

    tbody.querySelectorAll(".btn-set-for-client").forEach((b) => {
      b.addEventListener("click", async () => {
        const slug = b.getAttribute("data-slug");
        try {
          await API.setActiveClient(slug);
          await this.initActiveClient();
          this.renderSavedClients();
          const clientObj = this.clients.find((c) => c.client_slug === slug);
          const name = clientObj ? clientObj.client_name : slug;
          this.showToast(`${name} is now set as the active client for Client View.`, "success");
        } catch (err) {
          this.showGlobalError(`Failed to set active client: ${err.message}`);
        }
      });
    });

    tbody.querySelectorAll(".btn-set-active").forEach((b) => {
      b.addEventListener("click", () => {
        const slug = b.getAttribute("data-slug");
        this.switchActiveModel(slug);
        this.renderSavedClients();
      });
    });

    tbody.querySelectorAll(".btn-delete-client").forEach((b) => {
      b.addEventListener("click", async () => {
        const slug = b.getAttribute("data-slug");
        if (confirm(`Delete client '${slug}' and associated fine-tuned models?`)) {
          try {
            await API.deleteClient(slug);
            if (this.activeClient === slug) {
              this.switchActiveModel("");
            }
            if (this.activeClientSlug === slug) {
              await API.setActiveClient(null);
              await this.initActiveClient();
            }
            await this.loadClients();
            this.showToast(`Deleted client '${slug}'.`, "info");
          } catch (err) {
            this.showGlobalError(`Delete failed: ${err.message}`);
          }
        }
      });
    });
  },

  async renderClientShortfall28d(slug) {
    const card = document.getElementById("client-shortfall-28d-card");
    if (!card || !slug) return;
    try {
      const sf = await API.fetchClientShortfall(slug);
      const d28 = sf.last_28_days || {};
      if (d28.hide_card) {
        card.style.display = "none";
        return;
      }
      const elDays = document.getElementById("client-shortfall-28d-days");
      const elUnits = document.getElementById("client-shortfall-28d-units");
      const elLine = document.getElementById("client-shortfall-28d-line");
      if (elDays) elDays.textContent = `${d28.days_ran_short ?? 0} days`;
      if (elUnits) elUnits.textContent = `${d28.units_short ?? 0} units`;
      if (elLine) {
        elLine.textContent = `You ran short on ${d28.days_ran_short ?? 0} of the last ${d28.days_in_window ?? 28} days; the cushion is adjusted when this keeps happening.`;
      }
      card.style.display = "block";
    } catch {
      card.style.display = "none";
    }
  },

  async loadShortfallReport() {
    const card = document.getElementById("log-shortfall-card");
    const tbody = document.getElementById("log-shortfall-tbody");
    const slug = this.activeClient || this.activeClientSlug;
    if (!card || !tbody || !slug) {
      if (card) card.style.display = "none";
      return;
    }
    try {
      const sf = await API.fetchClientShortfall(slug);
      const rows = sf.last_14_days || [];
      tbody.innerHTML = rows.map((r) => `
        <tr>
          <td><strong>${r.category}</strong></td>
          <td style="text-align:right;">${r.days_logged}</td>
          <td style="text-align:right;">${r.days_ran_short}</td>
          <td style="text-align:right;">${r.units_short} units</td>
          <td style="text-align:right;">${r.waste_rate_pct}%</td>
          <td style="text-align:right;">+${r.effective_cushion_pct}%${r.adjustment_pts ? ` (${r.adjustment_pts > 0 ? "+" : ""}${r.adjustment_pts} pts)` : ""}</td>
        </tr>
      `).join("");

      const histWrap = document.getElementById("log-cushion-history-wrap");
      const histList = document.getElementById("log-cushion-history-list");
      const adjHist = sf.recent_adjustments || [];
      if (histWrap && histList && adjHist.length > 0) {
        histList.innerHTML = adjHist.map((h) => {
          const dir = h.new > h.old ? `raised to ${h.new > 0 ? "+" : ""}${h.new} pts` : h.new < h.old ? `lowered to ${h.new > 0 ? "+" : ""}${h.new} pts` : `reset to 0 pts`;
          return `<li><strong>${h.date}</strong> — ${h.category} cushion ${dir} (${h.reason})</li>`;
        }).join("");
        histWrap.style.display = "block";
      } else if (histWrap) {
        histWrap.style.display = "none";
      }
      card.style.display = "block";
    } catch {
      card.style.display = "none";
    }
  },

  async loadLearningCurve() {
    const card = document.getElementById("learning-curve-card");
    const tbody = document.getElementById("learning-curve-tbody");
    if (!card || !tbody) return;
    try {
      const lc = await API.fetchLearningCurve();
      const rows = lc.results || [];
      if (rows.length === 0) {
        card.style.display = "none";
        return;
      }
      tbody.innerHTML = rows.map((r) => `
        <tr>
          <td><strong>${r.weeks} weeks</strong></td>
          <td style="text-align:right;">${r.training_rows}</td>
          <td style="text-align:right;">+${r.buffer_pct.toFixed(1)}%</td>
          <td style="text-align:right;">${r.demand_accuracy_pct.toFixed(1)}%</td>
          <td style="text-align:right;">${r.typical_demand_error.toFixed(2)} u</td>
          <td style="text-align:right;">${r.naive_error.toFixed(2)} u</td>
          <td style="text-align:right;">${r.coverage_pct.toFixed(1)}%</td>
          <td style="text-align:right;">${r.avg_extra_units.toFixed(1)} u</td>
          <td style="text-align:right;">${r.waste_warning_accuracy_pct.toFixed(1)}%</td>
          <td style="text-align:right;">${r.mode_accuracy_pct.toFixed(1)}%</td>
        </tr>
      `).join("");
      card.style.display = "block";
    } catch {
      card.style.display = "none";
    }
  },
};
