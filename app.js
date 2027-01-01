"use strict";

const $ = (sel, el = document) => el.querySelector(sel);
const SVG = "http://www.w3.org/2000/svg";
const ui = {
  doc: null, fetched: 0, allRuns: false, stage: null, car: null,
  game: localStorage.getItem("pn-game") || "all",
  units: localStorage.getItem("pn-units") === "imperial" ? "imperial" : "metric",
  paint: localStorage.getItem("pn-paint") === "slip" ? "slip" : "speed",
  heat: localStorage.getItem("pn-heat") || "seat",
  course: localStorage.getItem("pn-course") === "large" ? "large" : "small",
  calm: matchMedia("(prefers-reduced-motion: reduce)"),
};
const AREAS = {
  setup: ["Front differential", "Centre differential", "Rear differential", "Front anti-roll bar",
    "Rear anti-roll bar", "Front springs", "Rear springs", "Bump damping", "Rebound damping", "Ride height",
    "Brake bias", "Tyre pressure", "Final drive", "Camber", "Toe"],
  rig: ["Wheel rotation", "Force feedback strength", "Base damping", "Base friction", "Road sensitivity",
    "Throttle curve", "Brake force", "Brake damper stack", "Clutch calibration", "Seat position",
    "Pedal position", "Wheel height", "Wheel tilt", "ABS", "Traction control", "Gearbox mode"],
};

function build(ns, tag, attrs, kids) {
  const el = ns ? document.createElementNS(ns, tag) : document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value == null || value === false) continue;
    if (key === "text") el.textContent = value;
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key === "class" && !ns) el.className = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  for (const kid of kids.flat(3)) if (kid != null && kid !== false) el.append(kid);
  return el;
}
const h = (tag, attrs, ...kids) => build(null, tag, attrs, kids);
const s = (tag, attrs, ...kids) => build(SVG, tag, attrs, kids);
const put = (el, ...kids) => el.replaceChildren(...kids.flat(3).filter((kid) => kid != null && kid !== false));

const pad = (n, w = 2) => String(n).padStart(w, "0");
function fmtMs(ms) {
  if (ms == null) return "";
  const total = Math.floor(ms / 1000), m = Math.floor(total / 60), hours = Math.floor(m / 60);
  const tail = pad(total % 60) + "." + pad(ms % 1000, 3);
  return hours ? hours + ":" + pad(m % 60) + ":" + tail : m + ":" + tail;
}
function fmtAxis(ms) {
  const total = Math.round(ms / 1000);
  return Math.floor(total / 60) + ":" + pad(total % 60);
}
function fmtSpan(seconds) {
  const minutes = Math.floor(seconds / 60);
  return Math.floor(minutes / 60) + ":" + pad(minutes % 60);
}
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const dayKey = (d) => d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());
function fmtDay(d) {
  return DAYS[d.getDay()] + " " + d.getDate() + " " + MONTHS[d.getMonth()] + " " + d.getFullYear();
}
function fmtWhen(at) {
  const d = new Date(at * 1000), year = d.getFullYear() === new Date().getFullYear() ? "" : " " + d.getFullYear();
  return d.getDate() + "\u00a0" + MONTHS[d.getMonth()] + year + " " + pad(d.getHours()) + ":" + pad(d.getMinutes());
}

const byId = (table) => new Map(ui.doc[table].map((row) => [row.id, row]));
const inGame = (row) => ui.game === "all" || row.game === ui.game || row.game == null;
const gameName = (id) => (ui.doc.games.find((g) => g.id === id) || { name: id || "" }).name;
const serverNow = () => ui.doc.now + (Date.now() - ui.fetched) / 1000;
function seatSeconds(row) {
  if (!row.is_open) return row.seconds;
  const limit = 2 * ui.doc.timing.watch_s + ui.doc.timing.reload_s;
  return row.seconds + Math.max(0, Math.min(serverNow() - row.last_seen, limit));
}
function incidents(run) {
  if (run.offs == null && run.spins == null && run.rolls == null && run.hits == null) return null;
  return (run.offs || 0) + (run.spins || 0) + (run.rolls || 0) + (run.hits || 0);
}
function seatByDay(rows) {
  const days = new Map();
  for (const row of rows) {
    if (row.start == null) continue;
    let t = row.start * 1000, left = seatSeconds(row);
    while (left > 0) {
      const d = new Date(t), next = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1).getTime();
      const take = Math.min(left, (next - t) / 1000), key = dayKey(d);
      const entry = days.get(key) || { total: 0, games: {} };
      entry.total += take;
      entry.games[row.game] = (entry.games[row.game] || 0) + take;
      days.set(key, entry);
      left -= take;
      t = next;
    }
  }
  return days;
}
function runsByDay(rows) {
  const days = new Map();
  for (const run of rows) {
    const key = dayKey(new Date(run.at * 1000));
    days.set(key, (days.get(key) || 0) + 1);
  }
  return days;
}

async function call(path, body) {
  const options = body ? {
    method: "POST", body: JSON.stringify(body),
    headers: { "Content-Type": "application/json", "X-Pace-Notes": "1" },
  } : {};
  const response = await fetch(path, options);
  const doc = await response.json();
  if (!response.ok) throw new Error(doc.error ? doc.error + ". " + doc.fix : "the panel answered " + response.status);
  return doc;
}
function fault(text) { $("#fault").textContent = text; }
async function load(force) {
  try {
    const doc = await call("/api/state" + (ui.doc && !force ? "?rev=" + ui.doc.rev : ""));
    fault("");
    if (ui.started && doc.started !== ui.started && !document.querySelector("dialog[open]")) { location.reload(); return; }
    if (!ui.started) ui.started = doc.started;
    if (doc.same) {
      ui.doc.now = doc.now;
      ui.doc.telemetry = doc.telemetry;
      ui.fetched = Date.now();
      renderTelemetry();
      return;
    }
    ui.doc = doc;
    ui.fetched = Date.now();
    render();
  } catch (error) {
    fault(error.message || "the panel did not answer");
  }
}
function loop() {
  const wait = ui.doc ? ui.doc.timing.reload_s * 1000 : 3000;
  setTimeout(async () => {
    if (!document.hidden) await load();
    loop();
  }, wait);
}

const UNITS = { metric: { per: 1, far: "km", fast: "km/h", step: 50 }, imperial: { per: 0.621371, far: "mi", fast: "mph", step: 25 } };
const unit = () => UNITS[ui.units];
const far = (metres, digits) => (metres / 1000 * unit().per).toFixed(digits);
const fmtFar = (metres, digits) => far(metres, digits) + " " + unit().far;
const farStep = (x) => [1, 2, 5, 10].find((n) => x(n * 1000 / unit().per) - x(0) >= 36) || 20;
const fmtAir = (c) => (ui.units === "imperial" ? Math.round(c * 1.8 + 32) + "\u00a0\u00b0F" : c.toFixed(1) + "\u00a0\u00b0C").replace("-", "\u2212");
const fmtShort = (metres) => (ui.units === "imperial" ? Math.round(metres * 3.281) + " ft" : Math.round(metres) + " m");
const fmtFast = (kmh) => Math.round(kmh * unit().per) + " " + unit().fast;
function seg(el, options, value, pick, small) {
  el.classList.toggle("small", !!small);
  put(el, ...options.map(([key, label]) => h("button", {
    type: "button", "aria-pressed": String(key === value), text: label, onclick: () => pick(key),
  })));
}
function tip(nodes, x, y) {
  const el = $("#tip");
  if (!nodes) { el.style.display = "none"; return; }
  put(el, ...nodes);
  el.style.display = "block";
  const box = el.getBoundingClientRect();
  el.style.left = Math.max(6, Math.min(x + 14, innerWidth - box.width - 6)) + "px";
  el.style.top = Math.max(6, y + 16 + box.height > innerHeight ? y - box.height - 10 : y + 16) + "px";
}
function countsButton(run) {
  return h("button", { class: "quiet write", type: "button", text: "Counts", title: "Offs, spins, rolls and hits of this run",
    onclick: () => openForm("Offs, spins, rolls and hits", [
      { key: "offs", label: "Offs", type: "number", value: run.offs == null ? "" : String(run.offs) },
      { key: "spins", label: "Spins", type: "number", value: run.spins == null ? "" : String(run.spins) },
      { key: "rolls", label: "Rolls", type: "number", value: run.rolls == null ? "" : String(run.rolls) },
      { key: "hits", label: "Hits", type: "number", value: run.hits == null ? "" : String(run.hits) },
      { key: "note", label: "Note", type: "area", help: "Added to the run's own note." },
    ], (v) => call("/api/runs/" + run.id + "/counts", trimmed(v)), "Save counts") });
}
const setupsOf = (car) => ui.doc.setups.filter((setup) => setup.car === Number(car));
const setupNamed = (id) => (id && ui.doc.setups.find((setup) => setup.id === id)) || null;
const setupTitle = (row) => row.name || "No named setup";
const SLIDING = "Share of the distance with the car over 10 degrees from its direction of travel";
const PRACTICE = "Runs driven later also have more practice behind them.";
// A car's runs of one stage by setup, where it drove that stage with two or more.
function setupsTable(car, stage) {
  const found = ui.doc.by_setup.find((item) => item.car === car && item.stage === stage), day = (at) => fmtWhen(at).replace(/ \d\d:\d\d$/, "");
  if (!found) return null;
  const time = (row, key) => h("td", { class: "n", text: row[key] == null ? "" : fmtMs(row[key]) });
  return h("div", { class: "sectors by-setup" }, h("h3", { text: "Runs by setup" }), h("div", { class: "wrap" }, h("table", {},
    h("tr", {}, h("th", { text: "Setup" }), h("th", { text: "Driven" }), ["Runs", "Clean", "Best", "Median"].map((t) => h("th", { class: "n", text: t })),
      h("th", { class: "n", text: "Sliding", title: SLIDING + ", median of its runs" }), h("th", { class: "n", text: "Top speed" })),
    found.setups.map((row) => h("tr", {}, h("td", { text: setupTitle(row) }),
      h("td", { class: "t", text: day(row.start) + (day(row.start) === day(row.last) ? "" : " to " + day(row.last)) }),
      h("td", { class: "n", text: row.runs + (row.finished < row.runs ? ", " + row.finished + " finished" : "") }),
      h("td", { class: "n", text: row.counted ? row.clean + " of " + row.counted : "" }), time(row, "best_ms"), time(row, "median_ms"),
      h("td", { class: "n", text: row.sliding == null ? "" : Math.round(100 * row.sliding) + " %" }),
      h("td", { class: "n", text: row.top_kmh == null ? "" : fmtFast(row.top_kmh) }))))),
    h("p", { class: "empty", text: "First driven first. " + PRACTICE }));
}
function setupLine(run) {
  const named = setupNamed(run.setup), found = setupsOf(run.car), text = named ? named.name : "No named setup";
  if (!found.length) return null;
  return ui.doc.read_only ? h("small", { class: "sub", text }) : h("button", { class: "sub", type: "button", text, title: "Setup of this run",
    onclick: () => openForm("Setup of this run", [
      { key: "setup", label: "Setup", type: "select", value: run.own_setup == null ? "auto" : run.own_setup || "none",
        options: [["auto", "The one in use at its time"]].concat(found.map((setup) => [setup.id, setup.name]), [["none", "No named setup"]]) },
    ], (v) => call("/api/runs/" + run.id + "/setup", { setup: v.setup }), "Save setup") });
}
const stepLabel = (step) => step.title + (step.status === "active" ? "" : step.status === "done" ? ", done" : ", to do");
function stepButton(run) {
  const named = run.step ? ui.doc.plan.find((step) => step.id === run.step) : null;
  return h("button", { class: "quiet write", type: "button", text: "Step", title: named ? "Plan step: " + named.title : "No plan step",
    onclick: () => openForm("Plan step of this run", [
      { key: "step", label: "Plan step", type: "select", value: run.step || "none", options: [["none", "No step"]]
        .concat(ui.doc.plan.filter((step) => !step.game || step.game === run.game).map((step) => [step.id, stepLabel(step)])) },
    ], (v) => call("/api/runs/" + run.id + "/step", { step: v.step }), "Save step") });
}
function delButton(table, id, after) {
  const button = h("button", { class: "del", type: "button", text: "Delete", title: "Remove this row" });
  let timer = null;
  button.addEventListener("click", async () => {
    if (!button.classList.contains("armed")) {
      button.classList.add("armed");
      button.textContent = "Sure?";
      timer = setTimeout(() => { button.classList.remove("armed"); button.textContent = "Delete"; }, 3000);
      return;
    }
    clearTimeout(timer);
    try {
      await call("/api/delete", { table, id });
      await load(true);
      if (after) await after();
    } catch (error) { fault(error.message); }
  });
  return button;
}
function empty(text, command) {
  return h("p", { class: "empty" }, text, command ? [" From a terminal: ", h("code", { text: command })] : null);
}

function drums(count) {
  const cells = [];
  for (let i = 0; i < count; i++) {
    cells.push(h("span", { class: "drum" + (i === count - 1 ? " last" : "") },
      h("span", { class: "col" }, [...Array(10).keys()].map((n) => h("span", { text: n })))));
    if (i === count - 3) cells.push(h("span", { class: "sep", text: ":" }));
  }
  return h("span", { class: "drums" }, cells);
}
function setDrums(el, seconds, hourDigits) {
  const minutes = Math.floor(seconds / 60);
  if (el.querySelectorAll(".col").length !== hourDigits + 2) put(el, drums(hourDigits + 2));
  const text = pad(Math.floor(minutes / 60), hourDigits) + pad(minutes % 60);
  el.querySelectorAll(".col").forEach((col, i) => { col.style.transform = "translateY(-" + text[i] * 36 + "px)"; });
  el.setAttribute("aria-label", fmtSpan(seconds) + " hours and minutes");
}
function buildBinnacle() {
  put($("#trip"), 
    h("div", { class: "row" }, h("div", { class: "legend" }, "Total", h("small", { text: "h : min" })),
      h("div", { id: "trip-total" }, drums(5))),
    h("div", { class: "row" }, h("div", { class: "legend" }, "7 days", h("small", { text: "h : min" })),
      h("div", { id: "trip-week" }, drums(5))));
  const rows = [["In seat", "lamp-seat"], ["Today", "lamp-today"], ["Last run", "lamp-last"],
    ["Runs", "lamp-runs"], ["Steam counts", "lamp-steam"], ["Telemetry", "lamp-telemetry"]];
  put($("#lamps"), rows.map(([label, id]) => h("div", {}, h("dt", { text: label }), h("dd", { id }))));
}
function renderSeat() {
  const rows = ui.doc.seat.filter(inGame), now = serverNow();
  const total = rows.reduce((sum, row) => sum + seatSeconds(row), 0);
  const week = rows.filter((row) => row.start != null && row.start >= now - 7 * 86400)
    .reduce((sum, row) => sum + seatSeconds(row), 0);
  const hourDigits = Math.max(3, String(Math.floor(total / 3600)).length);
  setDrums($("#trip-total"), total, hourDigits);
  setDrums($("#trip-week"), week, hourDigits);
  const open = rows.filter((row) => row.is_open);
  put($("#lamp-seat"), h("span", { class: "pilot" + (open.length ? " on" : "") }),
    open.length ? [h("b", { text: open.map((row) => gameName(row.game)).join(", ") }), " ",
      h("span", { class: "clock", text: fmtSpan(seatSeconds(open[0])) })] : "no game running");
  const today = seatByDay(rows).get(dayKey(new Date()));
  $("#lamp-today").textContent = fmtSpan(today ? today.total : 0);
}
function renderLamps() {
  const runs = ui.doc.runs.filter(inGame), cars = byId("cars"), stages = byId("stages");
  const last = runs[0];
  put($("#lamp-last"), ...(last ? [h("b", { text: last.finished ? fmtMs(last.time_ms) : "did not finish" }),
    "  " + cars.get(last.car).name + ", " + stages.get(last.stage).name] : ["none yet"]));
  const counted = runs.filter((run) => run.finished && incidents(run) != null);
  const clean = counted.filter((run) => incidents(run) === 0).length;
  const week = runs.filter((run) => run.at >= serverNow() - 7 * 86400).length;
  $("#lamp-runs").textContent = runs.length + " in all, " + week + " in 7 days"
    + (counted.length ? ", " + clean + " of " + counted.length + " counted runs clean" : "");
  const steam = ui.doc.games.filter((g) => inGame({ game: g.id }) && ui.doc.steam[g.id])
    .map((g) => g.name + " " + fmtSpan(ui.doc.steam[g.id].minutes * 60));
  $("#lamp-steam").textContent = steam.join(", ") || "nothing";
  renderTelemetry();
}
// Live strip: each animation frame draws a moment shortly before now, between its game's two samples around it.
const live = { source: null, game: null, hz: 0, el: null, fast: [], slow: [], place: [], about: {}, shown: {}, off: null,
  heard: 0, frame: 0, drawn: 0, lag: null, tally: null, rate: null, course: null, view: null, ramp: null, kmh: 0 };
