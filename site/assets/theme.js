"use strict";
(() => {
  const key = "emsa-theme";
  const system = window.matchMedia("(prefers-color-scheme: dark)");
  let preference = null;
  try {preference = localStorage.getItem(key);} catch (error) { /* Storage can be unavailable in private/offline browsing. */ }
  if (!["light", "dark"].includes(preference)) preference = null;

  function apply() {
    const theme = preference || (system.matches ? "dark" : "light");
    document.documentElement.dataset.theme = theme;
    document.querySelectorAll(".theme-toggle").forEach(button => {
      button.hidden = false;
      button.setAttribute("aria-checked", String(theme === "dark"));
      button.title = theme === "dark" ? "Zapnout světlý režim" : "Zapnout tmavý režim";
    });
  }
  // This small script runs before the stylesheet, avoiding a light flash on
  // navigation when a reader has already selected the dark theme.
  apply();
  document.addEventListener("DOMContentLoaded", () => {
    apply();
    document.querySelectorAll(".theme-toggle").forEach(button => {
      button.addEventListener("click", () => {
        preference = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
        try {localStorage.setItem(key, preference);} catch (error) { /* The switch still works without storage. */ }
        apply();
      });
    });
  });
  system.addEventListener("change", () => {if (!preference) apply();});
  window.addEventListener("storage", event => {
    if (event.key !== key && event.key !== null) return;
    preference = ["light", "dark"].includes(event.newValue) ? event.newValue : null;
    apply();
  });
})();
