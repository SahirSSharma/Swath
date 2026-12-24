import { createGlobe } from "./globe.js";

const $ = (id) => document.getElementById(id);
const dollars = (cents) =>
  (Number(cents) / 100).toLocaleString("en-US", { style: "currency", currency: "USD" });

const tasks = new Map();
let globe;
let webhookReady = false;

function utcClock() {
  const now = new Date();
  $("clock").textContent = now.toISOString().slice(11, 19) + "Z";
}
setInterval(utcClock, 1000);
utcClock();

function windowForTask() {
  const start = new Date(Date.now() + 2 * 3600 * 1000);
  const end = new Date(start.getTime() + 26 * 3600 * 1000);
  return { start: start.toISOString(), end: end.toISOString() };
}

function bodyFromForm() {
  const atr = $("atr").checked;
  const mode = $("mode").value;
  const productTypes = atr ? ["GRD", "QLK"] : ["GRD", "QLK"];
  const out = {
    imagingMode: mode,
    pointOfInterest: { lat: Number($("lat").value), lon: Number($("lon").value) },
    acquisitionWindow: windowForTask(),
    priority: $("priority").value,
    sla: $("sla").value,
    lookSide: $("look").value,
    passDirection: $("pass").value,
    exclusivity: "PUBLIC",
    productTypes,
  };
  if (atr) out.derivativeProductTypes = ["DC-ATR"];
  return out;
}

async function refreshPrice() {
  const b = bodyFromForm();
  const params = new URLSearchParams({
    imagingMode: b.imagingMode,
    sla: b.sla,
    exclusivity: "PUBLIC",
    derivativeProductTypes: (b.derivativeProductTypes || []).join(","),
  });
  const res = await fetch(`/console/price?${params}`);
  const data = await res.json();
  if (data.price != null) $("price").textContent = `PRICE · ${dollars(data.price)}  (${data.price} minor units)`;
}

async function refreshFeas() {
  const res = await fetch("/console/feasibility", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(bodyFromForm()),
  });
  const data = await res.json();
  const row = data.data?.[0];
  if (!row) return;
  $("feas").textContent = row.feasible
    ? `FEASIBLE · p≈${row.acquisitionProbability}`
    : `LIKELY REJECT · loosen look / pass / upgrade COMMERCIAL`;
}

function renderTasks() {
  const list = $("task-list");
  list.innerHTML = "";
  const rows = [...tasks.values()].sort((a, b) => (a.createdAt < b.createdAt ? 1 : -1));
  for (const t of rows) {
    const li = document.createElement("li");
    li.className = "task";
    const craft = t.fleetVisualization?.craft || "FLEET";
    li.innerHTML = `<span class="st ${t.status}">${t.status}</span><span>${craft} · ${t.imagingMode}</span><span>${t.id.slice(0, 8)}</span>`;
    if (t.status === "REJECTED") {
      const btn = document.createElement("button");
      btn.className = "looser";
      btn.textContent = "RETRY LOOSER";
      btn.addEventListener("click", () => retry(t.id));
      li.appendChild(btn);
    }
    list.appendChild(li);
  }
}

function pushTape(payload, extras) {
  $("tape-empty").hidden = true;
  const li = document.createElement("li");
  li.className = "event";
  const t = new Date().toISOString().slice(11, 19);
  const status = extras?.task?.status || payload.data?.status || "Δ";
  li.innerHTML = `<span>${t}Z</span><span>${payload.resourceKey}</span><span class="st ${status}">${status}</span>`;
  $("tape-list").prepend(li);
}

function applyTask(task, extras) {
  tasks.set(task.id, task);
  renderTasks();
  globe?.onTask(task, extras);
}

async function retry(id) {
  const res = await fetch(`/console/tasks/${id}/retry-looser`, { method: "POST" });
  const task = await res.json();
  if (!res.ok) {
    $("err").hidden = false;
    $("err").textContent = task.message || task.details || JSON.stringify(task);
    return;
  }
  applyTask(task, {});
}

async function fire() {
  $("err").hidden = true;
  $("fire").disabled = true;
  const res = await fetch("/console/tasks", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(bodyFromForm()),
  });
  const task = await res.json();
  $("fire").disabled = false;
  if (!res.ok) {
    $("err").hidden = false;
    $("err").textContent = task.message || task.details || JSON.stringify(task);
    return;
  }
  globe.setPOI(task.pointOfInterest.lat, task.pointOfInterest.lon);
  applyTask(task, {});
  const sum = await (await fetch("/console/summary")).json();
  if (sum.remainingFunds != null) $("funds").querySelector(".funds-val").textContent = dollars(sum.remainingFunds);
}

function connectEvents() {
  const es = new EventSource("/console/events");
  es.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === "hello") {
      webhookReady = true;
      $("live-badge").innerHTML = `<i class="pip"></i> WEBHOOKS LIVE`;
      return;
    }
    if (msg.type === "icas-webhook") {
      pushTape(msg.payload, msg);
      if (msg.task) applyTask(msg.task, msg);
      if (msg.task && document.querySelector(".funds-val")) {
        fetch("/console/summary")
          .then((r) => r.json())
          .then((s) => {
            if (s.remainingFunds != null)
              $("funds").querySelector(".funds-val").textContent = dollars(s.remainingFunds);
          });
      }
    }
  };
}

async function boot() {
  const canvas = $("globe");
  globe = await createGlobe(canvas, (lat, lon) => {
    $("lat").value = lat.toFixed(4);
    $("lon").value = lon.toFixed(4);
    refreshPrice();
    refreshFeas();
  });
  globe.setPOI(Number($("lat").value), Number($("lon").value));

  const bootEl = $("boot");
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  setTimeout(() => bootEl.classList.add("is-gone"), reduced ? 0 : 1400);

  const bootstrap = await (await fetch("/console/bootstrap")).json();
  if (!bootstrap.mock) $("env-badge").textContent = "LIVE ICAS";
  if (bootstrap.summary?.remainingFunds != null) {
    $("funds").querySelector(".funds-val").textContent = dollars(bootstrap.summary.remainingFunds);
  }
  connectEvents();
  await refreshPrice();
  await refreshFeas();

  ["mode", "sla", "priority", "look", "pass", "atr"].forEach((id) => {
    $(id).addEventListener("change", () => {
      refreshPrice();
      refreshFeas();
    });
  });
  $("fire").addEventListener("click", fire);
}

boot();