function buildLive() {
  const gauge = (cls, unit) => h("div", { class: "live-cell " + cls }, h("b", {}), h("span", { text: unit }));
  const bar = (cls, unit) => h("div", { class: "live-cell " + cls }, h("div", { class: "lbar" }, h("i", {})), h("span", { text: unit }));
  put($("#live"),
    h("div", { class: "live-cells" },
      h("div", { class: "live-cell live-id" }, h("b", {}), h("span", {})),
      gauge("live-gear", "gear"), gauge("live-speed", unit().fast), bar("live-rpm", "rpm"),
      h("div", { class: "live-cell live-pedals" }, h("div", { class: "lped" }, h("i", { class: "thr" })),
        h("div", { class: "lped" }, h("i", { class: "brk" })), h("span", { text: "throttle, brake" })),
      gauge("live-clock", "stage time"), bar("live-progress", "of stage")),
    h("div", { class: "live-cell live-course" },
      h("canvas", { role: "img", "aria-label": "Course driven so far, coloured by speed" }),
      h("div", { class: "live-foot" }, h("span", {}), h("button", { type: "button", onclick: () => {
        ui.course = ui.course === "large" ? "small" : "large";
        localStorage.setItem("pn-course", ui.course);
        liveSized();
      } }))));
  const at = (sel) => $("#live " + sel);
  live.el = { id: at(".live-id b"), state: at(".live-id span"), gear: at(".live-gear b"), speed: at(".live-speed b"),
    rpm: at(".live-rpm i"), revs: at(".live-rpm span"), thr: at(".thr"), brk: at(".brk"), clock: at(".live-clock b"),
    stage: at(".live-progress"), progress: at(".live-progress i"), share: at(".live-progress span"),
    course: at(".live-course"), map: at("canvas"), driven: at(".live-course span"), size: at(".live-course button") };
  live.shown = {};
  liveSized();
}
function liveSized() {
  $("#live").classList.toggle("large", ui.course === "large");
  live.el.size.textContent = ui.course === "large" ? "Smaller" : "Larger";
  live.el.size.setAttribute("aria-label", ui.course === "large" ? "Show the course beside the live values" : "Show the course larger, below the live values");
  live.view = null;
}
function liveText(key, text) {
  if (live.shown[key] !== text) { live.shown[key] = text; live.el[key].textContent = text; }
}
function liveBar(key, axis, share) {
  const text = "scale" + axis + "(" + Math.min(1, Math.max(0, share || 0)).toFixed(4) + ")";
  if (live.shown[key] !== text) { live.shown[key] = text; live.el[key].style.transform = text; }
}
function liveAbout() {
  const el = $("#live");
  if (!live.el) buildLive();
  el.hidden = false;
  el.classList.toggle("raw", !live.about.decoded);
  liveText("id", gameName(live.game));
  const status = live.about.status;
  liveText("state", live.about.decoded ? (status && status !== "live" ? status : "live") : "receiving, not decoded");
}
// Keeps a sample, and how late it came after the least delayed one.
function liveHeard(lag, row, rows) {
  const now = performance.now(), late = now - row[0];
  if (lag.t !== null && row[0] < lag.t - 1000) { live.fast.length = live.slow.length = 0; live.off = null; }
  live.off = live.off === null ? late : Math.min(late, live.off + 0.0005 * (now - live.heard));
  live.heard = now;
  const fade = lag.at === null ? 0 : Math.exp((lag.at - now) / 2000), step = lag.t === null ? 0 : row[0] - lag.t;
  lag.late = Math.max(late - live.off, lag.late * fade);
  if (step > 0 && step < 250) lag.gap = Math.max(step, lag.gap * fade);
  lag.t = row[0];
  lag.at = now;
  rows.push(row);
  if (rows.length > 600) rows.splice(0, 300);
  if (!live.frame && !document.hidden) live.frame = requestAnimationFrame(liveFrame);
}
// Two samples around a moment and the share of the way between them. A dry buffer gives its newest sample.
function liveAt(rows, lag, frame, step) {
  const want = lag.gap + lag.late + 2;
  lag.delay = lag.delay === null ? want : lag.delay + (want - lag.delay) * Math.min(1, step / 250);
  const at = frame - live.off - lag.delay;
  while (rows.length > 2 && rows[1][0] <= at) rows.shift();
  const a = rows[0], b = rows[1];
  if (!b || at <= a[0]) return [a, a, 0];
  return at >= b[0] || b[0] - a[0] > 250 ? [b, b, 0] : [a, b, (at - a[0]) / (b[0] - a[0])];
}
function liveFrame(frame) {
  live.frame = 0;
  if (!live.source || document.hidden) return;
  live.frame = requestAnimationFrame(liveFrame);
  const step = live.drawn ? frame - live.drawn : 0;
  live.drawn = frame;
  if (live.fast.length) {
    const [a, b, k] = liveAt(live.fast, live.lag.fast, frame, step), mix = (i) => a[i] + (b[i] - a[i]) * k;
    liveText("gear", (k < 0.5 ? a : b)[5]);
    liveText("speed", String(Math.max(0, Math.round(mix(1) * unit().per))).padStart(3, " "));
    liveBar("rpm", "X", mix(2) / (live.about.max_rpm || 9000));
    liveText("revs", String(Math.round(mix(2) / 10) * 10).padStart(5, " ") + " rpm");
    liveBar("thr", "Y", mix(3));
    liveBar("brk", "Y", mix(4));
    live.kmh = mix(1);
  }
  if (live.course.rows.length) liveCourse(frame, step);
  if (live.slow.length) {
    const [a, b, k] = liveAt(live.slow, live.lag.slow, frame, step);
    // A clock that stands, steps back or jumps ahead is drawn as sent.
    const ran = a[1] != null && b[1] != null && b[1] >= a[1] && b[1] - a[1] <= (b[0] - a[0]) / 500 + 0.05 ? k : 0;
    const clock = a[1] == null ? null : a[1] + (b[1] - a[1]) * ran;
    const share = a[2] == null || b[2] == null ? a[2] : a[2] + (b[2] - a[2]) * ran;
    liveText("clock", clock == null ? "–" : fmtMs(Math.round(clock * 1000)).replace(/\d$/, ""));
    if (live.shown.staged !== (share != null)) { live.shown.staged = share != null; live.el.stage.hidden = share == null; }
    if (share != null) {
      liveBar("progress", "X", share);
      liveText("share", Math.round(100 * share) + " % of stage");
    }
  }
  const tally = live.tally;
  tally.frames += 1;
  if (frame - tally.since >= 1000) {
    const span = (frame - tally.since) / 1000;
    live.rate = tally.since ? { values: Math.round(tally.values / span), frames: Math.round(tally.frames / span) } : null;
    Object.assign(tally, { values: 0, frames: 0, since: frame });
    live.ramp = null;
    if (ui.doc) renderTelemetry();
  }
}
// Course so far: its stretches in four colours by speed against the fastest yet, kept on a second canvas, with the
// car's place drawn over it between its two latest samples. The view moves only when the course leaves it.
function liveCourse(frame, step) {
  const c = live.course, el = live.el, lag = live.lag.place;
  if (!live.view) {
    const ratio = window.devicePixelRatio || 1, w = Math.round(el.map.clientWidth * ratio), high = Math.round(el.map.clientHeight * ratio);
    if (!w || !high) return;
    const layer = document.createElement("canvas");
    Object.assign(el.map, { width: w, height: high });
    Object.assign(layer, { width: w, height: high });
    live.view = { w, h: high - 22 * ratio, ratio, pen: el.map.getContext("2d"), layer, ink: layer.getContext("2d"),
      at: null, aim: null, key: "", rows: 0, dot: "" };
  }
  if (!live.ramp) {
    const style = getComputedStyle(document.documentElement);
    live.ramp = [1, 2, 3, 4].map((level) => style.getPropertyValue("--live-heat-" + level).trim() || "#e87619");
  }
  const v = live.view, rows = c.rows, box = c.box, small = Math.min(v.w, v.h);
  const due = frame - (lag.delay || 0);
  while (c.shown < rows.length && rows[c.shown][3] <= due) c.shown += 1;
  const n = c.shown, fits = (aim) => aim && [box[0] - aim[0], box[1] - aim[0]].every((d) => Math.abs(d) * small / aim[2] < v.w / 2 * 0.94)
    && [box[2] - aim[1], box[3] - aim[1]].every((d) => Math.abs(d) * small / aim[2] < v.h / 2 * 0.94);
  const wide = Math.max(box[1] - box[0], 1), tall = Math.max(box[3] - box[2], 1);
  const need = Math.max(wide * small / v.w, tall * small / v.h, 150);
  if (!fits(v.aim) || need < v.aim[2] / 3) v.aim = [(box[0] + box[1]) / 2, (box[2] + box[3]) / 2, need * 1.35];
  if (!v.at || ui.calm.matches) v.at = v.aim.slice();
  else {
    const ease = Math.min(1, step / 200);
    v.at = v.at.map((value, i) => (Math.abs(v.aim[i] - value) < v.aim[2] * 0.005 ? v.aim[i] : value + (v.aim[i] - value) * ease));
  }
  const [cx, cz, span] = v.at, scale = small / span, X = (x) => v.w / 2 + (x - cx) * scale, Y = (z) => v.h / 2 + (z - cz) * scale;
  const level = (kmh) => Math.min(3, Math.floor(4 * kmh / (c.top + 0.01)));
  const key = [cx, cz, span, Math.round(c.top), unit().far, live.ramp[0]].join(" ");
  const g = v.ink;
  if (key !== v.key || n < v.rows) {
    v.key = key;
    v.rows = 0;
    g.clearRect(0, 0, v.layer.width, v.layer.height);
    g.lineCap = g.lineJoin = "round";
    const metres = 1000 / unit().per, marks = [0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10].map((part) => part * metres);
    const bar = marks.find((mark) => mark * scale >= 34 * v.ratio) || marks[marks.length - 1];
    g.fillStyle = g.strokeStyle = "#99988f";
    g.lineWidth = 1.5 * v.ratio;
    g.beginPath();
    g.moveTo(1 * v.ratio, v.h + 17 * v.ratio);
    g.lineTo(1 * v.ratio + bar * scale, v.h + 17 * v.ratio);
    g.stroke();
    g.font = 11 * v.ratio + "px system-ui, sans-serif";
    g.fillText(+(bar / metres).toFixed(2) + " " + unit().far, 8 * v.ratio + bar * scale, v.h + 21 * v.ratio);
    if (n) {
      g.beginPath();
      g.arc(X(rows[0][0]), Y(rows[0][1]), 3 * v.ratio, 0, 2 * Math.PI);
      g.stroke();
    }
  }
  if (n > v.rows) {
    g.lineWidth = 3 * v.ratio;
    for (let shade = 0; shade < 4; shade++) {
      let open = false;
      g.beginPath();
      for (let i = Math.max(1, v.rows); i < n; i++) {
        if (level(rows[i][2]) !== shade) { open = false; continue; }
        if (!open) g.moveTo(X(rows[i - 1][0]), Y(rows[i - 1][1]));
        g.lineTo(X(rows[i][0]), Y(rows[i][1]));
        open = true;
      }
      g.strokeStyle = live.ramp[shade];
      g.stroke();
    }
    v.rows = n;
    v.dot = "";
  }
  let here = null;
  if (live.place.length) {
    const [a, b, k] = liveAt(live.place, lag, frame, step), jump = Math.hypot(b[1] - a[1], b[2] - a[2]) > 50;
    here = jump ? [b[1], b[2]] : [a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k];
  }
  const dot = here ? X(here[0]).toFixed(1) + " " + Y(here[1]).toFixed(1) + " " + level(live.kmh) : "none";
  if (dot === v.dot) return;
  v.dot = dot;
  const pen = v.pen;
  pen.clearRect(0, 0, v.layer.width, v.layer.height);
  pen.drawImage(v.layer, 0, 0);
  if (here) {
    const tip = n ? rows[n - 1] : here;
    pen.lineCap = "round";
    pen.beginPath();
    pen.moveTo(X(tip[0]), Y(tip[1]));
    pen.lineTo(X(here[0]), Y(here[1]));
    pen.lineWidth = 3 * v.ratio;
    pen.strokeStyle = live.ramp[level(live.kmh)];
    pen.stroke();
    pen.beginPath();
    pen.arc(X(here[0]), Y(here[1]), 4.5 * v.ratio, 0, 2 * Math.PI);
    pen.fillStyle = "#efeee8";
    pen.fill();
    pen.lineWidth = 2 * v.ratio;
    pen.strokeStyle = "#121110";
    pen.stroke();
  }
  liveText("driven", fmtFar(c.metres, 2) + " driven");
}
function liveClose(hide) {
  if (live.source) live.source.close();
  if (live.frame) cancelAnimationFrame(live.frame);
  Object.assign(live, { source: null, rate: null, frame: 0 });
  if (hide) $("#live").hidden = true;
}
function liveOpen(game, hz) {
  const source = new EventSource("/api/live/stream?game=" + encodeURIComponent(game) + "&hz=" + hz);
  const lag = () => ({ late: 0, gap: 0, delay: null, t: null, at: null });
  Object.assign(live, { source, game, hz, fast: [], slow: [], place: [], about: {}, off: null, drawn: 0,
    lag: { fast: lag(), slow: lag(), place: lag() }, tally: { values: 0, frames: 0, since: 0 },
    course: { run: null, rows: [], shown: 0, top: 0, metres: 0, box: null } });
  if (live.view) {
    live.view.pen.clearRect(0, 0, live.view.layer.width, live.view.layer.height);
    liveText("driven", "");
  }
  live.view = null;
  const mine = (work) => (event) => { if (live.source === source) work(JSON.parse(event.data)); };
  source.onmessage = mine((row) => {
    live.tally.values += 1;
    if (row.length > 8) liveHeard(live.lag.place, [row[0], row[8], row[9]], live.place);
    if (row.length > 6) liveHeard(live.lag.slow, [row[0], row[6], row[7]], live.slow);
    liveHeard(live.lag.fast, row, live.fast);
  });
  source.addEventListener("clock", mine((row) => {
    if (row.length > 3) liveHeard(live.lag.place, [row[0], row[3], row[4]], live.place);
    liveHeard(live.lag.slow, row, live.slow);
  }));
  source.addEventListener("course", mine((doc) => {
    const c = live.course, now = performance.now();
    if (doc.run !== c.run || !doc.from) Object.assign(c, { run: doc.run, rows: [], shown: 0, top: 0, box: null });
    if (doc.from !== c.rows.length) return;
    for (const [x, z, kmh] of doc.rows) {
      c.rows.push([x, z, kmh, now]);
      c.top = Math.max(c.top, kmh);
      c.box = c.box ? [Math.min(c.box[0], x), Math.max(c.box[1], x), Math.min(c.box[2], z), Math.max(c.box[3], z)] : [x, x, z, z];
    }
    c.metres = doc.metres;
  }));
  source.addEventListener("meta", mine((about) => { live.about = about; liveAbout(); }));
  source.addEventListener("end", mine(() => liveClose(true)));
  source.onerror = () => { if (live.source === source && source.readyState === 2) liveClose(true); };
}
function liveCheck() {
  const seen = document.hidden ? null : ui.doc.games.find((g) => {
    const t = inGame({ game: g.id }) && ui.doc.telemetry[g.id];
    return t && t.last != null && serverNow() - t.last < 3;
  });
  const hz = ui.doc.timing.live_hz;
  if (live.source && (document.hidden || !inGame({ game: live.game }) || (seen && (seen.id !== live.game || hz !== live.hz)))) {
    liveClose(!document.hidden);
  }
  if (seen && !live.source) liveOpen(seen.id, hz);
  if (!live.source && !document.hidden) $("#live").hidden = true;
}
function renderTelemetry() {
  liveCheck();
  const parts = ui.doc.games.filter((g) => inGame({ game: g.id }) && ui.doc.telemetry[g.id]).map((g) => {
    const t = ui.doc.telemetry[g.id];
    if (t.fault) return g.name + ": " + t.fault;
    const rate = live.game === g.id && live.rate, sends = !!rate || (t.last != null && serverNow() - t.last < 3);
    const state = rate ? rate.values + " values and " + rate.frames + " frames a second"
      : sends ? Math.round(t.rate) + " packets a second" : t.packets ? t.packets + " packets kept" : "nothing received";
    return g.name + ": " + state + (t.bridge && !sends ? ", " + t.bridge : "")
      + (t.faults ? ", " + t.faults + " faults in the service log" : "");
  });
  $("#lamp-telemetry").textContent = parts.join("; ") || "not set up";
}

const HEAT = {
  seat: { title: "Seat time by day", steps: [1, 1800, 3600, 7200],
    labels: ["none", "under 30 min", "30 to 59 min", "1 to 2 h", "2 h or more"] },
  runs: { title: "Runs by day", steps: [1, 3, 6, 10], labels: ["none", "1 or 2", "3 to 5", "6 to 9", "10 or more"] },
};
function renderHeat() {
  const mode = HEAT[ui.heat], box = $("#heat");
  $("#heat-title").textContent = mode.title;
  seg($("#heat-mode"), [["seat", "Seat time"], ["runs", "Runs"]], ui.heat, (key) => {
    ui.heat = key;
    localStorage.setItem("pn-heat", key);
    renderHeat();
  });
  const seat = seatByDay(ui.doc.seat.filter(inGame)), runs = runsByDay(ui.doc.runs.filter(inGame));
  const room = box.clientWidth - 28, left = 34, top = 20, gap = 3;
  const pitch = Math.max(16, Math.min(24, Math.floor((room - left) / 53))), cell = pitch - gap;
  const weeks = Math.max(8, Math.min(53, Math.floor((room - left) / pitch)));
  const today = new Date(), first = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  first.setDate(first.getDate() - first.getDay() - (weeks - 1) * 7);
  const svg = s("svg", { width: left + weeks * pitch, height: top + 7 * pitch, role: "img",
    "aria-label": mode.title + ", one square for each day of the last " + weeks + " weeks" });
  [1, 3, 5].forEach((d) => svg.append(s("text", { x: 0, y: top + d * pitch + 10, text: DAYS[d] })));
  let lastLabel = -3, month = -1;
  for (let w = 0; w < weeks; w++) {
    for (let d = 0; d < 7; d++) {
      const day = new Date(first.getFullYear(), first.getMonth(), first.getDate() + w * 7 + d);
      if (d === 0 && day.getMonth() !== month) {
        month = day.getMonth();
        if (w - lastLabel >= 3) { svg.append(s("text", { x: left + w * pitch, y: 11, text: MONTHS[month] })); lastLabel = w; }
      }
      if (day > today) continue;
      const key = dayKey(day), sat = seat.get(key), count = runs.get(key) || 0;
      const value = ui.heat === "seat" ? (sat ? sat.total : 0) : count;
      const level = mode.steps.filter((step) => value >= step).length;
      const rect = s("rect", { x: left + w * pitch, y: top + d * pitch, width: cell, height: cell, rx: 2,
        fill: "var(--heat-" + level + ")" });
      rect.addEventListener("mousemove", (event) => tip([
        h("div", {}, h("b", { text: fmtDay(day) })),
        h("div", { text: "Seat time " + fmtSpan(sat ? sat.total : 0) }),
        ...Object.entries(sat ? sat.games : {}).map(([g, sec]) => h("div", { text: gameName(g) + " " + fmtSpan(sec) })),
        h("div", { text: count + (count === 1 ? " run" : " runs") }),
      ], event.clientX, event.clientY));
      rect.addEventListener("mouseleave", () => tip(null));
      svg.append(rect);
    }
  }
  put(box, svg, h("div", { class: "heat-legend" }, mode.labels.map((label, i) =>
    h("span", {}, h("i", { style: "background:var(--heat-" + i + ")" }), label))));
  const keys = [...new Set([...seat.keys(), ...runs.keys()])].sort().reverse().slice(0, 60);
  put($("#heat-table .wrap"), keys.length ? h("table", {},
    h("tr", {}, h("th", { text: "Day" }), h("th", { class: "n", text: "Seat time" }), h("th", { class: "n", text: "Runs" })),
    keys.map((key) => h("tr", {}, h("td", { class: "t", text: fmtDay(new Date(key + "T12:00")) }),
      h("td", { class: "n", text: fmtSpan(seat.has(key) ? seat.get(key).total : 0) }),
      h("td", { class: "n", text: runs.get(key) || 0 })))) : empty("No dated seat time or runs yet."));
}

const FILLS = { runs: ["Runs", "run", "runs"], seat: ["Seat time"], changes: ["Setup and rig changes", "change", "changes"], notes: ["Notes", "note", "notes"] };
function pulse(runs, name, fill = "runs") {
  const weeks = 16, cell = 8, pitch = 10, seat = fill === "seat", days = seat ? seatByDay(runs) : runsByDay(runs);
  const steps = seat ? HEAT.seat.steps : fill === "runs" ? HEAT.runs.steps : [1, 2, 3, 5];
  const today = new Date(), first = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  first.setDate(first.getDate() - first.getDay() - (weeks - 1) * 7);
  const svg = s("svg", { width: weeks * pitch - 2, height: 7 * pitch - 2, role: "img",
    "aria-label": FILLS[fill][0] + (fill === "runs" ? " in the " + name : "") + " for each day of the last " + weeks + " weeks" });
  for (let w = 0; w < weeks; w++) {
    for (let d = 0; d < 7; d++) {
      const day = new Date(first.getFullYear(), first.getMonth(), first.getDate() + w * 7 + d);
      if (day > today) continue;
      const found = days.get(dayKey(day)), count = seat ? (found ? found.total : 0) : found || 0;
      const rect = s("rect", { x: w * pitch, y: d * pitch, width: cell, height: cell, rx: 1.5,
        fill: "var(--heat-" + steps.filter((step) => count >= step).length + ")" });
      rect.addEventListener("mousemove", (event) => tip([
        h("div", {}, h("b", { text: fmtDay(day) })),
        h("div", { text: seat ? Math.round(count / 60) + " min in the seat" : count + " " + FILLS[fill][count === 1 ? 1 : 2]
          + (fill === "runs" ? " in the " + name : "") }),
      ], event.clientX, event.clientY));
      rect.addEventListener("mouseleave", () => tip(null));
      svg.append(rect);
    }
  }
  return svg;
}

