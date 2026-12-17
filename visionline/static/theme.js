"use strict";

(function initVisionLineThemeAndHealth() {
  const STORAGE_KEY = "visionline.theme";
  const VALID = new Set(["system", "light", "dark"]);
  const root = document.documentElement;
  const media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function readSaved() {
    try {
      const value = localStorage.getItem(STORAGE_KEY);
      return VALID.has(value) ? value : "system";
    } catch {
      return "system";
    }
  }

  function effectiveMode(choice) {
    if (choice === "light" || choice === "dark") return choice;
    return media && media.matches ? "dark" : "light";
  }

  function applyTheme(choice) {
    const normalized = VALID.has(choice) ? choice : "system";
    if (normalized === "system") {
      root.removeAttribute("data-theme");
    } else {
      root.dataset.theme = normalized;
    }
    const resolved = effectiveMode(normalized);
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) {
      meta.setAttribute("content", resolved === "dark" ? "#0d1519" : "#f3f6f7");
    }
    const select = document.getElementById("theme-select");
    if (select && select.value !== normalized) {
      select.value = normalized;
    }
    document.querySelectorAll("button[data-theme-option]").forEach((btn) => {
      const active = btn.dataset.themeOption === normalized;
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  function setTheme(choice) {
    const normalized = VALID.has(choice) ? choice : "system";
    try {
      localStorage.setItem(STORAGE_KEY, normalized);
    } catch {
      // Ignore storage restrictions.
    }
    applyTheme(normalized);
  }

  applyTheme(readSaved());

  if (media && media.addEventListener) {
    media.addEventListener("change", () => {
      if (readSaved() === "system") applyTheme("system");
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    applyTheme(readSaved());
    const select = document.getElementById("theme-select");
    if (select) {
      select.value = readSaved();
      select.addEventListener("change", () => setTheme(select.value));
    }
    document.querySelectorAll("button[data-theme-option]").forEach((btn) => {
      btn.addEventListener("click", () => setTheme(btn.dataset.themeOption));
    });

    const pill = document.getElementById("cluster-health-pill");
    const label = document.getElementById("cluster-health-label");
    if (!pill || !label) return;

    async function checkHealth() {
      try {
        const res = await fetch("/healthz/", { cache: "no-store" });
        const data = await res.json();
        if (res.ok && data.ok) {
          pill.dataset.health = "operational";
          label.textContent = "Cluster ready";
        } else if (data.layers && data.layers.database_reachable) {
          pill.dataset.health = "degraded";
          label.textContent = "Cluster degraded";
        } else {
          pill.dataset.health = "unavailable";
          label.textContent = "Cluster offline";
        }
      } catch {
        pill.dataset.health = "unavailable";
        label.textContent = "Cluster offline";
      }
    }

    checkHealth();
    window.setInterval(checkHealth, 15000);
  });
})();
