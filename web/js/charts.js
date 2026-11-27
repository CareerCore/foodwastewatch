/**
 * FoodWasteWatch — Chart.js Management & Theme Adaptation Module
 * Fully offline-capable using local Chart.js 4.4.1 UMD build.
 */

const Charts = {
  instances: {},

  getThemeColors() {
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    return {
      textColor: isDark ? "#cbd5e1" : "#475569",
      gridColor: isDark ? "#334155" : "#e2e8f0",
      accent1: isDark ? "#38bdf8" : "#0284c7",
      accent2: isDark ? "#4ade80" : "#16a34a",
      accent3: isDark ? "#fbbf24" : "#d97706",
      accent4: isDark ? "#f87171" : "#dc2626",
      accent5: isDark ? "#a78bfa" : "#7c3aed",
      barBackgrounds: isDark
        ? ["#38bdf8", "#4ade80", "#fbbf24", "#f87171", "#a78bfa", "#f472b6"]
        : ["#0284c7", "#16a34a", "#d97706", "#dc2626", "#7c3aed", "#db2777"],
    };
  },

  destroy(id) {
    if (this.instances[id]) {
      this.instances[id].destroy();
      delete this.instances[id];
    }
  },

  showFallback(canvasId, message = "Chart visualization unavailable.") {
    const canvas = document.getElementById(canvasId);
    if (!canvas || !canvas.parentElement) return;
    let fallback = canvas.parentElement.querySelector(".chart-fallback-msg");
    if (!fallback) {
      fallback = document.createElement("div");
      fallback.className = "chart-fallback-msg";
      fallback.style.cssText =
        "position:absolute; top:0; left:0; width:100%; height:100%; display:flex; align-items:center; justify-content:center; color:var(--text-muted); font-size:0.9rem; text-align:center; padding:1rem;";
      canvas.parentElement.style.position = "relative";
      canvas.parentElement.appendChild(fallback);
    }
    fallback.textContent = message;
    canvas.style.display = "none";
  },

  clearFallback(canvasId) {
    const canvas = document.getElementById(canvasId);
    if (!canvas || !canvas.parentElement) return;
    const fallback = canvas.parentElement.querySelector(".chart-fallback-msg");
    if (fallback) fallback.remove();
    canvas.style.display = "block";
  },

  retheme() {
    if (typeof Chart === "undefined") return;
    const theme = this.getThemeColors();
    Object.values(this.instances).forEach((chart) => {
      if (chart.options.scales) {
        Object.values(chart.options.scales).forEach((scale) => {
          if (scale.ticks) scale.ticks.color = theme.textColor;
          if (scale.grid) scale.grid.color = theme.gridColor;
        });
      }
      if (chart.options.plugins && chart.options.plugins.legend) {
        chart.options.plugins.legend.labels.color = theme.textColor;
      }
      chart.update();
    });
  },

  renderDemandBenchmark(demandMetrics, canvasId = "chart-demand-benchmark") {
    if (typeof Chart === "undefined") {
      this.showFallback(canvasId, "Chart library offline. Values: Naive 1 MAE: 24.1, Naive 2 MAE: 23.3, Random Forest MAE: 16.1.");
      return;
    }
    this.destroy(canvasId);
    const ctx = document.getElementById(canvasId);
    if (!ctx) return;
    this.clearFallback(canvasId);

    const d = demandMetrics;
    if (!d || !d.test_metrics) {
      this.showFallback(canvasId, "Awaiting model evaluation metrics.");
      return;
    }

    const theme = this.getThemeColors();
    const naive1 = d.baseline_overall_mean ? d.baseline_overall_mean.MAE : 24.1;
    const naive2 = d.baseline_group_mean ? d.baseline_group_mean.MAE : 23.3;
    const modelMae = d.test_metrics.MAE;

    this.instances[canvasId] = new Chart(ctx, {
      type: "bar",
      data: {
        labels: [
          "Overall Average (Naive 1)",
          "Outlet × Category (Naive 2)",
          "Random Forest Forecaster",
        ],
        datasets: [
          {
            label: "Mean Absolute Error (MAE in units)",
            data: [naive1, naive2, modelMae],
            backgroundColor: [theme.accent4, theme.accent3, theme.accent2],
            borderRadius: 6,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (c) => `MAE: ${c.raw.toFixed(2)} units`,
            },
          },
        },
        scales: {
          x: { ticks: { color: theme.textColor }, grid: { display: false } },
          y: {
            ticks: { color: theme.textColor },
            grid: { color: theme.gridColor },
            title: {
              display: true,
              text: "Error (Units - Lower is Better)",
              color: theme.textColor,
            },
          },
        },
      },
    });
  },

  renderWasteLevelDistribution(levelDist, canvasId = "chart-waste-level-dist") {
    if (typeof Chart === "undefined") {
      this.showFallback(canvasId, "Chart library offline.");
      return;
    }
    this.destroy(canvasId);
    const ctx = document.getElementById(canvasId);
    if (!ctx) return;
    this.clearFallback(canvasId);

    if (!levelDist || !levelDist.counts) {
      this.showFallback(canvasId, "Historical waste distribution data not available.");
      return;
    }

    const theme = this.getThemeColors();
    const labels = ["Low", "Medium", "High"];
    const counts = labels.map((l) => levelDist.counts[l] || 0);

    this.instances[canvasId] = new Chart(ctx, {
      type: "doughnut",
      data: {
        labels: ["Low Severity", "Medium Severity", "High Severity"],
        datasets: [
          {
            data: counts,
            backgroundColor: [theme.accent2, theme.accent3, theme.accent4],
            borderWidth: 2,
            borderColor:
              document.documentElement.getAttribute("data-theme") === "dark"
                ? "#111827"
                : "#ffffff",
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            position: "bottom",
            labels: { color: theme.textColor, padding: 15 },
          },
          tooltip: {
            callbacks: {
              label: (c) => {
                const total = c.dataset.data.reduce((a, b) => a + b, 0);
                const pct = total > 0 ? ((c.raw / total) * 100).toFixed(1) : "0.0";
                return ` ${c.label}: ${c.raw.toLocaleString()} shifts (${pct}%)`;
              },
            },
          },
        },
      },
    });
  },

  renderWasteByOutlet(bizData, canvasId = "chart-waste-by-outlet") {
    if (typeof Chart === "undefined") {
      this.showFallback(canvasId, "Chart library offline.");
      return;
    }
    this.destroy(canvasId);
    const ctx = document.getElementById(canvasId);
    if (!ctx) return;
    this.clearFallback(canvasId);

    if (!bizData || Object.keys(bizData).length === 0) {
      this.showFallback(canvasId, "Outlet breakdown data unavailable.");
      return;
    }

    const theme = this.getThemeColors();
    const labels = Object.keys(bizData);
    const rates = labels.map((k) => bizData[k].waste_rate_pct);

    this.instances[canvasId] = new Chart(ctx, {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            label: "Waste as % of Purchased",
            data: rates,
            backgroundColor: theme.accent1,
            borderRadius: 4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: { label: (c) => `${c.raw.toFixed(1)}% waste rate` },
          },
        },
        scales: {
          x: { ticks: { color: theme.textColor }, grid: { display: false } },
          y: {
            ticks: { color: theme.textColor },
            grid: { color: theme.gridColor },
            title: {
              display: true,
              text: "% of Purchased Units",
              color: theme.textColor,
            },
          },
        },
      },
    });
  },

  renderWasteByCategory(catData, canvasId = "chart-waste-by-category") {
    if (typeof Chart === "undefined") {
      this.showFallback(canvasId, "Chart library offline.");
      return;
    }
    this.destroy(canvasId);
    const ctx = document.getElementById(canvasId);
    if (!ctx) return;
    this.clearFallback(canvasId);

    if (!catData || Object.keys(catData).length === 0) {
      this.showFallback(canvasId, "Category breakdown data unavailable.");
      return;
    }

    const theme = this.getThemeColors();
    const labels = Object.keys(catData);
    const rates = labels.map((k) => catData[k].waste_rate_pct);

    this.instances[canvasId] = new Chart(ctx, {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            label: "Waste as % of Purchased",
            data: rates,
            backgroundColor: theme.barBackgrounds,
            borderRadius: 4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: { label: (c) => `${c.raw.toFixed(1)}% waste rate` },
          },
        },
        scales: {
          x: { ticks: { color: theme.textColor }, grid: { display: false } },
          y: {
            ticks: { color: theme.textColor },
            grid: { color: theme.gridColor },
            title: {
              display: true,
              text: "% of Purchased Units",
              color: theme.textColor,
            },
          },
        },
      },
    });
  },

  renderWeekdayTrends(dowData, canvasId = "chart-weekday-trends") {
    if (typeof Chart === "undefined") {
      this.showFallback(canvasId, "Chart library offline.");
      return;
    }
    this.destroy(canvasId);
    const ctx = document.getElementById(canvasId);
    if (!ctx) return;
    this.clearFallback(canvasId);

    if (!dowData || Object.keys(dowData).length === 0) {
      this.showFallback(canvasId, "Weekday trends data unavailable.");
      return;
    }

    const theme = this.getThemeColors();
    const days = Object.keys(dowData);
    const demand = days.map((d) => dowData[d].avg_demand);
    const waste = days.map((d) => dowData[d].avg_waste);

    this.instances[canvasId] = new Chart(ctx, {
      type: "bar",
      data: {
        labels: days,
        datasets: [
          {
            label: "Average Demand (Units)",
            data: demand,
            backgroundColor: theme.accent1,
            borderRadius: 4,
          },
          {
            label: "Average Waste (Units)",
            data: waste,
            backgroundColor: theme.accent4,
            borderRadius: 4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: "top", labels: { color: theme.textColor } },
        },
        scales: {
          x: { ticks: { color: theme.textColor }, grid: { display: false } },
          y: {
            ticks: { color: theme.textColor },
            grid: { color: theme.gridColor },
            title: {
              display: true,
              text: "Average Units",
              color: theme.textColor,
            },
          },
        },
      },
    });
  },

  renderMonthlyTrends(monthData, canvasId = "chart-monthly-trends") {
    if (typeof Chart === "undefined") {
      this.showFallback(canvasId, "Chart library offline.");
      return;
    }
    this.destroy(canvasId);
    const ctx = document.getElementById(canvasId);
    if (!ctx) return;
    this.clearFallback(canvasId);

    if (!monthData || Object.keys(monthData).length === 0) {
      this.showFallback(canvasId, "Monthly trends data unavailable.");
      return;
    }

    const theme = this.getThemeColors();
    const months = Object.keys(monthData).map((k) => monthData[k].month_name);
    const demand = Object.keys(monthData).map((k) => monthData[k].avg_demand);
    const waste = Object.keys(monthData).map((k) => monthData[k].avg_waste);

    this.instances[canvasId] = new Chart(ctx, {
      type: "line",
      data: {
        labels: months,
        datasets: [
          {
            label: "Average Daily Demand",
            data: demand,
            borderColor: theme.accent1,
            backgroundColor: theme.accent1,
            tension: 0.3,
            fill: false,
          },
          {
            label: "Average Daily Waste",
            data: waste,
            borderColor: theme.accent4,
            backgroundColor: theme.accent4,
            tension: 0.3,
            fill: false,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: "top", labels: { color: theme.textColor } },
        },
        scales: {
          x: { ticks: { color: theme.textColor }, grid: { display: false } },
          y: {
            ticks: { color: theme.textColor },
            grid: { color: theme.gridColor },
            title: { display: true, text: "Units", color: theme.textColor },
          },
        },
      },
    });
  },

  renderClientWeeklyWaste(weeklyData, canvasId = "chart-client-weekly-waste") {
    if (typeof Chart === "undefined") {
      this.showFallback(canvasId, "Chart library offline.");
      return;
    }
    this.destroy(canvasId);
    const ctx = document.getElementById(canvasId);
    if (!ctx) return;
    this.clearFallback(canvasId);

    if (!weeklyData || weeklyData.length === 0) {
      this.showFallback(canvasId, "No weekly history recorded for this outlet yet.");
      return;
    }

    const theme = this.getThemeColors();
    const weeks = weeklyData.map((d) => d.week_label || d.week || d.week_start || "Wk");
    const rates = weeklyData.map((d) => d.waste_rate_pct);

    this.instances[canvasId] = new Chart(ctx, {
      type: "line",
      data: {
        labels: weeks,
        datasets: [
          {
            label: "Weekly Waste Rate (% of Purchased)",
            data: rates,
            borderColor: theme.accent4,
            backgroundColor: theme.accent4,
            tension: 0.3,
            fill: false,
            pointRadius: 4,
            pointHoverRadius: 6,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (c) => {
                const item = weeklyData[c.dataIndex] || {};
                const wasted = item.total_wasted !== undefined ? item.total_wasted : (item.units_wasted || 0);
                const purchased = item.total_purchased !== undefined ? item.total_purchased : (item.units_purchased || 0);
                return `${c.raw.toFixed(1)}% waste (${wasted} / ${purchased} units)`;
              },
            },
          },
        },
        scales: {
          x: {
            ticks: { color: theme.textColor, maxRotation: 45, minRotation: 45 },
            grid: { display: false },
          },
          y: {
            ticks: { color: theme.textColor },
            grid: { color: theme.gridColor },
            title: {
              display: true,
              text: "% of Purchased",
              color: theme.textColor,
            },
            beginAtZero: true,
          },
        },
      },
    });
  },

  renderClientAccuracyTrend(updateHistory, canvasId = "chart-client-accuracy-trend") {
    if (typeof Chart === "undefined") {
      this.showFallback(canvasId, "Chart library offline.");
      return;
    }
    this.destroy(canvasId);
    const ctx = document.getElementById(canvasId);
    if (!ctx) return;
    this.clearFallback(canvasId);

    if (!updateHistory || updateHistory.length === 0) {
      this.showFallback(canvasId, "Accuracy is measured upon initial onboarding and re-measured during monthly refreshes.");
      return;
    }

    const theme = this.getThemeColors();
    const labels = updateHistory.map((u, idx) => {
      const dt = u.date ? u.date.slice(0, 10) : `Update ${idx + 1}`;
      return dt;
    });
    const demandMaes = updateHistory.map((u) => {
      const hm = u.held_out_metrics || {};
      const d = hm.demand || {};
      const t = d.tuned || {};
      return t.mae !== undefined ? t.mae : (d.mae || 0);
    });

    this.instances[canvasId] = new Chart(ctx, {
      type: "line",
      data: {
        labels: labels,
        datasets: [
          {
            label: "Held-out Demand Error (MAE in units)",
            data: demandMaes,
            borderColor: theme.accent1,
            backgroundColor: theme.accent1,
            tension: 0.25,
            fill: false,
            pointRadius: 5,
            pointHoverRadius: 7,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
        },
        scales: {
          x: {
            ticks: { color: theme.textColor },
            grid: { display: false },
          },
          y: {
            ticks: { color: theme.textColor },
            grid: { color: theme.gridColor },
            title: {
              display: true,
              text: "MAE (Units)",
              color: theme.textColor,
            },
            beginAtZero: false,
          },
        },
      },
    });
  },

  renderClientFormatWaste(formatRates, canvasId = "chart-client-format-waste") {
    if (typeof Chart === "undefined") {
      this.showFallback(canvasId, "Chart library offline.");
      return;
    }
    this.destroy(canvasId);
    const ctx = document.getElementById(canvasId);
    if (!ctx) return;
    this.clearFallback(canvasId);

    if (!formatRates || formatRates.length === 0) {
      this.showFallback(canvasId, "No outlet format data recorded.");
      return;
    }

    const theme = this.getThemeColors();
    const labels = formatRates.map((f) => f.business_type);
    const data = formatRates.map((f) => f.waste_rate_pct);

    this.instances[canvasId] = new Chart(ctx, {
      type: "bar",
      data: {
        labels: labels,
        datasets: [
          {
            label: "Waste Rate (%)",
            data: data,
            backgroundColor: theme.barBackgrounds.slice(0, labels.length),
            borderRadius: 4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (c) => `${c.raw.toFixed(1)}% waste`,
            },
          },
        },
        scales: {
          x: { ticks: { color: theme.textColor }, grid: { display: false } },
          y: {
            ticks: { color: theme.textColor },
            grid: { color: theme.gridColor },
            title: { display: true, text: "Waste Rate (%)", color: theme.textColor },
            beginAtZero: true,
          },
        },
      },
    });
  },

  renderClientCategoryWaste(categoryRates, canvasId = "chart-client-category-waste") {
    if (typeof Chart === "undefined") {
      this.showFallback(canvasId, "Chart library offline.");
      return;
    }
    this.destroy(canvasId);
    const ctx = document.getElementById(canvasId);
    if (!ctx) return;
    this.clearFallback(canvasId);

    if (!categoryRates || categoryRates.length === 0) {
      this.showFallback(canvasId, "No category waste records found.");
      return;
    }

    const theme = this.getThemeColors();
    const labels = categoryRates.map((c) => c.category);
    const data = categoryRates.map((c) => c.waste_rate_pct);

    this.instances[canvasId] = new Chart(ctx, {
      type: "bar",
      data: {
        labels: labels,
        datasets: [
          {
            label: "Waste Rate (%)",
            data: data,
            backgroundColor: theme.barBackgrounds.slice(0, labels.length),
            borderRadius: 4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (c) => `${c.raw.toFixed(1)}% waste`,
            },
          },
        },
        scales: {
          x: { ticks: { color: theme.textColor }, grid: { display: false } },
          y: {
            ticks: { color: theme.textColor },
            grid: { color: theme.gridColor },
            title: { display: true, text: "Waste Rate (%)", color: theme.textColor },
            beginAtZero: true,
          },
        },
      },
    });
  },

  renderClientWeekdayDemand(weekdayDemand, canvasId = "chart-client-weekday-demand") {
    if (typeof Chart === "undefined") {
      this.showFallback(canvasId, "Chart library offline.");
      return;
    }
    this.destroy(canvasId);
    const ctx = document.getElementById(canvasId);
    if (!ctx) return;
    this.clearFallback(canvasId);

    if (!weekdayDemand || weekdayDemand.length === 0) {
      this.showFallback(canvasId, "No weekday demand records available.");
      return;
    }

    const theme = this.getThemeColors();
    const labels = weekdayDemand.map((w) => w.weekday ? w.weekday.slice(0, 3) : `Day ${w.day_number}`);
    const data = weekdayDemand.map((w) => w.avg_demand);

    this.instances[canvasId] = new Chart(ctx, {
      type: "bar",
      data: {
        labels: labels,
        datasets: [
          {
            label: "Avg Daily Demand (Units)",
            data: data,
            backgroundColor: theme.accent1,
            borderRadius: 4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (c) => `${c.raw.toFixed(1)} units/day`,
            },
          },
        },
        scales: {
          x: { ticks: { color: theme.textColor }, grid: { display: false } },
          y: {
            ticks: { color: theme.textColor },
            grid: { color: theme.gridColor },
            title: { display: true, text: "Demand (Units)", color: theme.textColor },
            beginAtZero: true,
          },
        },
      },
    });
  },

  renderClientWeeklyTrend(weeklyTrend, canvasId = "chart-client-weekly-trend") {
    if (typeof Chart === "undefined") {
      this.showFallback(canvasId, "Chart library offline.");
      return;
    }
    this.destroy(canvasId);
    const ctx = document.getElementById(canvasId);
    if (!ctx) return;
    this.clearFallback(canvasId);

    if (!weeklyTrend || weeklyTrend.length === 0) {
      this.showFallback(canvasId, "No weekly trend records found.");
      return;
    }

    const theme = this.getThemeColors();
    const labels = weeklyTrend.map((w) => w.week_label || w.week_start);
    const data = weeklyTrend.map((w) => w.waste_rate_pct);

    this.instances[canvasId] = new Chart(ctx, {
      type: "line",
      data: {
        labels: labels,
        datasets: [
          {
            label: "Waste Rate (%)",
            data: data,
            borderColor: theme.accent4,
            backgroundColor: theme.accent4,
            tension: 0.3,
            fill: false,
            pointRadius: 4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (c) => `${c.raw.toFixed(1)}% waste of purchased`,
            },
          },
        },
        scales: {
          x: { ticks: { color: theme.textColor, maxRotation: 45, minRotation: 45 }, grid: { display: false } },
          y: {
            ticks: { color: theme.textColor },
            grid: { color: theme.gridColor },
            title: { display: true, text: "% of Purchased", color: theme.textColor },
            beginAtZero: true,
          },
        },
      },
    });
  },

  // Backward compatible function aliases
  renderDemandBenchmarkChart(canvasId, metrics) {
    this.renderDemandBenchmark(metrics, canvasId);
  },
  renderWasteLevelDistChart(canvasId, dist) {
    this.renderWasteLevelDistribution(dist, canvasId);
  },
  renderWasteByOutletChart(canvasId, data) {
    this.renderWasteByOutlet(data, canvasId);
  },
  renderWasteByCategoryChart(canvasId, data) {
    this.renderWasteByCategory(data, canvasId);
  },
  renderWeekdayChart(canvasId, data) {
    this.renderWeekdayTrends(data, canvasId);
  },
  renderMonthlyTrendChart(canvasId, data) {
    this.renderMonthlyTrends(data, canvasId);
  },
};

if (typeof window !== "undefined") {
  window.Charts = Charts;
}

