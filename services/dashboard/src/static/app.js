const state = {
  branch: "main",
  refreshMs: 5000,
  refreshTimer: null,
  logService: "",
  logEvent: "",
  charts: {},
  probeTimer: null,
  probeTotal: 0,
  probeFailed: 0,
  probePods: new Set(),
  probeLabels: [],
  probeLatencies: [],
  lastProbePod: null,
  lastProbeTag: null,
};

async function fetchJson(url) {
  const resp = await fetch(url, { cache: "no-store" });
  if (!resp.ok) {
    throw new Error(`Request failed: ${url} (${resp.status})`);
  }
  return resp.json();
}

function fmtNumber(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "--";
  return Number(val).toLocaleString("en-US");
}

function fmtCurrency(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "--";
  return "$" + Number(val).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function shortId(val) {
  if (!val) return "--";
  return val.length > 12 ? `${val.slice(0, 10)}…` : val;
}

function upsertChart(key, canvasId, config) {
  if (state.charts[key]) {
    state.charts[key].data = config.data;
    state.charts[key].options = config.options;
    state.charts[key].update("none");
    return;
  }
  const ctx = document.getElementById(canvasId);
  if (!ctx) return;
  state.charts[key] = new Chart(ctx, config);
}

function setupTabs() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      const panel = document.getElementById(`tab-${btn.dataset.tab}`);
      if (panel) panel.classList.add("active");
    });
  });
}

function renderGateDetails(branchName, overview) {
  const gate = overview.gate || {};
  const metrics = overview.quality_metrics || {};

  document.getElementById("gateBranchTitle").textContent = branchName;
  const badge = document.getElementById("gateBranchBadge");
  if (gate.passed === true) {
    badge.className = "pill ok";
    badge.textContent = "PASSED";
  } else if (gate.passed === false) {
    badge.className = "pill fail";
    badge.textContent = `FAILED (${(gate.failed_rules || []).join(", ")})`;
  } else {
    badge.className = "pill warn";
    badge.textContent = "NO METRICS";
  }

  const tbody = document.getElementById("gateChecksBody");
  const checks = gate.checks || [];
  if (!checks.length) {
    tbody.innerHTML = '<tr><td colspan="4">No quality gate metrics recorded for this branch yet.</td></tr>';
  } else {
    tbody.innerHTML = checks
      .map((c) => {
        const valStr = Array.isArray(c.value) ? `${c.value.length}/3 tables` : String(c.value);
        const threshStr = Array.isArray(c.threshold) ? `${c.threshold.length} required` : String(c.threshold);
        const pill = c.passed ? '<span class="pill ok">PASS</span>' : '<span class="pill fail">FAIL</span>';
        return `<tr>
          <td><code>${c.name}</code></td>
          <td>${valStr}</td>
          <td>${threshStr}</td>
          <td>${pill}</td>
        </tr>`;
      })
      .join("");
  }

  const reasons = metrics.rejected_by_reason || {};
  const labels = Object.keys(reasons);
  const values = labels.map((k) => reasons[k]);
  upsertChart("rejectReasons", "rejectReasonsChart", {
    type: "bar",
    data: {
      labels: labels.length ? labels : ["none"],
      datasets: [
        {
          label: "Rejected Rows",
          data: values.length ? values : [0],
          backgroundColor: ["#f87171", "#fbbf24", "#fb923c", "#a78bfa", "#38bdf8"],
        },
      ],
    },
    options: {
      responsive: true,
      plugins: { legend: { labels: { color: "#f8fafc" } } },
      scales: {
        x: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(51,65,85,0.4)" } },
        y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(51,65,85,0.4)" } },
      },
    },
  });
}