function picker(el, options, value, pick) {
  el.hidden = options.length < 2;
  put(el, ...options.map(([key, label]) => h("option", { value: key, selected: key === value, text: label })));
  el.onchange = () => pick(Number(el.value));
}
const stageTitle = (stage) => stage.name + (stage.km ? ", " + fmtFar(stage.km * 1000, 2) : "");
function renderProgress() {
  const runs = ui.doc.runs.filter(inGame), cars = byId("cars"), stages = byId("stages"), box = $("#progress");
  if (!runs.length) {
    $("#trace").hidden = true;
    $("#pick-stage").hidden = $("#pick-car").hidden = true;
    put(box, empty("No runs yet. Log one with the button at the top.",
      "pace-notes run add GAME CAR STAGE 8:32.088"));
    return;
  }
  const stageIds = [...new Set(runs.map((run) => run.stage))];
  if (!stageIds.includes(ui.stage)) ui.stage = runs[0].stage;
  const carIds = [...new Set(runs.filter((run) => run.stage === ui.stage).map((run) => run.car))];
  if (!carIds.includes(ui.car) && !(ui.car === 0 && carIds.length > 1)) ui.car = carIds[0];
  const label = (stage) => (ui.game === "all" ? gameName(stage.game) + ": " : "") + stage.name;
  picker($("#pick-stage"), stageIds.map((id) => [id, label(stages.get(id))]), ui.stage, (id) => { ui.stage = id; renderProgress(); });
  picker($("#pick-car"), (carIds.length > 1 ? [[0, "All cars (" + carIds.length + ")"]] : []).concat(carIds.map((id) => [id, cars.get(id).name])),
    ui.car, (id) => { ui.car = id; renderProgress(); });
  const set = runs.filter((run) => run.stage === ui.stage && (ui.car === 0 || run.car === ui.car)).sort((a, b) => a.at - b.at || a.id - b.id);
  if (ui.car === 0) {
    renderCars(box, set, cars, stages.get(ui.stage));
    return;
  }
  const head = h("h3", { text: stageTitle(stages.get(ui.stage)) + ", " + cars.get(ui.car).name });
  const done = set.filter((run) => run.finished), ref = [...set].reverse().find((run) => run.ref_ms != null);
  const traced = ui.doc.traced || {}, lostMs = (run) => (run.finished && traced[run.id] && traced[run.id].lost_s ? traced[run.id].lost_s * 1000 : 0);
  renderTrace(set);
  if (!done.length) {
    put(box, head, empty("No finished run on this stage in this car yet."));
    return;
  }
  const width = Math.max(300, box.clientWidth - 28), height = 230, m = { l: 48, r: 132, t: 16, b: 28 };
  const values = done.map((run) => run.time_ms - lostMs(run)).concat(done.map((run) => run.time_ms), ref ? [ref.ref_ms] : []);
  const low = Math.min(...values), high = Math.max(...values), room = Math.max((high - low) * 0.14, 2000);
  const y = (ms) => m.t + (height - m.t - m.b) * (1 - (ms - (low - room)) / (high - low + 2 * room));
  const x = (i) => set.length === 1 ? (m.l + width - m.r) / 2 : m.l + 14 + (width - m.r - m.l - 28) * i / (set.length - 1);
  const svg = s("svg", { width, height, role: "img", "aria-label": "Stage times of " + set.length + " runs in order" });
  const span = high - low + 2 * room;
  const step = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600].map((sec) => sec * 1000).find((ms) => span / ms <= 5) || 600000;
  for (let tick = Math.ceil((low - room) / step) * step; tick <= high + room; tick += step) {
    svg.append(s("line", { x1: m.l, x2: width - m.r, y1: y(tick), y2: y(tick), stroke: "var(--hair)" }),
      s("text", { x: m.l - 8, y: y(tick) + 4, "text-anchor": "end", text: fmtAxis(tick) }));
  }
  svg.append(s("line", { x1: m.l, x2: width - m.r, y1: height - m.b, y2: height - m.b, stroke: "var(--edge)" }));
  const labels = [];
  if (ref) {
    svg.append(s("line", { x1: m.l, x2: width - m.r, y1: y(ref.ref_ms), y2: y(ref.ref_ms), stroke: "var(--text-muted)",
      "stroke-dasharray": "5 4" }));
    labels.push([y(ref.ref_ms), "reference " + fmtMs(ref.ref_ms)]);
  }
  let best = Infinity, path = "";
  set.forEach((run, i) => {
    if (!run.finished) return;
    if (run.time_ms < best) {
      path += (path ? "H" + x(i) + "V" : "M" + x(i) + ",") + y(run.time_ms);
      best = run.time_ms;
    }
  });
  path += "H" + (width - m.r);
  svg.append(s("path", { d: path, fill: "none", stroke: "var(--text-secondary)", "stroke-width": 2 }));
  labels.push([y(best), "best " + fmtMs(best)]);
  labels.sort((a, b) => a[0] - b[0]);
  if (labels.length === 2 && labels[1][0] - labels[0][0] < 15) labels[1][0] = labels[0][0] + 15;
  labels.forEach(([at, text]) => svg.append(s("text", { class: "ink", x: width - m.r + 8, y: at + 4, text })));
  const ring = s("circle", { r: 9, fill: "none", stroke: "var(--text-primary)", "stroke-width": 1.5, visibility: "hidden" });
  set.forEach((run, i) => {
    const hit = incidents(run), lost = lostMs(run);
    if (lost) {
      const low = y(run.time_ms - lost);
      svg.append(s("line", { x1: x(i), x2: x(i), y1: y(run.time_ms), y2: low, stroke: "var(--text-muted)", "stroke-width": 1.5, "stroke-dasharray": "2 3" }),
        s("line", { x1: x(i) - 5, x2: x(i) + 5, y1: low, y2: low, stroke: "var(--text-muted)", "stroke-width": 2 }));
    }
    if (!run.finished) {
      const cx = x(i), cy = m.t + 8;
      svg.append(s("path", { d: "M" + (cx - 5) + "," + (cy - 5) + "l10,10m0,-10l-10,10", stroke: "var(--text-muted)", "stroke-width": 2 }));
    } else if (hit) {
      svg.append(s("circle", { cx: x(i), cy: y(run.time_ms), r: 4.5, fill: "var(--surface-2)", stroke: "var(--series-1)", "stroke-width": 2.5 }));
    } else {
      svg.append(s("circle", { cx: x(i), cy: y(run.time_ms), r: 5.5, fill: "var(--series-1)", stroke: "var(--surface-2)", "stroke-width": 2 }));
    }
  });
  const open = !$("#trace").hidden;
  set.forEach((run, i) => {
    const shown = open && run.id === ui.trace, other = open && run.id === ui.compare;
    if (shown || other) svg.append(s("circle", { cx: x(i), cy: run.finished ? y(run.time_ms) : m.t + 8, r: 9.5, fill: "none",
      stroke: shown ? "var(--series-1)" : "var(--text-muted)", "stroke-width": 2, "stroke-dasharray": shown ? null : "3 3" }));
  });
  svg.append(ring, s("text", { x: m.l, y: height - 8, text: fmtWhen(set[0].at) }));
  if (set.length > 1) svg.append(s("text", { x: width - m.r, y: height - 8, "text-anchor": "end", text: fmtWhen(set[set.length - 1].at) }));
  const nearest = (event) => {
    const at = event.clientX - svg.getBoundingClientRect().left;
    let i = 0;
    set.forEach((run, k) => { if (Math.abs(x(k) - at) < Math.abs(x(i) - at)) i = k; });
    return i;
  };
  svg.addEventListener("click", (event) => {
    const run = set[nearest(event)];
    if (!traced[run.id] || run.id === ui.trace) return;
    ui.trace = run.id;
    ui.compare = undefined;
    tip(null);
    renderProgress();
  });
  svg.addEventListener("mousemove", (event) => {
    const i = nearest(event), run = set[i], hit = incidents(run);
    svg.style.cursor = traced[run.id] && run.id !== ui.trace ? "pointer" : "default";
    ring.setAttribute("cx", x(i));
    ring.setAttribute("cy", run.finished ? y(run.time_ms) : m.t + 8);
    ring.setAttribute("visibility", "visible");
    tip([
      h("div", {}, h("b", { text: run.finished ? fmtMs(run.time_ms) : "Did not finish" }), "  run " + (i + 1) + " of " + set.length),
      h("div", { text: fmtWhen(run.at) }),
      run.finished && run.time_ms > best ? h("div", { text: "+" + ((run.time_ms - best) / 1000).toFixed(3) + " s to best" }) : null,
      run.finished && run.ref_ms ? h("div", { text: gapText(run) + " to reference" }) : null,
      h("div", { text: hit == null ? "Offs not counted" : (run.offs || 0) + " offs, " + (run.spins || 0) + " spins, " + (run.rolls || 0) + " rolls, " + (run.hits || 0) + " hits" }),
      lostMs(run) ? h("div", { text: "About " + (lostMs(run) / 1000).toFixed(1) + " s lost to them, " + fmtMs(run.time_ms - lostMs(run)) + " without" }) : null,
      setupNamed(run.setup) ? h("div", { text: "Setup: " + setupNamed(run.setup).name }) : null,
      run.focus ? h("div", { text: "Focus: " + run.focus }) : null,
      run.splits && JSON.parse(run.splits).length ? h("div", { text: "Splits " + JSON.parse(run.splits).map(fmtMs).join(", ") }) : null,
      traced[run.id] ? h("div", { text: run.id === ui.trace && open ? "Its trace is shown below" : "Click to show its trace" }) : null,
    ], event.clientX, event.clientY);
  });
  svg.addEventListener("mouseleave", () => { ring.setAttribute("visibility", "hidden"); tip(null); });
  put(box, head, svg, h("div", { class: "heat-legend" },
    h("span", {}, dot(true), "no offs, or not counted"), h("span", {}, dot(false), "with offs, spins, rolls or hits"),
    set.some(lostMs) ? h("span", {}, withoutMark(), "time without them, estimated") : null,
    set.some((run) => !run.finished) ? h("span", { text: "\u00d7 did not finish" }) : null,
    open ? h("span", {}, ringed(true), "trace shown below") : null,
    open && ui.compare ? h("span", {}, ringed(false), "compared with it") : null), setupsTable(ui.car, ui.stage), splitsTable(set));
  fitTables(box);
  fitTables(box);
}
function renderCars(box, set, cars, stage) {
  const traced = ui.doc.traced || {}, by = new Map();
  set.forEach((run) => { if (!by.has(run.car)) by.set(run.car, []); by.get(run.car).push(run); });
  const rows = [...by.entries()].map(([car, mine]) => {
    const done = mine.filter((run) => run.finished), lost = mine.map((run) => (traced[run.id] || {}).lost_s).filter((v) => v != null);
    return { car, mine, done, best: done.length ? done.reduce((a, b) => (b.time_ms < a.time_ms ? b : a)) : null,
      latest: done.length ? done[done.length - 1] : null, lost: lost.length ? lost.reduce((a, b) => a + b, 0) : null };
  }).sort((a, b) => (a.best ? a.best.time_ms : Infinity) - (b.best ? b.best.time_ms : Infinity) || cars.get(a.car).name.localeCompare(cars.get(b.car).name));
  const fastest = rows[0].best ? rows[0].best.time_ms : null;
  const widest = Math.max(1, ...rows.filter((row) => row.best).map((row) => row.best.time_ms - fastest));
  const gap = (row) => {
    if (!row.best) return h("td", { class: "n" });
    const ms = row.best.time_ms - fastest, bar = s("svg", { width: 64, height: 10, "aria-hidden": "true" },
      s("rect", { x: 0, y: 1, width: Math.max(ms ? 2 : 0, 64 * ms / widest), height: 8, rx: 2, fill: "var(--series-1)" }));
    return h("td", { class: "n gap" }, bar, ms ? "+" + (ms / 1000).toFixed(3) + " s, +" + (100 * ms / fastest).toFixed(1) + " %" : "fastest");
  };
  const spark = (done) => {
    const svg = s("svg", { width: 96, height: 22, role: "img", "aria-label": "Best time after each finished run" });
    if (!done.length) return svg;
    const hi = Math.max(...done.map((run) => run.time_ms)), lo = Math.min(...done.map((run) => run.time_ms));
    const x = (i) => (done.length === 1 ? 48 : 3 + 90 * i / (done.length - 1)), y = (ms) => (hi === lo ? 11 : 19 - 16 * (ms - lo) / (hi - lo));
    let best = Infinity, d = "";
    done.forEach((run, i) => {
      if (run.time_ms < best) { d += (d ? "H" + x(i) + "V" : "M" + x(i) + ",") + y(run.time_ms); best = run.time_ms; }
    });
    svg.append(s("path", { d: d + "H" + x(done.length - 1), fill: "none", stroke: "var(--series-1)", "stroke-width": 2 }),
      s("circle", { cx: x(done.length - 1), cy: y(best), r: 2.5, fill: "var(--series-1)" }));
    return svg;
  };
  const cell = (cls, text) => h("td", { class: cls, text: text == null ? "" : text });
  const table = h("table", {}, h("tr", {}, h("th", { text: "Car" }), h("th", { text: "Drive" }),
    ["Runs", "Best", "To fastest", "Latest", "Best so far", "Lost to incidents"].map((t) => h("th", { class: "n", text: t })), h("th", {})),
    rows.map((row) => h("tr", {}, cell("", cars.get(row.car).name), cell("", cars.get(row.car).drive || ""),
      cell("n", row.mine.length + (row.done.length < row.mine.length ? ", " + row.done.length + " finished" : "")),
      cell("n", row.best ? fmtMs(row.best.time_ms) : "did not finish"), gap(row), cell("n", row.latest ? fmtMs(row.latest.time_ms) : ""),
      h("td", { class: "n" }, spark(row.done)), cell("n", row.lost == null ? "" : row.lost.toFixed(1) + " s"),
      h("td", { class: "act" }, h("button", { class: "quiet", type: "button", text: "Chart", title: "This car's runs of the stage",
        onclick: () => { ui.car = row.car; renderProgress(); } })))));
  const bests = rows.map((row) => row.done.filter((run) => traced[run.id]).sort((a, b) => a.time_ms - b.time_ms)[0]).filter(Boolean);
  if (bests.length && !set.some((run) => run.id === ui.trace)) {
    ui.trace = bests[0].id;
    ui.compare = bests.length > 1 ? bests[1].id : undefined;
  }
  renderTrace(set);
  put(box, h("h3", { text: stageTitle(stage) + ", all cars" }), h("div", { class: "wrap" }, table), carSectors(set, cars));
  fitTables(box);
}
function sectorsOf(runs) {
  const found = [];
  runs.forEach((run) => {
    if (!run.finished || !run.splits) return;
    let cut;
    try { cut = JSON.parse(run.splits).map(Number); } catch (error) { return; }
    const marks = [0, ...cut, run.time_ms];
    if (!cut.length || marks.some((value, i) => i && !(value > marks[i - 1]))) return;
    found.push({ run, sectors: marks.slice(1).map((value, i) => value - marks[i]) });
  });
  const sizes = found.map((item) => item.sectors.length), count = (n) => sizes.filter((size) => size === n).length;
  const size = [...new Set(sizes)].sort((a, b) => count(b) - count(a) || b - a)[0];
  const rows = found.filter((item) => item.sectors.length === size);
  return { rows, best: rows.length ? rows[0].sectors.map((_, i) => Math.min(...rows.map((item) => item.sectors[i]))) : [] };
}
function sectorCell(ms, best) {
  return ms === best ? h("td", { class: "n best", text: fmtMs(ms) })
    : h("td", { class: "n behind", title: fmtMs(ms), text: "+" + ((ms - best) / 1000).toFixed(3) });
}
function splitsTable(set) {
  const { rows, best } = sectorsOf(set);
  if (!rows.length) return null;
  const ideal = best.reduce((a, b) => a + b, 0), fastest = Math.min(...rows.map((item) => item.run.time_ms));
  const shown = rows.slice(-10).reverse();
  return h("div", { class: "sectors" }, h("h3", { text: "Sector times" }), h("div", { class: "wrap" }, h("table", {},
    h("tr", {}, h("th", { text: "When" }), best.map((_, i) => h("th", { class: "n", text: "Sector " + (i + 1) })), h("th", { class: "n", text: "Time" })),
    shown.map((item) => h("tr", {}, h("td", { text: fmtWhen(item.run.at) }), item.sectors.map((ms, i) => sectorCell(ms, best[i])),
      h("td", { class: "n" + (item.run.time_ms === fastest ? " best" : ""), text: fmtMs(item.run.time_ms) }))),
    h("tr", { class: "total" }, h("td", { text: "Best sectors" }), best.map((ms) => h("td", { class: "n", text: fmtMs(ms) })),
      h("td", { class: "n", text: fmtMs(ideal) })))),
    h("p", { class: "empty", text: "Best sectors add up to " + fmtMs(ideal) + ", " + ((fastest - ideal) / 1000).toFixed(3)
      + " s under the best run" + (rows.length > shown.length ? ". The table shows the latest " + shown.length + " of " + rows.length + " runs with splits." : ".") }));
}
function carSectors(set, cars) {
  const { rows } = sectorsOf(set), by = new Map();
  rows.forEach((item) => { if (!by.has(item.run.car)) by.set(item.run.car, []); by.get(item.run.car).push(item); });
  if (by.size < 2) return null;
  const lines = [...by.entries()].map(([car, mine]) => {
    const best = mine[0].sectors.map((_, i) => Math.min(...mine.map((item) => item.sectors[i])));
    return { car, best, ideal: best.reduce((a, b) => a + b, 0), fastest: Math.min(...mine.map((item) => item.run.time_ms)) };
  }).sort((a, b) => a.ideal - b.ideal);
  const top = lines[0].best.map((_, i) => Math.min(...lines.map((line) => line.best[i])));
  return h("div", { class: "sectors" }, h("h3", { text: "Best sectors by car" }), h("div", { class: "wrap" }, h("table", {},
    h("tr", {}, h("th", { text: "Car" }), top.map((_, i) => h("th", { class: "n", text: "Sector " + (i + 1) })),
      h("th", { class: "n", text: "Best sectors" }), h("th", { class: "n", text: "Best run" })),
    lines.map((line) => h("tr", {}, h("td", { text: cars.get(line.car).name }), line.best.map((ms, i) => sectorCell(ms, top[i])),
      h("td", { class: "n", text: fmtMs(line.ideal) }), h("td", { class: "n", text: fmtMs(line.fastest) }))))));
}
function withoutMark() {
  return s("svg", { width: 14, height: 20, "aria-hidden": "true" },
    s("line", { x1: 7, x2: 7, y1: 3, y2: 16, stroke: "var(--text-muted)", "stroke-width": 1.5, "stroke-dasharray": "2 3" }),
    s("line", { x1: 2, x2: 12, y1: 17, y2: 17, stroke: "var(--text-muted)", "stroke-width": 2 }));
}
const capital = (text) => text[0].toUpperCase() + text.slice(1);
const nearRow = (rows, metres) => rows.reduce((a, b) => (Math.abs(b[0] - metres) < Math.abs(a[0] - metres) ? b : a));
const wheelCross = ([x, y]) => s("path", { class: "wheel", d: "M" + (x - 6) + "," + (y - 6) + "l12,12m0,-12l-12,12", fill: "none",
  stroke: "var(--text-primary)", "stroke-width": 2.5, "stroke-linecap": "round" });
