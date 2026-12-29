/** Light or dark colours. A classic script in the head, so the page never appears in the wrong ones first. */
(() => {
  const system = window.matchMedia("(prefers-color-scheme: dark)");
  let choice = "";
  try {
    choice = localStorage.getItem("panelcraft_theme") || "";
  } catch {
    // Without storage the system decides.
  }
  const apply = () => {
    document.documentElement.dataset.theme = choice || (system.matches ? "dark" : "light");
  };
  system.addEventListener("change", apply);
  window.addEventListener("theme-chosen", (evt) => {
    choice = evt.detail;
    apply();
  });
  apply();
})();
