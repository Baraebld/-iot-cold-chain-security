// Cold-chain edge dashboard (Task 3.8). Plain JS + inline SVG, no external libraries or CDNs.
// Every string that comes from the DB (run ids, reasons, ...) is inserted with textContent, never as HTML:
// run ids and payload values can be attacker-controlled (the attacks publish over MQTT).
"use strict";

const COLORS = { sim: "#257de0", sim2: "#8fb9ec", phys: "#f47230" };
const SEV = { critical: "bad", high: "bad", medium: "warn", low: "warn", info: "none" };
const NAMES = {
  primary: "Primary (simulated)",
  reference: "Reference — ESP8266 + DHT11 (physical, ±2 °C)",
};
const $ = (id) => document.getElementById(id);
const SVGNS = "http://www.w3.org/2000/svg";

function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") el.className = v; else el.setAttribute(k, v);
  }
  for (const k of kids) if (k !== null && k !== undefined) el.append(k instanceof Node ? k : String(k));
  return el;
}
function s(tag, attrs = {}, text) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  if (text !== undefined) el.textContent = text;
  return el;
}

async function api(path) {
  const r = await fetch(path, { credentials: "same-origin", cache: "no-store" });
  if (r.status === 401) { location.href = "/login"; throw new Error("login required"); }
  if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
  return r.json();
}

const t = (iso) => Date.parse(iso);
const pad = (n) => String(n).padStart(2, "0");
function fmtTime(ms, withDate) {
  const d = new Date(ms);
  const hms = `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}`;
  return withDate ? `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} ${hms}` : hms;
}
function fmtAge(sec) {
  if (sec === null || sec === undefined) return "–";
  if (sec < 90) return `${Math.round(sec)} s ago`;
  if (sec < 5400) return `${Math.round(sec / 60)} min ago`;
  if (sec < 172800) return `${(sec / 3600).toFixed(1)} h ago`;
  return `${Math.round(sec / 86400)} d ago`;
}
function fmtSim(sec) {
  if (sec === null || sec === undefined) return "–";
  const h_ = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), x = Math.floor(sec % 60);
  return `${h_}:${pad(m)}:${pad(x)}`;
}
const num = (v, d = 1) => (v === null || v === undefined ? "–" : Number(v).toFixed(d));

// ---------------------------------------------------------------- tooltip
const tip = $("tooltip");
function showTip(ev, text) {
  tip.textContent = text; tip.hidden = false;
  const x = Math.min(ev.clientX + 14, window.innerWidth - tip.offsetWidth - 8);
  tip.style.left = `${x}px`; tip.style.top = `${ev.clientY + 14}px`;
}
const hideTip = () => { tip.hidden = true; };

// ---------------------------------------------------------------- scales
function niceTicks(lo, hi, n = 5) {
  if (!(hi > lo)) { hi = lo + 1; lo -= 1; }
  const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((x) => x >= raw);
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
  return { ticks: out, step };
}
const TIME_STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400]
  .map((x) => x * 1000);
function timeTicks(x0, x1, n = 6) {
  const step = TIME_STEPS.find((st) => (x1 - x0) / st <= n) || 86400000;
  const out = [];
  for (let v = Math.ceil(x0 / step) * step; v <= x1; v += step) out.push(v);
  return out;
}
function bisect(pts, x) {          // index of the point nearest to x (pts sorted by time)
  let lo = 0, hi = pts.length - 1;
  while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (pts[mid][0] < x) lo = mid; else hi = mid; }
  return Math.abs(pts[lo][0] - x) <= Math.abs(pts[hi][0] - x) ? lo : hi;
}
function gapLimit(pts) {          // break a line where messages stop (run boundary, sensor outage)
  if (pts.length < 3) return Infinity;
  const d = []; for (let i = 1; i < pts.length; i++) d.push(pts[i][0] - pts[i - 1][0]);
  d.sort((a, b) => a - b);
  return Math.max(10 * d[d.length >> 1], 20000);
}

// ---------------------------------------------------------------- charts
const M = { l: 48, r: 86, t: 20, b: 30 };