async function loadAnalyticsAndOverview() {
  const b = encodeURIComponent(state.branch);
  const overview = await fetchJson(`/api/overview?branch=${b}`);
  const charts = overview.charts || {};
  const hourly = charts.hourly_trips || (await fetchJson(`/api/hourly_trips?branch=${b}`));
  const revenue =
    charts.revenue_by_payment_type || (await fetchJson(`/api/revenue_by_payment_type?branch=${b}`));
  const bins = charts.trip_distance_bins || (await fetchJson(`/api/trip_distance_bins?branch=${b}`));

  const modeBadge = document.getElementById("modeBadge");
  modeBadge.textContent = overview.mode === "lakefs" ? "mode: lakeFS live" : "mode: sample";
  modeBadge.className = overview.mode === "lakefs" ? "pill ok" : "pill warn";

  document.getElementById("commitBadge").innerHTML = `main commit: <code>${shortId(overview.main_commit_id)}</code>`;
  document.getElementById("footerDataCommit").textContent = overview.main_commit_id || "n/a";

  document.getElementById("activeBranchLabel").textContent = overview.branch;
  document.getElementById("activeCommitLabel").textContent = `commit: ${overview.data_commit_id || "n/a"}`;

  const banner = document.getElementById("branchBanner");
  if (overview.branch !== "main" && overview.gate && overview.gate.passed === false) {
    banner.className = "banner fail";
  } else if (overview.branch !== "main") {
    banner.className = "banner warn";
  } else {
    banner.className = "banner ok";
  }

  const kpis = overview.kpis || {};
  const qm = overview.quality_metrics || {};
  document.getElementById("kpiTrips").textContent = fmtNumber(kpis.total_trips);
  document.getElementById("kpiRawClean").textContent =
    qm.rows_raw !== undefined ? `raw: ${fmtNumber(qm.rows_raw)} | clean: ${fmtNumber(qm.rows_clean)}` : "curated summary";
  document.getElementById("kpiRevenue").textContent = fmtCurrency(kpis.total_revenue);
  document.getElementById("kpiAvgFare").textContent = fmtCurrency(kpis.avg_fare);
  document.getElementById("kpiAvgDist").textContent = `avg distance: ${kpis.avg_distance ?? "--"} mi`;

  const gate = overview.gate || {};
  const gateEl = document.getElementById("kpiGateStatus");
  if (gate.passed === true) {
    gateEl.textContent = "PASSED";
    gateEl.style.color = "var(--green)";
  } else if (gate.passed === false) {
    gateEl.textContent = "FAILED";
    gateEl.style.color = "var(--red)";
  } else {
    gateEl.textContent = "PENDING";
    gateEl.style.color = "var(--amber)";
  }
  if (qm.rows_rejected !== undefined && qm.rows_raw) {
    const pct = ((qm.rows_rejected / qm.rows_raw) * 100).toFixed(2);
    document.getElementById("kpiRejected").textContent = `rejected: ${fmtNumber(qm.rows_rejected)} (${pct}%)`;
  } else {
    document.getElementById("kpiRejected").textContent = "rejected: --";
  }

  const axisOpts = {
    x: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(51,65,85,0.4)" } },
    y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(51,65,85,0.4)" } },
  };

  upsertChart("hourlyTrips", "hourlyTripsChart", {
    type: "line",
    data: {
      labels: hourly.map((r) => `${r.pickup_hour}:00`),
      datasets: [
        {
          label: "Trips",
          data: hourly.map((r) => r.trips),
          borderColor: "#38bdf8",
          backgroundColor: "rgba(56, 189, 248, 0.2)",
          tension: 0.3,
          fill: true,
        },
      ],
    },
    options: { responsive: true, plugins: { legend: { labels: { color: "#f8fafc" } } }, scales: axisOpts },
  });

  upsertChart("revenue", "revenueChart", {
    type: "bar",
    data: {
      labels: revenue.map((r) => r.payment_type),
      datasets: [
        {
          label: "Total Revenue ($)",
          data: revenue.map((r) => r.total_revenue),
          backgroundColor: ["#38bdf8", "#818cf8", "#34d399", "#fbbf24", "#f87171"],
        },
      ],
    },
    options: { responsive: true, plugins: { legend: { labels: { color: "#f8fafc" } } }, scales: axisOpts },
  });

  upsertChart("distanceBins", "distanceBinsChart", {
    type: "bar",
    data: {
      labels: bins.map((r) => r.bin_label),
      datasets: [
        {
          label: "Trips",
          data: bins.map((r) => r.trips),
          backgroundColor: "#34d399",
        },
      ],
    },
    options: { responsive: true, plugins: { legend: { labels: { color: "#f8fafc" } } }, scales: axisOpts },
  });

  upsertChart("hourlyQuality", "hourlyQualityChart", {
    type: "line",
    data: {
      labels: hourly.map((r) => `${r.pickup_hour}:00`),
      datasets: [
        {
          label: "Avg Fare ($)",
          data: hourly.map((r) => r.avg_fare),
          borderColor: "#fbbf24",
          tension: 0.3,
        },
        {
          label: "Avg Distance (mi)",
          data: hourly.map((r) => r.avg_distance),
          borderColor: "#a78bfa",
          tension: 0.3,
        },
      ],
    },
    options: { responsive: true, plugins: { legend: { labels: { color: "#f8fafc" } } }, scales: axisOpts },
  });

  renderGateDetails(overview.branch, overview);
}