const kindsText = (item) => item.kinds.join(" and ");
function ringed(shown) {
  return s("svg", { width: 20, height: 20, "aria-hidden": "true" },
    s("circle", { cx: 10, cy: 10, r: 3.5, fill: "var(--series-1)" }),
    s("circle", { cx: 10, cy: 10, r: 8, fill: "none", stroke: shown ? "var(--series-1)" : "var(--text-muted)",
      "stroke-width": 2, "stroke-dasharray": shown ? null : "3 3" }));
}
function paintChoice() {
  const box = h("span", { class: "seg", role: "group", "aria-label": "Colour of the path" });
  seg(box, [["speed", "Speed"], ["slip", "Sliding"]], ui.paint, (key) => {
    ui.paint = key;
    localStorage.setItem("pn-paint", key);
    renderProgress();
  }, true);
  return box;
}
function traceButton(run, against) {
  return h("button", { class: "quiet", type: "button", text: "Trace", onclick: () => {
    ui.stage = run.stage; ui.car = run.car; ui.trace = run.id; ui.compare = against || undefined;
    renderProgress();
    $("#progress").scrollIntoView({ behavior: "smooth", block: "start" });
  } });
}
function renderLookback() {
  const box = $("#lookback"), all = ui.doc.lookback || {};
  const docs = Object.values(all).filter((doc) => doc.sitting && inGame({ game: doc.sitting.game }));
  const doc = docs.sort((a, b) => b.sitting.start - a.sitting.start)[0];
  $("#lookback-title").textContent = doc && doc.sitting.open ? "This sitting" : "Last sitting";
  if (!doc) { put(box, empty("No sitting yet. One opens by itself when a game starts.")); return; }
  const seat = doc.sitting, totals = doc.totals;
  const head = h("h3", { text: fmtWhen(seat.start) + ", " + gameName(seat.game) + ", " + fmtSpan(seat.seconds) + " in the seat"
    + (totals.metres ? ", " + fmtFar(totals.metres, 1) + " on stage" : "") });
  if (!doc.runs.length) { put(box, head, empty("No runs in this sitting.")); return; }
  const cell = (cls, text) => h("td", { class: cls, text: text == null ? "" : text });
  const share = (value) => Math.round(100 * value) + " %";
  const gap = (run) => {
    if (!run.finished) return cell("n", "");
    if (run.gap_ms == null) return cell("n", "first run");
    return h("td", { class: "n turn " + (run.gap_ms < 0 ? "up" : "down"), text: (run.gap_ms < 0 ? "\u2212" : "+")
      + (Math.abs(run.gap_ms) / 1000).toFixed(3) + "\u00a0s" + (run.new_best ? ", new\u00a0best" : "") });
  };
  const strip = (run) => {
    const parts = run.against.sections, reach = Math.max(1, ...parts.map((p) => Math.abs(p.seconds)));
    const wide = Math.min(16, Math.max(6, Math.floor(420 / parts.length))), tall = 44, mid = tall / 2;
    const svg = s("svg", { width: parts.length * wide, height: tall, role: "img",
      "aria-label": "Seconds lost or gained by stretch against run of " + fmtWhen(run.against.at) });
    svg.append(s("line", { x1: 0, x2: parts.length * wide, y1: mid, y2: mid, stroke: "var(--edge)" }));
    parts.forEach((p, i) => {
      const size = Math.max(1, (mid - 2) * Math.abs(p.seconds) / reach);
      const bar = s("rect", { x: i * wide + 1, width: wide - 2, y: p.seconds > 0 ? mid - size : mid, height: size,
        fill: p.seconds > 0 ? "var(--bad)" : "var(--good)" });
      bar.append(s("title", { text: far(p.from, 1) + " to " + fmtFar(p.to, 1) + ": "
        + (p.seconds > 0 ? "+" : "\u2212") + Math.abs(p.seconds).toFixed(1) + " s" }));
      svg.append(bar);
    });
    const worst = parts.reduce((a, b) => (b.seconds > a.seconds ? b : a)), finest = parts.reduce((a, b) => (b.seconds < a.seconds ? b : a));
    const named = (p) => far(p.from, 1) + " to " + fmtFar(p.to, 1) + ", "
      + (p.seconds > 0 ? "+" : "\u2212") + Math.abs(p.seconds).toFixed(1) + " s";
    return h("tr", { class: "against" }, h("td", {}), h("td", { colspan: 13 },
      h("div", { class: "sections said" }, svg, h("span", { text: "Against " + fmtMs(run.against.time_ms) + " of " + fmtWhen(run.against.at)
        + (worst.seconds > 0 ? ". Most lost: " + named(worst) : "") + (finest.seconds < 0 ? ". Most gained: " + named(finest) : "") + "." }))));
  };
  put(box, head, h("div", { class: "wrap" }, h("table", {},
    h("tr", {}, ["When", "Car", "Stage"].map((t) => h("th", { text: t })),
      ["Time", "Against best before", "Top speed", "Median throttle", "Above 90 %", "Brake applications"]
        .map((t) => h("th", { class: "n", text: t })),
      h("th", { class: "n", text: "Sliding", title: SLIDING }),
      ["Pauses", "Stops"].map((t) => h("th", { class: "n", text: t })),
      h("th", { class: "n", text: "Backwards", title: "Times the car went backwards: in reverse gear, or rolling back" }), h("th", {})),
    doc.runs.map((run) => {
      const t = run.trace;
      return [h("tr", {}, cell("t", fmtWhen(run.at)), cell("", run.car_name), cell("", run.stage_name),
        cell("n turn", runTime(run)), gap(run),
        cell("n", t ? fmtFast(t.top_kmh) : ""), cell("n", t ? share(t.median_throttle) : ""),
        cell("n", t ? share(t.full_throttle) : ""), cell("n", t ? t.brake_applications : ""),
        cell("n", t && t.sliding != null ? share(t.sliding) : ""), cell("n", t ? t.pauses : ""), cell("n", t ? t.stops : ""), cell("n", t ? t.reversing : ""), h("td", { class: "act" }, t ? traceButton(run, run.against && run.against.run) : null)),
      run.against && run.against.sections.length ? strip(run) : null];
    }))));
}
function mapText(p, text, size) {
  const left = p[0] + 8 + text.length * 7 > size;
  return s("text", { class: "ink", x: left ? p[0] - 8 : p[0] + 8, y: p[1] < 16 ? p[1] + 16 : p[1] - 6, "text-anchor": left ? "end" : "start", text });
}
const traces = new Map();
async function traceOf(run) {
  const key = [run.id, run.at, run.time_ms, run.created, ((ui.doc.traced || {})[run.id] || {}).lost_s].join(":");
  if (!traces.has(key)) traces.set(key, await call("/api/runs/" + run.id + "/trace"));
  return traces.get(key);
}
function clockAt(rows, metres) {
  let lo = 0, hi = rows.length - 1;
  if (metres <= rows[0][0]) return rows[0][1];
  if (metres >= rows[hi][0]) return null;
  while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (rows[mid][0] <= metres) lo = mid; else hi = mid; }
  const a = rows[lo], b = rows[hi];
  return a[1] + (b[1] - a[1]) * (metres - a[0]) / (b[0] - a[0] || 1);
}
let traceTurn = 0;
async function renderTrace(set) {
  const box = $("#trace"), traced = ui.doc.traced || {}, runs = set.filter((run) => traced[run.id]), turn = ++traceTurn;
  box.hidden = !runs.length;
  if (!runs.length) return;
  if (!runs.some((run) => run.id === ui.trace)) ui.trace = runs[runs.length - 1].id;
  const others = runs.filter((run) => run.id !== ui.trace && run.finished);
  if (ui.compare !== 0 && !others.some((run) => run.id === ui.compare)) {
    ui.compare = others.length ? others.reduce((a, b) => (a.time_ms <= b.time_ms ? a : b)).id : 0;
  }
  const chosen = runs.find((run) => run.id === ui.trace), sameCar = runs.filter((run) => run.car === chosen.car).length;
  const all = ui.traceMode === "all" && sameCar > 1;
  const sig = [ui.trace, ui.compare, ui.units, ui.paint, all, box.clientWidth, runs.map((run) => run.id + ":" + run.time_ms).join()].join("|");
  if (box.dataset.sig === sig) return;
  const modes = h("span", { class: "seg", role: "group", "aria-label": "Runs the trace shows", hidden: sameCar < 2 });
  seg(modes, [["run", "One run"], ["all", "All runs"]], all ? "all" : "run", (key) => { ui.traceMode = key; renderProgress(); }, true);
  if (all) {
    if (await renderAllRuns(box, chosen, modes, turn)) box.dataset.sig = sig;
    return;
  }
  const cars = byId("cars"), multi = new Set(runs.map((run) => run.car)).size > 1;
  const label = (run) => (multi ? cars.get(run.car).name + ", " : "") + fmtWhen(run.at) + ", " + (run.finished ? fmtMs(run.time_ms) : "did not finish");
  const pickA = h("select", { "aria-label": "Run to show" }), pickB = h("select", { "aria-label": "Run to compare with" });
  put(pickA, runs.map((run) => h("option", { value: run.id, selected: run.id === ui.trace, text: label(run) })));
  put(pickB, h("option", { value: 0, selected: !ui.compare, text: "No comparison" }),
    others.map((run) => h("option", { value: run.id, selected: run.id === ui.compare, text: "Against " + label(run) })));
  pickA.hidden = runs.length < 2;
  pickB.hidden = !others.length;
  pickA.onchange = () => { ui.trace = Number(pickA.value); ui.compare = undefined; renderProgress(); };
  pickB.onchange = () => { ui.compare = Number(pickB.value); renderProgress(); };
  let main, other = null;
  try {
    main = await traceOf(runs.find((run) => run.id === ui.trace));
    if (ui.compare) other = await traceOf(runs.find((run) => run.id === ui.compare));
  } catch (error) { fault(error.message); return; }
  if (turn !== traceTurn) return;
  const rows = main.rows, shown = runs.find((run) => run.id === ui.trace), info = traced[ui.trace];
  const end = Math.max(rows[rows.length - 1][0], other ? other.rows[other.rows.length - 1][0] : 0);
  const xs = rows.map((r) => r[8]), zs = rows.map((r) => r[9]), hasMap = xs.every((v) => v != null) && rows.length > 2;
  const room = box.clientWidth - 28, stacked = room < 440;
  const mapSize = stacked ? Math.min(320, room) : Math.max(150, Math.min(300, Math.round(room * 0.28)));
  const width = stacked || !hasMap ? Math.max(260, room) : room - mapSize - 18, m = { l: 44, r: 10 };
  const x = (metres) => m.l + (width - m.l - m.r) * metres / end;
  const angle = (r) => (r.length > 10 ? r[10] : null), hasSlip = rows.some((r) => angle(r) != null);
  const bands = [["Speed, " + unit().fast, 104], ["Throttle above, brake below", 66], ["Steering", 56], ["Gear", 46]]
    .concat(hasSlip ? [["Heading against travel, degrees", 56]] : [])
    .concat(other ? [["Behind (+) or ahead (\u2212) of the other run, s", 60]] : []);
  let top = 6;
  const tops = bands.map(([, height]) => { const at = top; top += height + 22; return at; });
  const height = top + 8, svg = s("svg", { width, height, role: "img", "aria-label": "Trace of the run by distance" });
  const band = (i) => ({ y0: tops[i] + 16, y1: tops[i] + 16 + bands[i][1] });
  bands.forEach(([name], i) => {
    const b = band(i);
    svg.append(s("text", { class: "ink", x: m.l, y: tops[i] + 11, text: name }),
      s("line", { x1: m.l, x2: width - m.r, y1: b.y1, y2: b.y1, stroke: "var(--edge)" }));
  });
  const lost = main.incidents && main.incidents.items.length ? main.incidents : null;
  const lostAt = (metres) => (lost ? lost.items.find((item) => item.from <= metres && metres <= item.to) : null);
  if (lost) {
    lost.items.forEach((item) => svg.append(s("rect", { x: x(item.from), width: Math.max(2, x(item.to) - x(item.from)), y: band(0).y0,
      height: band(bands.length - 1).y1 - band(0).y0, fill: "var(--text-primary)", opacity: 0.08 })));
  }
  const wheels = main.wheels || [], flats = main.flats || [];
  const line = (points, stroke, w) => s("path", { d: "M" + points.map((p) => p[0].toFixed(1) + "," + p[1].toFixed(1)).join("L"),
    fill: "none", stroke, "stroke-width": w, "stroke-linejoin": "round" });
  const tick = (i, value, y, text) => svg.append(s("line", { x1: m.l, x2: width - m.r, y1: y, y2: y, stroke: "var(--hair)" }),
    s("text", { x: m.l - 6, y: y + 4, "text-anchor": "end", text }));
  const fastest = Math.max(info.top_kmh, other ? (ui.doc.traced[ui.compare] || {}).top_kmh || 0 : 0) * unit().per;
  const shownTop = Math.ceil(fastest / unit().step) * unit().step || unit().step, speedTop = shownTop / unit().per;
  const b0 = band(0), ySpeed = (v) => b0.y1 - (b0.y1 - b0.y0) * v / speedTop;
  for (let v = unit().step; v <= shownTop; v += unit().step) tick(0, v, ySpeed(v / unit().per), v);
  if (other) {
    const theirs = line(other.rows.map((r) => [x(r[0]), ySpeed(r[2])]), "var(--text-muted)", 1.5);
    theirs.setAttribute("stroke-dasharray", "5 3");
    svg.append(theirs);
  }
  svg.append(line(rows.map((r) => [x(r[0]), ySpeed(r[2])]), "var(--series-1)", 2));
  if (lost || wheels.length || flats.length) {
    const ends = [], labels = (lost ? lost.items : []).map((item) => [item.metres, kindsText(item) + ", " + item.seconds.toFixed(1) + " s"])
      .concat(wheels.map((mark) => [mark.metres, mark.wheel + " wheel stopped"]), flats.map((mark) => [mark.metres, mark.wheel + " flat"]));
    labels.sort((a, b) => a[0] - b[0]).forEach(([metres, text]) => {
      const at = x(metres), wide = 6.2 * text.length + 8;
      const left = Math.min(at + 4, width - m.r - wide), free = ends.findIndex((end) => end <= left);
      const row = free >= 0 ? free : ends.length < 6 ? ends.length : ends.indexOf(Math.min(...ends));
      ends[row] = left + wide;
      svg.append(s("line", { x1: at, x2: at, y1: b0.y0, y2: b0.y1, stroke: "var(--text-primary)", "stroke-width": 1.5, "stroke-dasharray": "3 2" }),
        s("text", { class: "ink", x: left, y: b0.y0 + 10 + 13 * row, text }));
    });
  }
  const b1 = band(1), mid = (b1.y0 + b1.y1) / 2, half = (b1.y1 - b1.y0) / 2;
  const area = (col, sign, colour) => s("path", { fill: colour, d: "M" + x(rows[0][0]) + "," + mid
    + rows.map((r) => "L" + x(r[0]).toFixed(1) + "," + (mid - sign * half * r[col]).toFixed(1)).join("")
    + "L" + x(rows[rows.length - 1][0]) + "," + mid + "Z" });
  svg.append(area(3, 1, "var(--good)"), area(4, -1, "var(--bad)"), s("line", { x1: m.l, x2: width - m.r, y1: mid, y2: mid, stroke: "var(--edge)" }));
  const b2 = band(2), midS = (b2.y0 + b2.y1) / 2, lock = Math.max(0.25, ...rows.map((r) => Math.abs(r[5])));
  svg.append(s("line", { x1: m.l, x2: width - m.r, y1: midS, y2: midS, stroke: "var(--hair)" }),
    s("text", { x: m.l - 6, y: b2.y0 + 8, "text-anchor": "end", text: Math.round(100 * lock) + " %" }),
    line(rows.map((r) => [x(r[0]), midS - (b2.y1 - b2.y0) / 2 * r[5] / lock]), "var(--text-primary)", 1.2));
  const b3 = band(3), gearOf = (g) => (g === "R" ? -1 : g === "N" ? 0 : Number(g)), gears = rows.map((r) => gearOf(r[6]));
  const gearTop = Math.max(...gears, 4), yGear = (g) => b3.y1 - (b3.y1 - b3.y0) * Math.max(0, g) / gearTop;
  let steps = "";
  rows.forEach((r, i) => { steps += (i ? "H" + x(r[0]).toFixed(1) + "V" : "M" + x(r[0]).toFixed(1) + ",") + yGear(gears[i]).toFixed(1); });
  svg.append(s("path", { d: steps, fill: "none", stroke: "var(--series-1)", "stroke-width": 2 }));
  [1, gearTop].forEach((g) => svg.append(s("text", { x: m.l - 6, y: yGear(g) + 4, "text-anchor": "end", text: g })));
  let gaps = null;
  if (other) {
    gaps = rows.map((r) => { const t = clockAt(other.rows, r[0]); return t == null ? null : r[1] - t; });
    const real = gaps.filter((g) => g != null), reach = Math.max(1, ...real.map(Math.abs));
    const b4 = band(bands.length - 1), midG = (b4.y0 + b4.y1) / 2, yGap = (g) => midG - (b4.y1 - b4.y0) / 2 * g / reach;
    svg.append(s("line", { x1: m.l, x2: width - m.r, y1: midG, y2: midG, stroke: "var(--edge)" }),
      s("text", { x: m.l - 6, y: b4.y0 + 8, "text-anchor": "end", text: "+" + reach.toFixed(reach < 10 ? 1 : 0) }),
      s("text", { x: m.l - 6, y: b4.y1, "text-anchor": "end", text: "\u2212" + reach.toFixed(reach < 10 ? 1 : 0) }),
      line(rows.map((r, i) => [x(r[0]), gaps[i]]).filter((p) => p[1] != null).map((p) => [p[0], yGap(p[1])]), "var(--series-1)", 2));
  }
  for (let mark = 0; mark * 1000 / unit().per <= end; mark += farStep(x)) {
    svg.append(s("text", { x: x(mark * 1000 / unit().per), y: height - 2, "text-anchor": mark ? "middle" : "start",
      text: mark + (mark ? "" : " " + unit().far) }));
  }
  const cross = s("line", { y1: 16, y2: height - 16, stroke: "var(--text-primary)", "stroke-width": 1, visibility: "hidden" });
  svg.append(cross);
  if (hasSlip) {
    const b = band(4), seen = rows.map(angle).filter((v) => v != null).sort((p, q) => p - q);
    const reach = Math.max(20, Math.ceil(seen[Math.floor(seen.length * 0.98)] / 10) * 10), ySlip = (v) => b.y1 - (b.y1 - b.y0) * Math.min(v, reach) / reach;
    tick(4, 10, ySlip(10), "10\u00b0");
    svg.append(s("text", { x: m.l - 6, y: b.y0 + 8, "text-anchor": "end", text: reach + "\u00b0" }));
    const trail = (list) => {
      let d = "", on = false;
      list.forEach((r) => {
        const v = angle(r);
        if (v == null) { on = false; return; }
        d += (on ? "L" : "M") + x(r[0]).toFixed(1) + "," + ySlip(v).toFixed(1);
        on = true;
      });
      return d;
    };
    if (other && other.rows.some((r) => angle(r) != null)) {
      svg.append(s("path", { d: trail(other.rows), fill: "none", stroke: "var(--text-muted)", "stroke-width": 1.5, "stroke-dasharray": "5 3" }));
    }
    svg.append(s("path", { d: trail(rows), fill: "none", stroke: "var(--series-1)", "stroke-width": 1.5, "stroke-linejoin": "round" }));
  }
  const paint = hasSlip ? ui.paint : "speed", slid = (v) => 1 + (v >= 5) + (v >= 10) + (v >= 20);
  const map = s("svg", { width: mapSize, height: mapSize, role: "img",
    "aria-label": "Path of the run, coloured by " + (paint === "slip" ? "heading against travel" : "speed") });
  const here = s("circle", { r: 5, fill: "var(--text-primary)", stroke: "var(--surface-2)", "stroke-width": 2, visibility: "hidden" });
  let place = null;
  if (hasMap) {
    const minX = Math.min(...xs), maxX = Math.max(...xs), minZ = Math.min(...zs), maxZ = Math.max(...zs);
    const scale = (mapSize - 28) / Math.max(maxX - minX, maxZ - minZ, 1);
    place = (r) => [14 + (r[8] - minX) * scale + (mapSize - 28 - (maxX - minX) * scale) / 2,
      14 + (r[9] - minZ) * scale + (mapSize - 28 - (maxZ - minZ) * scale) / 2];
    for (let i = 1; i < rows.length; i++) {
      const a = place(rows[i - 1]), b = place(rows[i]), level = paint === "slip" ? slid(angle(rows[i]) || 0)
        : 1 + Math.min(3, Math.floor(4 * rows[i][2] / (info.top_kmh + 0.01)));
      map.append(s("line", { x1: a[0], y1: a[1], x2: b[0], y2: b[1], stroke: "var(--heat-" + level + ")", "stroke-width": 3, "stroke-linecap": "round" }));
    }
    if (lost) {
      lost.items.forEach((item) => {
        const p = place(rows.reduce((a, b) => (Math.abs(b[0] - item.metres) < Math.abs(a[0] - item.metres) ? b : a)));
        map.append(s("circle", { cx: p[0], cy: p[1], r: 7, fill: "none", stroke: "var(--text-primary)", "stroke-width": 2 }));
      });
    }
    wheels.concat(flats).forEach((mark) => map.append(wheelCross(place(nearRow(rows, mark.metres)))));
    const a = place(rows[0]), z = place(rows[rows.length - 1]);
    map.append(s("circle", { cx: a[0], cy: a[1], r: 4, fill: "var(--text-primary)" }), mapText(a, "start", mapSize),
      s("rect", { x: z[0] - 4, y: z[1] - 4, width: 8, height: 8, fill: "var(--text-primary)" }),
      mapText(z, shown.finished ? "finish" : "left", mapSize), here);
  }
  const facts = fmtFar(info.metres, 2) + ", top " + fmtFast(info.top_kmh) + ", " + info.pauses + (info.pauses === 1 ? " pause, " : " pauses, ")
    + info.stops + (info.stops === 1 ? " stop" : " stops") + ". Median throttle " + Math.round(100 * main.median_throttle) + " %, above 90 % for "
    + Math.round(100 * main.full_throttle) + " % of the distance, coasting for " + Math.round(100 * main.coasting) + " %, "
    + main.brake_applications + " brake applications."
    + (main.reversing ? " Went backwards " + (main.reversing === 1 ? "once" : main.reversing === 2 ? "twice" : main.reversing + " times")
      + ", " + fmtShort(main.reverse_m) + " in all." : "")
    + (main.sliding != null ? " Heading over 10\u00b0 from travel for " + Math.round(100 * main.sliding) + " % of the distance, median "
      + main.median_slip.toFixed(1) + "\u00b0." : "")
    + (lost ? " Incidents cost about " + lost.seconds.toFixed(1) + " s against "
      + (lost.against ? "the run of " + fmtWhen(lost.against.at) + ", " + fmtMs(lost.against.time_ms) : "the speed before each one") + ": "
      + lost.items.map((item) => item.seconds.toFixed(1) + " s for the " + kindsText(item) + " at " + fmtFar(item.metres, 2)).join(", ") + "." : "")
    + wheels.map((mark) => " " + capital(mark.wheel) + " wheel stopped turning at " + fmtFar(mark.metres, 2) + " and dragged for "
      + fmtFar(mark.to - mark.metres, 2) + ".").join("")
    + flats.map((mark) => " " + capital(mark.wheel) + " tyre looked flat from " + fmtFar(mark.metres, 2) + " to " + fmtFar(mark.to, 2) + ".").join("");
  const readout = h("div", { class: "readout", text: "\u00a0" });
  const at = (event) => {
    const metres = Math.max(0, Math.min(end, (event.clientX - svg.getBoundingClientRect().left - m.l) / (width - m.l - m.r) * end));
    let i = 0;
    rows.forEach((r, k) => { if (Math.abs(r[0] - metres) < Math.abs(rows[i][0] - metres)) i = k; });
    const r = rows[i];
    cross.setAttribute("x1", x(r[0])); cross.setAttribute("x2", x(r[0])); cross.setAttribute("visibility", "visible");
    if (place) { const p = place(r); here.setAttribute("cx", p[0]); here.setAttribute("cy", p[1]); here.setAttribute("visibility", "visible"); }
    readout.textContent = fmtFar(r[0], 2) + ", " + fmtMs(Math.round(r[1] * 1000)) + ", " + fmtFast(r[2]) + ", gear " + r[6] + ", "
      + r[7] + " rpm, throttle " + Math.round(100 * r[3]) + " %, brake " + Math.round(100 * r[4]) + " %, steering " + Math.round(100 * r[5]) + " %"
      + (angle(r) != null ? ", heading " + Math.round(angle(r)) + "\u00b0 from travel" : "")
      + (gaps && gaps[i] != null ? ", " + (gaps[i] >= 0 ? "+" : "\u2212") + Math.abs(gaps[i]).toFixed(2) + " s against the other run" : "")
      + (lostAt(r[0]) ? ", in the " + kindsText(lostAt(r[0])) + " that cost " + lostAt(r[0]).seconds.toFixed(1) + " s" : "");
  };
  svg.addEventListener("mousemove", at);
  svg.addEventListener("mouseleave", () => { cross.setAttribute("visibility", "hidden"); here.setAttribute("visibility", "hidden"); readout.textContent = "\u00a0"; });
  put(box, h("h3", { class: "trace-head" }, "Run trace", modes, pickA, pickB), h("p", { class: "empty", text: facts }), readout,
    h("div", { class: "trace-body" + (stacked ? " stacked" : "") }, svg, hasMap ? h("div", {}, map, h("div", { class: "heat-legend" },
      h("span", { text: paint === "slip" ? "under 5\u00b0" : "slower" }),
      [1, 2, 3, 4].map((level) => h("i", { style: "background:var(--heat-" + level + ")" })), h("span", { text: paint === "slip" ? "20\u00b0 or more" : "faster" })),
      hasSlip ? paintChoice() : null) : null),
    h("div", { class: "heat-legend" }, h("span", {}, h("i", { style: "background:var(--series-1)" }), "this run"),
      other ? h("span", {}, h("i", { style: "background:var(--text-muted)" }), "the other run") : null,
      h("span", {}, h("i", { style: "background:var(--good)" }), "throttle"), h("span", {}, h("i", { style: "background:var(--bad)" }), "brake"),
      lost ? h("span", {}, h("i", { class: "shade" }), "stretch an incident cost") : null,
      wheels.length + flats.length && hasMap ? h("span", { class: "cross", text: "cross on the map: a wheel stopped turning or a tyre went flat" }) : null));
  box.dataset.sig = sig;
}
const heats = new Map();
async function heatOf(run) {
  const key = [run.stage, run.car, ui.doc.rev].join(":");
  if (!heats.has(key)) {
    heats.clear();
    heats.set(key, await call("/api/heat?stage=" + run.stage + "&car=" + run.car));
  }
  return heats.get(key);
}
async function renderAllRuns(box, run, modes, turn) {
  let heat, best;
  try {
    heat = await heatOf(run);
    best = heat.best_run ? await traceOf(ui.doc.runs.find((one) => one.id === heat.best_run)) : null;
  } catch (error) {
    fault(error.message);
    ui.traceMode = "run";
    setTimeout(renderProgress);
    return false;
  }
  if (turn !== traceTurn) return false;
  const parts = heat.stretches, head = h("h3", { class: "trace-head" }, "Run trace", modes);
  if (!parts.length || !best) {
    put(box, head, empty("This needs two traces that cover the same stretch, one of them from a finished run."));
    return true;
  }
  const rows = best.rows, end = parts[parts.length - 1].to, loss = parts.map((part) => (part.best == null ? 0 : Math.max(0, part.typical - part.best)));
  const most = Math.max(0.1, ...loss), level = (i) => (i < loss.length && parts[i].best != null ? 1 + Math.min(3, Math.floor(4 * loss[i] / (most + 1e-9))) : 0);
  const xs = rows.map((r) => r[8]), zs = rows.map((r) => r[9]), hasMap = xs.every((v) => v != null) && rows.length > 2;
  const room = box.clientWidth - 28, stacked = room < 440;
  const mapSize = stacked ? Math.min(320, room) : Math.max(150, Math.min(300, Math.round(room * 0.28)));
  const width = stacked || !hasMap ? Math.max(260, room) : room - mapSize - 18, m = { l: 44, r: 10 };
  const x = (metres) => m.l + (width - m.l - m.r) * metres / end;
  const slipped = parts.some((part) => part.slip != null);
  const b0 = { y0: 22, y1: 132 }, b1 = { y0: 170, y1: 260 }, b2 = { y0: 298, y1: 358 }, height = slipped ? 384 : 286;
  const svg = s("svg", { width, height, role: "img", "aria-label": "Seconds to gain in each stretch, over every run with a trace" });
  const rule = (y, text) => svg.append(s("line", { x1: m.l, x2: width - m.r, y1: y, y2: y, stroke: "var(--hair)" }),
    s("text", { x: m.l - 6, y: y + 4, "text-anchor": "end", text }));
  svg.append(s("text", { class: "ink", x: m.l, y: 12, text: "Seconds to gain in each " + heat.size + " m: typical time against best" }),
    s("text", { class: "ink", x: m.l, y: b1.y0 - 10, text: "Speed of the best run, " + unit().fast }));
  [0.5, 1].forEach((share) => rule(b0.y1 - (b0.y1 - b0.y0) * share, (most * share).toFixed(1)));
  parts.forEach((part, i) => {
    if (part.best == null) return;
    const tall = Math.max(1, (b0.y1 - b0.y0) * loss[i] / most);
    svg.append(s("rect", { x: x(part.from) + 0.5, width: Math.max(1, x(part.to) - x(part.from) - 1), y: b0.y1 - tall, height: tall,
      fill: "var(--heat-" + level(i) + ")" }));
  });
  svg.append(s("line", { x1: m.l, x2: width - m.r, y1: b0.y1, y2: b0.y1, stroke: "var(--edge)" }),
    s("line", { x1: m.l, x2: width - m.r, y1: b1.y1, y2: b1.y1, stroke: "var(--edge)" }));
  const fastest = Math.max(...rows.map((r) => r[2])) * unit().per, shownTop = Math.ceil(fastest / unit().step) * unit().step || unit().step;
  const ySpeed = (kmh) => b1.y1 - (b1.y1 - b1.y0) * kmh * unit().per / shownTop;
  for (let v = unit().step; v <= shownTop; v += unit().step) rule(ySpeed(v / unit().per), v);
  svg.append(s("path", { d: "M" + rows.filter((r) => r[0] <= end).map((r) => x(r[0]).toFixed(1) + "," + ySpeed(r[2]).toFixed(1)).join("L"),
    fill: "none", stroke: "var(--text-primary)", "stroke-width": 1.5, "stroke-linejoin": "round" }));
  const reach = slipped ? Math.max(20, Math.ceil(Math.max(...parts.map((part) => part.slip || 0)) / 10) * 10) : 0;
  if (slipped) {
    const ySlip = (v) => b2.y1 - (b2.y1 - b2.y0) * Math.min(v, reach) / reach;
    svg.append(s("text", { class: "ink", x: m.l, y: b2.y0 - 10, text: "Median heading against travel, degrees" }));
    rule(ySlip(10), "10\u00b0");
    svg.append(s("text", { x: m.l - 6, y: b2.y0 + 8, "text-anchor": "end", text: reach + "\u00b0" }));
    parts.forEach((part) => {
      if (part.slip == null) return;
      const top = ySlip(part.slip);
      svg.append(s("rect", { x: x(part.from) + 0.5, width: Math.max(1, x(part.to) - x(part.from) - 1), y: top, height: b2.y1 - top,
        fill: part.slip >= 10 ? "var(--text-primary)" : "var(--text-muted)" }));
    });
    svg.append(s("line", { x1: m.l, x2: width - m.r, y1: b2.y1, y2: b2.y1, stroke: "var(--edge)" }));
  }
  for (let mark = 0; mark * 1000 / unit().per <= end; mark += farStep(x)) {
    svg.append(s("text", { x: x(mark * 1000 / unit().per), y: height - 6, "text-anchor": mark ? "middle" : "start",
      text: mark + (mark ? "" : " " + unit().far) }));
  }
  const cross = s("rect", { y: b0.y0 - 4, height: (slipped ? b2.y1 : b1.y1) - b0.y0 + 4, fill: "var(--text-primary)", opacity: 0.12, visibility: "hidden" });
  svg.append(cross);
  const map = s("svg", { width: mapSize, height: mapSize, role: "img", "aria-label": "Path of the stage, coloured by seconds to gain" });
  const here = s("circle", { r: 5, fill: "var(--text-primary)", stroke: "var(--surface-2)", "stroke-width": 2, visibility: "hidden" });
  let place = null;
  if (hasMap) {
    const minX = Math.min(...xs), maxX = Math.max(...xs), minZ = Math.min(...zs), maxZ = Math.max(...zs);
    const scale = (mapSize - 28) / Math.max(maxX - minX, maxZ - minZ, 1);
    place = (r) => [14 + (r[8] - minX) * scale + (mapSize - 28 - (maxX - minX) * scale) / 2,
      14 + (r[9] - minZ) * scale + (mapSize - 28 - (maxZ - minZ) * scale) / 2];
    for (let i = 1; i < rows.length; i++) {
      const a = place(rows[i - 1]), b = place(rows[i]), step = level(Math.floor(rows[i][0] / heat.size));
      map.append(s("line", { x1: a[0], y1: a[1], x2: b[0], y2: b[1], stroke: step ? "var(--heat-" + step + ")" : "var(--edge)",
        "stroke-width": 2 + step, "stroke-linecap": "round" }));
    }
    parts.forEach((part) => {
      if (part.slip == null || part.slip < 10) return;
      const middle = (part.from + part.to) / 2, near = rows.reduce((p, q) => (Math.abs(q[0] - middle) < Math.abs(p[0] - middle) ? q : p));
      const p = place(near);
      map.append(s("circle", { cx: p[0], cy: p[1], r: Math.min(9, 3 + (part.slip - 10) / 3), fill: "none", stroke: "var(--text-primary)",
        "stroke-width": 1.5 }));
    });
    heat.wheels.concat(heat.flats).forEach((mark) => map.append(wheelCross(place(nearRow(rows, mark.metres)))));
    const a = place(rows[0]), z = place(rows[rows.length - 1]);
    map.append(s("circle", { cx: a[0], cy: a[1], r: 4, fill: "var(--text-primary)" }), mapText(a, "start", mapSize),
      s("rect", { x: z[0] - 4, y: z[1] - 4, width: 8, height: 8, fill: "var(--text-primary)" }),
      mapText(z, "finish", mapSize), here);
  }
  const named = (i) => far(parts[i].from, 1) + " to " + fmtFar(parts[i].to, 1);
  const sliding = parts.map((part, i) => [part.slip, i]).filter(([angle]) => angle != null && angle >= 10).sort((p, q) => q[0] - p[0]).slice(0, 3);
  const worst = loss.map((seconds, i) => [seconds, i]).sort((a, b) => b[0] - a[0]).slice(0, 3).filter(([seconds]) => seconds >= 0.05);
  const facts = heat.runs + " runs with a trace on this stage in this car, " + heat.finished + " finished. Best " + fmtMs(heat.best_ms) + "."
    + (heat.gain_ms != null ? " Best times through every stretch add up to " + fmtMs(heat.best_ms - heat.gain_ms) + ", "
      + (heat.gain_ms / 1000).toFixed(1) + " s under that." : "")
    + (worst.length ? " Most to gain: " + worst.map(([seconds, i]) => named(i) + " (" + seconds.toFixed(1) + " s)").join(", ") + "." : "")
    + (sliding.length ? " Most sliding: " + sliding.map(([angle, i]) => named(i) + " (" + Math.round(angle) + "\u00b0)").join(", ") + "." : "")
    + (heat.wheels.length ? " Wheels stopped turning at " + heat.wheels.map((mark) => fmtFar(mark.metres, 1) + " (" + mark.wheel + ")").join(", ") + "." : "")
    + (heat.flats.length ? " Tyres looked flat from " + heat.flats.map((mark) => fmtFar(mark.metres, 1) + " (" + mark.wheel + ")").join(", ") + "." : "");
  const readout = h("div", { class: "readout", text: "\u00a0" });
  svg.addEventListener("mousemove", (event) => {
    const metres = (event.clientX - svg.getBoundingClientRect().left - m.l) / (width - m.l - m.r) * end;
    const i = Math.max(0, Math.min(parts.length - 1, Math.floor(metres / heat.size))), part = parts[i];
    cross.setAttribute("x", x(part.from)); cross.setAttribute("width", x(part.to) - x(part.from)); cross.setAttribute("visibility", "visible");
    if (place) {
      const middle = (part.from + part.to) / 2, near = rows.reduce((a, b) => (Math.abs(b[0] - middle) < Math.abs(a[0] - middle) ? b : a));
      const p = place(near);
      here.setAttribute("cx", p[0]); here.setAttribute("cy", p[1]); here.setAttribute("visibility", "visible");
    }
    readout.textContent = part.best == null ? named(i) + ": fewer than two runs cover this stretch"
      : named(i) + ": best " + part.best.toFixed(2) + " s, typical " + part.typical.toFixed(2) + " s over "
      + part.runs + " runs, " + loss[i].toFixed(2) + " s to gain" + (part.slip != null ? ", median heading " + Math.round(part.slip) + "\u00b0 from travel" : "");
  });
  svg.addEventListener("mouseleave", () => { cross.setAttribute("visibility", "hidden"); here.setAttribute("visibility", "hidden"); readout.textContent = "\u00a0"; });
  const scale = h("div", { class: "heat-legend" }, h("span", { text: "less to gain" }),
    [1, 2, 3, 4].map((step) => h("i", { style: "background:var(--heat-" + step + ")" })), h("span", { text: "more to gain" }),
    slipped && hasMap ? h("span", { class: "ring", text: "ring: median heading 10\u00b0 or more from travel" }) : null,
    heat.wheels.length + heat.flats.length && hasMap ? h("span", { class: "cross", text: "cross: a wheel stopped turning or a tyre went flat" }) : null);
  put(box, head, h("p", { class: "empty", text: facts }), readout,
    h("div", { class: "trace-body" + (stacked ? " stacked" : "") }, svg, hasMap ? h("div", {}, map, scale) : scale));
  return true;
}

