"use strict";

(function initVisionLineThemeAndHealth() {
  const STORAGE_KEY = "visionline.theme";
  const VALID = new Set(["system", "light", "dark"]);
  const INDEX_MAP = { system: 0, light: 1, dark: 2 };
  const root = document.documentElement;
  const media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  const reducedMotion = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
  let currentTheme = "system";

  function getCsrfToken() {
    const meta = document.querySelector && document.querySelector('meta[name="csrf-token"]');
    if (meta && meta.getAttribute("content") && meta.getAttribute("content") !== "NOTPROVIDED") {
      return meta.getAttribute("content");
    }
    const m = (document.cookie || "").match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }

  function syncThemeToServer(theme) {
    if (typeof window.fetch !== "function") return;
    const token = getCsrfToken();
    if (!token) return;
    try {
      window.fetch("/api/v1/ui-preferences/", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": token,
        },
        body: JSON.stringify({ theme }),
      }).catch(() => {});
    } catch { /* ignore */ }
  }

  function readSaved() {
    const ds = root ? root.dataset || {} : {};
    if (ds.prefsPersisted === "1" && VALID.has(ds.defaultTheme)) {
      return ds.defaultTheme;
    }
    try {
      const value = localStorage.getItem(STORAGE_KEY);
      if (VALID.has(value)) return value;
    } catch { /* ignore */ }
    return VALID.has(ds.defaultTheme) ? ds.defaultTheme : "system";
  }

  function effectiveMode(choice) {
    if (choice === "light" || choice === "dark") return choice;
    return media && media.matches ? "dark" : "light";
  }

  function applyTheme(choice) {
    const normalized = VALID.has(choice) ? choice : "system";
    currentTheme = normalized;
    if (normalized === "system") {
      root.removeAttribute("data-theme");
    } else {
      root.dataset.theme = normalized;
    }
    const resolved = effectiveMode(normalized);
    const metaTheme = document.querySelector('meta[name="theme-color"]');
    if (metaTheme) {
      metaTheme.setAttribute("content", resolved === "dark" ? "#0d1519" : "#f3f6f7");
    }
    const metaScheme = document.querySelector('meta[name="color-scheme"]');
    if (metaScheme) {
      metaScheme.setAttribute("content", normalized === "system" ? "light dark" : normalized);
    }
    const select = document.getElementById("theme-select");
    if (select && select.value !== normalized) {
      select.value = normalized;
    }
    document.querySelectorAll(".theme-segmented").forEach((group) => {
      group.dataset.activeIndex = String(INDEX_MAP[normalized] ?? 0);
    });
    document.querySelectorAll("button[data-theme-option]").forEach((btn) => {
      const active = btn.dataset.themeOption === normalized;
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  function getOriginCoords(originEvent, originEl) {
    if (originEvent && typeof originEvent.clientX === "number" && originEvent.detail > 0) {
      return { x: originEvent.clientX, y: originEvent.clientY };
    }
    const target = originEl || (originEvent && originEvent.currentTarget) || document.querySelector(".theme-segmented");
    if (target && typeof target.getBoundingClientRect === "function") {
      const rect = target.getBoundingClientRect();
      return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
    }
    return { x: window.innerWidth / 2, y: 36 };
  }

  function runCircularReveal(applyFn, originEvent, originEl) {
    const canTransition =
      typeof document.startViewTransition === "function" &&
      !(reducedMotion && reducedMotion.matches);
    if (!canTransition) {
      applyFn();
      return;
    }
    const { x, y } = getOriginCoords(originEvent, originEl);
    const endRadius = Math.hypot(
      Math.max(x, window.innerWidth - x),
      Math.max(y, window.innerHeight - y)
    );
    root.classList.add("theme-transitioning");
    let transition;
    try {
      transition = document.startViewTransition(() => {
        applyFn();
      });
    } catch {
      root.classList.remove("theme-transitioning");
      applyFn();
      return;
    }
    transition.ready
      .then(() => {
        document.documentElement.animate(
          {
            clipPath: [
              `circle(0px at ${x}px ${y}px)`,
              `circle(${endRadius}px at ${x}px ${y}px)`,
            ],
          },
          {
            duration: 420,
            easing: "cubic-bezier(0.22, 1, 0.36, 1)",
            pseudoElement: "::view-transition-new(root)",
          }
        );
      })
      .catch(() => {});
    transition.finished
      .finally(() => {
        root.classList.remove("theme-transitioning");
      });
  }

  function setTheme(choice, syncServer = true, originEvent = null, originEl = null) {
    const normalized = VALID.has(choice) ? choice : "system";
    const prevResolved = effectiveMode(currentTheme);
    const nextResolved = effectiveMode(normalized);
    try {
      localStorage.setItem(STORAGE_KEY, normalized);
    } catch { /* ignore */ }
    if (prevResolved !== nextResolved && (originEvent || originEl)) {
      runCircularReveal(() => applyTheme(normalized), originEvent, originEl);
    } else {
      applyTheme(normalized);
    }
    if (syncServer) {
      syncThemeToServer(normalized);
    }
  }

  applyTheme(readSaved());

  window.VisionLineTheme = {
    getTheme: () => currentTheme,
    setTheme: (choice, syncServer) => setTheme(choice, syncServer !== false),
  };

  if (media && media.addEventListener) {
    media.addEventListener("change", () => {
      if (currentTheme === "system") applyTheme("system");
    });
  }

  window.addEventListener("storage", (event) => {
    if (event.key === STORAGE_KEY && VALID.has(event.newValue)) {
      applyTheme(event.newValue);
    }
  });

  document.addEventListener("DOMContentLoaded", () => {
    applyTheme(currentTheme);
    const select = document.getElementById("theme-select");
    if (select) {
      select.value = currentTheme;
      select.addEventListener("change", () => setTheme(select.value, true, null, select));
    }
    document.querySelectorAll("button[data-theme-option]").forEach((btn) => {
      btn.addEventListener("click", (event) => setTheme(btn.dataset.themeOption, true, event, btn));
    });

    const pill = document.getElementById("cluster-health-pill");
    const label = document.getElementById("cluster-health-label");
    if (!pill || !label) return;

    let lastHealthKey = "cluster.checking";

    function renderHealthLabel() {
      const i18n = window.VisionLineI18n;
      const fallbacks = {
        "cluster.checking": "Local cluster",
        "cluster.ready": "Cluster ready",
        "cluster.degraded": "Cluster degraded",
        "cluster.offline": "Cluster offline",
      };
      label.textContent = i18n ? i18n.t(lastHealthKey, fallbacks[lastHealthKey]) : fallbacks[lastHealthKey];
    }

    async function checkHealth() {
      try {
        const res = await fetch("/healthz/", { cache: "no-store" });
        const data = await res.json();
        if (res.ok && data.ok) {
          pill.dataset.health = "operational";
          lastHealthKey = "cluster.ready";
        } else if (data.layers && data.layers.database_reachable) {
          pill.dataset.health = "degraded";
          lastHealthKey = "cluster.degraded";
        } else {
          pill.dataset.health = "unavailable";
          lastHealthKey = "cluster.offline";
        }
      } catch {
        pill.dataset.health = "unavailable";
        lastHealthKey = "cluster.offline";
      }
      renderHealthLabel();
    }

    document.addEventListener("visionline:langchange", renderHealthLabel);
    checkHealth();
    window.setInterval(checkHealth, 15000);
  });
})();