async function loadBranches() {
  const data = await fetchJson("/api/branches");
  document.getElementById("mainHeadCommitFull").textContent = data.main_commit_id || "n/a";

  const select = document.getElementById("branchSelect");
  const existing = select.value || state.branch;
  const branches = data.branches || [];
  select.innerHTML = branches
    .map((br) => {
      const tag = br.gate && br.gate.passed === false ? " [FAILED GATE]" : "";
      return `<option value="${br.name}">${br.name}${tag}</option>`;
    })
    .join("");
  if (branches.some((b) => b.name === existing)) {
    select.value = existing;
  } else {
    state.branch = "main";
    select.value = "main";
  }

  const tbody = document.getElementById("branchesTableBody");
  if (!branches.length) {
    tbody.innerHTML = '<tr><td colspan="7">No branches found.</td></tr>';
    return;
  }
  tbody.innerHTML = branches
    .map((br) => {
      const qm = br.quality_metrics || {};
      const rowsSummary =
        qm.rows_raw !== undefined ? `${fmtNumber(qm.rows_raw)} &rarr; ${fmtNumber(qm.rows_clean)}` : "--";
      let rejectedStr = "--";
      if (qm.rows_rejected !== undefined && qm.rows_raw) {
        const pct = ((qm.rows_rejected / qm.rows_raw) * 100).toFixed(2);
        rejectedStr = `${fmtNumber(qm.rows_rejected)} (${pct}%)`;
      }
      const gate = br.gate || {};
      let gatePill = '<span class="pill warn">NO METRICS</span>';
      if (gate.passed === true) gatePill = '<span class="pill ok">PASSED</span>';
      if (gate.passed === false) gatePill = '<span class="pill fail">FAILED</span>';
      const failed = (gate.failed_rules || []).length
        ? gate.failed_rules.map((r) => `<code>${r}</code>`).join(" ")
        : '<span class="card-sub">none</span>';

      return `<tr>
        <td><code>${br.name}</code>${br.is_main ? ' <span class="pill info">prod</span>' : ""}</td>
        <td><code>${shortId(br.commit_id)}</code></td>
        <td>${rowsSummary}</td>
        <td>${rejectedStr}</td>
        <td>${gatePill}</td>
        <td>${failed}</td>
        <td><button class="action-btn inspect-branch-btn" data-branch="${br.name}">Inspect</button></td>
      </tr>`;
    })
    .join("");

  tbody.querySelectorAll(".inspect-branch-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.branch = btn.dataset.branch;
      document.getElementById("branchSelect").value = state.branch;
      await loadAnalyticsAndOverview();
    });
  });
}

