"use strict";

(function initVisionLineI18n() {
  const STORAGE_KEY = "visionline.lang";
  const VALID_LANGS = new Set(["en", "es"]);

  const DICT = {
    en: {
      "selector.language": "Language",
      "selector.language.aria": "Interface language",
      "selector.theme": "Theme",
      "selector.theme.aria": "Color theme",
      "theme.system": "System",
      "theme.light": "Light",
      "theme.dark": "Dark",
      "nav.station": "Station",
      "nav.plant": "Plant & recipes",
      "nav.replays": "Replay history",
      "nav.review": "Exception review",
      "cluster.checking": "Local cluster",
      "cluster.ready": "Cluster ready",
      "cluster.degraded": "Cluster degraded",
      "cluster.offline": "Cluster offline",
    },
    es: {
      "selector.language": "Idioma",
      "selector.language.aria": "Idioma de la interfaz",
      "selector.theme": "Tema",
      "selector.theme.aria": "Tema de color",
      "theme.system": "Sistema",
      "theme.light": "Claro",
      "theme.dark": "Oscuro",
      "nav.station": "Estación",
      "nav.plant": "Planta y recetas",
      "nav.replays": "Historial de reproducciones",
      "nav.review": "Revisión de excepciones",
      "cluster.checking": "Clúster local",
      "cluster.ready": "Clúster listo",
      "cluster.degraded": "Clúster degradado",
      "cluster.offline": "Clúster sin conexión",
    },
  };

  // English -> Spanish phrase map for full UI localization.
  const PHRASE_MAP = {
    "Skip to main content": "Saltar al contenido principal",
    "Primary navigation": "Navegación principal",
    "Station": "Estación",
    "Plant & recipes": "Planta y recetas",
    "Replay history": "Historial de reproducciones",
    "Exception review": "Revisión de excepciones",
    "Industrial engineering console": "Consola de ingeniería industrial",
    "Active recipe": "Receta activa",
    "Plant hierarchy & capture source": "Jerarquía de planta y fuente de captura",
    "Inspection recipes": "Recetas de inspección",
    "Inspection ROI & exclusion masks": "ROI de inspección y máscaras de exclusión",
    "Train, validate, deploy & rollback": "Entrenar, validar, desplegar y revertir",
    "Model drift & borderline review": "Deriva del modelo y revisión limítrofe",
    "Save plant profile": "Guardar perfil de planta",
    "New plant profile": "Nuevo perfil de planta",
    "Create recipe": "Crear receta",
    "Save zones": "Guardar zonas",
    "Clear zones": "Limpiar zonas",
    "Train & validate model": "Entrenar y validar modelo",
    "Rollback to previous": "Revertir a versión anterior",
    "Configure plant": "Configurar planta",
    "Local cluster": "Clúster local",
    "Cluster ready": "Clúster listo",
    "Cluster degraded": "Clúster degradado",
    "Cluster offline": "Clúster sin conexión",
    "Local workstation": "Estación local",
    "Controller outputs remain simulated": "Las salidas del controlador permanecen simuladas",
    "Language": "Idioma",
    "Theme": "Tema",
    "System": "Sistema",
    "Light": "Claro",
    "Dark": "Oscuro",

    // Station & controls
    "Start replay": "Iniciar reproducción",
    "Stop replay": "Detener reproducción",
    "Submit single image": "Enviar imagen individual",
    "Inspect": "Inspeccionar",
    "Reset": "Restablecer",
    "Refresh": "Actualizar",
    "Status": "Estado",
    "Running": "En ejecución",
    "Idle": "En reposo",
    "Stopped": "Detenido",
    "Completed": "Completado",
    "Connected": "Conectado",
    "Disconnected": "Desconectado",
    "Pending": "Pendiente",
    "Acknowledged": "Confirmado",
    "Failed": "Fallido",
    "Timeout": "Tiempo agotado",
    "Pass": "Conforme",
    "Reject": "Rechazo",
    "Error": "Error",
    "Confidence": "Confianza",
    "Latency": "Latencia",
    "Decision": "Decisión",
    "Recent inspections": "Inspecciones recientes",
    "No inspections yet.": "Todavía no hay inspecciones.",
    "Replay runs": "Ejecuciones de reproducción",
    "No replay runs recorded yet.": "Todavía no hay ejecuciones registradas.",
    "Exception queue": "Bandeja de excepciones",
    "No exceptions pending review.": "No hay excepciones pendientes de revisión.",
    "Review decision": "Decisión de revisión",
    "Confirm reject": "Confirmar rechazo",
    "False reject": "Falso rechazo",
    "Save review": "Guardar revisión",
    "Back to queue": "Volver a la bandeja",
    "Back to station": "Volver a la estación",
    "Back to history": "Volver al historial",
    "Details": "Detalles",
    "Notes": "Notas",
    "Reviewer": "Revisor",
    "Filter": "Filtrar",
    "All": "Todos",

    // Remote auth & DB unavailable pages
    "Remote Access Verification": "Verificación de acceso remoto",
    "Remote access verification": "Verificación de acceso remoto",
    "Enter Access Key": "Introduce la clave de acceso",
    "Access key": "Clave de acceso",
    "Sign in": "Iniciar sesión",
    "Continue": "Continuar",
    "PostgreSQL cluster unavailable": "Clúster PostgreSQL no disponible",
    "Retry connection": "Reintentar conexión",
    "Invalid access key.": "Clave de acceso no válida.",
    "Too many attempts. Please try again later.": "Demasiados intentos. Inténtalo más tarde.",
  };

  const originalText = new WeakMap();
  const originalAttrs = new WeakMap();
  const ATTRS = ["title", "aria-label", "placeholder"];
  let currentLang = "en";
  let applying = false;
  let observer = null;

  function loadLang() {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (VALID_LANGS.has(saved)) return saved;
    } catch { /* ignore */ }
    return "en";
  }

  function saveLang(lang) {
    try {
      localStorage.setItem(STORAGE_KEY, lang);
    } catch { /* ignore */ }
    try {
      document.cookie = "visionline_lang=" + encodeURIComponent(lang) + "; Path=/; Max-Age=31536000; SameSite=Lax";
    } catch { /* ignore */ }
  }

  function t(key, fallback) {
    const table = DICT[currentLang] || DICT.en;
    if (Object.prototype.hasOwnProperty.call(table, key)) return table[key];
    if (Object.prototype.hasOwnProperty.call(DICT.en, key)) return DICT.en[key];
    return fallback !== undefined ? fallback : key;
  }

  function translateText(raw, lang) {
    if (lang !== "es" || !raw) return raw;
    const trimmed = raw.trim();
    if (!trimmed) return raw;
    const out = PHRASE_MAP[trimmed];
    if (!out) return raw;
    const lead = raw.match(/^\s*/)[0];
    const trail = raw.match(/\s*$/)[0];
    return lead + out + trail;
  }

  function translateAttrs(el, lang) {
    if (!(el instanceof Element)) return;
    let saved = originalAttrs.get(el);
    if (!saved) {
      saved = {};
      originalAttrs.set(el, saved);
    }
    for (const attr of ATTRS) {
      if (!el.hasAttribute(attr)) continue;
      if (saved[attr] === undefined) saved[attr] = el.getAttribute(attr);
      const next = lang === "en" ? saved[attr] : translateText(saved[attr], lang);
      if (el.getAttribute(attr) !== next) el.setAttribute(attr, next);
    }
  }

  function applyExplicit(root) {
    if (!root || !root.querySelectorAll) return;
    for (const node of root.querySelectorAll("[data-i18n]")) {
      const val = t(node.getAttribute("data-i18n"));
      if (val && node.textContent !== val) node.textContent = val;
    }
    for (const node of root.querySelectorAll("[data-i18n-aria-label]")) {
      const val = t(node.getAttribute("data-i18n-aria-label"));
      if (val && node.getAttribute("aria-label") !== val) node.setAttribute("aria-label", val);
    }
  }

  function walk(root, lang) {
    if (!root) return;
    const skip = new Set(["SCRIPT", "STYLE", "CODE", "PRE"]);
    if (root instanceof Element && skip.has(root.tagName)) return;
    if (root instanceof Element) translateAttrs(root, lang);
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    let node = walker.nextNode();
    while (node) {
      if (node.nodeType === Node.ELEMENT_NODE) {
        if (!skip.has(node.tagName)) translateAttrs(node, lang);
      } else if (node.nodeType === Node.TEXT_NODE) {
        const p = node.parentElement;
        if (p && !skip.has(p.tagName) && !p.hasAttribute("data-i18n") && !p.hasAttribute("data-i18n-ignore")) {
          if (!originalText.has(node)) originalText.set(node, node.nodeValue);
          const base = originalText.get(node);
          const next = lang === "en" ? base : translateText(base, lang);
          if (node.nodeValue !== next) node.nodeValue = next;
        }
      }
      node = walker.nextNode();
    }
  }

  function applyLanguage(lang, persist) {
    const normalized = VALID_LANGS.has(lang) ? lang : "en";
    currentLang = normalized;
    document.documentElement.lang = normalized;
    document.documentElement.dataset.lang = normalized;
    if (persist) saveLang(normalized);
    const select = document.getElementById("lang-select");
    if (select && select.value !== normalized) select.value = normalized;
    if (document.body) {
      applying = true;
      try {
        applyExplicit(document);
        walk(document.body, normalized);
      } finally {
        applying = false;
      }
    }
    document.dispatchEvent(new CustomEvent("visionline:langchange", { detail: { lang: normalized } }));
  }

  function startObserver() {
    if (observer || !document.body || typeof MutationObserver !== "function") return;
    observer = new MutationObserver((mutations) => {
      if (applying) return;
      applying = true;
      try {
        for (const m of mutations) {
          if (m.type === "characterData") {
            const p = m.target.parentElement;
            if (p && !["SCRIPT", "STYLE", "CODE", "PRE"].includes(p.tagName) && !p.hasAttribute("data-i18n")) {
              originalText.set(m.target, m.target.nodeValue);
              if (currentLang === "es") {
                const next = translateText(m.target.nodeValue, "es");
                if (m.target.nodeValue !== next) m.target.nodeValue = next;
              }
            }
          } else if (m.type === "childList") {
            for (const added of m.addedNodes) {
              if (added.nodeType === Node.TEXT_NODE) {
                const p = added.parentElement;
                if (p && !["SCRIPT", "STYLE", "CODE", "PRE"].includes(p.tagName) && !p.hasAttribute("data-i18n")) {
                  originalText.set(added, added.nodeValue);
                  if (currentLang === "es") {
                    const next = translateText(added.nodeValue, "es");
                    if (added.nodeValue !== next) added.nodeValue = next;
                  }
                }
              } else if (added.nodeType === Node.ELEMENT_NODE) {
                applyExplicit(added);
                if (currentLang === "es") walk(added, "es");
              }
            }
          }
        }
      } finally {
        applying = false;
      }
    });
    observer.observe(document.body, { childList: true, characterData: true, subtree: true });
  }

  currentLang = loadLang();
  document.documentElement.lang = currentLang;
  document.documentElement.dataset.lang = currentLang;

  window.VisionLineI18n = {
    DICT,
    PHRASE_MAP,
    getLanguage: () => currentLang,
    setLanguage: (lang) => applyLanguage(lang, true),
    t,
  };

  document.addEventListener("DOMContentLoaded", () => {
    const select = document.getElementById("lang-select");
    if (select) {
      select.value = currentLang;
      select.addEventListener("change", () => {
        if (!VALID_LANGS.has(select.value)) {
          select.value = currentLang;
          return;
        }
        applyLanguage(select.value, true);
      });
    }
    applyLanguage(currentLang, false);
    startObserver();
  });
})();
