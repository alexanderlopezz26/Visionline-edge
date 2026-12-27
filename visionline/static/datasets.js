"use strict";

const dsById = (id) => document.getElementById(id);
const dsCsrf = document.cookie.split("; ").find((c) => c.startsWith("csrftoken="))?.split("=")[1] || "";

let dsState = null;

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
  dsById("export-dataset-btn").href = `/api/v1/datasets/${col.id}/export/`;
}

function renderSamples(samples) {
  const tbody = dsById("samples-tbody");
  if (!samples.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="empty-cell">No samples imported yet</td></tr>';
    return;
  }
  tbody.replaceChildren(...samples.map((s) => {
    const tr = document.createElement("tr");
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
    return tr;
  }));
}

function renderCorrections(corrections, inspections) {
  const sel = dsById("corr-inspection");
  if (sel) {
    sel.replaceChildren(...(inspections || []).map((i) => new Option(`${i.part_id} (${i.decision})`, i.id)));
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
    btn.disabled = true;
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
      btn.disabled = false;
    }
  });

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
