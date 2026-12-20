/* Mars Rover Explorer - frontend */
(function () {
  const { t } = I18N;
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const PAGE_SIZE = 24;
  const ENHANCE_CONCURRENCY = 2;

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // Session expired or signed out in another tab: go back to the login page.
  function toLogin() {
    location.href = "/login?next=" + encodeURIComponent(location.pathname + location.search);
  }

  async function api(path) {
    const res = await fetch(path);
    if (res.status === 401) { toLogin(); throw new Error(t("login.expired")); }
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : msg; } catch (e) { /* ignore */ }
      throw new Error(msg);
    }
    return res.json();
  }

  let toastTimer;
  function toast(msg) {
    const el = $("#toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 3200);
  }

  // ======================================================================
  // AI enhancement (shared cache of enhanced images, keyed by original URL)
  // ======================================================================
  const Enhance = {
    done: new Map(),     // src -> {url, model, size}
    pending: new Map(),  // src -> Promise
    queue: [],
    active: 0,

    get(src) { return this.done.get(src); },

    request(src) {
      if (this.done.has(src)) return Promise.resolve(this.done.get(src));
      if (this.pending.has(src)) return this.pending.get(src);
      const p = new Promise((resolve, reject) => this.queue.push({ src, resolve, reject }));
      this.pending.set(src, p);
      p.catch(() => {}).finally(() => this.pending.delete(src));
      this.pump();
      return p;
    },

    pump() {
      while (this.active < ENHANCE_CONCURRENCY && this.queue.length) {
        const job = this.queue.shift();
        this.active++;
        fetch(`/api/enhance?url=${encodeURIComponent(job.src)}`)
          .then(async (res) => {
            if (res.status === 401) { toLogin(); throw new Error(t("login.expired")); }
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const blob = await res.blob();
            const out = {
              url: URL.createObjectURL(blob),
              model: res.headers.get("X-Enhance-Model") || "",
              size: res.headers.get("X-Enhanced-Size") || "",
              originalSize: res.headers.get("X-Original-Size") || "",
            };
            this.done.set(job.src, out);
            job.resolve(out);
          })
          .catch(job.reject)
          .finally(() => { this.active--; this.pump(); });
      }
    },
  };

  // ======================================================================
  // Gallery component (used by both tabs)
  // ======================================================================
  class Gallery {
    constructor(container, opts = {}) {
      this.el = container;
      this.opts = opts;
      this.photos = [];
      this.page = 0;
      this.enhanceOn = false;
      this.state = "idle"; // idle | loading | error | ready
      this.error = "";
      this.title = "";
    }

    setLoading() { this.state = "loading"; this.render(); }
    setError(msg, retry) { this.state = "error"; this.error = msg; this.retry = retry; this.render(); }
    setPhotos(photos, title = "") {
      this.photos = photos; this.page = 0; this.title = title; this.state = "ready";
      this.render();
    }

    get pages() { return Math.max(1, Math.ceil(this.photos.length / PAGE_SIZE)); }
    get pagePhotos() { return this.photos.slice(this.page * PAGE_SIZE, (this.page + 1) * PAGE_SIZE); }

    render() {
      this.el.hidden = false;
      if (this.state === "loading") {
        this.el.innerHTML = `<div class="state-box"><div class="rover-loader" aria-hidden="true"><span></span></div><p>${esc(t("loading"))}</p></div>
          <div class="grid">${'<div class="card skeleton"></div>'.repeat(8)}</div>`;
        return;
      }
      if (this.state === "error") {
        this.el.innerHTML = `<div class="state-box error"><p>${esc(t("error.generic", { msg: this.error }))}</p>
          <button class="btn ghost" data-retry>${esc(t("btn.retry"))}</button></div>`;
        $("[data-retry]", this.el).onclick = () => this.retry && this.retry();
        return;
      }
      if (this.state !== "ready") { this.el.innerHTML = ""; return; }
      if (!this.photos.length) {
        this.el.innerHTML = `<div class="state-box"><div class="empty-planet" aria-hidden="true"></div><p>${esc(t("results.empty"))}</p></div>`;
        return;
      }

      const p = this.page, n = this.pages;
      this.el.innerHTML = `
        <div class="results-bar">
          <div>
            <h3>${esc(this.title || t("results.title"))}</h3>
            <span class="muted">${esc(t("results.count", { n: I18N.formatNumber(this.photos.length) }))}</span>
          </div>
          <div class="enhance-control">
            <label class="switch">
              <input type="checkbox" data-enhance ${this.enhanceOn ? "checked" : ""}>
              <span class="switch-track"><span class="switch-thumb"></span></span>
              <span class="switch-label">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z"/></svg>
                ${esc(t("enhance.toggle"))}
              </span>
            </label>
            <span class="muted small enhance-status" data-status>${esc(t("enhance.hint"))}</span>
          </div>
        </div>
        <div class="grid">
          ${this.pagePhotos.map((ph, i) => this.cardHtml(ph, i)).join("")}
        </div>
        ${n > 1 ? `<div class="pager">
          <button class="btn ghost" data-page="-1" ${p === 0 ? "disabled" : ""}>← ${esc(t("pager.prev"))}</button>
          <span class="muted">${esc(t("pager.page", { p: p + 1, n }))}</span>
          <button class="btn ghost" data-page="1" ${p >= n - 1 ? "disabled" : ""}>${esc(t("pager.next"))} →</button>
        </div>` : ""}`;

      $("[data-enhance]", this.el).onchange = (e) => this.toggleEnhance(e.target.checked);
      $$("[data-page]", this.el).forEach((b) => b.onclick = () => {
        this.page = Math.min(n - 1, Math.max(0, this.page + Number(b.dataset.page)));
        this.render();
        this.el.scrollIntoView({ behavior: "smooth", block: "start" });
      });
      $$(".card", this.el).forEach((c) => c.onclick = () =>
        Lightbox.open(this, this.page * PAGE_SIZE + Number(c.dataset.idx)));
      $$(".card img", this.el).forEach((img) => img.onerror = () => img.closest(".card").classList.add("broken"));
      if (this.enhanceOn) this.enhancePage();
    }

    cardHtml(ph, i) {
      const enh = this.enhanceOn && Enhance.get(ph.img_src);
      const src = enh ? enh.url : ph.img_src;
      return `<button class="card ${enh ? "enhanced" : ""}" data-idx="${i}" data-src="${esc(ph.img_src)}" style="--i:${i}">
        <img src="${esc(src)}" alt="${esc(`${ph.rover} ${ph.camera} sol ${ph.sol}`)}" loading="lazy" referrerpolicy="no-referrer">
        <span class="card-badge ai-badge">✦ ${esc(t("enhance.badge"))}</span>
        <span class="card-spinner" aria-hidden="true"></span>
        <span class="card-info">
          <strong>${esc(ph.camera)}</strong>
          <span>${esc(t("latest.sentOn", { sol: ph.sol, date: I18N.formatDate(ph.earth_date) }))}</span>
        </span>
      </button>`;
    }

    toggleEnhance(on) {
      this.enhanceOn = on;
      if (on) this.enhancePage();
      else {
        $$(".card", this.el).forEach((c) => {
          c.classList.remove("enhanced", "working");
          $("img", c).src = c.dataset.src;
        });
        this.status(t("enhance.hint"));
      }
    }

    status(msg) { const s = $("[data-status]", this.el); if (s) s.textContent = msg; }

    enhancePage() {
      const cards = $$(".card", this.el);
      const total = cards.length;
      let done = 0, failed = 0;
      const pageAtStart = this.page;
      const update = () => {
        if (!this.enhanceOn || this.page !== pageAtStart) return;
        this.status(done + failed < total
          ? t("enhance.progress", { done, total })
          : t("enhance.done", { n: done }) + (failed ? ` · ${t("enhance.failed")}: ${failed}` : ""));
      };
      update();
      cards.forEach((card) => {
        const src = card.dataset.src;
        if (!Enhance.get(src)) card.classList.add("working");
        Enhance.request(src).then((r) => {
          done++;
          if (this.enhanceOn && card.isConnected) {
            $("img", card).src = r.url;
            card.classList.add("enhanced");
          }
        }).catch(() => { failed++; card.classList.add("enhance-failed"); })
          .finally(() => { card.classList.remove("working"); update(); });
      });
    }
  }

  // ======================================================================
  // Lightbox with before/after comparison
  // ======================================================================
  const Lightbox = {
    gallery: null, idx: 0,
    el: $("#lightbox"),

    open(gallery, idx) {
      this.gallery = gallery; this.idx = idx;
      this.el.hidden = false;
      document.body.classList.add("no-scroll");
      this.render();
      $(".lightbox-close", this.el).focus();
    },
    close() {
      this.el.hidden = true;
      document.body.classList.remove("no-scroll");
    },
    step(d) {
      const n = this.gallery.photos.length;
      this.idx = (this.idx + d + n) % n;
      this.render();
    },
    get photo() { return this.gallery.photos[this.idx]; },

    render() {
      const ph = this.photo;
      const enh = Enhance.get(ph.img_src);
      const stage = $("#lb-stage");
      if (enh) {
        stage.innerHTML = `
          <div class="compare" style="--pos:50%">
            <img class="compare-before" src="${esc(ph.img_src)}" alt="" referrerpolicy="no-referrer">
            <img class="compare-after" src="${esc(enh.url)}" alt="${esc(t("compare.after"))}">
            <span class="compare-tag left">${esc(t("compare.before"))}</span>
            <span class="compare-tag right">✦ ${esc(t("compare.after"))}</span>
            <div class="compare-handle" aria-hidden="true"><span></span></div>
            <input type="range" min="0" max="100" value="50" class="compare-range" aria-label="${esc(t("compare.hint"))}">
          </div>
          <p class="muted small center">${esc(t("compare.hint"))}</p>`;
        const cmp = $(".compare", stage);
        $(".compare-range", stage).oninput = (e) => cmp.style.setProperty("--pos", e.target.value + "%");
      } else {
        stage.innerHTML = `<img class="lb-img" src="${esc(ph.img_src)}" alt="" referrerpolicy="no-referrer">`;
      }

      const rows = [
        ["meta.rover", ph.rover],
        ["meta.camera", `${ph.camera_full_name || ""} (${ph.camera})`],
        ["meta.sol", I18N.formatNumber(ph.sol)],
        ["meta.date", I18N.formatDate(ph.earth_date)],
        ["meta.id", ph.id],
      ];
      if (enh && enh.size) rows.push(["meta.resolution", `${enh.originalSize} → ${enh.size}`]);
      $("#lb-meta").innerHTML = rows.map(([k, v]) => `<dt>${esc(t(k))}</dt><dd>${esc(v)}</dd>`).join("");

      const btn = $("#lb-enhance");
      btn.disabled = !!enh;
      btn.classList.toggle("done", !!enh);
      $("span", btn).textContent = enh ? `✓ ${t("enhance.badge")}` : t("enhance.single");
      const dl = $("#lb-download");
      dl.href = enh ? enh.url : ph.img_src;
      dl.download = `${ph.rover}_${ph.camera}_sol${ph.sol}_${ph.id}${enh ? "_ai" : ""}.jpg`;
      $("#lb-original").href = ph.img_src;
      $("#lb-model").textContent = enh ? `${t("meta.model")}: ${enh.model}` : t("enhance.hint");
      $("#lb-prev").hidden = $("#lb-next").hidden = this.gallery.photos.length < 2;
    },

    async enhance() {
      const ph = this.photo;
      const btn = $("#lb-enhance");
      btn.disabled = true;
      btn.classList.add("working");
      $("span", btn).textContent = t("enhance.working");
      try {
        await Enhance.request(ph.img_src);
        if (this.photo === ph) this.render();
        // reflect in the grid if gallery is in enhance mode
        const card = $$(".card", this.gallery.el).find((c) => c.dataset.src === ph.img_src);
        if (card && this.gallery.enhanceOn) { $("img", card).src = Enhance.get(ph.img_src).url; card.classList.add("enhanced"); }
      } catch (e) {
        toast(`${t("enhance.failed")}: ${e.message}`);
        if (this.photo === ph) this.render();
      } finally {
        btn.classList.remove("working");
      }
    },
  };

  $$("[data-close]", Lightbox.el).forEach((b) => b.onclick = () => Lightbox.close());
  $("#lb-prev").onclick = () => Lightbox.step(-1);
  $("#lb-next").onclick = () => Lightbox.step(1);
  $("#lb-enhance").onclick = () => Lightbox.enhance();
  document.addEventListener("keydown", (e) => {
    if (Lightbox.el.hidden) return;
    if (e.key === "Escape") Lightbox.close();
    if (e.key === "ArrowLeft") Lightbox.step(-1);
    if (e.key === "ArrowRight") Lightbox.step(1);
  });

  // ======================================================================
  // Explore tab: rover -> camera -> date
  // ======================================================================
  const explore = {
    rovers: [], manifests: {}, rover: null, camera: null, dates: [], dateSet: new Set(),
    gallery: new Gallery($("#explore-results")),
  };

  const ROVER_ART = {
    perseverance: "linear-gradient(135deg,#c2410c 0%,#7c2d12 60%,#1c0f0a 100%)",
    curiosity: "linear-gradient(135deg,#b45309 0%,#78350f 60%,#1c120a 100%)",
  };

  function setStep(id, state) { $(`#step-${id}`).dataset.state = state; }

  function renderRovers() {
    $("#rover-grid").innerHTML = explore.rovers.map((r) => {
      const m = explore.manifests[r.key];
      const stat = (label, val) => `<div class="stat"><span>${esc(t(label))}</span><strong>${esc(val)}</strong></div>`;
      return `<button class="rover-card ${explore.rover === r.key ? "selected" : ""}" data-rover="${r.key}" style="--art:${ROVER_ART[r.key]}">
        <div class="rover-art" aria-hidden="true">${roverSvg()}</div>
        <div class="rover-body">
          <h3>${esc(t("rover." + r.key))}</h3>
          <p>${esc(t(`rover.${r.key}.desc`))}</p>
          <div class="stats">
            ${stat("stat.landed", m ? I18N.formatDate(m.landing_date) : "…")}
            ${stat("stat.maxSol", m ? I18N.formatNumber(m.max_sol) : "…")}
            ${stat("stat.photos", m ? I18N.formatNumber(m.total_photos) : "…")}
          </div>
        </div>
      </button>`;
    }).join("");
    $$(".rover-card").forEach((c) => c.onclick = () => selectRover(c.dataset.rover));
  }

  function roverSvg() {
    return `<svg viewBox="0 0 120 70" class="rover-svg">
      <rect x="22" y="26" width="62" height="16" rx="3"/>
      <rect x="70" y="8" width="4" height="20"/><rect x="62" y="2" width="20" height="9" rx="2"/>
      <circle cx="78" cy="6.5" r="2.2" class="lens"/>
      <path d="M30 42 L22 54 M54 42 L54 54 M78 42 L88 54" class="leg"/>
      <circle cx="22" cy="58" r="7"/><circle cx="54" cy="58" r="7"/><circle cx="88" cy="58" r="7"/>
      <path d="M84 30 L100 22 L106 30" class="leg"/>
      <rect x="28" y="20" width="22" height="6" rx="1.5" class="panel"/>
    </svg>`;
  }

  function renderCameras() {
    if (!explore.rover) return;
    const r = explore.rovers.find((x) => x.key === explore.rover);
    const days = (explore.manifests[r.key] || {}).camera_days || {};
    $("#camera-grid").innerHTML = r.cameras.map((c) => {
      const d = days[c.abbr];
      return `<button class="camera-card type-${c.type} ${explore.camera === c.abbr ? "selected" : ""} ${d === 0 || (explore.manifests[r.key] && !d) ? "empty" : ""}" data-camera="${c.abbr}">
        <div class="camera-top">
          <span class="camera-abbr">${esc(c.abbr)}</span>
          <span class="tone ${c.color ? "color" : "gray"}" title="${esc(t(c.color ? "cam.color" : "cam.gray"))}"></span>
        </div>
        <p>${esc(t("cam." + c.abbr))}</p>
        <div class="camera-tags">
          <span class="tag">${esc(t("camtype." + c.type))}</span>
          <span class="tag subtle">${esc(t(c.color ? "cam.color" : "cam.gray"))}</span>
          ${d ? `<span class="tag subtle">${esc(I18N.formatNumber(d))} ${esc(t("meta.sol"))}</span>` : ""}
        </div>
      </button>`;
    }).join("");
    $$(".camera-card").forEach((c) => c.onclick = () => selectCamera(c.dataset.camera));
  }

  async function loadManifest(rover) {
    if (explore.manifests[rover]) return explore.manifests[rover];
    const m = await api(`/api/rovers/${rover}/manifest`);
    explore.manifests[rover] = m;
    return m;
  }

  function selectRover(key) {
    if (explore.rover !== key) { explore.camera = null; explore.gallery.el.hidden = true; }
    explore.rover = key;
    $("#rover-choice").textContent = t("rover." + key);
    setStep("rover", "done");
    setStep("camera", "active");
    setStep("date", "locked");
    $("#camera-choice").textContent = "";
    renderRovers();
    renderCameras();
    loadManifest(key).then(renderCameras).catch(() => {});
    $("#step-camera").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function selectCamera(abbr) {
    explore.camera = abbr;
    $("#camera-choice").textContent = abbr;
    setStep("camera", "done");
    setStep("date", "active");
    renderCameras();
    $("#step-date").scrollIntoView({ behavior: "smooth", block: "start" });

    const info = $("#date-info");
    info.textContent = t("date.loading");
    $("#date-chips").innerHTML = "";
    $("#date-warning").hidden = true;
    const rover = explore.rover;
    try {
      const m = await api(`/api/rovers/${rover}/manifest?camera=${abbr}`);
      if (explore.rover !== rover || explore.camera !== abbr) return; // user moved on
      explore.dates = m.available_dates;
      explore.dateSet = new Set(m.available_dates);
      renderDateInfo();
      const input = $("#date-input");
      input.min = m.available_dates.at(-1) || m.landing_date || "";
      input.max = m.available_dates[0] || m.max_date || "";
      if (!input.value || !explore.dateSet.has(input.value)) input.value = m.available_dates[0] || "";
    } catch (e) {
      info.textContent = t("error.generic", { msg: e.message });
    }
  }

  function renderDateInfo() {
    const d = explore.dates;
    $("#date-info").textContent = d.length
      ? t("date.range", { n: I18N.formatNumber(d.length), from: I18N.formatDate(d.at(-1)), to: I18N.formatDate(d[0]) })
      : t("date.none");
    renderChips($("#date-chips"), d.slice(0, 14));
    checkDate();
  }

  function renderChips(container, dates) {
    container.innerHTML = dates.map((d) =>
      `<button type="button" class="chip ${$("#date-input").value === d ? "active" : ""}" data-date="${d}">${esc(I18N.formatDate(d))}</button>`).join("");
    $$(".chip", container).forEach((c) => c.onclick = () => {
      $("#date-input").value = c.dataset.date;
      checkDate();
      fetchExplorePhotos();
    });
  }

  function nearestDates(iso, k = 4) {
    const target = Date.parse(iso);
    return [...explore.dates].sort((a, b) => Math.abs(Date.parse(a) - target) - Math.abs(Date.parse(b) - target))
      .slice(0, k).sort().reverse();
  }

  function checkDate() {
    const v = $("#date-input").value;
    const warn = $("#date-warning");
    $$("#date-chips .chip").forEach((c) => c.classList.toggle("active", c.dataset.date === v));
    if (!v || !explore.dates.length || explore.dateSet.has(v)) { warn.hidden = true; return; }
    warn.hidden = false;
    warn.innerHTML = `<span>${esc(t("date.noPhotosOn", { date: I18N.formatDate(v) }))}</span><span class="chips inline"></span>`;
    renderChips($(".chips", warn), nearestDates(v));
  }

  $("#date-input").addEventListener("change", checkDate);
  $("#date-form").addEventListener("submit", (e) => { e.preventDefault(); fetchExplorePhotos(); });

  async function fetchExplorePhotos() {
    const date = $("#date-input").value;
    if (!explore.rover || !explore.camera || !date) return;
    const g = explore.gallery;
    const { rover, camera } = explore;
    g.setLoading();
    g.el.scrollIntoView({ behavior: "smooth", block: "start" });
    try {
      const data = await api(`/api/rovers/${rover}/photos?earth_date=${date}&camera=${camera}`);
      g.setPhotos(data.photos, `${t("rover." + rover)} · ${camera} · ${I18N.formatDate(date)}`);
      g.titleArgs = { rover, camera, date };
    } catch (e) {
      g.setError(e.message, fetchExplorePhotos);
    }
  }

  $$(".step-change").forEach((b) => b.onclick = (e) => {
    e.stopPropagation();
    if (b.dataset.step === "rover") {
      setStep("rover", "active");
      setStep("camera", explore.camera ? "done" : "locked");
    } else {
      setStep("camera", "active");
    }
  });

  // ======================================================================
  // Latest tab
  // ======================================================================
  const latest = { rover: "perseverance", data: {}, camera: null, gallery: new Gallery($("#latest-results")) };

  async function loadLatest() {
    const rover = latest.rover;
    const g = latest.gallery;
    if (!latest.data[rover]) {
      g.setLoading();
      $("#latest-cameras").innerHTML = "";
      try {
        latest.data[rover] = (await api(`/api/rovers/${rover}/latest`)).photos;
      } catch (e) {
        if (latest.rover === rover) g.setError(e.message, loadLatest);
        return;
      }
      if (latest.rover !== rover) return;
    }
    renderLatest();
  }

  function renderLatest() {
    const all = latest.data[latest.rover] || [];
    const counts = {};
    all.forEach((p) => { counts[p.camera] = (counts[p.camera] || 0) + 1; });
    if (latest.camera && !counts[latest.camera]) latest.camera = null;
    const chip = (cam, label, n) =>
      `<button class="chip ${latest.camera === cam ? "active" : ""}" data-cam="${cam || ""}">${esc(label)} <span class="count">${n}</span></button>`;
    $("#latest-cameras").innerHTML = chip(null, t("latest.allCameras"), all.length) +
      Object.entries(counts).sort((a, b) => b[1] - a[1]).map(([c, n]) => chip(c, c, n)).join("");
    $$("#latest-cameras .chip").forEach((c) => c.onclick = () => {
      latest.camera = c.dataset.cam || null;
      renderLatest();
    });
    const photos = latest.camera ? all.filter((p) => p.camera === latest.camera) : all;
    const first = all[0];
    const title = first ? `${t("rover." + latest.rover)} · ${t("latest.sentOn", { sol: first.sol, date: I18N.formatDate(first.earth_date) })}` : "";
    latest.gallery.setPhotos(photos, title);
  }

  $$("#latest-rover button").forEach((b) => b.onclick = () => {
    $$("#latest-rover button").forEach((x) => x.classList.toggle("active", x === b));
    latest.rover = b.dataset.rover;
    latest.camera = null;
    loadLatest();
  });

  // ======================================================================
  // Tabs, language, boot
  // ======================================================================
  let latestLoaded = false;
  function showTab(name) {
    $$(".tab").forEach((tb) => {
      const on = tb.dataset.tab === name;
      tb.classList.toggle("active", on);
      tb.setAttribute("aria-selected", on);
    });
    $("#panel-explore").hidden = name !== "explore";
    $("#panel-latest").hidden = name !== "latest";
    if (name === "latest" && !latestLoaded) { latestLoaded = true; loadLatest(); }
    history.replaceState(null, "", name === "latest" ? "#latest" : "#explore");
  }
  $$(".tab").forEach((tb) => tb.onclick = () => showTab(tb.dataset.tab));

  $$("[data-lang]").forEach((b) => b.addEventListener("click", () => I18N.setLang(b.dataset.lang)));

  document.addEventListener("langchange", () => {
    // Re-render everything that contains translated or locale-formatted text.
    renderRovers();
    renderCameras();
    if (explore.rover) $("#rover-choice").textContent = t("rover." + explore.rover);
    if (explore.dates.length) renderDateInfo();
    const g = explore.gallery;
    if (g.titleArgs) g.title = `${t("rover." + g.titleArgs.rover)} · ${g.titleArgs.camera} · ${I18N.formatDate(g.titleArgs.date)}`;
    if (g.state !== "idle") g.render();
    if (latest.data[latest.rover]) {
      const page = latest.gallery.page;
      renderLatest();
      latest.gallery.page = Math.min(page, latest.gallery.pages - 1);
      latest.gallery.render();
    }
    if (!Lightbox.el.hidden) Lightbox.render();
  });

  async function boot() {
    const saved = I18N.stored();
    await I18N.setLang(saved || "en", !!saved);
    if (!I18N.stored()) document.documentElement.classList.remove("lang-chosen"); // show splash
    try {
      explore.rovers = await api("/api/rovers");
      renderRovers();
      explore.rovers.forEach((r) => loadManifest(r.key).then(() => { renderRovers(); renderCameras(); }).catch(() => {}));
    } catch (e) {
      $("#rover-grid").innerHTML = `<div class="state-box error"><p>${esc(t("error.generic", { msg: e.message }))}</p></div>`;
    }
    if (location.hash === "#latest") showTab("latest");
  }
  boot();
})();
