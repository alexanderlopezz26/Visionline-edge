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
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Station request failed");
  return result;
}

function render(state, items) {
  station = state;
  node("state").textContent = state.state;
  node("start").disabled = state.state === "running";
  node("stop").disabled = state.state !== "running";
  node("scenario").value = state.mode;
  node("progress").textContent = state.position + " / " + state.total;
  node("clock").textContent = state.clock === "worker" ? "Process clock" : "Browser clock";
  node("counts").textContent = Object.entries(state.counts).map(([key, value]) => value + " " + key).join(" · ");
  const latest = items[0];
  if (!latest) return;
  node("decision").textContent = latest.decision;
  node("decision").dataset.result = latest.decision;
  node("part").textContent = latest.part_id;
  node("record-id").textContent = latest.id;
  node("score").textContent = number(latest.score) + " / " + number(latest.threshold);
  node("latency").textContent = number(latest.latency_ms, 1) + " ms";
  node("delivery").textContent = latest.delivery.status + " · " + latest.delivery.attempts + " attempts";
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

poll();
