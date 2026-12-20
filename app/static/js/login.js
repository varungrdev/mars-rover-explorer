/* Login page: language switch and show/hide password. */
(function () {
  const saved = I18N.stored();
  I18N.setLang(saved || "en", !!saved).then(() => { document.title = `${I18N.t("login.submit")} · ${I18N.t("app.title")}`; });
  document.querySelectorAll("[data-lang]").forEach((b) => b.addEventListener("click", () => I18N.setLang(b.dataset.lang)));
  document.addEventListener("langchange", () => { document.title = `${I18N.t("login.submit")} · ${I18N.t("app.title")}`; });

  const pw = document.getElementById("password");
  const toggle = document.getElementById("toggle-pw");
  toggle.addEventListener("click", () => {
    const show = pw.type === "password";
    pw.type = show ? "text" : "password";
    toggle.setAttribute("aria-label", I18N.t(show ? "login.hide" : "login.show"));
    toggle.classList.toggle("active", show);
    pw.focus();
  });
})();
