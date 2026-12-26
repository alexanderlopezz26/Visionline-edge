"use strict";

const node = (id) => document.getElementById(id);
const api = "/api/v1/";
const csrf = document.cookie.split("; ").find((item) => item.startsWith("csrftoken="))?.split("=")[1];
let station;
let pending = Promise.resolve();
let pollTimer = null;
let lastHistorySignature = "";
let lastLatestId = "";
let lastLatestHeatmap = null;
let heatmapEnabled = true;
let heatmapOpacity = 0.55;

const number = (value, digits = 3) => value == null ? "—" : value.toFixed(digits);

async function request(path, payload, extraHeaders = {}) {
  const headers = {...extraHeaders};
  if (payload) {
    headers["Content-Type"] = "application/json";
    headers["X-CSRFToken"] = csrf;
  }
  const options = payload ? {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  } : (Object.keys(headers).length ? {headers} : {});
  const response = await fetch(api + path, options);
  let result;
  try {
    result = await response.json();
  } catch {
    throw new Error(`Station returned an unreadable response (HTTP ${response.status}). Retry or check the local server.`);
  }
  if (!response.ok) throw new Error(result.error || `Station request failed (HTTP ${response.status}).`);
  return result;
}

function heatColor(v) {
  if (v < 0.32) return [0, 0, 0, 0];
  const t = Math.min(1, (v - 0.32) / 0.68);
  const r = Math.round(255 * Math.min(1, t * 1.45));
  const g = Math.round(255 * (t < 0.55 ? 0.72 + t * 0.4 : Math.max(0, 1.3 - t * 1.35)));
  const b = Math.round(45 * (1 - t));
  const a = Math.round(255 * Math.min(0.95, 0.22 + t * 0.78));
  return [r, g, b, a];
}

function drawHeatmap(canvas, img, grid, opacity, visible) {
  if (!canvas || !img) return;
  if (!visible || !Array.isArray(grid) || !grid.length || img.hidden) {
    canvas.hidden = true;
    return;
  }
  const rows = grid.length;
  const cols = Array.isArray(grid[0]) ? grid[0].length : 0;
  if (!cols) {
    canvas.hidden = true;
    return;
  }
  const off = document.createElement("canvas");
  off.width = cols;
  off.height = rows;
  const offCtx = off.getContext("2d");
  const imgData = offCtx.createImageData(cols, rows);
  let ptr = 0;
  for (let y = 0; y < rows; y++) {
    const row = grid[y];
    for (let x = 0; x < cols; x++) {
      const [r, g, b, a] = heatColor(Number(row[x]) || 0);
      imgData.data[ptr++] = r;
      imgData.data[ptr++] = g;
      imgData.data[ptr++] = b;
      imgData.data[ptr++] = a;
    }
  }
  offCtx.putImageData(imgData, 0, 0);

  const w = img.clientWidth || img.naturalWidth || 320;
  const h = img.clientHeight || img.naturalHeight || 320;
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, w, h);
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  ctx.globalAlpha = opacity;
  ctx.drawImage(off, 0, 0, w, h);
  canvas.hidden = false;
}

function renderHistory(items) {
  const signature = items
    .map((item) => `${item.id}:${item.decision}:${item.delivery.status}:${item.delivery.attempts}`)
    .join("|");
  if (signature === lastHistorySignature) return;
  const prevIds = new Set(lastHistorySignature ? lastHistorySignature.split("|").map((s) => s.split(":")[0]) : []);
  lastHistorySignature = signature;

  if (!items.length) {
    node("history").innerHTML = '<tr><td colspan="5" class="empty-cell">No inspections yet</td></tr>';
    return;
  }

  const fragment = document.createDocumentFragment();
  for (const item of items) {
    const row = document.createElement("tr");
    row.className = "history-row";
    if (prevIds.size && !prevIds.has(String(item.id))) row.classList.add("is-new");
    row.tabIndex = 0;
    row.dataset.inspectionId = item.id;
    row.setAttribute("aria-label", `Inspect ${item.part_id} (${item.decision})`);
    for (const value of [
      item.part_id,
      item.decision,
      number(item.score),
      number(item.latency_ms, 1) + " ms",
      item.delivery.status,
    ]) {
      row.insertCell().textContent = value;
    }
    row.cells[1].dataset.result = item.decision;
    fragment.appendChild(row);
  }
  node("history").replaceChildren(fragment);
}