async function loadCluster() {
  const data = await fetchJson("/api/cluster");
  document.getElementById("k8sAvailLabel").textContent = data.k8s_available
    ? `Kubernetes namespace: ${data.namespace} (live API)`
    : "Local / Compose mode (Kubernetes API inactive)";

  const platformEl = document.getElementById("platformHealthPills");
  const platform = data.platform || {};
  platformEl.innerHTML = Object.entries(platform)
    .map(([name, info]) => {
      const st = (info && info.status) || "unknown";
      const cls = st === "healthy" ? "ok" : st === "unconfigured" ? "warn" : "fail";
      return `<span class="pill ${cls}">${name}: ${st}</span>`;
    })
    .join("");

  const rate = data.producer_rate ?? "--";
  const rateEl = document.getElementById("producerRateVal");
  rateEl.textContent = `${fmtNumber(rate)} rows/s`;
  rateEl.style.color = Number(rate) >= 1000 ? "var(--amber)" : "var(--text)";

  const hpa = data.hpa;
  const lagBar = document.getElementById("kedaLagBar");
  if (hpa) {
    const curLag = Number(hpa.current_lag || 0);
    const tgtLag = Number(hpa.target_lag || 5000);
    document.getElementById("kedaLagVal").textContent = `${fmtNumber(curLag)} / ${fmtNumber(tgtLag)}`;
    const pct = Math.min(100, Math.round((curLag / Math.max(1, tgtLag)) * 100));
    lagBar.style.width = `${pct}%`;
    lagBar.style.background = curLag > tgtLag ? "var(--amber)" : "var(--accent)";
    document.getElementById("kedaLagSub").textContent = `HPA: ${hpa.name} (${hpa.current_replicas}/${hpa.max_replicas} replicas)`;
  } else {
    document.getElementById("kedaLagVal").textContent = "n/a (outside K8s)";
    lagBar.style.width = "0%";
  }

  const deploys = data.deployments || {};
  const worker = deploys["ingest-worker"];
  const workerCount = worker ? Number(worker.ready || worker.replicas || 0) : 0;
  const workerMax = hpa ? Number(hpa.max_replicas || 5) : 5;
  document.getElementById("workerReplicasVal").textContent = worker ? `${workerCount} / ${workerMax}` : "--";
  document.querySelectorAll("#workerReplicaDots .replica-dot").forEach((dot, idx) => {
    dot.classList.toggle("active", idx < workerCount);
  });

  const dash = deploys["dashboard"];
  document.getElementById("dashboardReplicasSub").textContent = dash
    ? `Dashboard HA: ${dash.ready || 0}/${dash.desired || 2} ready (RollingUpdate maxUnavailable=0)`
    : "Dashboard HA: local single process";

  const podsBody = document.getElementById("podsTableBody");
  const pods = data.pods || [];
  if (!pods.length) {
    podsBody.innerHTML = '<tr><td colspan="5">No Kubernetes pods discovered in this environment.</td></tr>';
  } else {
    podsBody.innerHTML = pods
      .map((p) => {
        const stCls = p.phase === "Running" ? "ok" : p.phase === "Pending" ? "warn" : "fail";
        return `<tr>
          <td><code>${p.name}</code></td>
          <td>${p.app}</td>
          <td><span class="pill ${stCls}">${p.phase}</span></td>
          <td>${p.ready}</td>
          <td>${p.restarts}</td>
        </tr>`;
      })
      .join("");
  }

  const jobsBody = document.getElementById("jobsTableBody");
  const jobs = data.jobs || [];
  if (!jobs.length) {
    jobsBody.innerHTML = '<tr><td colspan="4">No ETL jobs recorded yet.</td></tr>';
  } else {
    jobsBody.innerHTML = jobs
      .map((j) => {
        const stCls = j.state === "Succeeded" ? "ok" : j.state === "Running" ? "info" : "fail";
        return `<tr>
          <td><code>${j.name}</code></td>
          <td>${j.namespace}</td>
          <td><span class="pill ${stCls}">${j.state}</span></td>
          <td>${j.start_time || "--"}</td>
        </tr>`;
      })
      .join("");
  }
}

