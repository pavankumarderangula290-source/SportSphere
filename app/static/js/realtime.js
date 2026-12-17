/* SportSphere Real-Time Inventory, Moving Shows Carousel, Checkout & Admin Telemetry */
(function () {
  function updateClock() {
    const el = document.getElementById("syncClock");
    if (el) el.textContent = new Date().toLocaleTimeString();
  }

  function applyBadgeClasses(el, badge) {
    if (!el || !badge) return;
    el.textContent = badge.label;
    if (badge.tone === "danger") {
      el.className = "px-2.5 py-1 rounded-full text-[11px] font-bold uppercase tracking-wider bg-rose-50 text-rose-800 border border-rose-300 shadow";
    } else if (badge.tone === "amber") {
      el.className = "px-2.5 py-1 rounded-full text-[11px] font-bold uppercase tracking-wider bg-amber-50 text-amber-800 border border-amber-300 shadow";
    } else if (badge.tone === "emerald") {
      el.className = "px-2.5 py-1 rounded-full text-[11px] font-bold uppercase tracking-wider bg-emerald-50 text-emerald-800 border border-emerald-300 shadow";
    } else {
      el.className = "px-2.5 py-1 rounded-full text-[11px] font-bold uppercase tracking-wider bg-white text-black border border-slate-300 shadow";
    }
  }

  /* 0. Moving Shows Hero Carousel */
  function initShowsCarousel() {
    const carousel = document.getElementById("showsCarousel");
    const track = document.getElementById("carouselTrack");
    if (!carousel || !track) return;

    const dots = Array.from(document.querySelectorAll(".carousel-dot"));
    const total = dots.length;
    if (total <= 1) return;

    let current = 0;
    let timer = null;

    function goTo(index) {
      current = (index + total) % total;
      track.style.transform = `translateX(-${current * 100}%)`;
      dots.forEach((d, idx) => {
        d.className = idx === current
          ? "carousel-dot w-6 h-2 rounded-full transition-all bg-[#0F4C81]"
          : "carousel-dot w-2.5 h-2 rounded-full transition-all bg-slate-400";
      });
    }

    function startAuto() {
      stopAuto();
      timer = setInterval(() => goTo(current + 1), 4500);
    }

    function stopAuto() {
      if (timer) clearInterval(timer);
      timer = null;
    }

    const prevBtn = document.getElementById("carouselPrev");
    const nextBtn = document.getElementById("carouselNext");
    if (prevBtn) prevBtn.addEventListener("click", () => { goTo(current - 1); startAuto(); });
    if (nextBtn) nextBtn.addEventListener("click", () => { goTo(current + 1); startAuto(); });
    dots.forEach((d) => {
      d.addEventListener("click", () => {
        goTo(parseInt(d.dataset.slideIdx || "0", 10));
        startAuto();
      });
    });

    carousel.addEventListener("mouseenter", stopAuto);
    carousel.addEventListener("mouseleave", startAuto);

    let touchStartX = 0;
    let touchStartY = 0;
    carousel.addEventListener("touchstart", (e) => {
      if (e.touches && e.touches[0]) {
        touchStartX = e.touches[0].clientX;
        touchStartY = e.touches[0].clientY;
      }
    }, { passive: true });
    carousel.addEventListener("touchend", (e) => {
      if (!e.changedTouches || !e.changedTouches[0]) return;
      const dx = e.changedTouches[0].clientX - touchStartX;
      const dy = e.changedTouches[0].clientY - touchStartY;
      if (Math.abs(dx) >= 40 && Math.abs(dx) > Math.abs(dy)) {
        goTo(dx < 0 ? current + 1 : current - 1);
        startAuto();
      }
    }, { passive: true });

    startAuto();
  }

  /* 1. Home Page Live Seat Polling */
  function initHomePolling() {
    const grid = document.getElementById("matchesGrid");
    if (!grid) return;

    const sport = grid.dataset.sport || "All";
    const q = grid.dataset.q || "";
    const city = grid.dataset.city || "";
    const date = grid.dataset.date || "";

    async function syncHome() {
      try {
        const params = new URLSearchParams({ sport, q, city, date });
        const res = await fetch(`/events/live?${params.toString()}`);
        if (!res.ok) return;
        const data = await res.json();
        (data.events || []).forEach((ev) => {
          const seatEl = document.getElementById(`seats-${ev.event_id}`);
          const badgeEl = document.getElementById(`badge-${ev.event_id}`);
          const barEl = document.getElementById(`bar-${ev.event_id}`);
          if (seatEl) seatEl.textContent = `${ev.available_seats.toLocaleString()} seats left`;
          if (badgeEl) applyBadgeClasses(badgeEl, ev.badge);
          if (barEl && ev.total_seats > 0) {
            const pct = ((ev.total_seats - ev.available_seats) / ev.total_seats) * 100;
            barEl.style.width = `${pct.toFixed(1)}%`;
          }
        });
        updateClock();
      } catch (_err) {}
    }

    setInterval(syncHome, 5000);
  }

  /* 2. Event Detail Live Inventory Sync */
  function initDetailSync() {
    const root = document.getElementById("eventDetailRoot");
    if (!root) return;
    const eventId = root.dataset.eventId;

    async function syncDetail() {
      try {
        const res = await fetch(`/events/${encodeURIComponent(eventId)}/live`);
        if (!res.ok) return;
        const { event } = await res.json();
        if (!event) return;
        const rem = document.getElementById("detailTotalRemaining");
        if (rem) rem.textContent = `${event.available_seats} / ${event.total_seats} remaining`;
        updateClock();
      } catch (_err) {}
    }

    setInterval(syncDetail, 5000);
  }

  /* 3. Admin Telemetry Auto-Refresh */
  function initAdminTelemetry() {
    const root = document.getElementById("adminTelemetryRoot");
    if (!root) return;

    async function syncAdmin() {
      try {
        const res = await fetch("/admin/telemetry");
        if (!res.ok) return;
        const data = await res.json();
        const m = data.metrics;
        const p95El = document.getElementById("adminHttpP95");
        const dbEl = document.getElementById("adminDbOps");
        const snsEl = document.getElementById("adminSnsCount");
        if (p95El && m) p95El.textContent = `${m.http.p95_ms} ms`;
        if (dbEl && m) dbEl.textContent = `${m.dynamodb.read_ops} R / ${m.dynamodb.write_ops} W (${m.dynamodb.conditional_conflicts} conflicts)`;
        if (snsEl && m) snsEl.textContent = `${m.sns.messages_published} alerts`;
        updateClock();
      } catch (_err) {}
    }

    setInterval(syncAdmin, 5000);
  }

  document.addEventListener("DOMContentLoaded", function () {
    updateClock();
    initShowsCarousel();
    initHomePolling();
    initDetailSync();
    initAdminTelemetry();
  });
})();