function frame(el, x0, x1) {
  el.textContent = "";
  const W = el.clientWidth || 600, H = el.clientHeight || 200;
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  el.append(svg);
  const X = (v) => M.l + ((v - x0) / (x1 - x0 || 1)) * (W - M.l - M.r);
  const withDate = x1 - x0 > 86400000 || new Date(x0).getUTCDate() !== new Date(x1).getUTCDate();
  const ax = s("g", { class: "axis" });
  const ticks = timeTicks(x0, x1);
  const secs = ticks.length > 1 && ticks[1] - ticks[0] < 60000;     // sub-minute spacing: show seconds
  ticks.forEach((v, i) => {
    ax.append(s("line", { x1: X(v), x2: X(v), y1: H - M.b, y2: H - M.b + 4 }));
    ax.append(s("text", { x: X(v), y: H - M.b + 16, "text-anchor": "middle" },
      withDate && i === 0 ? fmtTime(v, true).slice(5, 16) : fmtTime(v).slice(0, secs ? 8 : 5)));
  });
  ax.append(s("line", { x1: M.l, x2: W - M.r, y1: H - M.b, y2: H - M.b }));
  svg.append(ax);
  return { svg, W, H, X };
}

function empty(f, msg) {
  f.svg.append(s("text", { class: "empty", x: (f.W - M.r + M.l) / 2, y: f.H / 2, "text-anchor": "middle" }, msg));
}

function alertTicks(f, alerts) {
  const g = s("g");
  for (const a of alerts) {
    const x = f.X(t(a.receive_time));
    const c = SEV[a.severity] === "bad" ? "#b3261e" : SEV[a.severity] === "warn" ? "#c98a00" : "#5d6673";
    g.append(s("line", { class: "alert-tick", x1: x, x2: x, y1: f.H - M.b + 1, y2: f.H - M.b + 9, stroke: c }));
  }
  f.svg.append(g);
}

function hover(f, x0, x1, describe) {
  const cross = s("line", { class: "cross", y1: M.t, y2: f.H - M.b, visibility: "hidden" });
  const rect = s("rect", { x: M.l, y: 0, width: f.W - M.l - M.r, height: f.H, fill: "transparent" });
  f.svg.append(cross, rect);
  rect.addEventListener("mousemove", (ev) => {
    const box = f.svg.getBoundingClientRect();
    const px = ((ev.clientX - box.left) / box.width) * f.W;
    const tx = x0 + ((px - M.l) / (f.W - M.l - M.r)) * (x1 - x0);
    cross.setAttribute("x1", px); cross.setAttribute("x2", px); cross.setAttribute("visibility", "visible");
    const pxPerMs = (f.W - M.l - M.r) / (x1 - x0 || 1);
    showTip(ev, describe(tx, 6 / pxPerMs));
  });
  rect.addEventListener("mouseleave", () => { cross.setAttribute("visibility", "hidden"); hideTip(); });
}

function lineChart(el, { x0, x1, series, unit, digits = 1, alerts = [], emptyMsg = "no data in this window" }) {
  const f = frame(el, x0, x1);
  const all = series.flatMap((se) => se.pts.map((p) => p[1]));
  if (!all.length) { empty(f, emptyMsg); return; }
  let lo = Math.min(...all), hi = Math.max(...all);
  const padY = (hi - lo) * 0.08 || 1; lo -= padY; hi += padY;
  const { ticks } = niceTicks(lo, hi, 4);
  lo = Math.min(lo, ticks[0]); hi = Math.max(hi, ticks[ticks.length - 1]);
  const Y = (v) => f.H - M.b - ((v - lo) / (hi - lo)) * (f.H - M.b - M.t);
  const grid = s("g", { class: "axis" });
  for (const v of ticks) {
    grid.append(s("line", { class: "gridline", x1: M.l, x2: f.W - M.r, y1: Y(v), y2: Y(v) }));
    grid.append(s("text", { x: M.l - 6, y: Y(v) + 4, "text-anchor": "end" }, `${+v.toFixed(2)}`));
  }
  grid.append(s("text", { x: M.l - 6, y: 10, "text-anchor": "end" }, unit));
  f.svg.prepend(grid);
  const labels = [];
  for (const se of series) {
    if (!se.pts.length) continue;
    const lim = gapLimit(se.pts);
    let d = "";
    se.pts.forEach((p, i) => {
      const move = i === 0 || p[0] - se.pts[i - 1][0] > lim;
      d += `${move ? "M" : "L"}${f.X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`;
    });
    f.svg.append(s("path", { class: "series", d, stroke: se.color }));
    if (se.pts.length === 1 || se.dots) {
      for (const p of se.pts.slice(-300)) f.svg.append(s("circle", { cx: f.X(p[0]), cy: Y(p[1]), r: 2.5, fill: se.color }));
    }
    const last = se.pts[se.pts.length - 1];
    labels.push({ y: Y(last[1]), text: `${se.short || se.name} ${num(last[1], digits)}` });
  }
  labels.sort((a, b) => a.y - b.y);                       // keep direct labels from overlapping
  for (let i = 1; i < labels.length; i++) labels[i].y = Math.max(labels[i].y, labels[i - 1].y + 14);
  for (const l of labels) f.svg.append(s("text", { class: "endlabel", x: f.W - M.r + 6, y: l.y + 4 }, l.text));
  alertTicks(f, alerts);
  hover(f, x0, x1, (tx, tol) => {
    const lines = [fmtTime(tx, true) + " UTC"];
    for (const se of series) {
      if (!se.pts.length) continue;
      const p = se.pts[bisect(se.pts, tx)];
      if (Math.abs(p[0] - tx) <= Math.max(tol * 4, gapLimit(se.pts) / 2)) lines.push(`${se.name}: ${num(p[1], digits)} ${unit}`);
    }
    for (const a of alerts) {
      if (Math.abs(t(a.receive_time) - tx) <= tol) lines.push(`⚠ ${a.detector}/${a.type} (${a.severity})`);
    }
    return lines.join("\n");
  });
}

