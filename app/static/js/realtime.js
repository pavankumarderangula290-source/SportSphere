/* Real-Time SportSphere Frontend Sync & Interactive Controls */
(function () {
  function setSyncClock() {
    const el = document.getElementById("syncClock");
    if (el) {
      const now = new Date();
      el.textContent = now.toLocaleTimeString();
    }
  }

  /* 1. Events Explorer Live Seat Polling */
  function initEventsFeed() {
    const grid = document.getElementById("eventsGrid");
    if (!grid) return;

    const sport = grid.dataset.sport || "All";
    const query = grid.dataset.query || "";

    async function refreshEvents() {
      try {
        const params = new URLSearchParams({ sport, q: query });
        const res = await fetch(`/api/events?${params.toString()}`, { headers: { Accept: "application/json" } });
        if (!res.ok) return;
        const data = await res.json();

        let totalSeats = 0;
        (data.events || []).forEach((ev) => {
          totalSeats += Number(ev.available_tickets || 0);
          const seatEl = document.getElementById(`seats-${ev.event_id}`);
          const barEl = document.getElementById(`bar-${ev.event_id}`);
          if (seatEl) {
            seatEl.textContent = `${ev.available_tickets} / ${ev.total_capacity} seats left`;
          }
          if (barEl && ev.total_capacity > 0) {
            const pct = ((ev.total_capacity - ev.available_tickets) / ev.total_capacity) * 100;
            barEl.style.width = `${pct.toFixed(1)}%`;
          }
        });

        const totalEl = document.getElementById("totalLiveSeats");
        if (totalEl) {
          totalEl.textContent = totalSeats.toLocaleString();
        }
        setSyncClock();
      } catch (_err) {
        /* Silent retry on next interval */
      }
    }

    setInterval(refreshEvents, 5000);
  }

  /* 2. Event Detail Live Inventory & Price Calculator */
  function initEventDetail() {
    const container = document.getElementById("eventDetailRoot");
    if (!container) return;

    const eventId = container.dataset.eventId;
    const tierSelect = document.getElementById("tier");
    const qtyInput = document.getElementById("quantity");
    const totalEl = document.getElementById("liveOrderTotal");

    function updateOrderTotal() {
      if (!tierSelect || !qtyInput || !totalEl) return;
      const opt = tierSelect.options[tierSelect.selectedIndex];
      const price = parseFloat(opt ? opt.dataset.price || "0" : "0");
      const qty = Math.max(1, Math.min(10, parseInt(qtyInput.value || "1", 10) || 1));
      totalEl.textContent = `$${(price * qty).toFixed(2)}`;
    }

    if (tierSelect) tierSelect.addEventListener("change", updateOrderTotal);
    if (qtyInput) qtyInput.addEventListener("input", updateOrderTotal);
    updateOrderTotal();

    async function refreshEvent() {
      try {
        const res = await fetch(`/api/events/${encodeURIComponent(eventId)}`);
        if (!res.ok) return;
        const data = await res.json();
        const ev = data.event;
        if (!ev) return;

        const remEl = document.getElementById("detailRemainingTotal");
        if (remEl) remEl.textContent = `${ev.available_tickets} / ${ev.total_capacity}`;

        ["VIP", "Premium", "Standard"].forEach((tName) => {
          const t = ev.tiers && ev.tiers[tName];
          if (!t) return;
          const cell = document.getElementById(`tier-avail-${tName}`);
          if (cell) cell.textContent = t.available;
          if (tierSelect) {
            const opt = Array.from(tierSelect.options).find((o) => o.value === tName);
            if (opt) {
              opt.textContent = `${tName} — $${Number(t.price).toFixed(2)} (${t.available} left)`;
              opt.disabled = Number(t.available) <= 0;
            }
          }
        });
        setSyncClock();
      } catch (_err) {}
    }

    setInterval(refreshEvent, 4000);
  }

  /* 3. My Tickets Live Check-In Sync */
  function initMyTicketsSync() {
    const root = document.getElementById("myTicketsRoot");
    if (!root) return;

    async function refreshTickets() {
      try {
        const res = await fetch("/api/bookings", { headers: { Accept: "application/json" } });
        if (!res.ok) return;
        const data = await res.json();
        (data.bookings || []).forEach((b) => {
          const badge = document.getElementById(`ticket-status-${b.booking_id}`);
          if (!badge) return;
          if (b.checked_in) {
            badge.className = "badge badge-success";
            badge.textContent = "Checked In";
          } else if (b.status === "confirmed") {
            badge.className = "badge badge-success";
            badge.textContent = "Confirmed";
          } else {
            badge.className = "badge badge-danger";
            badge.textContent = b.status;
          }
        });
        setSyncClock();
      } catch (_err) {}
    }

    setInterval(refreshTickets, 5000);
  }

  /* 4. Admin Command Center Live Telemetry & SNS Feed */
  function initAdminRealtime() {
    const root = document.getElementById("adminRealtimeRoot");
    if (!root) return;

    async function refreshAdmin() {
      try {
        const [mRes, sRes] = await Promise.all([
          fetch("/api/metrics", { headers: { Accept: "application/json" } }),
          fetch("/api/sns/logs", { headers: { Accept: "application/json" } }),
        ]);

        if (mRes.ok) {
          const m = await mRes.json();
          const p95 = document.getElementById("kpiHttpP95");
          const reqs = document.getElementById("kpiHttpReqs");
          const dbP95 = document.getElementById("kpiDbP95");
          const dbOps = document.getElementById("kpiDbOps");
          const snsCount = document.getElementById("kpiSnsCount");

          if (p95) p95.textContent = `${m.http.p95_ms} ms`;
          if (reqs) reqs.textContent = `${m.http.total_requests} reqs · ${m.http.error_rate_pct}% errors`;
          if (dbP95) dbP95.textContent = `${m.dynamodb.p95_ms} ms`;
          if (dbOps) {
            dbOps.textContent = `${m.dynamodb.read_ops} R / ${m.dynamodb.write_ops} W / ${m.dynamodb.conditional_conflicts} conflicts`;
          }
          if (snsCount) snsCount.textContent = `${m.sns.messages_published} SNS msgs`;
        }

        if (sRes.ok) {
          const s = await sRes.json();
          const tbody = document.getElementById("snsFeedBody");
          if (tbody && Array.isArray(s.messages)) {
            tbody.innerHTML = s.messages
              .slice(0, 15)
              .map(
                (msg) => `
                <tr>
                  <td>
                    <div><strong>${escapeHtml(msg.subject)}</strong></div>
                    <div style="font-size:0.8rem; color:var(--muted);">${escapeHtml(msg.message)}</div>
                  </td>
                  <td><code>${escapeHtml(msg.delivery_mode)}</code></td>
                  <td style="font-size:0.78rem;">${escapeHtml((msg.published_at || "").slice(0, 19))}</td>
                </tr>`
              )
              .join("");
          }
        }
        setSyncClock();
      } catch (_err) {}
    }

    setInterval(refreshAdmin, 4000);
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  document.addEventListener("DOMContentLoaded", function () {
    setSyncClock();
    initEventsFeed();
    initEventDetail();
    initMyTicketsSync();
    initAdminRealtime();
  });
})();