function render(state, items) {
  station = state;
  node("state").textContent = state.state;
  node("state").closest(".station-state").dataset.state = state.state;
  node("start").disabled = state.state === "running";
  node("stop").disabled = state.state !== "running";
  node("scenario").value = state.mode;
  node("progress").textContent = state.position + " / " + state.total;
  const progressMeter = node("progress-meter");
  progressMeter.max = Math.max(state.total, 1);
  progressMeter.value = Math.min(state.position, progressMeter.max);
  progressMeter.setAttribute("aria-valuetext", state.position + " of " + state.total + " images processed");
  node("clock").textContent = state.clock === "worker" ? "Process clock" : "Browser clock";
  for (const [key, value] of Object.entries(state.counts)) {
    node("count-" + key.toLowerCase()).textContent = String(value);
  }
  const apBar = node("active-profile-bar");
  if (apBar && state.active_profile) {
    apBar.hidden = false;
    node("ap-plant").textContent = `${state.active_profile.plant} / ${state.active_profile.station}`;
    node("ap-recipe").textContent = `${state.active_profile.recipe_name} (${state.active_profile.product_code})`;
    node("ap-model").textContent = state.active_profile.model_tag;
    node("ap-drift").textContent = state.active_profile.drift_status;
  }

  renderHistory(items);

  const latest = items[0];
  if (!latest) return;
  const isNewLatest = String(latest.id) !== lastLatestId;
  lastLatestId = String(latest.id);

  const decisionEl = node("decision");
  decisionEl.textContent = latest.decision;
  decisionEl.dataset.result = latest.decision;
  if (isNewLatest) {
    decisionEl.classList.remove("is-updated");
    void decisionEl.offsetWidth;
    decisionEl.classList.add("is-updated");
  }
  node("part").textContent = latest.part_id;
  node("record-id").textContent = latest.id;
  node("score").textContent = number(latest.score) + " / " + number(latest.threshold);
  node("latency").textContent = number(latest.latency_ms, 1) + " ms";
  node("delivery-status").textContent = latest.delivery.status;
  node("delivery-attempts").textContent = "Attempts: " + latest.delivery.attempts;
  node("error").textContent = latest.error || "—";

  const preview = node("preview");
  const heatmapCanvas = node("heatmap-overlay");
  lastLatestHeatmap = latest.telemetry?.heatmap || null;

  preview.hidden = !latest.image_url;
  node("preview-empty").hidden = !preview.hidden;
  if (latest.image_url) {
    if (preview.getAttribute("src") !== latest.image_url) {
      preview.onload = () => drawHeatmap(heatmapCanvas, preview, lastLatestHeatmap, heatmapOpacity, heatmapEnabled);
      preview.src = latest.image_url;
    } else if (preview.complete) {
      drawHeatmap(heatmapCanvas, preview, lastLatestHeatmap, heatmapOpacity, heatmapEnabled);
    }
  } else {
    preview.removeAttribute("src");
    if (heatmapCanvas) heatmapCanvas.hidden = true;
  }
}

async function refresh(action, mode) {
  try {
    const includeHeader = {"X-VisionLine-Include": "inspections"};
    const payload = action
      ? await request("station/commands/", {action, mode}, includeHeader)
      : await request("station/status/", null, includeHeader);
    const items = Array.isArray(payload.items) ? payload.items : (await request("inspections/")).items;
    render(payload, items);
    node("notice").hidden = true;
  } catch (error) {
    node("notice").textContent = error.message;
    node("notice").hidden = false;
    node("state").textContent = "Unavailable";
    node("state").closest(".station-state").dataset.state = "unavailable";
  }
}

function enqueue(action, mode) {
  pending = pending.then(() => refresh(action, mode));
  return pending;
}

function nextPollDelay() {
  if (document.hidden) return 0;
  if (!station || station.state === "running" || station.pending) return 500;
  return 2500;
}

function schedulePoll() {
  if (pollTimer) clearTimeout(pollTimer);
  const delay = nextPollDelay();
  if (!delay) return;
  pollTimer = setTimeout(poll, delay);
}