function laneChart(el, { x0, x1, lanes }) {
  const f = frame(el, x0, x1);
  if (!lanes.some((l) => l.pts.length)) { empty(f, "no controller telemetry in this window"); return; }
  const laneH = (f.H - M.t - M.b) / lanes.length;
  lanes.forEach((ln, i) => {
    const y = M.t + i * laneH;
    f.svg.append(s("rect", { x: M.l, y: y + 4, width: f.W - M.l - M.r, height: laneH - 8, fill: "#f1f3f6", rx: 3 }));
    f.svg.append(s("text", { class: "endlabel", x: M.l - 6, y: y + laneH / 2 + 4, "text-anchor": "end" }, ln.short));
    const lim = gapLimit(ln.pts);
    for (let k = 0; k < ln.pts.length; k++) {
      const [ts, v] = ln.pts[k];
      if (!v) continue;
      const next = k + 1 < ln.pts.length ? ln.pts[k + 1][0] : ts;
      const end = next - ts > lim ? ts : next;
      const xa = f.X(ts), xb = Math.max(f.X(end), xa + 1);
      f.svg.append(s("rect", { x: xa, y: y + 6, width: xb - xa, height: laneH - 12, fill: ln.color, rx: 2 }));
    }
    const last = ln.pts[ln.pts.length - 1];
    if (last) f.svg.append(s("text", { class: "endlabel", x: f.W - M.r + 6, y: y + laneH / 2 + 4 }, last[1] ? "ON" : "OFF"));
  });
  hover(f, x0, x1, (tx) => {
    const lines = [fmtTime(tx, true) + " UTC"];
    for (const ln of lanes) {
      let v = null;
      for (const p of ln.pts) { if (p[0] <= tx) v = p[1]; else break; }
      lines.push(`${ln.name}: ${v === null ? "–" : v ? "ON" : "OFF"}`);
    }
    return lines.join("\n");
  });
}

// ---------------------------------------------------------------- state
const state = { run: "", minutes: 30, feedMax: 0, feedInit: false, page: 0, pageSize: 50, runs: [] };

function legend() {
  const el = $("legend-temp"); el.textContent = "";
  for (const [name, c] of [[NAMES.primary, COLORS.sim], [NAMES.reference, COLORS.phys]]) {
    const sp = h("span", {}, name); sp.style.setProperty("--c", c); el.append(sp);
  }
}