async function loadLogs() {
  const params = new URLSearchParams();
  if (state.logService) params.set("service", state.logService);
  if (state.logEvent) params.set("event", state.logEvent);
  params.set("limit", "40");

  const data = await fetchJson(`/api/logs?${params.toString()}`);
  const statusEl = document.getElementById("elkStatusLabel");
  const tbody = document.getElementById("logsTableBody");

  if (!data.available) {
    statusEl.textContent = `Elasticsearch unavailable (${data.reason || "offline"})`;
    tbody.innerHTML = `<tr><td colspan="5">Elasticsearch logs not available in this mode (${data.reason || "offline"}).</td></tr>`;
    return;
  }

  statusEl.textContent = `Connected to Elasticsearch databranch-logs-* (${fmtNumber(data.total)} matching events)`;
  const logs = data.logs || [];
  if (!logs.length) {
    tbody.innerHTML = '<tr><td colspan="5">No matching log events found.</td></tr>';
    return;
  }

  tbody.innerHTML = logs
    .map((l) => {
      const lvl = l.level || "INFO";
      const lvlCls = lvl === "ERROR" ? "fail" : lvl === "WARNING" ? "warn" : "ok";
      const ctxParts = [];
      if (l.pod) ctxParts.push(`pod=${l.pod}`);
      if (l.branch) ctxParts.push(`branch=${l.branch}`);
      if (l.rows !== null && l.rows !== undefined) ctxParts.push(`rows=${l.rows}`);
      if (l.rows_raw !== null && l.rows_raw !== undefined) ctxParts.push(`raw=${l.rows_raw}`);
      if (l.rows_clean !== null && l.rows_clean !== undefined) ctxParts.push(`clean=${l.rows_clean}`);
      if (l.passed !== null && l.passed !== undefined) ctxParts.push(`passed=${l.passed}`);
      if (l.status) ctxParts.push(`status=${l.status}`);
      if (l.duration_s !== null && l.duration_s !== undefined) ctxParts.push(`dur=${l.duration_s}s`);
      if (l.image_tag) ctxParts.push(`tag=${l.image_tag}`);
      if (l.lag !== null && l.lag !== undefined) ctxParts.push(`lag=${JSON.stringify(l.lag)}`);
      return `<tr>
        <td><code>${(l.timestamp || "").replace("T", " ").slice(0, 19)}</code></td>
        <td><span class="pill info">${l.service}</span></td>
        <td><span class="pill ${lvlCls}">${lvl}</span></td>
        <td><code>${l.event || "--"}</code></td>
        <td>${ctxParts.join(" | ") || "--"}</td>
      </tr>`;
    })
    .join("");
}

function setupLogFilters() {
  document.querySelectorAll("#logServiceChips .chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      document.querySelectorAll("#logServiceChips .chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      state.logService = chip.dataset.service || "";
      loadLogs().catch(console.error);
    });
  });

  document.getElementById("logEventSelect").addEventListener("change", (e) => {
    state.logEvent = e.target.value;
    loadLogs().catch(console.error);
  });

  document.getElementById("refreshLogsBtn").addEventListener("click", () => {
    loadLogs().catch(console.error);
  });
}

function appendProbeLine(text, ok) {
  const box = document.getElementById("probeLog");
  if (state.probeTotal === 1) {
    box.innerHTML = "";
  }
  const div = document.createElement("div");
  div.className = `probe-line ${ok ? "ok" : "fail"}`;
  div.textContent = text;
  box.prepend(div);
  while (box.children.length > 40) {
    box.removeChild(box.lastChild);
  }
}

async function runSingleProbe() {
  const t0 = performance.now();
  state.probeTotal += 1;
  try {
    const data = await fetchJson("/api/probe");
    const latency = Math.round(performance.now() - t0);
    state.probePods.add(data.pod);

    document.getElementById("probeTotal").textContent = String(state.probeTotal);
    document.getElementById("probeFailed").textContent = String(state.probeFailed);
    document.getElementById("probeLatency").textContent = `${latency} ms`;
    document.getElementById("probePodsCount").textContent = String(state.probePods.size);

    state.probeLabels.push(`#${state.probeTotal}`);
    state.probeLatencies.push(latency);
    if (state.probeLabels.length > 40) {
      state.probeLabels.shift();
      state.probeLatencies.shift();
    }
    upsertChart("probeLatency", "probeLatencyChart", {
      type: "line",
      data: {
        labels: state.probeLabels,
        datasets: [
          {
            label: "HTTP 200 Latency (ms)",
            data: state.probeLatencies,
            borderColor: "#34d399",
            backgroundColor: "rgba(52, 211, 153, 0.15)",
            tension: 0.25,
            fill: true,
          },
        ],
      },
      options: {
        responsive: true,
        animation: false,
        plugins: { legend: { labels: { color: "#f8fafc" } } },
        scales: {
          x: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(51,65,85,0.4)" } },
          y: { beginAtZero: true, ticks: { color: "#94a3b8" }, grid: { color: "rgba(51,65,85,0.4)" } },
        },
      },
    });

    const transition =
      (state.lastProbePod && state.lastProbePod !== data.pod) ||
      (state.lastProbeTag && state.lastProbeTag !== data.image_tag)
        ? " [REPLICA SWITCH]"
        : "";
    state.lastProbePod = data.pod;
    state.lastProbeTag = data.image_tag;
    appendProbeLine(
      `[${new Date().toLocaleTimeString()}] 200 OK (${latency}ms) pod=${data.pod} tag=${data.image_tag}${transition}`,
      true,
    );
  } catch (err) {
    state.probeFailed += 1;
    document.getElementById("probeTotal").textContent = String(state.probeTotal);
    const failEl = document.getElementById("probeFailed");
    failEl.textContent = String(state.probeFailed);
    failEl.style.color = "var(--red)";
    appendProbeLine(`[${new Date().toLocaleTimeString()}] ERROR: ${err.message}`, false);
  }
}

