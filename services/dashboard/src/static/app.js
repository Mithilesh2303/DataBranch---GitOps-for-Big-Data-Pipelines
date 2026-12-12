async function fetchJson(url) {
  const resp = await fetch(url);
  if (!resp.ok) {
    throw new Error(`Request failed: ${url} (${resp.status})`);
  }
  return resp.json();
}

async function renderCharts() {
  const [hourly, revenue, bins] = await Promise.all([
    fetchJson("/api/hourly_trips"),
    fetchJson("/api/revenue_by_payment_type"),
    fetchJson("/api/trip_distance_bins"),
  ]);

  new Chart(document.getElementById("hourlyTripsChart"), {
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
    options: { responsive: true, plugins: { legend: { labels: { color: "#f8fafc" } } } },
  });

  new Chart(document.getElementById("revenueChart"), {
    type: "bar",
    data: {
      labels: revenue.map((r) => r.payment_type),
      datasets: [
        {
          label: "Total Revenue ($)",
          data: revenue.map((r) => r.total_revenue),
          backgroundColor: ["#38bdf8", "#818cf8", "#34d399", "#fbbf24"],
        },
      ],
    },
    options: { responsive: true, plugins: { legend: { labels: { color: "#f8fafc" } } } },
  });

  new Chart(document.getElementById("distanceBinsChart"), {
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
    options: { responsive: true, plugins: { legend: { labels: { color: "#f8fafc" } } } },
  });
}

document.addEventListener("DOMContentLoaded", () => {
  renderCharts().catch((err) => console.error("Chart render failed:", err));
});