async function poll() {
  pollTimer = null;
  if (document.hidden) return;
  const needsTick = station?.clock === "browser" && (station.state === "running" || station.pending);
  await enqueue(needsTick ? "tick" : undefined);
  schedulePoll();
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    if (pollTimer) clearTimeout(pollTimer);
    poll();
  }
});

node("start").addEventListener("click", () => enqueue("start").then(schedulePoll));
node("stop").addEventListener("click", () => enqueue("stop").then(schedulePoll));
node("scenario").addEventListener("change", (event) => enqueue("mode", event.target.value));

const heatmapToggle = node("heatmap-toggle");
const heatmapSlider = node("heatmap-opacity");
if (heatmapToggle) {
  heatmapToggle.addEventListener("click", () => {
    heatmapEnabled = !heatmapEnabled;
    heatmapToggle.setAttribute("aria-pressed", String(heatmapEnabled));
    drawHeatmap(node("heatmap-overlay"), node("preview"), lastLatestHeatmap, heatmapOpacity, heatmapEnabled);
  });
}
if (heatmapSlider) {
  heatmapSlider.addEventListener("input", (event) => {
    heatmapOpacity = Number(event.target.value) / 100;
    drawHeatmap(node("heatmap-overlay"), node("preview"), lastLatestHeatmap, heatmapOpacity, heatmapEnabled);
  });
}

/* Native <dialog> inspection detail drawer with progressive light-dismiss fallback */
const drawer = node("inspection-drawer");
const drawerClose = node("drawer-close");

if (drawer) {
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    const isOutside = (event) => {
      const rect = drawer.getBoundingClientRect();
      return event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom;
    };
    let pressedOutside = false;
    drawer.addEventListener("pointerdown", (event) => { pressedOutside = isOutside(event); });
    drawer.addEventListener("pointerup", (event) => { if (pressedOutside && isOutside(event)) drawer.close(); });
  }
  drawerClose?.addEventListener("click", () => drawer.close());
}

async function openInspectionDrawer(inspectionId) {
  if (!drawer || !inspectionId) return;
  try {
    const rec = await request(`inspections/${inspectionId}/`);
    node("drawer-title").textContent = rec.part_id || "Inspection";
    node("drawer-id").textContent = rec.id;
    const dec = node("drawer-decision");
    dec.textContent = rec.decision;
    dec.dataset.result = rec.decision;
    node("drawer-score").textContent = `${number(rec.score)} / ${number(rec.threshold)}`;
    node("drawer-latency").textContent = `${number(rec.inference_ms, 1)} ms / ${number(rec.latency_ms, 1)} ms`;
    const tel = rec.telemetry || {};
    node("drawer-luma").textContent = tel.mean_luma != null
      ? `${number(tel.mean_luma, 3)} / ${number(tel.std_luma, 3)}`
      : "—";
    node("drawer-delivery").textContent = `${rec.delivery.status} (${rec.delivery.attempts} attempts)`;
    node("drawer-model").textContent = `${rec.model_version || "—"} (${rec.protocol || "—"})`;
    node("drawer-json-link").href = `${api}inspections/${rec.id}/`;
    const reviewLink = node("drawer-review-link");
    if (rec.decision === "FAIL" || rec.decision === "ERROR") {
      reviewLink.href = `/review/${rec.id}/`;
      reviewLink.hidden = false;
    } else {
      reviewLink.hidden = true;
    }

    const dImg = node("drawer-preview");
    const dCanvas = node("drawer-heatmap");
    const dEmpty = node("drawer-preview-empty");
    dImg.hidden = !rec.image_url;
    dEmpty.hidden = !dImg.hidden;
    if (rec.image_url) {
      dImg.onload = () => drawHeatmap(dCanvas, dImg, tel.heatmap || null, heatmapOpacity, heatmapEnabled);
      dImg.src = rec.image_url;
    } else {
      dImg.removeAttribute("src");
      dCanvas.hidden = true;
    }

    if (!drawer.open) drawer.showModal();
  } catch (error) {
    node("notice").textContent = error.message;
    node("notice").hidden = false;
  }
}

node("history").addEventListener("click", (event) => {
  const row = event.target.closest("tr[data-inspection-id]");
  if (row) openInspectionDrawer(row.dataset.inspectionId);
});
node("history").addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === " ") {
    const row = event.target.closest("tr[data-inspection-id]");
    if (row) {
      event.preventDefault();
      openInspectionDrawer(row.dataset.inspectionId);
    }
  }
});

