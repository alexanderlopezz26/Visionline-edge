"use strict";

const opsById = (id) => document.getElementById(id);
const opsCsrf = document.cookie.split("; ").find((c) => c.startsWith("csrftoken="))?.split("=")[1] || "";

let opsState = null;

function setOpsBusy(btn, busy) {
  if (!btn) return;
  btn.disabled = busy;
  btn.setAttribute("aria-busy", String(busy));
}

async function opsApi(url, payload) {
  const opts = payload !== undefined ? {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRFToken": opsCsrf },
    body: JSON.stringify(payload),
  } : {};
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (HTTP ${res.status})`);
  return data;
}

function showOpsNotice(msg, isError = false) {
  const el = opsById("ops-notice");
  if (!el) return;
  el.textContent = msg;
  el.dataset.tone = isError ? "error" : "ok";
  el.hidden = !msg;
}

function fmtOpt(val, suffix = "", digits = 2) {
  if (val == null) return "—";
  return `${Number(val).toFixed(digits)}${suffix}`;
}

function humanCategory(raw) {
  const map = {
    unclassified_anomaly: "Unclassified anomaly",
    confirmed_defect: "Confirmed defect",
    false_reject: "False reject",
    technical_issue: "Technical issue",
    inconclusive: "Inconclusive",
    subtle_scratch: "Subtle scratch",
    surface_stain: "Surface stain",
    edge_chip: "Edge chip",
    unknown_product: "Unknown product",
  };
  return map[raw] || String(raw || "—").replace(/_/g, " ");
}

function renderParetoChart(pareto) {
  const wrap = opsById("pareto-chart");
  if (!wrap) return;
  if (!pareto || !pareto.length) {
    wrap.innerHTML = "";
    return;
  }
  const items = pareto.slice(0, 6);
  const maxCnt = Math.max(...items.map((x) => x.count), 1);
  const w = 480;
  const h = 150;
  const barW = Math.floor((w - 40) / items.length) - 10;
  const bars = items.map((item, idx) => {
    const x = 24 + idx * (barW + 10);
    const barH = Math.max(8, Math.round((item.count / maxCnt) * 95));
    const y = 112 - barH;
    const label = humanCategory(item.category).slice(0, 11);
    return (
      `<rect x="${x}" y="${y}" width="${barW}" height="${barH}" rx="4" fill="var(--accent)" opacity="0.85"></rect>` +
      `<text x="${x + barW / 2}" y="${y - 4}" text-anchor="middle" font-size="10" fill="var(--ink)">${item.count}</text>` +
      `<text x="${x + barW / 2}" y="130" text-anchor="middle" font-size="10" fill="var(--muted)">${label}</text>`
    );
  }).join("");

  const pts = items.map((item, idx) => {
    const x = 24 + idx * (barW + 10) + barW / 2;
    const y = 112 - Math.round((item.cumulative_pct / 100) * 95);
    return `${x},${y}`;
  }).join(" ");

  wrap.innerHTML =
    `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="Pareto defect frequency and cumulative curve" class="pareto-svg">` +
    bars +
    `<polyline points="${pts}" fill="none" stroke="var(--warning)" stroke-width="2.2"></polyline>` +
    `</svg>`;
}

function renderTrendChart(trends) {
  const wrap = opsById("trend-chart");
  if (!wrap) return;
  if (!trends || !trends.length) {
    wrap.innerHTML = "";
    return;
  }
  const w = 480;
  const h = 115;
  const padX = 28;
  const span = Math.max(1, trends.length - 1);
  const pts = trends.map((t, idx) => {
    const x = padX + Math.round((idx / span) * (w - padX * 2));
    const y = 86 - Math.round((Math.min(100, Number(t.ng_rate_pct || 0)) / 100) * 66);
    return { x, y, label: t.label, val: t.ng_rate_pct };
  });
  const poly = pts.map((p) => `${p.x},${p.y}`).join(" ");
  const dots = pts.map((p) =>
    `<circle cx="${p.x}" cy="${p.y}" r="3.5" fill="var(--accent)"></circle>` +
    `<text x="${p.x}" y="104" text-anchor="middle" font-size="9" fill="var(--muted)">${p.label}</text>`
  ).join("");
  wrap.innerHTML =
    `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="Chronological reject rate trend" class="pareto-svg">` +
    `<line x1="${padX}" y1="86" x2="${w - padX}" y2="86" stroke="var(--border)" stroke-width="1"></line>` +
    `<polyline points="${poly}" fill="none" stroke="var(--accent)" stroke-width="2"></polyline>` +
    dots +
    `</svg>`;
}

function renderLicenseRegistry(licenses) {
  const tbody = opsById("license-registry-tbody");
  if (!tbody) return;
  const entries = Object.entries(licenses || {});
  if (!entries.length) {
    tbody.innerHTML = '<tr><td colspan="4" class="empty-cell">No datasets registered</td></tr>';
    return;
  }
  tbody.replaceChildren(...entries.map(([key, info]) => {
    const tr = document.createElement("tr");
    tr.insertCell().textContent = key;
    tr.insertCell().textContent = info.license || "—";
    const commCell = tr.insertCell();
    commCell.textContent = info.commercial_allowed ? "Allowed" : "Non-Commercial only";
    commCell.dataset.result = info.commercial_allowed ? "PASS" : "FAIL";
    tr.insertCell().textContent = humanCategory(info.role);
    return tr;
  }));
}

function renderOperations(data) {
  opsState = data;
  const k = data.kpis || {};
  opsById("kpi-total").textContent = String(k.total_inspections ?? 0);
  opsById("kpi-yield").textContent = k.yield_pct == null ? "—" : `${k.yield_pct}%`;
  opsById("kpi-availability").textContent = k.availability_pct == null ? "—" : `${k.availability_pct}%`;
  opsById("kpi-latency").textContent = k.latency_p50_ms == null ? "—" : `${k.latency_p50_ms} / ${k.latency_p95_ms} ms`;
  opsById("kpi-throughput").textContent = k.throughput_ppm == null ? "—" : `${k.throughput_ppm}/min`;
  opsById("kpi-review").textContent = String(k.open_review_queue ?? 0);

  const shiftInfo = data.distribution_shift || {};
  const shiftStatusLabels = {
    insufficient_data: "Insufficient data",
    stable: "Stable",
    watch: "Watch",
    shift_detected: "Shift detected",
  };
  opsById("ops-shift-status").textContent = shiftStatusLabels[shiftInfo.status] || shiftInfo.status || "Stable";
  const banner = opsById("dist-shift-banner");
  banner.textContent = shiftInfo.message || "Distribution status unavailable.";
  banner.dataset.verified = shiftInfo.shift_detected ? "false" : "true";

  renderParetoChart(data.pareto || []);
  renderTrendChart(data.trends || []);
  const paretoBody = opsById("pareto-tbody");
  const paretoRows = data.pareto || [];
  if (!paretoRows.length) {
    paretoBody.innerHTML = '<tr><td colspan="4" class="empty-cell">No defects recorded in window</td></tr>';
  } else {
    paretoBody.replaceChildren(...paretoRows.map((p) => {
      const tr = document.createElement("tr");
      tr.insertCell().textContent = humanCategory(p.category);
      tr.insertCell().textContent = String(p.count);
      tr.insertCell().textContent = `${p.share_pct}%`;
      tr.insertCell().textContent = `${p.cumulative_pct}%`;
      return tr;
    }));
  }

  const shiftBody = opsById("shifts-tbody");
  shiftBody.replaceChildren(...(data.shifts || []).map((s) => {
    const tr = document.createElement("tr");
    tr.insertCell().textContent = s.label;
    tr.insertCell().textContent = String(s.total);
    tr.insertCell().textContent = String(s.ok);
    tr.insertCell().textContent = String(s.ng);
    tr.insertCell().textContent = String(s.error);
    tr.insertCell().textContent = s.yield_pct == null ? "—" : `${s.yield_pct}%`;
    return tr;
  }));

  const errBody = opsById("errors-tbody");
  const errRows = data.camera_errors || [];
  if (!errRows.length) {
    errBody.innerHTML = '<tr><td colspan="2" class="empty-cell">No processing errors recorded</td></tr>';
  } else {
    errBody.replaceChildren(...errRows.map((e) => {
      const tr = document.createElement("tr");
      tr.insertCell().textContent = e.error;
      tr.insertCell().textContent = String(e.count);
      return tr;
    }));
  }

  const skuBody = opsById("sku-tbody");
  const skuRows = data.by_sku || [];
  if (!skuRows.length) {
    skuBody.innerHTML = '<tr><td colspan="5" class="empty-cell">No inspections grouped by SKU yet</td></tr>';
  } else {
    skuBody.replaceChildren(...skuRows.map((s) => {
      const tr = document.createElement("tr");
      tr.insertCell().textContent = s.sku;
      tr.insertCell().textContent = s.recipe_name;
      tr.insertCell().textContent = `${s.ok} / ${s.ng}`;
      tr.insertCell().textContent = s.yield_pct == null ? "—" : `${s.yield_pct}%`;
      tr.insertCell().textContent = s.latency_p95_ms == null ? "—" : `${s.latency_p95_ms} ms`;
      return tr;
    }));
  }

  const stBody = opsById("stations-tbody");
  const stRows = data.by_station || [];
  if (!stRows.length) {
    stBody.innerHTML = '<tr><td colspan="5" class="empty-cell">No station metrics yet</td></tr>';
  } else {
    stBody.replaceChildren(...stRows.map((s) => {
      const tr = document.createElement("tr");
      tr.insertCell().textContent = s.station;
      tr.insertCell().textContent = String(s.total);
      tr.insertCell().textContent = s.yield_pct == null ? "—" : `${s.yield_pct}%`;
      tr.insertCell().textContent = `${s.availability_pct}%`;
      tr.insertCell().textContent = s.latency_p95_ms == null ? "—" : `${s.latency_p95_ms} ms`;
      return tr;
    }));
  }

  const modBody = opsById("active-models-tbody");
  const modRows = data.active_models || [];
  if (!modRows.length) {
    modBody.innerHTML = '<tr><td colspan="7" class="empty-cell">No models configured yet</td></tr>';
  } else {
    modBody.replaceChildren(...modRows.map((m) => {
      const tr = document.createElement("tr");
      tr.insertCell().textContent = `${m.product_code} / ${m.recipe_name}`;
      tr.insertCell().textContent = `${m.version_tag} (${m.status})`;
      tr.insertCell().textContent = fmtOpt(m.auroc, "", 3);
      tr.insertCell().textContent = `${fmtOpt(m.recall, "", 3)} / ${fmtOpt(m.precision, "", 3)}`;
      tr.insertCell().textContent = `${fmtOpt(m.fpr, "", 3)} / ${fmtOpt(m.fnr, "", 3)}`;
      tr.insertCell().textContent = `${m.false_rejects ?? "—"} / ${m.false_accepts ?? "—"}`;
      tr.insertCell().textContent = m.latency_p95_ms == null ? "—" : `${Number(m.latency_p95_ms).toFixed(1)} ms`;
      return tr;
    }));
  }

  renderLicenseRegistry(data.dataset_licenses);

  const io = data.industrial_io || {};
  const safetyEl = opsById("safety-notice-banner");
  safetyEl.textContent = io.safety_notice || "";
  safetyEl.dataset.verified = "true";

  const opc = io.opcua || {};
  opsById("opcua-state").textContent = `${opc.vision_state || "—"} (${opc.connected ? "Connected" : "Disconnected"}, dry-run)`;
  opsById("opcua-recipe").textContent = opc.prepared_recipe
    ? `${opc.prepared_recipe.name} (${opc.prepared_recipe.product_code})`
    : "None";
  opsById("opcua-queued").textContent = String(opc.queued_offline_events ?? 0);

  const mq = io.mqtt || {};
  opsById("mqtt-state").textContent = mq.connected ? "Connected (loopback dry-run)" : "Disconnected (offline queue active)";
  opsById("mqtt-topic").textContent = mq.topic_template || "—";
  opsById("mqtt-queued").textContent = String(mq.queued_offline_events ?? 0);

  const auditBody = opsById("industrial-audit-tbody");
  const auditRows = io.recent_audit || [];
  if (!auditRows.length) {
    auditBody.innerHTML = '<tr><td colspan="5" class="empty-cell">No industrial protocol commands logged yet</td></tr>';
  } else {
    auditBody.replaceChildren(...auditRows.map((a) => {
      const tr = document.createElement("tr");
      tr.insertCell().textContent = a.protocol;
      tr.insertCell().textContent = a.action;
      tr.insertCell().textContent = a.dry_run ? "dry-run" : "live";
      const stCell = tr.insertCell();
      stCell.textContent = a.status;
      stCell.dataset.result = a.status === "acknowledged" || a.status === "recovered" ? "PASS" : "FAIL";
      tr.insertCell().textContent = a.ack_id || a.error || "—";
      return tr;
    }));
  }
}

async function loadOperations() {
  const hours = opsById("ops-window-select")?.value || "168";
  const btn = opsById("ops-refresh-btn");
  setOpsBusy(btn, true);
  try {
    const data = await opsApi(`/api/v1/operations/summary/?hours=${encodeURIComponent(hours)}`);
    renderOperations(data);
  } catch (err) {
    showOpsNotice(err.message, true);
  } finally {
    setOpsBusy(btn, false);
  }
}

function initOperationsEvents() {
  opsById("ops-window-select")?.addEventListener("change", () => loadOperations());
  opsById("ops-refresh-btn")?.addEventListener("click", () => loadOperations());

  opsById("opcua-job-btn")?.addEventListener("click", async () => {
    const btn = opsById("opcua-job-btn");
    setOpsBusy(btn, true);
    try {
      const res = await opsApi("/api/v1/industrial/opcua/command/", { method: "StartSingleJob", params: {} });
      showOpsNotice(`OPC 40100-1 StartSingleJob completed: ${res.result?.ProcessingResult || "OK"} (${res.result?.PartId || ""})`);
      await loadOperations();
    } catch (err) {
      showOpsNotice(err.message, true);
      await loadOperations();
    } finally {
      setOpsBusy(btn, false);
    }
  });

  opsById("opcua-selftest-btn")?.addEventListener("click", async () => {
    const btn = opsById("opcua-selftest-btn");
    const summaryEl = opsById("opcua-selftest-summary");
    setOpsBusy(btn, true);
    try {
      const rep = await opsApi("/api/v1/industrial/opcua/selftest/", {});
      if (summaryEl) {
        summaryEl.textContent = `OPC 40100-1 loopback self-test: ${rep.passed_steps}/${rep.total_steps} steps passed (dry-run harness, physical PLC not commissioned).`;
      }
      showOpsNotice(`OPC 40100-1 self-test passed (${rep.passed_steps}/${rep.total_steps} steps).`);
      await loadOperations();
    } catch (err) {
      showOpsNotice(err.message, true);
    } finally {
      setOpsBusy(btn, false);
    }
  });

  opsById("opcua-timeout-btn")?.addEventListener("click", async () => {
    try {
      await opsApi("/api/v1/industrial/opcua/command/", { method: "SimulateTimeout", params: { timeout_ms: 2000 } });
    } catch (err) {
      showOpsNotice(err.message, true);
    }
    await loadOperations();
  });

  opsById("opcua-disconnect-btn")?.addEventListener("click", async () => {
    try {
      await opsApi("/api/v1/industrial/opcua/command/", { method: "SimulateDisconnect" });
      showOpsNotice("Simulated OPC UA disconnect active.");
      await loadOperations();
    } catch (err) {
      showOpsNotice(err.message, true);
    }
  });

  opsById("opcua-reconnect-btn")?.addEventListener("click", async () => {
    try {
      const res = await opsApi("/api/v1/industrial/opcua/command/", { method: "Reconnect" });
      showOpsNotice(`OPC UA reconnected (recovered ${res.result?.recovered_events || 0} offline events).`);
      await loadOperations();
    } catch (err) {
      showOpsNotice(err.message, true);
    }
  });

  opsById("mqtt-pub-btn")?.addEventListener("click", async () => {
    try {
      const res = await opsApi("/api/v1/industrial/mqtt/publish/", {
        channel: "heartbeat",
        qos: 1,
        payload: { status: "operational", source: "operations_center" },
      });
      showOpsNotice(`MQTT heartbeat published to ${res.topic}.`);
      await loadOperations();
    } catch (err) {
      showOpsNotice(err.message, true);
      await loadOperations();
    }
  });

  opsById("mqtt-toggle-btn")?.addEventListener("click", async () => {
    const connected = Boolean(opsState?.industrial_io?.mqtt?.connected);
    try {
      const res = await opsApi("/api/v1/industrial/mqtt/publish/", { set_connected: !connected });
      showOpsNotice(
        res.connected
          ? `MQTT reconnected (recovered ${res.recovered_events || 0} queued messages).`
          : "MQTT simulated disconnect active; new messages will queue offline."
      );
      await loadOperations();
    } catch (err) {
      showOpsNotice(err.message, true);
    }
  });

  opsById("run-validation-btn")?.addEventListener("click", async () => {
    const btn = opsById("run-validation-btn");
    const statusEl = opsById("validation-run-status");
    const tbody = opsById("validation-results-tbody");
    setOpsBusy(btn, true);
    if (statusEl) statusEl.textContent = "Running multi-condition validation suite (v1 vs v2)...";
    try {
      const rep = await opsApi("/api/v1/validation/run/", { risk_profile: "balanced" });
      if (statusEl) {
        statusEl.textContent = `Completed ${rep.sku_count} SKUs (MIT suite, MVTec AD isolated as non-commercial academic benchmark).`;
      }
      tbody.replaceChildren(...(rep.skus || []).map((s) => {
        const v2 = s.protocols?.["roi-photometric-multiscale-grad/v2"]?.test || {};
        const delta = s.v2_vs_v1_test_delta || {};
        const conds = Object.keys(v2.by_condition || {}).length;
        const tr = document.createElement("tr");
        tr.insertCell().textContent = s.sku;
        tr.insertCell().textContent = `${conds} conditions / ${(s.cameras || []).length} cameras`;
        tr.insertCell().textContent = delta.auroc_delta_v2_minus_v1 != null
          ? `${delta.auroc_delta_v2_minus_v1 >= 0 ? "+" : ""}${Number(delta.auroc_delta_v2_minus_v1).toFixed(4)}`
          : "—";
        tr.insertCell().textContent = fmtOpt(v2.f1, "", 4);
        tr.insertCell().textContent = `${fmtOpt(v2.fpr, "", 3)} / ${fmtOpt(v2.fnr, "", 3)}`;
        const leakCell = tr.insertCell();
        leakCell.textContent = s.leakage_audit?.leakage_detected ? "Leakage!" : "Zero leakage";
        leakCell.dataset.result = s.leakage_audit?.leakage_detected ? "FAIL" : "PASS";
        return tr;
      }));
      showOpsNotice("Multi-condition validation completed.");
    } catch (err) {
      showOpsNotice(err.message, true);
    } finally {
      setOpsBusy(btn, false);
    }
  });
}

initOperationsEvents();
loadOperations();
