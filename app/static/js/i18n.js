/* Tiny i18n layer: English / Kannada. */
(function () {
  const STORAGE_KEY = "mre.lang";
  const SUPPORTED = ["en", "kn"];
  const dicts = {};
  let lang = "en";

  async function load(code) {
    if (!dicts[code]) {
      const res = await fetch(`/static/locales/${code}.json`);
      dicts[code] = await res.json();
    }
    return dicts[code];
  }

  function t(key, vars) {
    let s = (dicts[lang] && dicts[lang][key]) ?? (dicts.en && dicts.en[key]) ?? key;
    if (vars) for (const [k, v] of Object.entries(vars)) s = s.split(`{${k}}`).join(v);
    return s;
  }

  function apply(root = document) {
    root.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
    root.querySelectorAll("[data-i18n-aria]").forEach((el) => el.setAttribute("aria-label", t(el.dataset.i18nAria)));
    root.querySelectorAll("[data-i18n-title]").forEach((el) => el.setAttribute("title", t(el.dataset.i18nTitle)));
    document.title = t("app.title");
    document.documentElement.lang = lang;
    document.querySelectorAll(".lang-switch button").forEach((b) =>
      b.classList.toggle("active", b.dataset.lang === lang));
  }

  let seq = 0;
  async function setLang(code, persist = true) {
    if (!SUPPORTED.includes(code)) code = "en";
    const mine = ++seq;
    await Promise.all([load("en"), load(code)]);
    if (mine !== seq) return; // a newer choice (e.g. a quick click during boot) wins
    lang = code;
    if (persist) try { localStorage.setItem(STORAGE_KEY, code); } catch (e) { /* private mode */ }
    document.documentElement.classList.add("lang-chosen");
    apply();
    document.dispatchEvent(new CustomEvent("langchange", { detail: { lang } }));
  }

  function stored() {
    try { return localStorage.getItem(STORAGE_KEY); } catch (e) { return null; }
  }

  const locale = () => (lang === "kn" ? "kn-IN" : "en-GB");

  function formatDate(iso) {
    if (!iso) return "";
    const d = new Date(iso + "T00:00:00Z");
    return new Intl.DateTimeFormat(locale(), { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(d);
  }

  function formatNumber(n) {
    return n == null ? "—" : new Intl.NumberFormat(locale()).format(n);
  }

  window.I18N = { t, apply, setLang, load, stored, formatDate, formatNumber, get lang() { return lang; } };
})();
