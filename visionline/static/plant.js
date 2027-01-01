"use strict";

const byId = (id) => document.getElementById(id);
const csrfToken = document.cookie.split("; ").find((c) => c.startsWith("csrftoken="))?.split("=")[1] || "";

let overviewState = null;
let selectedPlantId = null;
let currentZones = [];
let refImage = null;
let dragStart = null;
let dragCurrent = null;

function setBusy(btn, busy) {
  if (!btn) return;
  btn.disabled = busy;
  btn.setAttribute("aria-busy", String(busy));
}

async function apiCall(url, payload) {
  const opts = payload !== undefined ? {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
    body: JSON.stringify(payload),
  } : {};
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (HTTP ${res.status})`);
  return data;
}

function showNotice(msg, isError = false) {
  const el = byId("plant-notice");
  el.textContent = msg;
  el.dataset.tone = isError ? "error" : "ok";
  el.hidden = !msg;
}

function activeRecipe() {
  if (!overviewState) return null;
  return overviewState.recipes.find((r) => r.id === overviewState.active_recipe_id) || overviewState.recipes[0] || null;
}

function activePlant() {
  if (!overviewState) return null;
  if (selectedPlantId) {
    const match = overviewState.plants.find((p) => p.id === selectedPlantId);
    if (match) return match;
  }
  return overviewState.plants.find((p) => p.id === overviewState.active_plant_id) || overviewState.plants[0] || null;
}

function renderPlantSelector(plants, current) {
  const sel = byId("plant-select");
  if (!sel) return;
  sel.replaceChildren(...(plants || []).map((p) => new Option(
    `${p.plant_name} / ${p.line_name} / ${p.station_name} (${p.camera_name})`,
    p.id
  )));
  if (current) sel.value = current.id;
}

async function loadModelComparison() {
  const tbody = byId("compare-models-tbody");
  if (!tbody) return;
  const sku = (byId("compare-sku-filter")?.value || "").trim();
  const qs = sku ? `?sku=${encodeURIComponent(sku)}` : "";
  try {
    const data = await apiCall(`/api/v1/plant/models/compare/${qs}`);
    const rows = data.models || [];
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="7" class="empty-cell">No trained models available for comparison</td></tr>';
      return;
    }
    const fmt = (v) => (v == null ? "—" : Number(v).toFixed(3));
    tbody.replaceChildren(...rows.map((m) => {
      const tr = document.createElement("tr");
      tr.insertCell().textContent = `${m.version_tag} (${m.status})`;
      tr.insertCell().textContent = `${m.product_code} / ${m.recipe_name}`;
      tr.insertCell().textContent = m.station_name;
      tr.insertCell().textContent = `${fmt(m.metrics?.auroc)} / ${fmt(m.metrics?.f1)}`;
      tr.insertCell().textContent = `${fmt(m.metrics?.fpr)} / ${fmt(m.metrics?.fnr)}`;
      tr.insertCell().textContent = m.approved_by || "Pending";
      const lp = m.live_production || {};
      tr.insertCell().textContent = lp.inspections ? `${(lp.fail_rate * 100).toFixed(1)}% (${lp.inspections})` : "No runs";
      return tr;
    }));
  } catch (err) {
    showNotice(err.message, true);
  }
}

function renderPlantForm(plant) {
  if (!plant) return;
  byId("plant-id").value = plant.id;
  byId("plant-name").value = plant.plant_name;
  byId("area-name").value = plant.area_name || "";
  byId("line-name").value = plant.line_name;
  byId("station-name").value = plant.station_name;
  byId("equipment-name").value = plant.equipment_name || "";
  byId("camera-name").value = plant.camera_name || "";
  byId("source-type").value = plant.source_type;
  byId("source-uri").value = plant.source_uri || "";

  const cp = plant.camera_params || {};
  if (byId("cam-resolution")) byId("cam-resolution").value = cp.resolution || "1280x960";
  if (byId("cam-exposure")) byId("cam-exposure").value = cp.exposure_us ?? 4000;
  if (byId("cam-gain")) byId("cam-gain").value = cp.gain_db ?? 0;
  if (byId("cam-focus")) byId("cam-focus").value = cp.focus_mode || "manual";
  if (byId("cam-lighting")) byId("cam-lighting").value = cp.lighting_mode || cp.lighting || "Controlled LED ring";
  if (byId("cam-lighting-pct")) byId("cam-lighting-pct").value = cp.lighting_intensity_pct ?? 75;

  const ver = byId("source-verification");
  ver.textContent = plant.verification?.message || "Source not verified";
  ver.dataset.verified = plant.verification?.verified ? "true" : "false";
}

function renderCommissioning(commissioning) {
  if (!commissioning) return;
  const prog = byId("commissioning-progress");
  const meter = byId("commissioning-meter");
  const list = byId("commissioning-steps");
  const qual = byId("quality-check-summary");
  if (prog) prog.textContent = `${commissioning.completed_steps} / ${commissioning.total_steps}`;
  if (meter) {
    meter.max = commissioning.total_steps || 6;
    meter.value = commissioning.completed_steps || 0;
  }
  if (list) {
    list.replaceChildren(...(commissioning.steps || []).map((step) => {
      const li = document.createElement("li");
      li.className = "commissioning-step";
      li.dataset.done = step.completed ? "true" : "false";
      const badge = document.createElement("span");
      badge.className = "step-badge";
      badge.textContent = step.completed ? "OK" : "TODO";
      const text = document.createElement("span");
      text.textContent = `${step.title}: ${step.detail}`;
      li.append(badge, text);
      return li;
    }));
  }
  if (qual) {
    const q = commissioning.last_quality;
    qual.textContent = q
      ? `Last quality check: ${String(q.status).toUpperCase()} (resolution ${q.resolution?.[0]}x${q.resolution?.[1]}, sharpness ${q.sharpness_score}, luma ${q.mean_luma}, contrast ${q.std_luma}). ${(q.issues || []).join(" ")}`
      : "No test capture executed yet.";
  }
}

function renderDeploymentHistory(history) {
  const tbody = byId("deploy-history-tbody");
  if (!tbody) return;
  if (!history || !history.length) {
    tbody.innerHTML = '<tr><td colspan="4" class="empty-cell">No deployment events recorded yet</td></tr>';
    return;
  }
  tbody.replaceChildren(...history.map((ev) => {
    const tr = document.createElement("tr");
    tr.insertCell().textContent = ev.action;
    tr.insertCell().textContent = ev.version_tag;
    tr.insertCell().textContent = ev.actor;
    tr.insertCell().textContent = ev.reason || "—";
    return tr;
  }));
}

function renderRetrainAdvisory(advisory) {
  const el = byId("retrain-advisory");
  if (!el || !advisory) return;
  const evText = (advisory.evidence || []).join(" ");
  el.textContent = `${advisory.summary}${evText ? " " + evText : ""}`;
  el.dataset.verified = advisory.recommended ? "false" : "true";
}

function renderRecipes(recipes) {
  const tbody = byId("recipes-tbody");
  if (!recipes.length) {
    tbody.innerHTML = '<tr><td colspan="5" class="empty-cell">No recipes configured</td></tr>';
    return;
  }
  tbody.replaceChildren(...recipes.map((r) => {
    const tr = document.createElement("tr");
    const nameCell = tr.insertCell();
    nameCell.textContent = r.is_active ? `${r.name} (Active)` : r.name;
    tr.insertCell().textContent = r.product_code;
    tr.insertCell().textContent = r.risk_profile;
    tr.insertCell().textContent = String((r.zones || []).length);

    const actionsCell = tr.insertCell();
    actionsCell.className = "table-actions";
    if (!r.is_active) {
      const actBtn = document.createElement("button");
      actBtn.type = "button";
      actBtn.className = "button button-small button-primary";
      actBtn.textContent = "Activate";
      actBtn.addEventListener("click", () => handleActivateRecipe(r.id));
      actionsCell.appendChild(actBtn);
    }
    const dupBtn = document.createElement("button");
    dupBtn.type = "button";
    dupBtn.className = "button button-small button-secondary";
    dupBtn.textContent = "Duplicate";
    dupBtn.addEventListener("click", () => handleDuplicateRecipe(r.id));
    actionsCell.appendChild(dupBtn);
    return tr;
  }));
}

function renderModels(models) {
  const tbody = byId("models-tbody");
  if (!models.length) {
    tbody.innerHTML = '<tr><td colspan="5" class="empty-cell">No trained versions yet</td></tr>';
    return;
  }
  tbody.replaceChildren(...models.map((m) => {
    const tr = document.createElement("tr");
    tr.insertCell().textContent = m.version_tag;
    const gateCell = tr.insertCell();
    gateCell.textContent = m.validation_passed ? "PASSED" : "REJECTED";
    gateCell.dataset.result = m.validation_passed ? "PASS" : "FAIL";
    const met = m.metrics || {};
    const fmt = (v) => (v == null ? "—" : Number(v).toFixed(2));
    tr.insertCell().textContent = `${fmt(met.f1)} / ${fmt(met.recall)} / ${fmt(met.fpr)}`;
    tr.insertCell().textContent = m.status;
    const actCell = tr.insertCell();
    actCell.className = "table-actions";
    if (m.status === "deployed") {
      actCell.textContent = "Active";
    } else {
      if (m.validation_passed && m.status !== "approved") {
        const appBtn = document.createElement("button");
        appBtn.type = "button";
        appBtn.className = "button button-small button-secondary";
        appBtn.textContent = "Approve";
        appBtn.addEventListener("click", () => handleApproveModel(m.id));
        actCell.appendChild(appBtn);
      }
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "button button-small button-primary";
      btn.textContent = "Deploy";
      btn.disabled = !m.validation_passed;
      btn.addEventListener("click", () => handleDeployModel(m.id));
      actCell.appendChild(btn);
    }
    return tr;
  }));
}

function renderDrift(drift) {
  if (!drift) return;
  byId("drift-status").textContent = drift.status;
  byId("drift-status").dataset.result = drift.status === "healthy" ? "PASS" : "FAIL";
  byId("drift-luma").textContent = drift.luma_z == null ? "—" : `${drift.luma_z} σ`;
  byId("drift-contrast").textContent = drift.contrast_z == null ? "—" : `${drift.contrast_z} σ`;
  byId("drift-fail-rate").textContent = `${(Number(drift.fail_rate || 0) * 100).toFixed(1)}%`;
  byId("drift-fpr").textContent = drift.false_reject_rate == null ? "No reviews yet" : `${(drift.false_reject_rate * 100).toFixed(1)}%`;
  byId("drift-reasons").textContent = (drift.reasons || []).join(" ");

  const tbody = byId("borderline-tbody");
  const rows = drift.borderline_samples || [];
  if (!rows.length) {
    tbody.innerHTML = '<tr><td colspan="4" class="empty-cell">No borderline captures in window</td></tr>';
    return;
  }
  tbody.replaceChildren(...rows.map((s) => {
    const tr = document.createElement("tr");
    tr.insertCell().textContent = s.part_id;
    tr.insertCell().textContent = s.decision;
    tr.insertCell().textContent = `${s.margin_pct}%`;
    const linkCell = tr.insertCell();
    if (s.decision === "FAIL" || s.decision === "ERROR") {
      const a = document.createElement("a");
      a.href = `/review/${s.id}/`;
      a.className = "text-link";
      a.textContent = s.reviewed ? "View review" : "Review";
      linkCell.appendChild(a);
    } else {
      linkCell.textContent = "Monitor";
    }
    return tr;
  }));
}

function drawZonesCanvas() {
  const canvas = byId("roi-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);

  if (refImage && refImage.complete && refImage.naturalWidth > 0) {
    ctx.drawImage(refImage, 0, 0, canvas.width, canvas.height);
  } else {
    ctx.fillStyle = "#182026";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "#9aa8b4";
    ctx.font = "14px sans-serif";
    const i18n = window.VisionLineI18n;
    const previewLabel = i18n ? i18n.translateText("Reference capture preview", i18n.getLanguage()) : "Reference capture preview";
    ctx.fillText(previewLabel, 16, 28);
  }

  for (const z of currentZones) {
    const x = z.x * canvas.width;
    const y = z.y * canvas.height;
    const w = z.w * canvas.width;
    const h = z.h * canvas.height;
    const isExclude = z.kind === "exclude";
    ctx.fillStyle = isExclude ? "rgba(217, 56, 41, 0.28)" : "rgba(24, 148, 86, 0.22)";
    ctx.strokeStyle = isExclude ? "#e04836" : "#189456";
    ctx.lineWidth = 2;
    ctx.fillRect(x, y, w, h);
    ctx.strokeRect(x, y, w, h);
    ctx.fillStyle = "#ffffff";
    ctx.font = "12px sans-serif";
    ctx.fillText(`${z.name} (${z.kind})`, x + 4, Math.max(14, y + 14));
  }

  if (dragStart && dragCurrent) {
    const x = Math.min(dragStart.x, dragCurrent.x);
    const y = Math.min(dragStart.y, dragCurrent.y);
    const w = Math.abs(dragCurrent.x - dragStart.x);
    const h = Math.abs(dragCurrent.y - dragStart.y);
    ctx.strokeStyle = "#f59e0b";
    ctx.setLineDash([5, 4]);
    ctx.lineWidth = 2;
    ctx.strokeRect(x, y, w, h);
    ctx.setLineDash([]);
  }
}

function renderZonesList() {
  const list = byId("zones-list");
  if (!currentZones.length) {
    list.innerHTML = '<li class="empty-cell">Full frame active (no custom ROI or exclusion masks)</li>';
    drawZonesCanvas();
    return;
  }
  list.replaceChildren(...currentZones.map((z, idx) => {
    const li = document.createElement("li");
    li.className = "zone-item";
    const info = document.createElement("span");
    info.textContent = `${z.name} [${z.kind}] (${z.x.toFixed(2)}, ${z.y.toFixed(2)}, ${z.w.toFixed(2)}x${z.h.toFixed(2)})`;
    const del = document.createElement("button");
    del.type = "button";
    del.className = "button button-small button-secondary";
    del.textContent = "Remove";
    del.addEventListener("click", () => {
      currentZones.splice(idx, 1);
      renderZonesList();
    });
    li.append(info, del);
    return li;
  }));
  drawZonesCanvas();
}

async function loadOverview() {
  try {
    overviewState = await apiCall("/api/v1/plant/overview/");
    const plant = activePlant();
    const recipe = activeRecipe();
    byId("active-recipe-badge").textContent = recipe ? `${recipe.name} (${recipe.product_code})` : "None";
    renderPlantSelector(overviewState.plants, plant);
    renderPlantForm(plant);
    renderCommissioning(overviewState.commissioning);
    if (plant?.commissioning_state?.last_capture_preview_path) {
      const wrap = byId("test-capture-preview-wrap");
      const img = byId("test-capture-preview");
      if (wrap && img) {
        img.src = `/api/v1/plant/profiles/${plant.id}/test-capture/image/?t=${Date.now()}`;
        wrap.hidden = false;
      }
    }
    renderRecipes(overviewState.recipes);
    renderModels(overviewState.models);
    renderDeploymentHistory(overviewState.deployment_history);
    renderDrift(overviewState.drift);
    renderRetrainAdvisory(overviewState.retraining_recommendation);
    loadModelComparison();
    currentZones = (recipe?.zones || []).map((z) => ({ ...z }));
    renderZonesList();

    if (!refImage) {
      refImage = new Image();
      refImage.onload = drawZonesCanvas;
      refImage.onerror = drawZonesCanvas;
      refImage.src = overviewState.reference_image_url + "?t=" + Date.now();
    }
  } catch (err) {
    showNotice(err.message, true);
  }
}

async function handleActivateRecipe(id) {
  try {
    await apiCall(`/api/v1/plant/recipes/${id}/activate/`, {});
    showNotice("Active recipe switched without restarting the station.");
    await loadOverview();
  } catch (err) {
    showNotice(err.message, true);
  }
}

async function handleDuplicateRecipe(id) {
  try {
    await apiCall(`/api/v1/plant/recipes/${id}/duplicate/`, {});
    showNotice("Recipe duplicated.");
    await loadOverview();
  } catch (err) {
    showNotice(err.message, true);
  }
}

async function handleDeployModel(id) {
  try {
    await apiCall(`/api/v1/plant/models/${id}/deploy/`, {});
    showNotice("Validated model deployed to active recipe.");
    await loadOverview();
  } catch (err) {
    showNotice(err.message, true);
  }
}

async function handleApproveModel(id) {
  try {
    await apiCall(`/api/v1/plant/models/${id}/approve/`, {
      approver: "QA-Engineer",
      note: "Approved in Plant Studio after validation gate inspection.",
    });
    showNotice("Model version approved for deployment.");
    await loadOverview();
  } catch (err) {
    showNotice(err.message, true);
  }
}

function initEvents() {
  byId("new-plant-btn").addEventListener("click", () => {
    byId("plant-id").value = "";
    byId("plant-name").value = "";
    byId("area-name").value = "";
    byId("line-name").value = "";
    byId("station-name").value = "";
    byId("equipment-name").value = "";
    byId("source-uri").value = "";
    byId("plant-name").focus();
  });

  byId("plant-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiCall("/api/v1/plant/profiles/", {
        id: byId("plant-id").value || undefined,
        plant_name: byId("plant-name").value,
        area_name: byId("area-name").value,
        line_name: byId("line-name").value,
        station_name: byId("station-name").value,
        equipment_name: byId("equipment-name").value,
        camera_name: byId("camera-name").value,
        source_type: byId("source-type").value,
        source_uri: byId("source-uri").value,
        camera_params: {
          resolution: byId("cam-resolution")?.value || "1280x960",
          exposure_us: Number(byId("cam-exposure")?.value || 4000),
          gain_db: Number(byId("cam-gain")?.value || 0),
          focus_mode: byId("cam-focus")?.value || "manual",
          lighting_mode: byId("cam-lighting")?.value || "Controlled LED ring",
          lighting_intensity_pct: Number(byId("cam-lighting-pct")?.value || 75),
        },
      });
      showNotice("Plant profile saved.");
      await loadOverview();
    } catch (err) {
      showNotice(err.message, true);
    }
  });

  byId("plant-select")?.addEventListener("change", (e) => {
    selectedPlantId = e.target.value;
    const p = activePlant();
    if (p) renderPlantForm(p);
  });

  byId("discover-devices-btn")?.addEventListener("click", async () => {
    const btn = byId("discover-devices-btn");
    setBusy(btn, true);
    try {
      const data = await apiCall("/api/v1/plant/devices/discover/");
      const box = byId("discovered-devices-box");
      const list = byId("discovered-devices-list");
      const note = byId("discovered-devices-note");
      const items = [
        ...(data.replay_sources || []).map((d) => ({
          badge: d.verified ? "OK" : "EMPTY",
          done: d.verified,
          label: `${d.name} (${d.image_count} images) — ${d.note}`,
          sourceType: d.source_type,
          sourceUri: d.source_uri,
          camName: d.name,
        })),
        ...(data.usb_uvc_devices || []).map((d) => ({
          badge: "UVC",
          done: false,
          label: `${d.name} [${d.device_id}] — ${d.note}`,
          sourceType: d.source_type,
          sourceUri: d.source_uri,
          camName: d.name,
        })),
      ];
      if (!items.length) {
        list.innerHTML = '<li class="empty-cell">No local replay sources or USB cameras detected</li>';
      } else {
        list.replaceChildren(...items.map((item) => {
          const li = document.createElement("li");
          li.className = "commissioning-step";
          li.dataset.done = item.done ? "true" : "false";
          const badge = document.createElement("span");
          badge.className = "step-badge";
          badge.textContent = item.badge;
          const text = document.createElement("span");
          text.textContent = item.label;
          const useBtn = document.createElement("button");
          useBtn.type = "button";
          useBtn.className = "button button-small button-secondary";
          useBtn.textContent = "Use";
          useBtn.addEventListener("click", () => {
            byId("camera-name").value = item.camName;
            byId("source-type").value = item.sourceType;
            byId("source-uri").value = item.sourceUri || "";
            showNotice(`Selected ${item.camName}. Save plant profile to persist.`);
          });
          li.append(badge, text, useBtn);
          return li;
        }));
      }
      if (note) {
        const sdk = data.sdk_readiness || {};
        note.textContent = `${data.honesty_notice} SDK status: OpenCV UVC=${sdk.opencv_uvc_installed ? "installed" : "not installed"}, Harvesters GenICam=${sdk.harvesters_genicam_installed ? "installed" : "not installed"}.`;
      }
      box.hidden = false;
    } catch (err) {
      showNotice(err.message, true);
    } finally {
      setBusy(btn, false);
    }
  });

  byId("close-discover-btn")?.addEventListener("click", () => {
    const box = byId("discovered-devices-box");
    if (box) box.hidden = true;
  });

  byId("compare-refresh-btn")?.addEventListener("click", () => loadModelComparison());

  byId("probe-camera-btn")?.addEventListener("click", async () => {
    const plant = activePlant();
    if (!plant) return;
    const btn = byId("probe-camera-btn");
    setBusy(btn, true);
    try {
      const res = await apiCall(`/api/v1/plant/profiles/${plant.id}/probe/`, {});
      renderCommissioning(res.commissioning);
      showNotice(res.probe?.message || "Connection probe completed.", !res.probe?.verified);
    } catch (err) {
      showNotice(err.message, true);
    } finally {
      setBusy(btn, false);
    }
  });

  byId("test-capture-btn")?.addEventListener("click", async () => {
    const plant = activePlant();
    if (!plant) return;
    const btn = byId("test-capture-btn");
    setBusy(btn, true);
    try {
      const res = await apiCall(`/api/v1/plant/profiles/${plant.id}/test-capture/`, {});
      renderCommissioning(res.commissioning);
      if (res.preview_url) {
        const wrap = byId("test-capture-preview-wrap");
        const img = byId("test-capture-preview");
        if (wrap && img) {
          img.src = `${res.preview_url}?t=${Date.now()}`;
          wrap.hidden = false;
        }
      }
      const q = res.capture?.quality;
      showNotice(
        q
          ? `Test capture verified (${q.status.toUpperCase()}, sharpness ${q.sharpness_score}, luma ${q.mean_luma}).`
          : "Test capture completed."
      );
    } catch (err) {
      showNotice(err.message, true);
    } finally {
      setBusy(btn, false);
    }
  });

  // Pre-fill dataset_dir if navigated from Dataset Studio with ?dataset_dir=...
  const urlParams = new URLSearchParams(window.location.search);
  const prefillDir = urlParams.get("dataset_dir");
  if (prefillDir && byId("train-dataset")) {
    byId("train-dataset").value = prefillDir;
  }

  byId("recipe-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const plant = activePlant();
    try {
      await apiCall("/api/v1/plant/recipes/", {
        plant_id: plant?.id,
        name: byId("recipe-name").value,
        product_code: byId("recipe-sku").value,
        inspection_type: byId("recipe-type").value,
        risk_profile: byId("recipe-risk").value,
        threshold_override: byId("recipe-threshold").value || null,
        plc_dry_run: byId("recipe-dry-run").checked,
      });
      byId("recipe-form").reset();
      byId("recipe-dry-run").checked = true;
      showNotice("Inspection recipe created.");
      await loadOverview();
    } catch (err) {
      showNotice(err.message, true);
    }
  });

  byId("manual-zone-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const x = parseFloat(byId("mz-x").value);
    const y = parseFloat(byId("mz-y").value);
    const w = parseFloat(byId("mz-w").value);
    const h = parseFloat(byId("mz-h").value);
    const kind = byId("mz-kind").value;
    const name = byId("mz-name").value.trim() || `Zone ${currentZones.length + 1}`;
    currentZones.push({ id: `z-${Date.now()}`, name, kind, x, y, w, h, weight: 1.0 });
    byId("mz-name").value = "";
    renderZonesList();
  });

  byId("zone-clear-btn").addEventListener("click", () => {
    currentZones = [];
    renderZonesList();
  });

  byId("zone-save-btn").addEventListener("click", async () => {
    const recipe = activeRecipe();
    if (!recipe) return;
    try {
      await apiCall(`/api/v1/plant/recipes/${recipe.id}/zones/`, { zones: currentZones });
      showNotice("Inspection zones saved to active recipe.");
      await loadOverview();
    } catch (err) {
      showNotice(err.message, true);
    }
  });

  byId("train-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const recipe = activeRecipe();
    if (!recipe) return;
    const btn = byId("train-submit");
    btn.disabled = true;
    try {
      const mv = await apiCall(`/api/v1/plant/recipes/${recipe.id}/train/`, {
        dataset_dir: byId("train-dataset").value,
        protocol: byId("train-protocol").value,
        version_tag: byId("train-tag").value.trim() || undefined,
        min_f1: parseFloat(byId("gate-f1").value),
        min_recall: parseFloat(byId("gate-recall").value),
        max_fpr: parseFloat(byId("gate-fpr").value),
        max_fnr: parseFloat(byId("gate-fnr")?.value ?? "0.50"),
      });
      if (mv.validation_passed) {
        showNotice(`Model ${mv.version_tag} passed validation gate and is ready to deploy.`);
      } else {
        showNotice(`Model ${mv.version_tag} rejected by validation gate: ${(mv.validation_gate?.reasons || []).join("; ")}`, true);
      }
      await loadOverview();
    } catch (err) {
      showNotice(err.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  byId("rollback-btn").addEventListener("click", async () => {
    const recipe = activeRecipe();
    if (!recipe) return;
    try {
      const mv = await apiCall(`/api/v1/plant/recipes/${recipe.id}/rollback/`, {});
      showNotice(`Rolled back active recipe to validated model ${mv.version_tag}.`);
      await loadOverview();
    } catch (err) {
      showNotice(err.message, true);
    }
  });

  const canvas = byId("roi-canvas");
  const relPos = (ev) => {
    const rect = canvas.getBoundingClientRect();
    return {
      x: ((ev.clientX - rect.left) / rect.width) * canvas.width,
      y: ((ev.clientY - rect.top) / rect.height) * canvas.height,
    };
  };
  canvas.addEventListener("pointerdown", (ev) => {
    dragStart = relPos(ev);
    dragCurrent = dragStart;
  });
  canvas.addEventListener("pointermove", (ev) => {
    if (!dragStart) return;
    dragCurrent = relPos(ev);
    drawZonesCanvas();
  });
  canvas.addEventListener("pointerup", () => {
    if (!dragStart || !dragCurrent) return;
    const x = Math.min(dragStart.x, dragCurrent.x) / canvas.width;
    const y = Math.min(dragStart.y, dragCurrent.y) / canvas.height;
    const w = Math.abs(dragCurrent.x - dragStart.x) / canvas.width;
    const h = Math.abs(dragCurrent.y - dragStart.y) / canvas.height;
    dragStart = null;
    dragCurrent = null;
    if (w >= 0.03 && h >= 0.03) {
      const kind = byId("zone-draw-kind").value;
      currentZones.push({
        id: `z-${Date.now()}`,
        name: kind === "exclude" ? `Mask ${currentZones.length + 1}` : `ROI ${currentZones.length + 1}`,
        kind,
        x: Math.max(0, Math.min(0.99, x)),
        y: Math.max(0, Math.min(0.99, y)),
        w: Math.min(1 - x, w),
        h: Math.min(1 - y, h),
        weight: 1.0,
      });
      renderZonesList();
    } else {
      drawZonesCanvas();
    }
  });
}

document.addEventListener("visionline:langchange", () => {
  drawZonesCanvas();
});

initEvents();
loadOverview();