// ---------------------------------------------------------------- badges
function badge(k, v, sub, cls) {
  return h("div", { class: "badge" }, h("span", { class: "k" }, k),
    h("span", { class: "v" }, cls ? h("span", { class: `st ${cls}` }, v) : v), h("span", { class: "s" }, sub || ""));
}
function renderStatus(st) {
  const el = $("badges"); el.textContent = "";
  const r = st.reference || { state: "none" };
  const RS = {
    ok: ["OK", "good"], invalid: ["READ ERROR", "warn"], disconnected: ["DHT11 DISCONNECTED", "bad"],
    offline: ["NO MESSAGES", "bad"], none: ["NO DATA", "none"],
  }[r.state] || [String(r.state).toUpperCase(), "warn"];
  el.append(badge("Reference sensor_status", RS[0],
    r.receive_time ? `${num(r.temperature_c)} °C · ${num(r.humidity_pct, 0)} %RH · ${fmtAge(r.age_s)}${r.time_synced === 0 ? " · clock unsynced" : ""}` : "ESP8266 + DHT11", RS[1]));
  const p = st.primary;
  const live = p && p.age_s !== null && p.age_s < 30;
  el.append(badge("Primary stream", live ? "RECEIVING" : "IDLE",
    p ? `${p.run_id || "–"} · ${num(p.temperature_c)} °C · ${fmtAge(p.age_s)}` : "no data", live ? "good" : "none"));
  const c = st.controller;
  el.append(badge("Compressor / defrost (reported)",
    c ? `${c.compressor_reported ? "ON" : "OFF"} / ${c.defrost_reported ? "ON" : "OFF"}` : "–", c ? fmtAge(c.age_s) : ""));
  const e = st.energy;
  el.append(badge("Power · energy (reported)", e ? `${num(e.power_w)} W · ${num(e.energy_wh_cumulative, 0)} Wh` : "–",
    e ? fmtAge(e.age_s) : ""));
  const n = st.security_alerts_last_hour;
  el.append(badge("Security alerts, last hour", String(n), "Pi receive time", n ? "warn" : "good"));
  for (const [name, v] of Object.entries(st.services || {})) {
    el.append(badge(name, v.toUpperCase(), "systemd", v === "active" ? "good" : "bad"));
  }
}

// ---------------------------------------------------------------- series
const pts = (arr) => (arr || []).map(([ts, v]) => [t(ts), v]);
async function refreshSeries() {
  const q = state.run ? `run=${encodeURIComponent(state.run)}` : `minutes=${state.minutes}`;
  const d = await api(`/api/series?${q}`);
  const x0 = t(d.from), x1 = Math.max(t(d.to), x0 + 1000);
  const c = d.counts;
  $("window-info").textContent = `${fmtTime(x0, true)} → ${fmtTime(x1, true)} UTC · ${c.primary} primary, ` +
    `${c.reference} reference, ${c.controller} controller, ${c.energy} energy messages` +
    (d.live && d.runs_in_window.length ? ` · runs: ${d.runs_in_window.slice(-4).join(", ")}` : "") +
    (d.truncated ? " · TRUNCATED: only the newest 200 000 messages per stream are shown" : "");
  lineChart($("chart-temp"), {
    x0, x1, unit: "°C", alerts: d.alerts,
    series: [
      { name: NAMES.primary, short: "Primary", color: COLORS.sim, pts: pts(d.primary_temperature_c) },
      { name: NAMES.reference, short: "Reference", color: COLORS.phys, pts: pts(d.reference_temperature_c), dots: true },
    ],
  });
  lineChart($("chart-hum"), {
    x0, x1, unit: "%RH", digits: 0, emptyMsg: "no valid DHT11 reading in this window",
    series: [{ name: "Humidity (physical)", short: "RH", color: COLORS.phys, pts: pts(d.reference_humidity_pct), dots: true }],
  });
  laneChart($("chart-ctrl"), {
    x0, x1, lanes: [
      { name: "Compressor (reported)", short: "Compressor", color: COLORS.sim, pts: pts(d.compressor_reported) },
      { name: "Defrost (reported)", short: "Defrost", color: COLORS.sim2, pts: pts(d.defrost_reported) },
    ],
  });
  lineChart($("chart-power"), {
    x0, x1, unit: "W", alerts: d.alerts,
    series: [{ name: "Power (simulated)", short: "W", color: COLORS.sim, pts: pts(d.power_w) }],
  });
  lineChart($("chart-energy"), {
    x0, x1, unit: "Wh", digits: 0,
    series: [{ name: "Cumulative energy (simulated)", short: "Wh", color: COLORS.sim, pts: pts(d.energy_wh_cumulative) }],
  });
}

// ---------------------------------------------------------------- alerts
function sevBadge(sev) { return h("span", { class: `st ${SEV[sev] || "none"}` }, sev || "–"); }

async function refreshFeed() {
  const d = await api("/api/alerts?limit=25");
  const ol = $("feed"); ol.textContent = "";
  if (!d.rows.length) ol.append(h("li", { class: "muted" }, "no security alerts yet"));
  for (const a of d.rows) {
    const li = h("li", { class: state.feedInit && a.id > state.feedMax ? "new" : "" },
      sevBadge(a.severity), " ", h("b", {}, a.type), " ", h("span", { class: "muted" }, a.detector),
      h("div", {}, a.reason || ""),
      h("div", { class: "meta" }, `${fmtTime(t(a.receive_time), true)} UTC · run ${a.run_id || "–"}` +
        (a.experiment_id && a.experiment_id !== a.run_id ? ` · experiment ${a.experiment_id}` : "") +
        (a.sim_time_s !== null ? ` · sim ${fmtSim(a.sim_time_s)}` : "")));
    ol.append(li);
  }
  state.feedMax = Math.max(state.feedMax, ...d.rows.map((a) => a.id), 0);
  state.feedInit = true;
}