function dot(solid) {
  const svg = s("svg", { width: 14, height: 14 });
  svg.append(s("circle", { cx: 7, cy: 7, r: solid ? 5.5 : 4.5, fill: solid ? "var(--series-1)" : "var(--surface-2)",
    stroke: "var(--series-1)", "stroke-width": solid ? 0 : 2.5 }));
  return svg;
}
function gapText(run) {
  const gap = (run.time_ms - run.ref_ms) / run.ref_ms * 100;
  return (gap >= 0 ? "+" : "\u2212") + Math.abs(gap).toFixed(1) + " %";
}
function renderRuns() {
  const all = ui.doc.runs.filter(inGame), cars = byId("cars"), stages = byId("stages"), table = $("#runs");
  if (!all.length) { put(table); return; }
  const rows = ui.allRuns ? all : all.slice(0, 20);
  const cell = (cls, text) => h("td", { class: cls, text: text == null ? "" : text });
  put(table, 
    h("tr", {}, ["When", "Car", "Stage"].map((t) => h("th", { text: t })), h("th", { class: "n", text: "Time" }),
      h("th", { class: "n", text: "To reference" }), h("th", { class: "n", text: "Place" }),
      h("th", { class: "n", title: "Offs, spins, rolls, hits", text: "Off / spin / roll / hit" }),
      h("th", { text: "Assists and gears" }),
      h("th", { title: "Conditions as entered, weather and time of day from the game's save, and air temperature at the start from telemetry", text: "Conditions" }), h("th", {})),
    rows.map((run) => {
      const note = [run.source === "save" && !run.note ? "From the save" : null, run.focus, run.note].filter(Boolean).join(". ");
      return [h("tr", { class: note ? "more" : null },
      cell("t", fmtWhen(run.at)), h("td", {}, cars.get(run.car).name, setupLine(run)),
      cell("", (ui.game === "all" ? run.game + ": " : "") + stages.get(run.stage).name),
      cell("n", runTime(run)),
      cell("n", run.finished && run.ref_ms ? gapText(run) : ""),
      cell("n", run.position ? run.position + (run.field ? " of " + run.field : "") : ""),
      cell("n", incidents(run) == null ? "" : [run.offs, run.spins, run.rolls, run.hits].map((n) => n == null ? "\u2013" : n).join(" / ")),
      cell("", [run.abs && "ABS " + run.abs, run.tcs && "TCS " + run.tcs, run.gears].filter(Boolean).join(", ")),
      cell("", [run.conditions, weatherText(run.weather), run.air_c == null ? null : "air\u00a0" + fmtAir(run.air_c)].filter(Boolean).join(", ")),
      h("td", { class: "act" }, (ui.doc.traced || {})[run.id] ? traceButton(run) : null, countsButton(run), stepButton(run), delButton("runs", run.id))),
      note ? h("tr", { class: "under" }, h("td", {}), h("td", { colspan: 9 }, h("div", { class: "said", text: note }))) : null];
    }),
    all.length > rows.length ? h("tr", {}, h("td", { colspan: 10 }, h("button", { type: "button",
      text: "Show all " + all.length + " runs", onclick: () => { ui.allRuns = true; renderRuns(); fitTables(); } }))) : null);
}

// Runs that fill a plan step's calendar. A step without a car or stage counts the runs that name it once any do, else
// the runs of its game. Other steps count the runs of their car and stage, and the runs that name them. Null for a
// step that names nothing and that no run names.
function stepRuns(item) {
  const which = item.which ? JSON.parse(item.which) : {}, own = !item.car && !which.stage;
  const named = ui.doc.runs.some((run) => run.step === item.id), filtered = !(own && named) && (item.game || item.car || which.stage);
  if (!filtered && !named) return null;
  return ui.doc.runs.filter((run) => (run.step === item.id || (filtered && (!item.game || run.game === item.game)
    && (!item.car || run.car === item.car) && (!which.stage || run.stage === which.stage))) && (which.runs !== "finished" || run.finished)
    && (which.runs !== "clean" || (run.finished && incidents(run) === 0))
    && (!which.under_ms || (run.finished && run.time_ms < which.under_ms)) && (which.since !== "added" || run.at >= item.created));
}
// What fills a plan step's calendar: its source and that source's rows, or null for a runs step that names nothing.
function stepFill(item) {
  const which = item.which ? JSON.parse(item.which) : {}, fill = which.fill || "runs";
  const since = which.since === "added" ? item.created : -Infinity, fits = (row) => !item.game || !row.game || row.game === item.game;
  if (fill === "runs") {
    const runs = stepRuns(item);
    return runs && { fill, rows: runs };
  }
  if (fill === "seat") return { fill, rows: ui.doc.seat.filter((row) => row.start != null && fits(row) && row.start + seatSeconds(row) >= since) };
  if (fill === "changes") {
    return { fill, rows: ui.doc.changes.filter((row) => fits(row) && (!which.kind || row.kind === which.kind)
      && (!item.car || !row.car || row.car === item.car) && row.at >= since) };
  }
  return { fill, rows: ui.doc.notes.filter((row) => fits(row) && row.at >= since) };
}
function stepSummary(filled) {
  const rows = filled.rows, last = (at) => ", last on " + fmtWhen(at).replace(/ \d\d:\d\d$/, "");
  if (filled.fill === "seat") {
    const seconds = rows.reduce((a, row) => a + seatSeconds(row), 0), latest = Math.max(...rows.map((row) => row.start));
    return rows.length ? Math.floor(seconds / 3600) + " h " + Math.floor(seconds % 3600 / 60) + " min in the seat over " + rows.length + (rows.length === 1 ? " sitting" : " sittings") + last(latest)
      : "No seat time yet";
  }
  if (!rows.length) return "No " + FILLS[filled.fill][2] + " yet";
  const latest = Math.max(...rows.map((row) => row.at));
  return rows.length + " " + FILLS[filled.fill][rows.length === 1 ? 1 : 2]
    + (filled.fill === "changes" ? ", " + rows.filter((row) => row.verdict).length + " with a verdict" : "") + last(latest);
}
function stepRunsText(item, cars, stages) {
  const which = item.which ? JSON.parse(item.which) : {}, own = !item.car && !which.stage;
  if (which.fill && which.fill !== "runs") {
    return "Counts " + (which.fill === "seat" ? "seat time" : which.fill === "notes" ? "notes"
      : (which.kind ? which.kind + " changes" : "setup and rig changes") + (item.car ? " of the " + cars.get(item.car).name : ""))
      + (item.game ? " of " + gameName(item.game) : "") + (which.since === "added" ? ", since this step was added" : "");
  }
  const named = ui.doc.runs.some((run) => run.step === item.id), filtered = !(own && named) && (item.game || item.car || which.stage);
  return "Counts " + ({ finished: "finished runs", clean: "clean runs" }[which.runs] || "runs")
    + (filtered ? "" : " that name this step")
    + (!filtered ? "" : item.car ? " in the " + cars.get(item.car).name : item.game ? " of " + gameName(item.game) : "")
    + (which.stage ? " on " + stages.get(which.stage).name : "") + (filtered && named ? ", and runs that name this step" : "")
    + (which.under_ms ? ", under " + fmtMs(which.under_ms) : "") + (which.since === "added" ? ", since this step was added" : "");
}
function runsButton(item) {
  const which = item.which ? JSON.parse(item.which) : {};
  const runsOnly = (v) => v.fill === "runs";
  return h("button", { type: "button", class: "write", title: "What fills this step's calendar", text: "Calendar", onclick: () => openForm("What fills this step's calendar", [
    { key: "fill", label: "Calendar of", type: "select", value: which.fill || "runs", options: Object.entries(FILLS).map(([key, words]) => [key, words[0]]) },
    { key: "kind", label: "Changes", type: "select", value: which.kind || "", options: [["", "Setup and rig"], ["setup", "Setup"], ["rig", "Rig"]],
      show: (v) => v.fill === "changes" },
    { key: "game", label: "Game", type: "select", options: gameOptions(true), value: item.game || "" },
    { key: "car", label: "Car", type: "select", options: carOptions([["", "Any car"]]), value: item.car || "", show: (v) => v.game !== "" },
    { key: "stage", label: "Stage", type: "select", value: which.stage || "", show: (v) => runsOnly(v) && v.game !== "",
      options: (v) => [["", "Any stage"]].concat(ui.doc.stages.filter((one) => one.game === v.game).map((one) => [one.id, one.name])) },
    { key: "runs", label: "Runs", type: "select", value: which.runs || "all", show: runsOnly,
      options: [["all", "Every run"], ["finished", "Finished runs"], ["clean", "Clean runs: finished, no offs, spins, rolls or hits"]] },
    { key: "under", label: "Faster than", help: "A stage time such as 4:10.000. Empty means any time.", value: which.under_ms ? fmtMs(which.under_ms) : "", show: runsOnly },
    { key: "since", label: "Since", type: "select", value: which.since || "any", options: [["any", "Any time"], ["added", "This step was added"]] },
  ], (v) => call("/api/plan/" + item.id, { game: v.game, car: v.game ? v.car : "", which: { fill: v.fill, kind: v.fill === "changes" ? v.kind : "",
    stage: v.game && runsOnly(v) ? v.stage : "", runs: runsOnly(v) ? v.runs : "all", under: runsOnly(v) ? v.under : "", since: v.since } }), "Save") });
}
function renderPlan() {
  const items = ui.doc.plan.filter(inGame), cars = byId("cars"), list = $("#plan");
  if (!items.length) {
    put(list, h("li", { style: "display:block" }, empty("No steps yet. A step is one car or drill to work on, in order.")));
    return;
  }
  const order = ui.doc.plan.map((item) => item.id);
  put(list, ...items.map((item) => {
    const filled = stepFill(item), picked = filled && filled.fill === "runs" ? filled.rows : null, runs = picked || [];
    const counted = runs.filter((run) => run.finished && incidents(run) != null);
    const switches = h("span", { class: "seg small", role: "group", "aria-label": "Status" });
    seg(switches, [["todo", "To do"], ["active", "Active"], ["done", "Done"]], item.status, async (status) => {
      try { await call("/api/plan/" + item.id, { status }); await load(true); } catch (error) { fault(error.message); }
    }, true);
    const move = (by) => async () => {
      try { await call("/api/plan/" + item.id, { pos: order.indexOf(item.id) + 1 + by }); await load(true); } catch (error) { fault(error.message); }
    };
    const at = order.indexOf(item.id);
    return h("li", { class: item.status }, switches,
      h("div", { class: "what" },
        h("h3", {}, item.title, item.car ? h("span", { class: "car", text: "  " + cars.get(item.car).name }) : null,
          item.lesson ? h("span", { class: "car", text: "  from the library" }) : null),
        item.drill ? h("p", { text: item.drill }) : null,
        item.criterion ? h("p", { text: "Move on when: " + item.criterion }) : null,
        picked ? h("p", { text: (runs.length ? runs.length + (runs.length === 1 ? " run" : " runs") : "No runs yet") + (counted.length
          ? ", " + counted.filter((run) => incidents(run) === 0).length + " of " + counted.length + " counted runs clean" : "")
          + (runs.length ? ", last on " + fmtWhen(runs[0].at).replace(/ \d\d:\d\d$/, "") : "") }) : filled ? h("p", { text: stepSummary(filled) }) : null,
        filled ? h("p", { class: "which", text: stepRunsText(item, cars, byId("stages")) }) : null),
      filled ? h("div", { class: "pulse" }, pulse(filled.rows, item.car ? cars.get(item.car).name : gameName(item.game || ""), filled.fill))
        : h("div", { class: "pulse" }),
      h("div", { class: "tools" },
        at > 0 ? h("button", { type: "button", title: "Move up", text: "\u2191", onclick: move(-1) }) : null,
        at < order.length - 1 ? h("button", { type: "button", title: "Move down", text: "\u2193", onclick: move(1) }) : null,
        runsButton(item),
        delButton("plan", item.id)));
  }));
}
function renderChanges() {
  const rows = ui.doc.changes.filter(inGame), cars = byId("cars"), table = $("#changes");
  if (!rows.length) {
    put(table, h("tr", {}, h("td", {}, empty("No changes yet. Record one change at a time, then give it a verdict after a few runs."))));
    return;
  }
  const marks = { better: ["\u25b2", "up"], worse: ["\u25bc", "down"], same: ["=", ""] };
  put(table, 
    h("tr", {}, ["When", "Kind", "Car or game", "Area", "Was", "Now", "Verdict"].map((t) => h("th", { text: t })), h("th", {})),
    rows.map((row) => {
      const switches = h("span", { class: "seg small", role: "group", "aria-label": "Verdict" });
      seg(switches, ui.doc.words.verdicts.map((v) => [v, v[0].toUpperCase() + v.slice(1)]), row.verdict, async (verdict) => {
        try {
          await call("/api/changes/" + row.id + "/verdict", { verdict: verdict === row.verdict ? "none" : verdict });
          await load(true);
        } catch (error) { fault(error.message); }
      }, true);
      const mark = marks[row.verdict] || ["", ""];
      return [h("tr", { class: row.why ? "more" : null }, h("td", { class: "t", text: fmtWhen(row.at) }), h("td", { text: row.kind }),
        h("td", { text: row.car ? cars.get(row.car).name : gameName(row.game) }), h("td", { text: row.area }),
        h("td", { text: row.was || "" }), h("td", { text: row.now }),
        h("td", { class: "t" }, h("span", { class: "mark " + mark[1], text: mark[0] }), switches),
        h("td", { class: "act" }, delButton("changes", row.id))),
      row.why ? h("tr", { class: "under" }, h("td", {}), h("td", { colspan: 7 }, h("div", { class: "said", text: row.why }))) : null];
    }));
}
function runTime(run) {
  return run.finished ? fmtMs(run.time_ms) + (run.penalty_ms ? " + " + (run.penalty_ms / 1000).toFixed(1) + " s" : "") : "did not finish";
}
function weatherText(text) {
  let weather = null;
  try { weather = text ? JSON.parse(text) : null; } catch (error) { weather = null; }
  if (!weather || weather.time_s == null) return "";
  const two = (n) => String(Math.floor(n)).padStart(2, "0");
  return (weather.random ? "random weather" : weather.type) + "\u00a0" + two(weather.time_s / 3600) + ":" + two(weather.time_s % 3600 / 60);
}
function tyresText(text) {
  let tyres = null;
  try { tyres = text ? JSON.parse(text) : null; } catch (error) { tyres = null; }
  if (!tyres || !tyres.wheels) return "";
  const word = (code) => code.replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase(), counts = new Map();
  tyres.wheels.forEach((code) => counts.set(code, (counts.get(code) || 0) + 1));
  const fitted = counts.size === 1 ? word(tyres.wheels[0]) : [...counts].map(([code, n]) => n + " " + word(code)).join(", ");
  const spares = (tyres.spares || []).map(word), out = fitted + (spares.length ? ", spare " + spares.join(" and ") : "");
  return out.charAt(0).toUpperCase() + out.slice(1);
}
function renderRallies() {
  const rallies = ui.doc.rallies.filter(inGame), cars = byId("cars"), stages = byId("stages"), box = $("#rallies");
  if (!rallies.length) {
    put(box, empty("No rallies yet. A rally groups stage runs in leg order and adds up their times."));
    return;
  }
  put(box, ...rallies.map((rally) => {
    const legs = ui.doc.runs.filter((run) => run.rally === rally.id)
      .sort((a, b) => (a.leg == null) - (b.leg == null) || a.leg - b.leg || a.at - b.at);
    let sum = 0;
    const loose = ui.doc.runs.filter((run) => run.game === rally.game && run.rally == null).slice(0, 20);
    const pick = h("select", { "aria-label": "Put a logged run in this rally", hidden: !loose.length },
      h("option", { value: "", text: "Add a logged run" }),
      loose.map((run) => h("option", { value: run.id, text: fmtWhen(run.at) + ", " + stages.get(run.stage).name + ", "
        + (run.finished ? fmtMs(run.time_ms) : "did not finish") })));
    const move = async (run, to) => {
      try {
        await call("/api/runs/" + run + "/rally", { rally: to });
        await load(true);
      } catch (error) { fault(error.message); }
    };
    pick.onchange = () => { if (pick.value) move(pick.value, rally.id); };
    const done = legs.filter((run) => run.finished), tyred = legs.some((run) => tyresText(run.tyres));
    const after = new Map(rally.running.map((row) => [row.leg, row])), me = rally.around.find((row) => row.me);
    const gap = (ms) => ms ? (ms > 0 ? "+" : "\u2212") + (Math.abs(ms) / 1000).toFixed(3) : "";
    const open = ui.standings = ui.standings || new Set();
    const total = done.reduce((t, run) => t + run.time_ms + (run.penalty_ms || 0), 0);
    return h("div", { class: "rally" },
      h("header", {}, h("h3", { text: rally.name }),
        h("span", { text: [gameName(rally.game), rally.car && cars.get(rally.car).name, fmtWhen(rally.at)].filter(Boolean).join(", ") }),
        h("span", { class: "total", text: done.length ? "Total " + fmtMs(total) : "" }),
        rally.position ? h("span", { text: "Place " + rally.position + (rally.field ? " of " + rally.field : "")
          + (rally.legs ? " after leg " + rally.legs : "") }) : null,
        h("button", { type: "button", text: "Add a stage run", onclick: () => formRun(rally) }), pick, delButton("rallies", rally.id)),
      rally.note ? h("p", { class: "empty", text: rally.note }) : null,
      legs.length ? h("div", { class: "wrap" }, h("table", {},
        h("tr", {}, h("th", { class: "n", text: "Leg" }), h("th", { text: "Stage" }), tyred ? h("th", { text: "Tyres" }) : null, h("th", { class: "n", text: "Time" }),
          h("th", { class: "n", text: "Place on stage" }),
          after.size ? h("th", { class: "n", text: "Rally place", title: "Place in the rally after this leg, by total time with penalties" }) : null,
          h("th", { class: "n", text: "Penalty" }), h("th", { class: "n", text: "Running total" }), h("th", { text: "Note" }), h("th", {})),
        legs.map((run) => {
          if (run.finished) sum += run.time_ms + (run.penalty_ms || 0);
          return h("tr", {}, h("td", { class: "n", text: run.leg || "" }), h("td", { text: stages.get(run.stage).name }),
            tyred ? h("td", { text: tyresText(run.tyres) }) : null,
            h("td", { class: "n", text: run.finished ? fmtMs(run.time_ms) : "did not finish" }),
            h("td", { class: "n", text: run.position ? run.position + (run.field ? " of " + run.field : "") : "" }),
            after.size ? h("td", { class: "n", text: after.has(run.leg) ? after.get(run.leg).place + " of " + after.get(run.leg).field : "" }) : null,
            h("td", { class: "n", text: fmtMs(run.penalty_ms) }), h("td", { class: "n", text: run.finished ? fmtMs(sum) : "" }),
            h("td", { class: "long", text: run.note || "" }),
            h("td", { class: "act" }, h("button", { class: "quiet", type: "button", text: "Take out", onclick: () => move(run.id, "none") })));
        }))) : empty("No stage runs in this rally yet."),
      me ? h("details", { class: "around", open: open.has(rally.id), ontoggle: (event) => { open[event.target.open ? "add" : "delete"](rally.id); fitTables(box); } },
        h("summary", { text: "Cars around after leg " + rally.around_leg }),
        h("div", { class: "wrap" }, h("table", {},
          h("tr", {}, h("th", { class: "n", text: "Place" }), h("th", { text: "Driver" }), h("th", { text: "Car" }), h("th", { class: "n", text: "Total" }),
            h("th", { class: "n", text: "To leader" }), h("th", { class: "n", text: "To you" })),
          rally.around.map((row) => h("tr", { class: row.me ? "me" : null }, h("td", { class: "n", text: row.place }),
            h("td", { text: row.me ? "You" : row.name }), h("td", { text: row.car || "" }), h("td", { class: "n", text: fmtMs(row.total_ms) }),
            h("td", { class: "n", text: gap(row.gap_ms) }), h("td", { class: "n", text: row.me ? "" : gap(row.total_ms - me.total_ms) })))))) : null);
  }));
}
function renderNotes() {
  const rows = ui.doc.notes.filter(inGame), list = $("#notes");
  if (!rows.length) {
    put(list, h("li", { style: "display:block" }, empty("No notes yet. Keep lessons and goals here in your own words.")));
    return;
  }
  put(list, ...rows.map((row) => h("li", {},
    h("span", { class: "kind", text: row.kind[0].toUpperCase() + row.kind.slice(1) }),
    h("time", { text: fmtWhen(row.at).replace(/ \d\d:\d\d$/, "") }), h("span", { text: row.text }), delButton("notes", row.id))));
}

