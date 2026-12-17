"use strict";

const node = (id) => document.getElementById(id);
const api = "/api/v1/";
const csrf = document.cookie.split("; ").find((item) => item.startsWith("csrftoken="))?.split("=")[1];
let station;
let pending = Promise.resolve();

const number = (value, digits = 3) => value == null ? "—" : value.toFixed(digits);

async function request(path, payload) {
  const options = payload ? {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-CSRFToken": csrf},
    body: JSON.stringify(payload),
  } : {};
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
  const latest = items[0];
  if (!latest) return;
  node("decision").textContent = latest.decision;
  node("decision").dataset.result = latest.decision;
  node("part").textContent = latest.part_id;
  node("record-id").textContent = latest.id;
  node("score").textContent = number(latest.score) + " / " + number(latest.threshold);
  node("latency").textContent = number(latest.latency_ms, 1) + " ms";
  node("delivery-status").textContent = latest.delivery.status;
  node("delivery-attempts").textContent = "Attempts: " + latest.delivery.attempts;
  node("error").textContent = latest.error || "—";
  const preview = node("preview");
  preview.hidden = !latest.image_url;
  node("preview-empty").hidden = !preview.hidden;
  if (latest.image_url && preview.getAttribute("src") !== latest.image_url) preview.src = latest.image_url;
  if (!latest.image_url) preview.removeAttribute("src");

  node("history").replaceChildren(...items.map((item) => {
    const row = document.createElement("tr");
    for (const value of [item.part_id, item.decision, number(item.score), number(item.latency_ms, 1) + " ms", item.delivery.status]) {
      row.insertCell().textContent = value;
    }
    row.cells[1].dataset.result = item.decision;
    return row;
  }));
}

async function refresh(action, mode) {
  try {
    const state = action ? await request("station/commands/", {action, mode}) : await request("station/status/");
    const {items} = await request("inspections/");
    render(state, items);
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

node("start").addEventListener("click", () => enqueue("start"));
node("stop").addEventListener("click", () => enqueue("stop"));
node("scenario").addEventListener("change", (event) => enqueue("mode", event.target.value));

async function poll() {
  const needsTick = station?.clock === "browser" && (station.state === "running" || station.pending);
  await enqueue(needsTick ? "tick" : undefined);
  setTimeout(poll, 500);
}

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
    imageSelect.replaceChildren(...items.map(name => new Option(name, name)));
    if (items.includes(previous)) imageSelect.value = previous;
    imageSelect.disabled = node("single-submit").disabled = !items.length;
    node("catalog-status").textContent = items.length ? "" : "No source images available.";
  } catch (error) {
    if (version === catalogVersion) {
      node("catalog-status").textContent = error.message + ". Reopen this panel to try again.";
    }
  }
});

node("single-form").addEventListener("submit", async event => {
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