async function refreshHistory() {
  const p = new URLSearchParams({ limit: state.pageSize, offset: state.page * state.pageSize });
  for (const k of ["run", "detector", "type", "severity"]) { const v = $(`f-${k}`).value.trim(); if (v) p.set(k, v); }
  if ($("f-all").checked) p.set("all", "1");
  const d = await api(`/api/alerts?${p}`);
  const tb = $("history").querySelector("tbody"); tb.textContent = "";
  for (const a of d.rows) {
    tb.append(h("tr", {}, h("td", {}, fmtTime(t(a.receive_time), true)), h("td", {}, a.run_id || "–"),
      h("td", {}, a.experiment_id || "–"), h("td", {}, fmtSim(a.sim_time_s)), h("td", {}, a.detector),
      h("td", {}, a.type), h("td", {}, sevBadge(a.severity)), h("td", { class: "reason" }, a.reason || "")));
  }
  if (!d.rows.length) tb.append(h("tr", {}, h("td", { colspan: 8, class: "muted" }, "no alerts match")));
  const first = d.total ? state.page * state.pageSize + 1 : 0;
  $("page-info").textContent = `${first}–${state.page * state.pageSize + d.rows.length} of ${d.total}`;
  $("prev").disabled = state.page === 0;
  $("next").disabled = (state.page + 1) * state.pageSize >= d.total;
}

// ---------------------------------------------------------------- runs + facets
function fillSelect(sel, values) {
  const cur = sel.value; sel.length = 1;
  for (const v of values) sel.append(h("option", { value: v }, v));
  sel.value = values.includes(cur) ? cur : "";
}
async function refreshRuns() {
  const d = await api("/api/runs");
  const sel = $("run"), cur = sel.value; sel.length = 1;
  for (const r of d.runs) {
    sel.append(h("option", { value: r.run_id }, `${r.run_id} · ${fmtTime(t(r.first), true).slice(0, 16)} · ${r.n} msgs`));
  }
  sel.value = d.runs.some((r) => r.run_id === cur) ? cur : "";
  fillSelect($("f-detector"), d.facets.detector);
  fillSelect($("f-type"), d.facets.type);
  fillSelect($("f-severity"), d.facets.severity);
  const dl = $("dl-run"); dl.textContent = "";
  for (const v of [...new Set([...d.facets.experiment_id, ...d.facets.run_id])]) dl.append(h("option", { value: v }));
}

// ---------------------------------------------------------------- wiring
const safe = (fn) => () => fn().catch((e) => console.error(e));
let timer = null;
function schedule() {
  clearInterval(timer);
  if ($("auto").checked) {
    timer = setInterval(() => {
      safe(refreshSeries)(); safe(refreshFeed)();
      safe(async () => renderStatus(await api("/api/status")))();
      if (state.page === 0) safe(refreshHistory)();
    }, 5000);
  }
}

function init() {
  legend();
  $("run").addEventListener("change", () => {
    state.run = $("run").value;
    $("minutes-wrap").hidden = Boolean(state.run);
    $("f-run").value = state.run; state.page = 0;
    safe(refreshSeries)(); safe(refreshHistory)();
  });
  $("minutes").addEventListener("change", () => { state.minutes = +$("minutes").value; safe(refreshSeries)(); });
  $("auto").addEventListener("change", schedule);
  let deb = null;
  const refilter = () => { clearTimeout(deb); deb = setTimeout(() => { state.page = 0; safe(refreshHistory)(); }, 300); };
  for (const id of ["f-run", "f-detector", "f-type", "f-severity", "f-all"]) {
    $(id).addEventListener("input", refilter); $(id).addEventListener("change", refilter);
  }
  $("prev").addEventListener("click", () => { state.page = Math.max(0, state.page - 1); safe(refreshHistory)(); });
  $("next").addEventListener("click", () => { state.page += 1; safe(refreshHistory)(); });
  window.addEventListener("resize", () => { clearTimeout(init.rz); init.rz = setTimeout(safe(refreshSeries), 200); });
  safe(async () => renderStatus(await api("/api/status")))();
  safe(refreshRuns)(); safe(refreshSeries)(); safe(refreshFeed)(); safe(refreshHistory)();
  setInterval(safe(refreshRuns), 30000);
  schedule();
}
init();