function openForm(title, fields, submit, action, after) {
  const dialog = $("#form"), err = h("span", { class: "err" }), inputs = {}, wraps = {};
  const values = () => Object.fromEntries(Object.entries(inputs).map(([key, input]) => [key, input.value.trim()]));
  const filled = new Set();
  const fill = (field) => {
    const input = inputs[field.key], keep = filled.has(field.key) ? input.value : null, options = typeof field.options === "function" ? field.options(values()) : field.options;
    put(input, ...options.map(([key, label]) => h("option", { value: key, text: label })));
    filled.add(field.key);
    input.value = options.some(([key]) => String(key) === keep) ? keep : String(field.value != null && options.some(([key]) => String(key) === String(field.value)) ? field.value : options[0][0]);
  };
  const refresh = () => {
    fields.forEach((field) => { if (field.type === "select" && typeof field.options === "function") fill(field); });
    fields.forEach((field) => { if (field.show) wraps[field.key].hidden = !field.show(values()); });
  };
  const make = (field) => {
    const id = "f-" + field.key;
    if (field.type === "note") return (wraps[field.key] = h("p", { class: "thelp", text: field.label }));
    let input;
    if (field.type === "select") input = h("select", { id });
    else if (field.type === "area") input = h("textarea", { id });
    else input = h("input", { id, type: field.type === "when" ? "datetime-local" : field.type === "number" ? "number" : "text",
      min: field.type === "number" ? 0 : null, step: field.step, list: field.list ? id + "-list" : null,
      inputmode: field.type === "number" ? "numeric" : null, autocomplete: "off" });
    inputs[field.key] = input;
    if (field.type === "select") fill(field);
    else if (field.value != null) input.value = field.value;
    input.addEventListener("change", refresh);
    wraps[field.key] = h("div", { class: "field" }, h("label", { for: id, text: field.label }), input,
      field.list ? h("datalist", { id: id + "-list" }) : null, field.help ? h("small", { text: field.help }) : null);
    return wraps[field.key];
  };
  const main = fields.filter((field) => !field.more).map(make), more = fields.filter((field) => field.more).map(make);
  const form = h("form", { method: "dialog" }, h("h3", { text: title }), main,
    more.length ? h("details", {}, h("summary", { text: "More detail" }), h("div", { class: "inner" }, more)) : null,
    h("div", { class: "buttons" }, err,
      h("button", { type: "button", text: "Cancel", onclick: () => dialog.close() }),
      h("button", { class: "primary", type: "submit", text: action })));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    err.textContent = "";
    try {
      await submit(values());
      dialog.close();
      await load(true);
      if (after) after();
    } catch (error) { err.textContent = error.message; }
  });
  put(dialog, form);
  refresh();
  fields.forEach((field) => { if (field.list) setList(field, inputs, values()); });
  fields.forEach((field) => { if (field.list) inputs.kind && inputs.kind.addEventListener("change", () => setList(field, inputs, values())); });
  dialog.showModal();
}
function setList(field, inputs, values) {
  put($("#f-" + field.key + "-list"), ...field.list(values).map((text) => h("option", { value: text })));
}
const trimmed = (object) => Object.fromEntries(Object.entries(object).filter(([, value]) => value !== "" && value != null));
const gameOptions = (none) => (none ? [["", "No game"]] : []).concat(ui.doc.games.map((g) => [g.id, g.name]));
const startGame = () => ui.game !== "all" ? ui.game : (ui.doc.runs[0] ? ui.doc.runs[0].game : ui.doc.games[0].id);
const carOptions = (extra) => (v) => extra.concat(ui.doc.cars.filter((car) => car.game === v.game).map((car) => [car.id, car.name]));
const stageOptions = (v) => ui.doc.stages.filter((stage) => stage.game === v.game).map((stage) => [stage.id, stage.name]).concat([["+", "New stage"]]);

function formRun(rally) {
  const game = rally ? rally.game : startGame();
  const last = ui.doc.runs.find((run) => run.game === game) || {};
  const made = {};
  const nextLeg = rally ? ui.doc.runs.filter((run) => run.rally === rally.id).length + 1 : "";
  openForm(rally ? "Add a stage run to " + rally.name : "Log a run", [
    { key: "game", label: "Game", type: "select", options: rally ? [[rally.game, gameName(rally.game)]] : gameOptions(), value: game },
    { key: "car", label: "Car", type: "select", options: (v) => carOptions([])(v).concat([["+", "New car"]]), value: rally && rally.car ? rally.car : last.car },
    { key: "car_name", label: "New car's name", show: (v) => v.car === "+" },
    { key: "car_drive", label: "New car's driven wheels", type: "select", show: (v) => v.car === "+",
      options: [["", "Not recorded"], ["fwd", "Front"], ["rwd", "Rear"], ["awd", "All four"]] },
    { key: "stage", label: "Stage", type: "select", options: stageOptions, value: last.stage },
    { key: "stage_name", label: "New stage's name", show: (v) => v.stage === "+" },
    { key: "stage_location", label: "New stage's rally or country", show: (v) => v.stage === "+", help: "Empty means not recorded." },
    { key: "time", label: "Stage time", help: "Such as 8:32.088. Write dnf for a run you did not finish." },
    { key: "at", label: "When", type: "when", help: "Empty means now." },
    { key: "offs", label: "Offs", type: "number", help: "Times you left the road. Empty means not counted." },
    { key: "spins", label: "Spins", type: "number", help: "Empty means not counted." },
    { key: "rolls", label: "Rolls", type: "number", help: "Empty means not counted." },
    { key: "hits", label: "Hits", type: "number", help: "Hard hits you drove on from. Empty means not counted." },
    { key: "focus", label: "Focus", help: "What you worked on in this run. Empty means none." },
    { key: "note", label: "Note", type: "area" },
    { key: "position", label: "Place", type: "number", more: true, help: "Your place on the stage. Empty means not recorded." },
    { key: "field", label: "Out of", type: "number", more: true, help: "How many drivers ran. Empty means not recorded." },
    { key: "ref", label: "Reference time", more: true,
      help: "A time to compare with on this stage, such as the leader's. Empty means none." },
    { key: "abs", label: "ABS", more: true, value: last.abs || "", help: "Such as on or off. Starts as your last run's." },
    { key: "tcs", label: "Traction control", more: true, value: last.tcs || "", help: "Such as on, off or a level. Starts as your last run's." },
    { key: "gears", label: "Gears", type: "select", more: true, value: last.gears || "",
      options: [["", "Not recorded"], ["auto", "Automatic"], ["sequential", "Sequential"], ["h-pattern", "H pattern"], ["paddles", "Paddles"]] },
    { key: "conditions", label: "Conditions", more: true, help: "Such as dry, wet or night. Empty means not recorded." },
    { key: "difficulty", label: "Difficulty", more: true, value: last.difficulty || "", help: "Opponent and realism settings. Starts as your last run's." },
    { key: "step", label: "Plan step", type: "select", more: true, value: "",
      options: (v) => [["", "The active step that fits"]].concat(ui.doc.plan.filter((step) => !step.game || step.game === v.game)
        .map((step) => [step.id, stepLabel(step)]), [["none", "No step"]]),
      help: "Left as it is, the run names the plan's first active step for its game and car." },
    { key: "setup", label: "Setup", type: "select", more: true, value: "", show: (v) => setupsOf(v.car).length > 0,
      options: (v) => [["", "The one in use at its time"]].concat(setupsOf(v.car).map((setup) => [setup.id, setup.name]), [["none", "No named setup"]]) },
    { key: "leg", label: "Leg", type: "number", more: !rally, value: nextLeg, show: () => !!rally, help: "This stage's place in the rally's order." },
    { key: "penalty", label: "Penalty", more: !rally, show: () => !!rally, help: "Time added on this stage, such as 0:10. Empty means none." },
  ], async (v) => {
    let car = v.car, stage = v.stage;
    if (car === "+") {
      made["c" + v.car_name] = made["c" + v.car_name] || (await call("/api/cars", trimmed({ game: v.game, name: v.car_name, drive: v.car_drive }))).id;
      car = made["c" + v.car_name];
    }
    if (stage === "+") {
      made["s" + v.stage_name] = made["s" + v.stage_name] || (await call("/api/stages", trimmed({ game: v.game, name: v.stage_name, location: v.stage_location }))).id;
      stage = made["s" + v.stage_name];
    }
    const run = await call("/api/runs", trimmed({ game: v.game, car, stage, time: v.time, at: v.at, offs: v.offs, spins: v.spins,
      rolls: v.rolls, hits: v.hits, focus: v.focus, note: v.note, position: v.position, field: v.field, ref: v.ref, abs: v.abs, tcs: v.tcs,
      gears: v.gears, conditions: v.conditions, difficulty: v.difficulty, rally: rally ? rally.id : "", leg: rally ? v.leg : "",
      penalty: rally ? v.penalty : "", step: v.step, setup: v.setup }));
    ui.stage = run.stage;
    ui.car = run.car;
  }, "Save run");
}
const FORMS = {
  run: () => formRun(null),
  seat: () => openForm("Add seat time", [
    { key: "game", label: "Game", type: "select", options: gameOptions(), value: startGame() },
    { key: "minutes", label: "Minutes", type: "number", help: "The panel counts time by itself while a game runs. Add only time it did not see." },
    { key: "dated", label: "Days", type: "select", options: [["yes", "One sitting with a start time"], ["no", "A total whose days are not known"]] },
    { key: "at", label: "Started", type: "when", show: (v) => v.dated === "yes", help: "Empty means it ended just now." },
    { key: "note", label: "Note" },
  ], (v) => call("/api/seat", trimmed({ game: v.game, minutes: Number(v.minutes), at: v.dated === "yes" ? v.at : "", undated: v.dated === "no", note: v.note })), "Save seat time"),
  change: () => openForm("Add a change", [
    { key: "kind", label: "Kind", type: "select", options: [["setup", "Car setup"], ["rig", "Rig, wheel or game settings"]] },
    { key: "area", label: "What changed", list: (v) => AREAS[v.kind] || [], help: "Pick a common one or write your own." },
    { key: "was", label: "Was", help: "The old value. Empty means not recorded." },
    { key: "now", label: "Now", help: "The new value." },
    { key: "game", label: "Game", type: "select", options: gameOptions(true), value: ui.game === "all" ? "" : ui.game },
    { key: "car", label: "Car", type: "select", options: carOptions([["", "No car"]]), show: (v) => v.game !== "" },
    { key: "new_setup", label: "Keep as a new setup", show: (v) => v.kind === "setup" && v.game !== "" && v.car !== "",
      help: "Its name. It has the values in use and this change, and is in use from then on. Empty means no new setup." },
    { key: "why", label: "Why", type: "area" },
    { key: "at", label: "When", type: "when", help: "Empty means now." },
  ], (v) => call("/api/changes", trimmed({ kind: v.kind, area: v.area, was: v.was, now: v.now, game: v.game, car: v.game ? v.car : "",
    new_setup: v.kind === "setup" && v.game && v.car ? v.new_setup : "", why: v.why, at: v.at })), "Save change"),
  plan: (lesson) => openForm(lesson ? "Add a step from the library" : "Add a step", [
    { key: "title", label: "Step", help: "Such as a car to drive next, or one habit to build.", value: lesson ? lesson.title : null },
    { key: "game", label: "Game", type: "select", options: gameOptions(true), value: ui.game === "all" ? "" : ui.game },
    { key: "car", label: "Car", type: "select", options: carOptions([["", "No car"]]), show: (v) => v.game !== "" },
    { key: "drill", label: "Drill", type: "area", value: lesson ? lesson.text : null },
    { key: "criterion", label: "Move on when", help: "Empty means no rule.", value: lesson ? lesson.criterion : null },
    { key: "status", label: "Status", type: "select", options: [["todo", "To do"], ["active", "Active"], ["done", "Done"]] },
  ], (v) => call("/api/plan", trimmed({ title: v.title, game: v.game, car: v.game ? v.car : "", drill: v.drill, criterion: v.criterion,
    status: v.status, lesson: lesson ? lesson.id : "" })), "Save step"),
  note: () => openForm("Add a note", [
    { key: "kind", label: "Kind", type: "select", options: [["lesson", "Lesson"], ["goal", "Goal"], ["note", "Note"]] },
    { key: "text", label: "Text", type: "area" },
    { key: "at", label: "When", type: "when", help: "Empty means now." },
  ], (v) => call("/api/notes", trimmed({ kind: v.kind, text: v.text, at: v.at, game: ui.game === "all" ? "" : ui.game })), "Save note"),
  rally: () => openForm("Add a rally", [
    { key: "game", label: "Game", type: "select", options: gameOptions(), value: startGame() },
    { key: "name", label: "Name" },
    { key: "car", label: "Car", type: "select", options: carOptions([["", "Not recorded"]]) },
    { key: "at", label: "When", type: "when", help: "Empty means now." },
    { key: "note", label: "Note", type: "area" },
  ], (v) => call("/api/rallies", trimmed({ game: v.game, name: v.name, car: v.car, at: v.at, note: v.note })), "Save rally"),
};

