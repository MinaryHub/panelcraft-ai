/* Applies the saved colour theme before first paint (no flash). Kept as a tiny classic
   script so it runs synchronously in <head> and works under a strict CSP (script-src 'self'). */
(function () {
  try {
    var t = localStorage.getItem("panelcraft_theme");
    if (t === "light" || t === "dark") document.documentElement.setAttribute("data-theme", t);
  } catch (e) {
    /* storage unavailable: follow the OS setting */
  }
})();
