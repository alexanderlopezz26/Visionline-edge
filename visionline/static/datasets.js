"use strict";

const dsById = (id) => document.getElementById(id);
const dsCsrf = document.cookie.split("; ").find((c) => c.startsWith("csrftoken="))?.split("=")[1] || "";

let dsState = null;
let selectedSample = null;
let sampleRegions = [];
let sampleImg = null;
let annDragStart = null;
let annDragCurrent = null;

function setDsBusy(btn, busy) {
  if (!btn) return;
  btn.disabled = busy;
  btn.setAttribute("aria-busy", String(busy));
}

async function dsApi(url, payload) {
  const opts = payload !== undefined ? {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRFToken": dsCsrf },
    body: JSON.stringify(payload),
  } : {};
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (HTTP ${res.status})`);
  return data;
}

function showDsNotice(msg, isError = false) {
  const el = dsById("dataset-notice");
  if (!el) return;
  el.textContent = msg;
  el.dataset.tone = isError ? "error" : "ok";
  el.hidden = !msg;
}

function activeCollection() {
  if (!dsState) return null;
  return dsState.collections.find((c) => c.id === dsState.active_collection_id) || dsState.collections[0] || null;
}

function renderCollections() {
  const select = dsById("collection-select");
  const cols = dsState?.collections || [];
  select.replaceChildren(...cols.map((c) => new Option(`${c.name} (${c.product_code} ${c.version_tag})`, c.id)));
  const col = activeCollection();
  if (!col) return;
  select.value = col.id;
  dsById("active-dataset-badge").textContent = `${col.name} (${col.version_tag})`;
  dsById("col-sku").textContent = col.product_code;
  dsById("col-version").textContent = col.version_tag;
  dsById("col-license").textContent = `${col.license_name} (${col.commercial_allowed ? "Commercial OK" : "Non-Commercial"})`;
  const sc = col.split_counts || {};
  dsById("col-splits").textContent = `train ${sc.train || 0} / cal ${sc.calibration || 0} / val ${sc.validation || 0} / test ${sc.test || 0}`;
  dsById("col-dups").textContent = String(col.duplicate_count || 0);
  if (dsById("col-training-dir")) dsById("col-training-dir").textContent = col.training_dir || "—";
  dsById("export-dataset-btn").href = `/api/v1/datasets/${col.id}/export/`;
  const trainLink = dsById("train-with-dataset-link");
  if (trainLink && col.training_dir) {
    trainLink.href = `/plant/?dataset_dir=${encodeURIComponent(col.training_dir)}`;
  }
}

function drawSampleCanvas() {
  const canvas = dsById("sample-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);

  if (sampleImg && sampleImg.complete && sampleImg.naturalWidth > 0) {
    ctx.drawImage(sampleImg, 0, 0, canvas.width, canvas.height);
  } else {
    ctx.fillStyle = "#182026";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
  }

  for (const r of sampleRegions) {
    const x = r.x * canvas.width;
    const y = r.y * canvas.height;
    const w = r.w * canvas.width;
    const h = r.h * canvas.height;
    ctx.fillStyle = "rgba(217, 56, 41, 0.25)";
    ctx.strokeStyle = "#e04836";
    ctx.lineWidth = 2;
    ctx.fillRect(x, y, w, h);
    ctx.strokeRect(x, y, w, h);
    ctx.fillStyle = "#ffffff";
    ctx.font = "12px sans-serif";
    ctx.fillText(r.category || "defect", x + 4, Math.max(14, y + 14));
  }

  if (annDragStart && annDragCurrent) {
    const x = Math.min(annDragStart.x, annDragCurrent.x);
    const y = Math.min(annDragStart.y, annDragCurrent.y);
    const w = Math.abs(annDragCurrent.x - annDragStart.x);
    const h = Math.abs(annDragCurrent.y - annDragStart.y);
    ctx.strokeStyle = "#f59e0b";
    ctx.setLineDash([5, 4]);
    ctx.lineWidth = 2;
    ctx.strokeRect(x, y, w, h);
    ctx.setLineDash([]);
  }
}

function renderAnnotatorRegions() {
  const list = dsById("ann-regions-list");
  if (!list) return;
  if (!sampleRegions.length) {
    list.innerHTML = '<li class="empty-cell">No defect regions drawn yet</li>';
    drawSampleCanvas();
    return;
  }
  list.replaceChildren(...sampleRegions.map((r, idx) => {
    const li = document.createElement("li");
    li.className = "zone-item";
    const info = document.createElement("span");
    info.textContent = `${r.category} (${r.x.toFixed(2)}, ${r.y.toFixed(2)}, ${r.w.toFixed(2)}x${r.h.toFixed(2)})`;
    const del = document.createElement("button");
    del.type = "button";
    del.className = "button button-small button-secondary";
    del.textContent = "Remove";
    del.addEventListener("click", () => {
      sampleRegions.splice(idx, 1);
      renderAnnotatorRegions();
    });
    li.append(info, del);
    return li;
  }));
  drawSampleCanvas();
}

function openSampleAnnotator(sample) {
  selectedSample = sample;
  sampleRegions = (sample.regions || []).map((r) => ({ ...r }));
  const box = dsById("sample-annotator-box");
  if (!box) return;
  dsById("annotator-title").textContent = `Visual defect region editor: ${sample.filename}`;
  dsById("ann-label").value = sample.label || "good";
  sampleImg = new Image();
  sampleImg.onload = drawSampleCanvas;
  sampleImg.onerror = drawSampleCanvas;
  sampleImg.src = sample.image_url;
  box.hidden = false;
  renderAnnotatorRegions();
}

function renderSamples(samples) {
  const tbody = dsById("samples-tbody");
  if (!samples.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="empty-cell">No samples imported yet</td></tr>';
    return;
  }
  tbody.replaceChildren(...samples.map((s) => {
    const tr = document.createElement("tr");
    tr.className = "history-row";
    tr.tabIndex = 0;
    tr.insertCell().textContent = s.filename;
    tr.insertCell().textContent = s.split;
    const lblCell = tr.insertCell();
    lblCell.textContent = s.label;
    lblCell.dataset.result = s.is_anomalous ? "FAIL" : "PASS";
    tr.insertCell().textContent = String((s.regions || []).length);
    tr.insertCell().textContent = `${(s.image_sha256 || "").slice(0, 10)} / ${s.perceptual_hash || "—"}`;
    const dupCell = tr.insertCell();
    dupCell.textContent = s.duplicate_of ? `Duplicate (${s.duplicate_of.slice(0, 8)})` : "Unique";
    dupCell.dataset.result = s.duplicate_of ? "FAIL" : "PASS";
    tr.addEventListener("click", () => openSampleAnnotator(s));
    tr.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        openSampleAnnotator(s);
      }
    });
    return tr;
  }));
}

function renderCorrections(corrections, inspections) {
  const sel = dsById("corr-inspection");
  if (sel) {
    const list = inspections || [];
    sel.replaceChildren(...list.map((i) => new Option(`${i.part_id} (${i.decision})`, i.id)));
    const prefill = new URLSearchParams(window.location.search).get("inspection_id");
    if (prefill) {
      if (!list.some((i) => i.id === prefill)) {
        sel.appendChild(new Option(`Inspection ${prefill.slice(0, 8)}`, prefill));
      }
      sel.value = prefill;
    }
  }
  const tbody = dsById("corrections-tbody");
  if (!corrections.length) {
    tbody.innerHTML = '<tr><td colspan="5" class="empty-cell">No operator corrections submitted yet</td></tr>';
    return;
  }
  tbody.replaceChildren(...corrections.map((c) => {
    const tr = document.createElement("tr");
    tr.insertCell().textContent = c.part_id;
    tr.insertCell().textContent = `${c.machine_decision} -> ${c.corrected_label} (${c.operator_name})`;
    tr.insertCell().textContent = c.rationale;
    const stCell = tr.insertCell();
    stCell.textContent = c.approval_status;
    stCell.dataset.result = c.approval_status === "approved" ? "PASS" : (c.approval_status === "rejected" ? "FAIL" : "NONE");
    const actCell = tr.insertCell();
    actCell.className = "table-actions";
    if (c.approval_status === "pending") {
      const appBtn = document.createElement("button");
      appBtn.type = "button";
      appBtn.className = "button button-small button-primary";
      appBtn.textContent = "Approve";
      appBtn.addEventListener("click", () => handleReviewCorrection(c.id, true));
      const rejBtn = document.createElement("button");
      rejBtn.type = "button";
      rejBtn.className = "button button-small button-secondary";
      rejBtn.textContent = "Reject";
      rejBtn.addEventListener("click", () => handleReviewCorrection(c.id, false));
      actCell.append(appBtn, rejBtn);
    } else {
      actCell.textContent = c.reviewed_by ? `By ${c.reviewed_by}` : c.approval_status;
    }
    return tr;
  }));
}

async function loadDatasetOverview(collectionId) {
  try {
    const query = collectionId ? `?collection_id=${encodeURIComponent(collectionId)}` : "";
    dsState = await dsApi(`/api/v1/datasets/overview/${query}`);
    renderCollections();
    renderSamples(dsState.samples || []);
    renderCorrections(dsState.corrections || [], dsState.recent_inspections || []);
  } catch (err) {
    showDsNotice(err.message, true);
  }
}

async function handleReviewCorrection(id, approve) {
  const col = activeCollection();
  try {
    await dsApi(`/api/v1/corrections/${id}/review/`, {
      approve,
      reviewer: "QA-Engineer",
      review_note: approve ? "Verified evidence promoted to validation split." : "Rejected after engineering review.",
      collection_id: col?.id,
      target_split: "validation",
    });
    showDsNotice(approve ? "Correction approved and promoted to dataset." : "Correction rejected.");
    await loadDatasetOverview(col?.id);
  } catch (err) {
    showDsNotice(err.message, true);
  }
}

function initDatasetEvents() {
  dsById("collection-select")?.addEventListener("change", (e) => {
    loadDatasetOverview(e.target.value);
  });

  dsById("bump-version-btn")?.addEventListener("click", async () => {
    const col = activeCollection();
    if (!col) return;
    const btn = dsById("bump-version-btn");
    setDsBusy(btn, true);
    try {
      const updated = await dsApi(`/api/v1/datasets/${col.id}/bump-version/`, { note: "Snapshot from Dataset Studio" });
      showDsNotice(`Dataset version bumped to ${updated.version_tag}.`);
      await loadDatasetOverview(col.id);
    } catch (err) {
      showDsNotice(err.message, true);
    } finally {
      setDsBusy(btn, false);
    }
  });

  dsById("category-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const col = activeCollection();
    const input = dsById("new-category-input");
    if (!col || !input?.value.trim()) return;
    try {
      await dsApi(`/api/v1/datasets/${col.id}/categories/`, { category: input.value.trim() });
      input.value = "";
      showDsNotice("Defect category added to collection.");
      await loadDatasetOverview(col.id);
    } catch (err) {
      showDsNotice(err.message, true);
    }
  });

  dsById("collection-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const col = await dsApi("/api/v1/datasets/", {
        name: dsById("new-col-name").value,
        product_code: dsById("new-col-sku").value,
        version_tag: dsById("new-col-version").value,
        license_name: dsById("new-col-license").value,
        categories: dsById("new-col-categories").value,
      });
      dsById("collection-form").reset();
      showDsNotice("Dataset collection created.");
      await loadDatasetOverview(col.id);
    } catch (err) {
      showDsNotice(err.message, true);
    }
  });

  dsById("sample-upload-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const col = activeCollection();
    const fileInput = dsById("sample-file");
    const file = fileInput?.files?.[0];
    if (!col || !file) return;
    const btn = dsById("sample-upload-btn");
    setDsBusy(btn, true);
    try {
      const fd = new FormData();
      fd.append("image", file);
      fd.append("split", dsById("sample-split").value);
      fd.append("label", dsById("sample-label").value);
      fd.append("capture_conditions", JSON.stringify({
        lighting: dsById("sample-lighting").value,
        camera: dsById("sample-camera").value,
      }));
      const rx = dsById("reg-x").value;
      const ry = dsById("reg-y").value;
      const rw = dsById("reg-w").value;
      const rh = dsById("reg-h").value;
      if (rx !== "" && ry !== "" && rw !== "" && rh !== "") {
        fd.append("regions", JSON.stringify([{
          category: dsById("sample-label").value || "defect",
          x: parseFloat(rx), y: parseFloat(ry), w: parseFloat(rw), h: parseFloat(rh),
        }]));
      }
      const res = await fetch(`/api/v1/datasets/${col.id}/samples/`, {
        method: "POST",
        headers: dsCsrf ? { "X-CSRFToken": dsCsrf } : {},
        body: fd,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `Import failed (HTTP ${res.status})`);
      fileInput.value = "";
      showDsNotice("Sample imported with SHA-256 and perceptual dHash verification.");
      await loadDatasetOverview(col.id);
    } catch (err) {
      showDsNotice(err.message, true);
    } finally {
      setDsBusy(btn, false);
    }
  });

  dsById("bulk-import-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const col = activeCollection();
    if (!col) return;
    const btn = dsById("bulk-import-btn");
    setDsBusy(btn, true);
    try {
      const res = await dsApi(`/api/v1/datasets/${col.id}/import-directory/`, {
        directory: dsById("bulk-dir").value,
        split: dsById("bulk-split").value,
        label: dsById("bulk-label").value,
      });
      showDsNotice(`Folder import finished: ${res.imported} imported, ${res.skipped_duplicates} duplicates skipped.`);
      await loadDatasetOverview(col.id);
    } catch (err) {
      showDsNotice(err.message, true);
    } finally {
      setDsBusy(btn, false);
    }
  });

  dsById("annotator-close-btn")?.addEventListener("click", () => {
    const box = dsById("sample-annotator-box");
    if (box) box.hidden = true;
    selectedSample = null;
  });

  dsById("ann-clear-btn")?.addEventListener("click", () => {
    sampleRegions = [];
    renderAnnotatorRegions();
  });

  dsById("ann-save-btn")?.addEventListener("click", async () => {
    if (!selectedSample) return;
    const btn = dsById("ann-save-btn");
    setDsBusy(btn, true);
    try {
      await dsApi(`/api/v1/datasets/samples/${selectedSample.id}/annotate/`, {
        label: dsById("ann-label").value.trim(),
        regions: sampleRegions,
      });
      showDsNotice("Sample annotation saved.");
      await loadDatasetOverview(activeCollection()?.id);
    } catch (err) {
      showDsNotice(err.message, true);
    } finally {
      setDsBusy(btn, false);
    }
  });

  const canvas = dsById("sample-canvas");
  if (canvas) {
    const relPos = (ev) => {
      const rect = canvas.getBoundingClientRect();
      return {
        x: ((ev.clientX - rect.left) / rect.width) * canvas.width,
        y: ((ev.clientY - rect.top) / rect.height) * canvas.height,
      };
    };
    canvas.addEventListener("pointerdown", (ev) => {
      annDragStart = relPos(ev);
      annDragCurrent = annDragStart;
    });
    canvas.addEventListener("pointermove", (ev) => {
      if (!annDragStart) return;
      annDragCurrent = relPos(ev);
      drawSampleCanvas();
    });
    canvas.addEventListener("pointerup", () => {
      if (!annDragStart || !annDragCurrent) return;
      const x = Math.min(annDragStart.x, annDragCurrent.x) / canvas.width;
      const y = Math.min(annDragStart.y, annDragCurrent.y) / canvas.height;
      const w = Math.abs(annDragCurrent.x - annDragStart.x) / canvas.width;
      const h = Math.abs(annDragCurrent.y - annDragStart.y) / canvas.height;
      annDragStart = null;
      annDragCurrent = null;
      if (w >= 0.03 && h >= 0.03) {
        const cat = (dsById("ann-region-cat")?.value || "defect").trim() || "defect";
        sampleRegions.push({
          id: `r-${Date.now()}`,
          category: cat,
          x: Math.max(0, Math.min(0.99, x)),
          y: Math.max(0, Math.min(0.99, y)),
          w: Math.min(1 - x, w),
          h: Math.min(1 - y, h),
        });
        renderAnnotatorRegions();
      } else {
        drawSampleCanvas();
      }
    });
  }

  dsById("correction-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await dsApi("/api/v1/corrections/", {
        inspection_id: dsById("corr-inspection").value,
        operator_name: dsById("corr-operator").value,
        corrected_label: dsById("corr-label").value,
        rationale: dsById("corr-rationale").value,
      });
      dsById("corr-rationale").value = "";
      showDsNotice("Operator correction submitted for engineering approval.");
      await loadDatasetOverview(activeCollection()?.id);
    } catch (err) {
      showDsNotice(err.message, true);
    }
  });
}

initDatasetEvents();
loadDatasetOverview();