// Library: shipped lessons, drills and setup lessons in categories that fold, with filters and search.
async function openLibrary() {
  const dialog = $("#library"), scroll = dialog.open ? dialog.scrollTop : ui.libraryScroll || 0;
  ui.libraryScroll = 0;
  if (!ui.library || ui.libraryRev !== ui.doc.rev) {
    try { ui.library = await call("/api/library"); } catch (error) { fault(error.message); return; }
    ui.libraryRev = ui.doc.rev;
  }
  const lib = ui.library, pick = ui.pick || (ui.pick = { level: "", kind: "", find: "", open: [], subs: [], view: "items", hidden: false, state: "" });
  pick.subs = pick.subs || [];
  const aside = () => { ui.libraryScroll = dialog.scrollTop; dialog.close(); };
  const write = !ui.doc.read_only, again = async () => { ui.library = null; await openLibrary(); };
  const tops = () => [...new Set(lib.items.map((one) => one.path[0]))];
  const subsOf = (top) => [...new Set(lib.items.filter((one) => one.path[0] === top).map((one) => one.path[1]))];
  const then = (work) => async (v) => { await work(v); ui.library = null; setTimeout(openLibrary); };
  const itemForm = (one) => {
    aside();
    openForm(one ? "Edit " + one.title : "New library item", [
      { key: "kind", label: "Kind", type: "select", options: Object.entries(lib.kinds), value: one ? one.kind : "drill" },
      { key: "top", label: "Category", value: one ? one.path[0] : "", list: tops },
      { key: "sub", label: "Subcategory", value: one ? one.path[1] : "", list: (v) => subsOf(v.top) },
      { key: "level", label: "Level", type: "select", options: Object.entries(lib.levels).map(([key, name]) => [key, key + ". " + name]),
        value: one ? String(one.level) : "1" },
      { key: "title", label: "Title", value: one ? one.title : "" },
      { key: "text", label: "What to do", type: "area", value: one ? one.text : "" },
      { key: "criterion", label: "Move on when", help: "Empty means no rule.", value: one ? one.criterion || "" : "" },
    ], then((v) => call(one ? "/api/library/items/" + one.id : "/api/library/items",
      { kind: v.kind, top: v.top, sub: v.sub, level: v.level, title: v.title, text: v.text, criterion: v.criterion })), one ? "Save item" : "Add item");
  };
  const moveForm = (one) => {
    aside();
    openForm("Move " + one.title, [
      { key: "top", label: "Category", value: one.path[0], list: tops },
      { key: "sub", label: "Subcategory", value: one.path[1], list: (v) => subsOf(v.top) },
    ], then((v) => call("/api/library/place", { item: one.id, top: v.top, sub: v.sub })), "Move");
  };
  const place = (one, change) => async () => {
    try { await call("/api/library/place", { item: one.id, ...change }); await again(); } catch (error) { fault(error.message); }
  };
  const mark = (one) => async () => {
    try { await call("/api/library/done", { item: one.id, done: !one.done }); await again(); } catch (error) { fault(error.message); }
  };
  const resetForm = () => {
    aside();
    const marked = lib.items.filter((one) => one.done).length;
    openForm("Clear every done mark?", [{ key: "about", type: "note",
      label: marked + (marked === 1 ? " item is" : " items are") + " marked done. Plan steps keep their status." }],
    then(() => call("/api/library/reset", { confirm: "reset" })), "Clear done marks");
  };
  const levels = Object.entries(lib.levels), kinds = Object.entries(lib.kinds);
  const level = h("select", { "aria-label": "Level" }, h("option", { value: "", text: "Every level" }),
    levels.map(([key, name]) => h("option", { value: key, text: key + ". " + name, selected: key === pick.level })));
  const kind = h("select", { "aria-label": "Kind" }, h("option", { value: "", text: "Every kind" }),
    kinds.map(([key, name]) => h("option", { value: key, text: name + "s", selected: key === pick.kind })));
  const find = h("input", { type: "search", placeholder: "Find", "aria-label": "Find in the library", value: pick.find });
  const showHidden = h("input", { type: "checkbox", checked: pick.hidden || null });
  const state = h("select", { "aria-label": "Done or not" }, [["", "Done or not"], ["todo", "Not done"], ["done", "Done"]]
    .map(([key, name]) => h("option", { value: key, text: name, selected: key === pick.state })));
  const body = h("div", { class: "lib-body" }), count = h("span", { class: "lib-count" });
  const item = (one) => h("li", { class: "lib-item" + (one.done ? " done" : "") },
    h("div", { class: "lib-head" }, one.done ? checkMark() : null, h("b", { text: one.title }),
      h("span", { class: "lib-tags", text: lib.kinds[one.kind] + ", level " + one.level + ", " + lib.levels[one.level]
        + (one.drive && one.drive.length ? ", " + one.drive.join(" or ") : "") + (one.own ? ", your own" : "")
        + (one.moved ? ", moved" : "") + (one.hidden ? ", hidden" : "")
        + (one.done ? ", done " + fmtWhen(one.done).replace(/ \d\d:\d\d$/, "") + (one.done_step ? " with its plan step" : "") : "") })),
    h("p", { text: one.text }), one.criterion ? h("p", { class: "lib-rule", text: "Move on when: " + one.criterion }) : null,
    write ? h("div", { class: "buttons" },
      one.own ? delButton("lessons", Number(one.id.slice(4)), again) : null,
      one.own ? h("button", { type: "button", class: "write", text: "Edit", onclick: () => itemForm(one) }) : null,
      one.moved ? h("button", { type: "button", class: "write", text: "Put back", onclick: place(one, { top: "", sub: "" }) })
        : h("button", { type: "button", class: "write", text: "Move", onclick: () => moveForm(one) }),
      h("button", { type: "button", class: "write", text: one.hidden ? "Show" : "Hide", onclick: place(one, { hidden: !one.hidden }) }),
      h("button", { type: "button", class: "write", text: one.done ? "Not done" : "Done", title: one.done ? "Take back its done mark" : "Mark it done",
        onclick: mark(one) }),
      h("button", { type: "button", class: "write", text: "Add to plan", onclick: () => {
        dialog.close();
        FORMS.plan(one);
      } })) : null);
  const views = h("span", { class: "seg", role: "group", "aria-label": "Library part" });
  const filters = h("div", { class: "lib-filters" }, level, kind, state, find, h("label", { class: "lib-hidden" }, showHidden, " Hidden"), count,
    write ? h("button", { type: "button", class: "write", text: "New item", onclick: () => itemForm(null) }) : null,
    write && lib.items.some((one) => one.done) ? h("button", { type: "button", class: "write", text: "Clear done marks", onclick: resetForm }) : null);
  const draw = () => {
    seg(views, [["items", "Items"], ["regimens", "Regimens"]], pick.view, (key) => { pick.view = key; draw(); }, true);
    filters.hidden = pick.view !== "items";
    if (pick.view === "regimens") { put(body, regimenList(lib, dialog)); return; }
    Object.assign(pick, { level: level.value, kind: kind.value, find: find.value.trim().toLowerCase(), hidden: showHidden.checked, state: state.value });
    const shown = lib.items.filter((one) => (pick.hidden || !one.hidden) && (!pick.level || String(one.level) === pick.level) && (!pick.kind || one.kind === pick.kind)
      && (!pick.state || (pick.state === "done") === Boolean(one.done))
      && (!pick.find || (one.title + " " + one.text + " " + one.path.join(" ")).toLowerCase().includes(pick.find)));
    const tally = (list) => list.length + (list.some((one) => one.done) ? ", " + list.filter((one) => one.done).length + " done" : "");
    count.textContent = shown.length + " of " + lib.items.length + (lib.items.some((one) => one.done) ? ", " + lib.items.filter((one) => one.done).length + " done" : "");
    const tops = [...new Set(shown.map((one) => one.path[0]))];
    put(body, shown.length ? tops.map((top) => {
      const subs = [...new Set(shown.filter((one) => one.path[0] === top).map((one) => one.path[1]))];
      const open = pick.find || pick.open.includes(top);
      return h("details", { class: "lib-top", open: open || null, ontoggle: (event) => {
        pick.open = event.target.open ? [...new Set([...pick.open, top])] : pick.open.filter((name) => name !== top);
      } }, h("summary", { text: top + " (" + tally(shown.filter((one) => one.path[0] === top)) + ")" }),
        subs.map((sub) => {
          const list = shown.filter((one) => one.path[0] === top && one.path[1] === sub);
          const key = top + "\n" + sub;
          return h("details", { class: "lib-sub", open: pick.find || pick.subs.includes(key) ? true : null, ontoggle: (event) => {
            if (pick.find) return;
            pick.subs = event.target.open ? [...new Set([...pick.subs, key])] : pick.subs.filter((name) => name !== key);
          } }, h("summary", { text: sub + " (" + tally(list) + ")" }),
            h("ul", {}, list.map(item)));
        }));
    }) : empty("Nothing in the library matches."));
  };
  [level, kind, state, showHidden].forEach((el) => { el.onchange = draw; });
  find.oninput = draw;
  put(dialog, h("form", { method: "dialog" },
    h("h3", {}, "Library ", views),
    h("p", { class: "thelp", text: "Lessons, drills and setup lessons, from first drives to realistic training, and regimens built from them. Add any of them to the plan." }),
    filters,
    body,
    h("div", { class: "buttons" }, h("button", { type: "submit", text: "Close" }))));
  draw();
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = scroll;
}
// Setups: named setups by car, with their values, the one in use and the runs that used each.
function openSetups() {
  const dialog = $("#setups"), scroll = dialog.open ? dialog.scrollTop : 0, write = !ui.doc.read_only;
  const cars = ui.doc.cars.filter((car) => inGame(car) && setupsOf(car.id).length), stages = byId("stages");
  const form = (title, fields, submit) => { dialog.close(); openForm(title, fields, submit, "Save setup", openSetups); };
  const surfaces = () => [...new Set(["Gravel", "Tarmac", "Snow"].concat(ui.doc.setups.map((setup) => setup.surface).filter(Boolean)))];
  const lines = (setup) => setup.values.map((pair) => pair.join(": ")).join("\n");
  const about = "One a line, such as Rear springs: 30 N/mm. Setup changes logged while it is in use add to them.";
  const make = () => form("New setup", [
    { key: "game", label: "Game", type: "select", options: gameOptions(), value: startGame() },
    { key: "car", label: "Car", type: "select", options: carOptions([]), value: (ui.doc.runs.find((run) => run.game === startGame()) || {}).car },
    { key: "name", label: "Name" },
    { key: "surface", label: "Surface", list: surfaces, help: "Empty means not recorded." },
    { key: "from", label: "Starts as", type: "select", show: (v) => setupsOf(v.car).length > 0,
      options: (v) => [["", "Empty"]].concat(setupsOf(v.car).map((setup) => [setup.id, "A copy of " + setup.name])) },
    { key: "values", label: "Values", type: "area", show: (v) => !v.from, help: about },
    { key: "use", label: "In use", type: "select", options: [["yes", "Yes, runs of this car have it"], ["no", "Not yet"]] },
    { key: "at", label: "In use from", type: "when", show: (v) => v.use === "yes",
      help: "Empty means now. Runs from then until the car's next setup have it." },
    { key: "note", label: "Note", type: "area" },
  ], (v) => call("/api/setups", { ...trimmed({ game: v.game, car: v.car, name: v.name, surface: v.surface, from: v.from,
    values: v.from ? "" : v.values, at: v.use === "yes" ? v.at : "", note: v.note }), use: v.use === "yes" }));
  const edit = (setup) => form("Edit " + setup.name, [
    { key: "name", label: "Name", value: setup.name },
    { key: "surface", label: "Surface", list: surfaces, value: setup.surface || "", help: "Empty means not recorded." },
    { key: "values", label: "Values", type: "area", value: lines(setup), help: about },
    { key: "note", label: "Note", type: "area", value: setup.note || "" },
  ], (v) => call("/api/setups/" + setup.id, { name: v.name, surface: v.surface, note: v.note, ...(v.values === lines(setup) ? {} : { values: v.values }) }));
  const use = (car) => form("Setup in use on " + car.name, [
    { key: "setup", label: "Setup", type: "select", value: (setupsOf(car.id).find((setup) => setup.in_use) || {}).id || "none",
      options: setupsOf(car.id).map((setup) => [setup.id, setup.name]).concat([["none", "No named setup"]]) },
    { key: "at", label: "From", type: "when", help: "Empty means now. Runs from then until the car's next setup have it." },
  ], (v) => call("/api/setups/use", trimmed({ game: car.game, car: car.id, setup: v.setup, at: v.at })));
  const again = () => { if (dialog.open) openSetups(); };
  const card = (setup) => {
    const runs = ui.doc.runs.filter((run) => run.setup === setup.id), last = runs[0];
    return h("li", { class: "lib-item" }, h("div", { class: "lib-head" }, h("b", { text: setup.name }), h("span", { class: "lib-tags",
      text: [setup.surface, setup.in_use ? "in use since " + fmtWhen(setup.since) : null, runs.length + (runs.length === 1 ? " run" : " runs"),
        last ? "last on " + stages.get(last.stage).name + ", " + fmtWhen(last.at) : null].filter(Boolean).join(", ") })),
    setup.values.length ? h("dl", { class: "values" }, setup.values.map(([area, value]) => h("div", {}, h("dt", { text: area }), h("dd", { text: value })))) : null,
    setup.note ? h("p", { text: setup.note }) : null,
    write ? h("div", { class: "buttons" }, delButton("setups", setup.id, again), h("button", { type: "button", text: "Edit", onclick: () => edit(setup) })) : null);
  };
  const folds = ui.folds = ui.folds || new Set(), pairs = ui.pairs = ui.pairs || {};
  const fold = (key, title, ...kids) => h("details", { open: folds.has(key), ontoggle: (event) => { folds[event.target.open ? "add" : "delete"](key); fitTables(dialog); } },
    h("summary", { text: title }), kids);
  // Two of a car's setups side by side: values that differ, then each stage driven with both.
  const compare = (car) => {
    const driven = ui.doc.by_setup.filter((item) => item.car === car.id), key = (row) => row.setup || 0;
    if (!driven.length) return null;
    const used = new Map(driven.flatMap((item) => item.setups).map((row) => [key(row), setupTitle(row)]));
    const pair = pairs[car.id] && pairs[car.id].every((id) => used.has(id)) ? pairs[car.id]
      : driven[0].setups.slice().sort((a, b) => a.last - b.last).slice(-2).map(key);
    const pick = (side) => h("select", { "aria-label": side ? "Second setup" : "First setup", onchange: (event) => {
      const next = [...pair], id = Number(event.target.value);
      if (id === pair[1 - side]) next[1 - side] = pair[side];
      next[side] = id;
      pairs[car.id] = next;
      openSetups();
    } }, [...used].map(([id, name]) => h("option", { value: id, text: name, selected: id === pair[side] })));
    const values = pair.map((id) => new Map(((setupNamed(id) || {}).values || []).map(([area, value]) => [area.toLowerCase(), [area, value]])));
    const differ = [...new Set(values.flatMap((map) => [...map.keys()]))].filter((area) => (values[0].get(area) || [])[1] !== (values[1].get(area) || [])[1]);
    const both = driven.map((item) => [item, ...pair.map((id) => item.setups.find((row) => key(row) === id))]).filter(([, a, b]) => a && b);
    const cell = (row) => h("td", { class: "n" }, row.median_ms == null ? "did not finish" : fmtMs(row.median_ms), h("small", { text: [
      row.best_ms == null ? null : "best " + fmtMs(row.best_ms), row.runs + (row.runs === 1 ? " run" : " runs"),
      row.counted ? row.clean + " of " + row.counted + " clean" : null,
      row.sliding == null ? null : "sliding " + Math.round(100 * row.sliding) + " %"].filter(Boolean).join(", ") }));
    const gap = (a, b) => {
      if (a.median_ms == null || b.median_ms == null) return "";
      const ms = b.median_ms - a.median_ms, sign = ms > 0 ? "+" : ms < 0 ? "\u2212" : "";
      return sign + (Math.abs(ms) / 1000).toFixed(3) + " s, " + sign + Math.abs(100 * ms / a.median_ms).toFixed(1) + " %";
    };
    return fold("pair" + car.id, "Compare two setups", h("div", { class: "wrap" }, h("table", { class: "pair" },
      h("tr", {}, h("th", {}), h("th", { class: "n" }, pick(0)), h("th", { class: "n" }, pick(1)), h("th", { class: "n", text: "Second to first" })),
      differ.map((area) => h("tr", {}, h("td", { text: (values[0].get(area) || values[1].get(area))[0] }),
        values.map((map) => h("td", { class: "n", text: (map.get(area) || ["", "not recorded"])[1] })), h("td", {}))),
      both.map(([item, a, b]) => h("tr", {}, h("td", { text: stages.get(item.stage).name + ", median" }), cell(a), cell(b), h("td", { class: "n t", text: gap(a, b) }))))),
    h("p", { class: "thelp", text: both.length ? PRACTICE : "No stage driven with both." }));
  };
  const uses = (car) => {
    const rows = ui.doc.fitted.filter((row) => row.car === car.id);
    return rows.length ? fold("uses" + car.id, "When each was in use",
      h("table", {}, rows.map((row) => h("tr", {}, h("td", { class: "t", text: "From " + fmtWhen(row.at) }),
        h("td", { text: row.setup ? setupNamed(row.setup).name : "No named setup" }),
        write ? h("td", { class: "act" }, delButton("fitted", row.id, again)) : null)))) : null;
  };
  put(dialog, h("form", { method: "dialog" }, h("h3", { text: "Setups" }),
    cars.length ? cars.map((car) => h("section", { class: "fits" },
      h("div", { class: "lib-head" }, h("h4", { text: car.name }), write ? h("button", { type: "button", text: "Setup in use", onclick: () => use(car) }) : null),
      h("ul", {}, setupsOf(car.id).slice().sort((a, b) => b.in_use - a.in_use || a.name.localeCompare(b.name)).map(card)), compare(car), uses(car)))
      : empty("No setups yet. Name the setup a car has, and its runs from then on have it.", 'pace-notes setup add GAME CAR "Tarmac base"'),
    h("div", { class: "buttons" }, write ? h("button", { type: "button", text: "New setup", onclick: make }) : null, h("button", { type: "submit", text: "Close" }))));
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = scroll;
  fitTables(dialog);
}
function checkMark() {
  return s("svg", { class: "lib-check", width: 14, height: 14, viewBox: "0 0 14 14", role: "img", "aria-label": "Done" },
    s("path", { d: "M2 7.5L5.5 11L12 3.5", fill: "none", stroke: "var(--good)", "stroke-width": 2.2, "stroke-linecap": "round", "stroke-linejoin": "round" }));
}
function regimenDocument(regimen) {
  return { paceNotes: "regimen", version: 1, title: regimen.title, text: regimen.text || null,
    steps: regimen.steps.map((step) => ({ lesson: step.lesson || null, title: step.title, drill: step.drill || null, criterion: step.criterion || null,
      which: step.which || null })) };
}
function regimenList(lib, dialog) {
  const items = Object.fromEntries(lib.items.map((one) => [one.id, one]));
  const shipped = lib.regimens.slice().sort((a, b) => a.level - b.level).map((one) => ({ ...one, steps: one.steps.map((id) => ({
    lesson: id, title: items[id].title, drill: items[id].text, criterion: items[id].criterion, which: items[id].which || null })) }));
  const own = (ui.doc.regimens || []).map((row) => ({ ...row, steps: JSON.parse(row.steps), own: true }));
  const write = !ui.doc.read_only;
  const exportFile = (regimen) => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(regimenDocument(regimen), null, 1)], { type: "application/json" }));
    const link = h("a", { href: url, download: regimen.title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") + ".json" });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const finished = (step) => Boolean(step.lesson && items[step.lesson] && items[step.lesson].done);
  const card = (regimen) => h("li", { class: "lib-item" },
    h("div", { class: "lib-head" }, h("b", { text: regimen.title }), h("span", { class: "lib-tags", text: (regimen.own
      ? "Your own, saved " + fmtWhen(regimen.created).replace(/ \d\d:\d\d$/, "")
      : "Level " + regimen.level + ", " + lib.levels[regimen.level] + (regimen.drive ? ", " + regimen.drive.join(" or ") : ""))
      + (regimen.steps.some(finished) ? ", " + regimen.steps.filter(finished).length + " of " + regimen.steps.length + " done" : "") })),
    regimen.text ? h("p", { text: regimen.text }) : null,
    h("ol", { class: "lib-steps" }, regimen.steps.map((step) => h("li", { class: finished(step) ? "done" : null },
      finished(step) ? checkMark() : null, step.title))),
    h("div", { class: "buttons" },
      h("button", { type: "button", text: "Export", title: "Save this regimen as a file to share", onclick: () => exportFile(regimen) }),
      write && regimen.own ? delButton("regimens", regimen.id) : null,
      write ? h("button", { type: "button", class: "write", text: "Add to plan", onclick: () => {
        dialog.close();
        openForm("Add " + regimen.title + " to the plan", [
          { key: "game", label: "Game", type: "select", options: gameOptions(true), value: ui.game === "all" ? "" : ui.game },
          { key: "car", label: "Car", type: "select", options: carOptions([["", "No car"]]), show: (v) => v.game !== "" },
        ], (v) => call("/api/regimens/apply", trimmed({ regimen: regimen.id, game: v.game, car: v.game ? v.car : "" })),
        "Add " + regimen.steps.length + " steps");
      } }) : null));
  const file = h("input", { type: "file", accept: ".json,application/json", "aria-label": "Regimen file to import", onchange: async () => {
    try {
      await call("/api/regimens/import", { document: await file.files[0].text() });
      await load(true);
      put(dialog.querySelector(".lib-body"), regimenList(lib, dialog));
    } catch (error) { fault(error.message); }
  } });
  return [
    write ? h("div", { class: "buttons lib-own" },
      h("label", { class: "filebutton write" }, "Import a file", file),
      h("button", { type: "button", class: "write", text: "Import text", onclick: () => {
        dialog.close();
        openForm("Import a regimen", [{ key: "document", label: "Regimen", type: "area", help: "Paste a regimen that Export wrote." }],
          (v) => call("/api/regimens/import", { document: v.document }), "Import");
      } }),
      h("button", { type: "button", class: "write", text: "Save plan as regimen", onclick: () => {
        dialog.close();
        openForm("Save the plan as a regimen", [{ key: "title", label: "Title" }, { key: "text", label: "What it is for", type: "area" }],
          (v) => call("/api/regimens", trimmed({ title: v.title, text: v.text, plan: true })), "Save regimen");
      } })) : null,
    own.length ? h("details", { class: "lib-top", open: true }, h("summary", { text: "Your own (" + own.length + ")" }), h("ul", {}, own.map(card))) : null,
    h("details", { class: "lib-top", open: true }, h("summary", { text: "Included (" + shipped.length + ")" }), h("ul", {}, shipped.map(card))),
  ];
}
const fmtBytes = (bytes) => (bytes == null ? "not written" : bytes === 0 ? "0 kB" : bytes >= 1e9 ? (bytes / 1e9).toFixed(2) + " GB"
  : bytes >= 1e6 ? (bytes / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(bytes / 1e3)) + " kB");
async function openStorage() {
  const dialog = $("#storage");
  let doc;
  try { doc = await call("/api/storage"); } catch (error) { fault(error.message); return; }
  const write = !ui.doc.read_only, caps = doc.captures, all = ui.storageAll;
  const copy = (path) => (navigator.clipboard && path ? h("button", { type: "button", class: "quiet", text: "Copy", title: "Copy this path",
    onclick: () => navigator.clipboard.writeText(path).catch(() => fault("the browser did not copy the path")) }) : null);
  const where = [["Database", doc.database.path, doc.database.bytes], ["Captures", caps.path, caps.bytes]]
    .concat(doc.files.map((row) => [row.name, row.path, row.bytes]));
  const share = Math.min(1, caps.share);
  const limit = h("input", { type: "number", min: caps.range_mb[0], max: caps.range_mb[1], step: 1, value: caps.keep_mb,
    "aria-label": "Megabytes of captures kept" });
  const setLimit = async () => {
    const mb = Number(limit.value);
    if (!Number.isInteger(mb) || mb < caps.range_mb[0] || mb > caps.range_mb[1]) {
      fault("the limit is a whole number of megabytes from " + caps.range_mb[0] + " to " + caps.range_mb[1]);
      return;
    }
    let kept = 0;
    const gone = caps.files.filter((row) => (kept += row.bytes) > mb * 1e6);
    const apply = async () => { await call("/api/storage/limit", { keep_mb: mb }); };
    if (!gone.length) {
      try { await apply(); await openStorage(); } catch (error) { fault(error.message); }
      return;
    }
    dialog.close();
    openForm("Lower the capture limit?", [{ key: "about", type: "note", label: "A limit of " + mb + " MB removes the " + gone.length
      + (gone.length === 1 ? " oldest capture, " : " oldest captures, ") + fmtBytes(gone.reduce((a, row) => a + row.bytes, 0)) + "." }],
    async () => { await apply(); setTimeout(openStorage); }, "Remove and set limit");
  };
  const shown = all ? caps.files : caps.files.slice(0, 10), picked = new Set();
  const removeSelected = h("button", { type: "button", class: "write", hidden: true, onclick: () => {
    const names = [...picked], bytes = caps.files.filter((row) => picked.has(row.name)).reduce((a, row) => a + row.bytes, 0);
    removeFiles(dialog, names, "Delete " + names.length + (names.length === 1 ? " capture?" : " captures?"), names.length
      + (names.length === 1 ? " capture, " : " captures, ") + fmtBytes(bytes) + ", go for good. Runs and traces made from them stay.");
  } });
  const pick = (row) => h("input", { type: "checkbox", "aria-label": "Select " + row.name, onchange: (event) => {
    if (event.target.checked) picked.add(row.name); else picked.delete(row.name);
    removeSelected.hidden = !picked.size;
    removeSelected.textContent = "Delete " + picked.size + " selected";
  } });
  put(dialog, h("form", { method: "dialog" },
    h("h3", { text: "Storage" }),
    h("p", { class: "thelp", text: "Where this panel keeps its data, and how large each part is." }),
    h("div", { class: "wrap" }, h("table", { class: "store-files" },
      h("tr", {}, h("th", { text: "What" }), h("th", { text: "Where" }), h("th", { class: "n", text: "Size" }), h("th", {})),
      where.map(([name, path, bytes]) => h("tr", {}, h("td", { text: name }), h("td", { class: "path", text: path || "" }),
        h("td", { class: "n", text: fmtBytes(bytes) }), h("td", { class: "act" }, copy(path)))))),
    h("p", { class: "store-rows", text: "Rows: " + Object.entries(doc.database.rows).map(([table, n]) => table + " " + n).join(", ") + "." }),
    h("h3", { text: "Captures" }),
    h("div", { class: "store-meter", role: "img", "aria-label": Math.round(100 * caps.share) + " % of the capture limit in use" },
      h("i", { style: "width:" + (100 * share).toFixed(1) + "%" })),
    h("p", { class: "store-use", text: fmtBytes(caps.bytes) + " in " + caps.files.length + (caps.files.length === 1 ? " file" : " files")
      + ", " + (100 * caps.share).toFixed(1) + " % of the " + caps.keep_mb + " MB kept. The oldest captures above the limit are removed." }),
    write ? h("div", { class: "store-limit" }, h("label", {}, "Limit, MB ", limit),
      h("button", { type: "button", class: "write", text: "Set limit", onclick: setLimit })) : null,
    caps.files.length ? h("div", { class: "wrap" }, h("table", {},
      h("tr", {}, write ? h("th", {}) : null, ["Capture", "Game"].map((t) => h("th", { text: t })), h("th", { class: "n", text: "Size" }),
        h("th", { text: "Ended" }), h("th", {})),
      shown.map((row) => h("tr", {}, write ? h("td", {}, pick(row)) : null, h("td", { class: "path", text: row.name }), h("td", { text: gameName(row.game) }),
        h("td", { class: "n", text: fmtBytes(row.bytes) }), h("td", { text: fmtWhen(row.at) }),
        h("td", { class: "act" }, write ? keepButton(row, doc, dialog) : row.kept ? "kept" : null, " ",
          write ? h("a", { class: "quiet", href: "/api/storage/captures/" + encodeURIComponent(row.name),
            download: row.name, text: "Download" }) : null))),
      caps.files.length > shown.length ? h("tr", {}, h("td", { colspan: 6 }, h("button", { type: "button", text: "Show all " + caps.files.length,
        onclick: () => { ui.storageAll = true; openStorage(); } }))) : null)) : null,
    write && caps.files.length ? h("div", { class: "store-limit" }, removeSelected) : null,
    keepingPart(doc, dialog, write),
    write ? backupPart(doc, dialog) : null,
    h("div", { class: "buttons" }, h("button", { type: "submit", text: "Close", onclick: () => { ui.storageAll = false; } }))));
  if (!dialog.open) dialog.showModal();
}
function keepButton(row, doc, dialog) {
  const age = doc.ageing, old = age.capture_days && row.at < Date.now() / 1000 - age.capture_days * 86400;
  const send = async () => { await call("/api/storage/keep", { name: row.name, kept: !row.kept }); };
  return h("button", { type: "button", class: "quiet write", text: row.kept ? "Kept" : "Keep",
    title: row.kept ? "Kept past every limit. Click to let it go" : "Keep this capture past every limit", onclick: async () => {
      if (row.kept && old) {
        dialog.close();
        openForm("Let this capture go?", [{ key: "about", type: "note", label: row.name + " is older than " + age.capture_days
          + " days, so it goes as soon as it is let go." }], async () => { await send(); setTimeout(openStorage); }, "Let it go");
        return;
      }
      try { await send(); await openStorage(); } catch (error) { fault(error.message); }
    } });
}
function keepingText(age) {
  return (age.capture_days ? "Captures are kept until " + age.capture_days + " days old or the size limit." : "Captures are kept until the size limit.")
    + (age.trace_days ? " Whole traces are kept for " + age.trace_days + " days, then one row every " + age.trace_step + " m"
      + (age.keep_best || age.keep_incidents ? ", except " + [age.keep_best ? "personal bests" : "", age.keep_incidents ? "runs with incidents" : ""]
        .filter(Boolean).join(" and ") : "") + "." : " Whole traces are kept for good.");
}
function keepingPart(doc, dialog, write) {
  const age = doc.ageing, traces = doc.traces;
  const days = (value, label) => h("input", { type: "number", min: age.range_days[0], max: age.range_days[1], step: 1, value: value || "",
    placeholder: "never", "aria-label": label });
  const captureDays = days(age.capture_days, "Days captures are kept"), traceDays = days(age.trace_days, "Days whole traces are kept");
  const step = h("select", { "aria-label": "Metres between rows of a thinned trace" },
    age.steps.map((one) => h("option", { value: one, selected: one === age.trace_step, text: one + " m" })));
  const box = (on, label) => { const input = h("input", { type: "checkbox", checked: on || null }); return [input, h("label", {}, input, " " + label)]; };
  const [best, bestLabel] = box(age.keep_best, "Keep personal bests in full");
  const [hurt, hurtLabel] = box(age.keep_incidents, "Keep runs with incidents in full");
  const save = async () => {
    const body = { capture_days: captureDays.value.trim() || null, trace_days: traceDays.value.trim() || null, trace_step: Number(step.value),
      keep_best: best.checked, keep_incidents: hurt.checked };
    let plan;
    try { plan = await call("/api/storage/age", Object.assign({ dry: true }, body)); } catch (error) { fault(error.message); return; }
    const now = plan.now;
    if (!now.captures.files && !now.traces.traces) {
      try { await call("/api/storage/age", body); await openStorage(); } catch (error) { fault(error.message); }
      return;
    }
    dialog.close();
    openForm("Remove and thin now?", [{ key: "about", type: "note", label: [
      now.captures.files ? now.captures.files + (now.captures.files === 1 ? " capture, " : " captures, ") + fmtBytes(now.captures.bytes) + ", go for good." : "",
      now.traces.traces ? now.traces.traces + (now.traces.traces === 1 ? " trace is" : " traces are") + " thinned to one row every " + body.trace_step
        + " m, freeing " + fmtBytes(now.traces.saved) + ". Each keeps its figures, and its rows cannot come back." : ""].filter(Boolean).join(" ") }],
    async () => { await call("/api/storage/age", body); setTimeout(openStorage); }, "Save and apply");
  };
  return [h("h3", { text: "Keeping" }),
    h("p", { class: "store-use", text: keepingText(age) + " Traces: " + traces.count + ", " + fmtBytes(traces.bytes) + ", " + traces.thinned + " thinned." }),
    write ? h("div", { class: "store-keep" },
      h("label", {}, "Delete captures older than ", captureDays, " days"),
      h("label", {}, "Thin traces older than ", traceDays, " days to one row every ", step),
      h("div", { class: "store-limit" }, bestLabel, hurtLabel, h("button", { type: "button", class: "write", text: "Save keeping", onclick: save }))) : null];
}
function removeFiles(dialog, names, title, about) {
  dialog.close();
  openForm(title, [{ key: "about", type: "note", label: about }], async () => {
    await call("/api/storage/delete", { names });
    setTimeout(openStorage);
  }, "Delete for good");
}
function backupPart(doc, dialog) {
  const caps = doc.captures, withCaptures = h("input", { type: "checkbox", "aria-label": "Include captures" });
  const link = h("a", { class: "button", href: "/api/storage/backup", download: "", text: "Export backup" });
  withCaptures.onchange = () => { link.href = "/api/storage/backup" + (withCaptures.checked ? "?captures=1" : ""); };
  const file = h("input", { type: "file", accept: ".gz,.tar.gz,application/gzip", "aria-label": "Backup file to import", onchange: () => {
    const chosen = file.files[0];
    if (!chosen) return;
    dialog.close();
    openForm("Replace the panel's data with this backup?", [{ key: "about", type: "note", label: chosen.name + ", " + fmtBytes(chosen.size)
      + ". The data now is kept first as a backup in " + doc.backups.path + ". The config file stays as it is." }], async () => {
      const answer = await fetch("/api/storage/restore", { method: "POST", body: chosen,
        headers: { "X-Pace-Notes": "1", "Content-Type": "application/gzip" } });
      const got = await answer.json().catch(() => ({}));
      if (!answer.ok) throw new Error(got.error ? got.error + ". " + got.fix : "the panel answered " + answer.status);
      ui.library = null;
      setTimeout(openStorage);
    }, "Replace data");
  } });
  const kept = doc.backups.files;
  return [h("h3", { text: "Backup" }),
    h("p", { class: "store-use", text: "A backup is one .tar.gz file of the database, the Settings intervals, the keeping settings and the config. "
      + "Importing one replaces the panel's rows and settings, and adds its captures that are missing here." }),
    h("div", { class: "store-limit" }, h("label", {}, withCaptures, " With captures, " + fmtBytes(caps.bytes)), link,
      h("label", { class: "filebutton write" }, "Import backup", file)),
    kept.length ? h("div", { class: "wrap" }, h("table", {},
      h("tr", {}, h("th", { text: "Kept before a restore" }), h("th", { class: "n", text: "Size" }), h("th", { text: "Made" }), h("th", {})),
      kept.map((row) => h("tr", {}, h("td", { class: "path", text: row.name }), h("td", { class: "n", text: fmtBytes(row.bytes) }),
        h("td", { text: fmtWhen(row.at) }), h("td", { class: "act" }, h("a", { class: "quiet", href: "/api/storage/backups/" + encodeURIComponent(row.name),
          download: row.name, text: "Download" }), " ", h("button", { type: "button", class: "quiet write", text: "Delete", onclick: () => removeFiles(dialog,
          [row.name], "Delete this backup?", row.name + ", " + fmtBytes(row.bytes) + ", goes for good. It kept the panel's data from before a restore.") })))))) : null];
}
function crossMark() {
  return s("svg", { class: "lib-check", width: 14, height: 14, viewBox: "0 0 14 14", role: "img", "aria-label": "Not read" },
    s("path", { d: "M3 3L11 11M11 3L3 11", fill: "none", stroke: "var(--bad)", "stroke-width": 2.2, "stroke-linecap": "round" }));
}
const SOURCE_FROM = { page: "set here", config: "named in the config", usual: "at the usual place", found: "found in a Steam library", off: "off" };
async function fillGameFiles(box) {
  let doc;
  try { doc = await call("/api/sources"); } catch (error) { put(box, h("p", { class: "thelp", text: error.message })); return; }
  const write = !ui.doc.read_only;
  put(box, doc.sources.map((one) => {
    const input = h("input", { type: "text", value: one.set ? one.path : "", placeholder: "Path, or empty to find it",
      "aria-label": "Path of the " + one.label, spellcheck: false });
    const result = h("p", { class: "thelp source-check" });
    const check = async () => {
      try {
        const got = await call("/api/sources", { key: one.key, path: input.value, dry: true });
        put(result, got.ok ? checkMark() : crossMark(), (got.ok ? "Reads: " : "Not read: ") + got.detail + (got.path ? ", " + got.path : ""));
      } catch (error) { fault(error.message); }
    };
    const use = async (path) => {
      try { await call("/api/sources", { key: one.key, path }); await fillGameFiles(box); } catch (error) { fault(error.message); }
    };
    return h("div", { class: "source" },
      h("div", { class: "source-head" }, one.ok ? checkMark() : crossMark(), h("b", { text: one.label }),
        h("span", { text: (one.ok ? "" : "not read: ") + one.detail })),
      h("code", { class: "source-path", text: one.from === "off" ? "Off in the config"
        : one.path ? one.path + (one.from ? ", " + SOURCE_FROM[one.from] : "") : "No path found" }),
      write ? h("div", { class: "source-set" }, input,
        h("button", { type: "button", class: "write", text: "Check", onclick: check }),
        h("button", { type: "button", class: "write", text: "Use", onclick: () => use(input.value) }),
        one.set ? h("button", { type: "button", class: "write", text: "Find it again", onclick: () => use("auto") }) : null) : null,
      result);
  }), h("p", { class: "thelp", text: "The panel looks in every Steam library, Flatpak and Snap Steam included. A path set here is kept by the service "
    + "and is used in place of the config's." }));
}
async function openSettings() {
  const dialog = $("#settings"), gameFiles = h("div", { class: "sources" });
  fillGameFiles(gameFiles);
  const draw = (rows, keep) => {
    let group = "";
    const controls = () => [...dialog.querySelectorAll("button, input")], held = controls().indexOf(document.activeElement);
    const parts = ui.parts, standard = SECTIONS.map((part) => part.id);
    const moved = parts.order.join() !== standard.join() || parts.folded.length > 0 || parts.hidden.length > 0;
    const place = (change, key) => { setParts(change); draw(rows, key); };
    const without = (list, id) => list.filter((other) => other !== id);
    const partRows = parts.order.map((id, at) => {
      const part = SECTIONS.find((one) => one.id === id), el = h("div", { class: "seg", role: "group", "aria-label": part.name });
      seg(el, [["open", "Shown"], ["folded", "Collapsed"], ["hidden", "Hidden"]],
        parts.hidden.includes(id) ? "hidden" : parts.folded.includes(id) ? "folded" : "open", (key) => place((now) => {
          now.folded = without(now.folded, id).concat(key === "folded" ? [id] : []);
          now.hidden = without(now.hidden, id).concat(key === "hidden" ? [id] : []);
        }, key + ":" + id), true);
      [...el.children].forEach((button, i) => { button.dataset.keep = ["open", "folded", "hidden"][i] + ":" + id; });
      const step = (by, label, arrow) => (at + by < 0 || at + by >= parts.order.length ? h("span", {}) : h("button", {
        type: "button", class: "step", title: label, "aria-label": label + ": " + part.name, "data-keep": by + ":" + id, text: arrow,
        onclick: () => place((now) => { now.order.splice(at, 1); now.order.splice(at + by, 0, id); }, by + ":" + id),
      }));
      return h("div", { class: "prow" }, h("span", { text: part.name }), step(-1, "Move up", "\u2191"), step(1, "Move down", "\u2193"), el);
    });
    const choice = (label, options, value, pick) => {
      const el = h("div", { class: "seg", role: "group", "aria-label": label });
      seg(el, options, value, (key) => { pick(key); draw(rows); });
      return h("div", { class: "srow" }, h("span", { text: label }), el);
    };
    const look = (key, label, names) => choice(label, Look.keys[key].map((name) => [name, names(name)]), Look.read(key),
      (name) => Look.set(key, name));
    const chart = s("svg", { width: 150, height: 46, role: "img", "aria-label": "Sample of run lines, throttle and brake" },
      s("path", { d: "M2,34 L2,26 L30,18 L52,24 L78,12 L104,20 L104,34 Z", fill: "var(--good)" }),
      s("path", { d: "M104,34 L104,44 L122,44 L130,34 Z", fill: "var(--bad)" }),
      s("path", { d: "M2,16 L30,10 L52,15 L78,6 L104,11 L148,4", fill: "none", stroke: "var(--text-muted)", "stroke-width": 1.5, "stroke-dasharray": "5 3" }),
      s("path", { d: "M2,20 L30,7 L52,18 L78,9 L104,15 L148,8", fill: "none", stroke: "var(--series-1)", "stroke-width": 2 }));
    const sample = h("div", { class: "sample" },
      h("div", { class: "stripe", "aria-hidden": "true" }, h("i", {}), h("i", {}), h("i", {})),
      h("div", { class: "strip", "aria-hidden": "true" }, h("b", { text: "3" }), h("b", { text: "87" }),
        h("div", { class: "lped" }, h("i", { class: "thr", style: "transform:scaleY(.7)" })),
        h("div", { class: "lped" }, h("i", { class: "brk", style: "transform:scaleY(.35)" }))),
      h("div", { class: "ramp", "aria-hidden": "true" }, [1, 2, 3, 4].map((step) => h("i", { style: "background:var(--heat-" + step + ")" }))),
      chart, h("span", { class: "up", text: "\u22121.204 s" }), h("span", { class: "down", text: "+0.532 s" }),
      h("span", { class: "chip", text: "Log a run" }));
    put(dialog, h("form", { method: "dialog" }, h("h3", { text: "Settings" }),
      h("div", { class: "tgroup", text: "Look" }),
      look("scheme", "Scheme", (name) => ({ system: "System", light: "Light", dark: "Dark" })[name]),
      look("look", "Colours", (name) => Look.palettes.looks[name].name),
      look("vision", "Colour vision", (name) => Look.palettes.visions[name].name),
      sample,
      h("p", { class: "thelp", text: "Colour vision changes the colours of gains and losses, throttle and brake, and run lines." }),
      h("div", { class: "tgroup", text: "Units" }),
      choice("Distances, speeds and temperatures", [["metric", "Metric"], ["imperial", "Imperial"]], ui.units, (key) => {
        ui.units = key;
        localStorage.setItem("pn-units", key);
        if (live.el) buildLive();
        if (live.source && live.about.game) liveAbout();
        render();
      }),
      ui.doc.read_only ? null : [h("div", { class: "tgroup", text: "Other devices" }),
        ui.doc.lan && !ui.doc.lan.fault ? h("div", { class: "srow" }, h("span", { text: ui.doc.lan.writes ? "Open, may change" : "Open, may look" }),
          h("code", { text: ui.doc.lan.address }))
          : h("p", { class: "thelp", text: ui.doc.lan ? "Not open: " + ui.doc.lan.address + ", " + ui.doc.lan.fault + "."
            : "Off. Set lan address in the config to this machine's address on its network." })],
      h("div", { class: "tgroup", text: "Game files" }), gameFiles,
      h("div", { class: "tgroup srow" }, h("span", { text: "Sections" }), moved ? h("button", { type: "button", text: "Reset",
        onclick: () => place((now) => { now.order = standard.slice(); now.folded = []; now.hidden = []; }) }) : null),
      partRows,
      h("p", { class: "thelp", text: "Sections fill each column from its top in this order. Look, units and sections are kept in this browser."
        + (ui.doc.read_only ? "" : " Timing below is kept by the service.") }),
      (ui.doc.read_only ? [] : [...new Set(rows.map((row) => row.group))]).flatMap((name) => rows.filter((row) => row.group === name)).map((row) => {
        const input = h("input", { type: "number", min: row.min, max: row.max, value: row.value, "aria-label": row.label });
        const send = async (value) => {
          try { draw(await call("/timing", { [row.key]: value })); await load(true); } catch (error) { fault(error.message); }
        };
        input.addEventListener("change", () => send(Number(input.value)));
        const head = row.group !== group ? h("div", { class: "tgroup", text: "Timing: " + row.group }) : null;
        group = row.group;
        return [head, h("div", { class: "trow" }, h("span", { text: row.label }), input, h("span", { text: row.unit }),
          h("button", { type: "button", text: "Reset", onclick: () => send(row.default) })), h("p", { class: "thelp", text: row.help })];
      }), h("div", { class: "buttons" }, h("button", { type: "submit", text: "Close" }))));
    const again = keep ? $('[data-keep="' + keep + '"]', dialog) || $('[data-keep="' + -parseInt(keep, 10) + ":" + keep.split(":")[1] + '"]', dialog)
      : controls()[held];
    if (again) again.focus();
  };
  try { draw(await call("/timing")); dialog.showModal(); } catch (error) { fault(error.message); }
}

const SECTIONS = [
  { id: "lookback", name: "Last sitting", tall: 2, min: 900, grow: 1.3 },
  { id: "heat", name: "Seat time by day", tall: 3, min: 560, grow: 1 },
  { id: "progress", name: "Stage progress", tall: 15, min: 760, grow: 1.3 },
  { id: "plan", name: "Practice plan", tall: 12, min: 600, grow: 1 },
  { id: "changes", name: "Setup and rig changes", tall: 7, min: 710, grow: 1 },
  { id: "rallies", name: "Rallies", tall: 4, min: 630, grow: 1 },
  { id: "notes", name: "Notes", tall: 1.5, min: 400, grow: 1 },
];
function readParts() {
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem("pn-sections")); } catch (error) { saved = null; }
  const ids = SECTIONS.map((part) => part.id);
  const list = (value) => [...new Set(Array.isArray(value) ? value.filter((id) => ids.includes(id)) : [])];
  const order = list(saved && saved.order);
  return { order: order.concat(ids.filter((id) => !order.includes(id))), folded: list(saved && saved.folded), hidden: list(saved && saved.hidden) };
}
function setParts(change) {
  change(ui.parts);
  arrange();
  renderHeat();
  renderProgress();
  fitTables();
  try { localStorage.setItem("pn-sections", JSON.stringify(ui.parts)); } catch (error) { return; }
}
// Tables wider than their column get tighter cells, in two steps. One that fits keeps its plain cells.
function fitTables(root = $("#deck")) {
  const at = scrollY;
  for (const wrap of root.querySelectorAll(".wrap")) {
    wrap.classList.remove("tight", "tighter");
    for (const step of ["tight", "tighter"]) if (wrap.scrollWidth > wrap.clientWidth) wrap.classList.add(step);
  }
  if (scrollY !== at) scrollTo(0, at);
}
function split(tall, count) {
  if (count <= 1) return [tall.map((_, i) => i)];
  let best = null;
  for (let cut = 1; cut <= tall.length - count + 1; cut++) {
    const groups = [tall.slice(0, cut).map((_, i) => i)]
      .concat(split(tall.slice(cut), count - 1).map((group) => group.map((i) => i + cut)));
    const sums = groups.map((group) => group.reduce((sum, i) => sum + tall[i], 0));
    const score = [Math.max(...sums), sums.reduce((sum, value) => sum + value * value, 0)];
    if (!best || score[0] < best.score[0] || (score[0] === best.score[0] && score[1] < best.score[1])) best = { groups, score };
  }
  return best.groups;
}
function arrange() {
  const deck = $("#deck"), gutter = 26, state = ui.parts || (ui.parts = readParts());
  const el = (id) => $('[data-section="' + id + '"]');
  SECTIONS.forEach((part) => {
    const section = el(part.id), head = $("h2", section), folded = state.folded.includes(part.id);
    if (!$(".fold", head)) head.prepend(h("button", { type: "button", class: "fold", "aria-label": part.name, "data-fold": part.id }));
    $(".fold", head).setAttribute("aria-expanded", String(!folded));
    $(".fold", head).title = folded ? "Expand" : "Collapse";
    section.classList.toggle("folded", folded);
    section.hidden = state.hidden.includes(part.id);
  });
  const shown = state.order.filter((id) => !state.hidden.includes(id)).map((id) => SECTIONS.find((part) => part.id === id));
  const most = (group, key) => Math.max(...group.map((i) => shown[i][key]));
  let groups = shown.length ? null : [];
  for (let count = Math.min(3, shown.length); count >= 1 && !groups; count--) {
    const tried = split(shown.map((part) => part.tall), count);
    const need = tried.reduce((sum, group) => sum + most(group, "min"), gutter * (count - 1));
    if (count === 1 || need <= deck.clientWidth) groups = tried;
  }
  const key = groups.map((group) => group.map((i) => shown[i].id).join()).join("|") + "/" + state.hidden.join();
  if (deck.dataset.key === key) return;
  put(deck, groups.map((group) => h("div", { class: "col", style: "flex:" + most(group, "grow") + " 1 " + most(group, "min") + "px" },
    group.map((i) => el(shown[i].id)))), state.hidden.map(el));
  deck.dataset.key = key;
}