/* Operator keyboard shortcuts */
document.addEventListener("keydown", (event) => {
  if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
  if (drawer?.open) return;
  const tag = event.target?.tagName;
  if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA" || event.target?.isContentEditable) return;
  if (event.code === "Space" && station) {
    event.preventDefault();
    enqueue(station.state === "running" ? "stop" : "start").then(schedulePoll);
  } else if (event.key === "h" || event.key === "H") {
    heatmapToggle?.click();
  } else if (event.key >= "1" && event.key <= "4") {
    const links = document.querySelectorAll(".primary-nav .nav-link");
    const target = links[Number(event.key) - 1];
    if (target) target.click();
  }
});

const imageSelect = node("single-image");
const singleStatus = node("single-status");
let submission;
let sending = false;
let catalogVersion = 0;

node("single-panel").addEventListener("toggle", async () => {
  const version = ++catalogVersion;
  if (!node("single-panel").open || sending) return;
  const previous = imageSelect.value;
  imageSelect.disabled = node("single-submit").disabled = true;
  try {
    const {items} = await request("station/inputs/");
    if (version !== catalogVersion) return;
    imageSelect.replaceChildren(...items.map((name) => new Option(name, name)));
    if (items.includes(previous)) imageSelect.value = previous;
    imageSelect.disabled = node("single-submit").disabled = !items.length;
    node("catalog-status").textContent = items.length ? "" : "No source images available.";
  } catch (error) {
    if (version === catalogVersion) {
      node("catalog-status").textContent = error.message + ". Reopen this panel to try again.";
    }
  }
});

node("single-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (sending || imageSelect.disabled) return;
  const part_id = node("single-part").value.trim();
  const image = imageSelect.value;
  if (!submission || submission.part_id !== part_id || submission.image !== image) {
    submission = {id: crypto.randomUUID(), part_id, image};
  }
  sending = true;
  node("single-submit").disabled = imageSelect.disabled = node("single-part").disabled = true;
  node("single-record").hidden = true;
  singleStatus.textContent = "Inspecting…";
  try {
    const record = await request("inspections/", submission);
    singleStatus.textContent = "Inspection " + record.part_id + " was recorded as " + record.decision
      + " using source image " + record.image_reference + "."
      + (record.error ? " Processing error: " + record.error + "." : "");
    node("single-record").href = api + "inspections/" + record.id + "/";
    node("single-record").hidden = false;
    submission = undefined;
    enqueue();
  } catch (error) {
    singleStatus.textContent = error.message + ". Check the inputs and retry.";
  } finally {
    sending = false;
    node("single-submit").disabled = imageSelect.disabled = node("single-part").disabled = false;
  }
});

poll();

// Direct PNG/JPEG upload inspection via POST /api/v1/inspections/upload/.
(() => {
  const uploadForm = node("upload-form");
  const uploadInput = node("upload-image");
  const uploadPart = node("upload-part");
  const uploadBtn = node("upload-submit");
  const uploadStatus = node("upload-status");
  if (!uploadForm || !uploadInput || !uploadBtn) return;

  uploadForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const file = uploadInput.files?.[0];
    if (!file) return;
    uploadBtn.disabled = true;
    if (uploadStatus) uploadStatus.textContent = "Inspecting uploaded image…";
    try {
      const fd = new FormData();
      fd.append("image", file);
      if (uploadPart?.value.trim()) fd.append("part_id", uploadPart.value.trim());
      const resp = await fetch(api + "inspections/upload/", {
        method: "POST",
        headers: csrf ? {"X-CSRFToken": csrf} : {},
        body: fd,
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.error || `Upload failed (HTTP ${resp.status}).`);
      if (uploadStatus) {
        uploadStatus.textContent = `${data.part_id}: ${data.decision} (score ${number(data.score)} / ${number(data.threshold)}, ${number(data.inference_ms, 1)} ms)`;
      }
      uploadInput.value = "";
      if (typeof refresh === "function") refresh();
    } catch (err) {
      if (uploadStatus) uploadStatus.textContent = err?.message || "Upload inspection failed.";
    } finally {
      uploadBtn.disabled = false;
    }
  });
})();