function setupProbeControls() {
  const startBtn = document.getElementById("startProbeBtn");
  const stopBtn = document.getElementById("stopProbeBtn");
  const clearBtn = document.getElementById("clearProbeBtn");

  startBtn.addEventListener("click", () => {
    if (state.probeTimer) return;
    startBtn.disabled = true;
    stopBtn.disabled = false;
    runSingleProbe();
    state.probeTimer = setInterval(runSingleProbe, 500);
  });

  stopBtn.addEventListener("click", () => {
    if (state.probeTimer) {
      clearInterval(state.probeTimer);
      state.probeTimer = null;
    }
    startBtn.disabled = false;
    stopBtn.disabled = true;
  });

  clearBtn.addEventListener("click", () => {
    state.probeTotal = 0;
    state.probeFailed = 0;
    state.probePods.clear();
    state.probeLabels = [];
    state.probeLatencies = [];
    state.lastProbePod = null;
    state.lastProbeTag = null;
    document.getElementById("probeTotal").textContent = "0";
    document.getElementById("probeFailed").textContent = "0";
    document.getElementById("probeFailed").style.color = "var(--green)";
    document.getElementById("probeLatency").textContent = "-- ms";
    document.getElementById("probePodsCount").textContent = "0";
    document.getElementById("probeLog").textContent = "Probe log cleared.";
  });
}

async function refreshAll() {
  if (state.refreshing) return;
  state.refreshing = true;
  try {
    const tasks = [
      loadAnalyticsAndOverview().catch((err) => console.error("Overview load failed:", err)),
      loadBranches().catch((err) => console.error("Branches load failed:", err)),
      loadCluster().catch((err) => console.error("Cluster load failed:", err)),
      loadLogs().catch((err) => console.error("Logs load failed:", err)),
    ];
    await Promise.allSettled(tasks);
    document.getElementById("lastUpdated").textContent = `Updated: ${new Date().toLocaleTimeString()}`;
  } finally {
    state.refreshing = false;
  }
}

function resetAutoRefresh() {
  if (state.refreshTimer) {
    clearInterval(state.refreshTimer);
    state.refreshTimer = null;
  }
  if (state.refreshMs > 0) {
    state.refreshTimer = setInterval(() => {
      refreshAll().catch(console.error);
    }, state.refreshMs);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  setupTabs();
  setupLogFilters();
  setupProbeControls();

  document.getElementById("branchSelect").addEventListener("change", (e) => {
    state.branch = e.target.value || "main";
    loadAnalyticsAndOverview().catch(console.error);
  });

  document.getElementById("refreshSelect").addEventListener("change", (e) => {
    state.refreshMs = Number(e.target.value || 0);
    resetAutoRefresh();
  });

  document.getElementById("refreshNowBtn").addEventListener("click", () => {
    refreshAll().catch(console.error);
  });

  document.getElementById("refreshBranchesBtn").addEventListener("click", () => {
    loadBranches().catch(console.error);
  });

  refreshAll().catch((err) => console.error("Dashboard load failed:", err));
  resetAutoRefresh();
});