function renderUpdate() {
  const button = $("#update"), up = ui.doc.update;
  button.hidden = !(up && (up.to || up.restarting));
  if (button.hidden) return;
  button.disabled = up.restarting;
  button.textContent = up.restarting ? "Restarting" : "Update to " + up.to;
  button.title = up.restarting ? "" : up.kind === "checkout"
    ? up.behind + (up.behind === 1 ? " commit" : " commits") + " ahead on origin/main" : "A newer package is in the AUR";
}
function openUpdate(up) {
  const dialog = $("#form"), text = up.kind === "checkout"
    ? "This checkout cannot move forward by itself: " + up.blocked + ". Update it by hand, then restart the service."
    : "This install is a package. Update it with the command below. paceNotes restarts by itself once the new files are in place and no game runs.";
  put(dialog, h("form", { method: "dialog" }, h("h3", { text: "Update to " + up.to }), h("p", { text }),
    h("code", { class: "cmd", text: up.command }),
    h("div", { class: "buttons" },
      h("button", { type: "button", text: "Copy command", onclick: () => navigator.clipboard.writeText(up.command).catch(() => fault("the browser did not copy the command")) }),
      h("button", { type: "submit", class: "primary", text: "Close" }))));
  dialog.showModal();
}
async function applyUpdate() {
  const up = ui.doc.update, button = $("#update");
  if (up.kind !== "checkout" || up.blocked) { openUpdate(up); return; }
  button.disabled = true;
  button.textContent = "Updating";
  try { await call("/api/update", { commit: up.commit }); await load(true); } catch (error) { fault(error.message); await load(true); }
}

function render() {
  if (ui.game !== "all" && !ui.doc.games.some((g) => g.id === ui.game)) ui.game = "all";
  arrange();
  document.body.classList.toggle("readonly", !!ui.doc.read_only);
  renderUpdate();
  $("#version").textContent = ui.doc.version ? "paceNotes " + ui.doc.version : "";
  seg($("#game-filter"), [["all", "All games"]].concat(ui.doc.games.map((g) => [g.id, g.name])), ui.game, (key) => {
    ui.game = key;
    ui.allRuns = false;
    localStorage.setItem("pn-game", key);
    render();
  });
  $("#game-filter").hidden = ui.doc.games.length < 2;
  renderSeat();
  renderLamps();
  renderLookback();
  renderHeat();
  renderProgress();
  renderRuns();
  renderPlan();
  renderChanges();
  renderRallies();
  renderNotes();
  fitTables();
}

buildBinnacle();
document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-form]");
  if (button && ui.doc) FORMS[button.dataset.form]();
  const fold = event.target.closest("[data-fold]"), id = fold && fold.dataset.fold;
  if (fold && ui.doc) setParts((now) => { now.folded = now.folded.includes(id) ? now.folded.filter((other) => other !== id) : now.folded.concat(id); });
});
$("#settings-open").addEventListener("click", openSettings);
$("#storage-open").addEventListener("click", openStorage);
$("#setups-open").addEventListener("click", () => { if (ui.doc) openSetups(); });
$("#open-library").addEventListener("click", () => { if (ui.doc) openLibrary(); });
$("#update").addEventListener("click", applyUpdate);
document.addEventListener("visibilitychange", () => { if (document.hidden) liveClose(); else load(); });
let resizeTimer = null;
addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => { if (ui.doc) { arrange(); renderHeat(); renderProgress(); fitTables(); live.view = null; } }, 150);
});
setInterval(() => { if (ui.doc && !document.hidden) renderSeat(); }, 1000);
load().then(loop);
