"use strict";

// Gives the page its answers from files beside it, for a static copy with sample data. Every write is refused.
(() => {
  const real = window.fetch.bind(window), files = new Map();
  const TIMES = new Set(["at", "start", "last_seen", "created", "changed", "verdict_at", "now", "started", "last", "since"]);
  const file = (name) => {
    if (!files.has(name)) files.set(name, real("data/" + name + ".json").then((found) => (found.ok ? found.json() : null)));
    return files.get(name);
  };
  const answer = (doc, status = 200) => new Response(JSON.stringify(doc), { status, headers: { "Content-Type": "application/json" } });
  let shift = null;
  const moved = (value, key) => {
    if (Array.isArray(value)) return value.map((item) => moved(item));
    if (value && typeof value === "object") return Object.fromEntries(Object.entries(value).map(([name, item]) => [name, moved(item, name)]));
    return typeof value === "number" && TIMES.has(key) ? value + shift : value;
  };
  window.fetch = async (input, options) => {
    const url = new URL(typeof input === "string" ? input : input.url, location.href), path = url.pathname;
    if (!path.startsWith("/api/") && path !== "/timing") return real(input, options);
    if (options && options.method === "POST") {
      return answer({ error: "this demo keeps nothing", fix: "install paceNotes to log your own driving" }, 403);
    }
    const state = await file("state");
    if (shift === null) shift = Date.now() / 1000 - state.now;
    if (path === "/api/state") {
      const doc = moved(state);
      doc.now = Date.now() / 1000;
      doc.telemetry.acr.last = doc.now;
      return answer(url.searchParams.get("rev") === String(doc.rev)
        ? { rev: doc.rev, same: true, now: doc.now, started: doc.started, telemetry: doc.telemetry } : doc);
    }
    if (path === "/timing") return answer(await file("timing"));
    if (path === "/api/library") return answer(await file("library"));
    if (path === "/api/storage") return answer(moved(await file("storage")));
    if (path === "/api/sources") return answer(await file("sources"));
    const trace = path.match(/^\/api\/runs\/(\d+)\/trace$/);
    if (trace) return answer(await file("trace-" + trace[1]) || { error: "this run has no trace", fix: "choose a run with a Trace button" }, 200);
    if (path === "/api/heat") {
      return answer(await file("heat-" + url.searchParams.get("stage") + "-" + url.searchParams.get("car"))
        || { runs: 0, finished: 0, size: 100, best_ms: null, best_run: null, gain_ms: null, stretches: [] });
    }
    return answer({ error: "this demo has no such address", fix: "install paceNotes for its whole API" }, 404);
  };
  // Live stream: a file's readings, sent at the times they name and repeated.
  window.EventSource = class {
    constructor() {
      const began = performance.now(), heard = {};
      let sent = 0, lap = -1, course = [], given = 0, far = 0, mark = 0, last = null;
      Object.assign(this, { readyState: 1, heard, onmessage: null });
      const say = (name, doc) => {
        const hears = name ? heard[name] : this.onmessage;
        if (hears) hears({ data: JSON.stringify(doc) });
      };
      file("live").then((drive) => {
        const span = drive.rows.length * 1000 / drive.rate;
        say("meta", drive.about);
        this.timer = setInterval(() => {
          const now = performance.now() - began;
          if (now - sent * 1000 / drive.rate > 1000) sent = Math.floor(now * drive.rate / 1000);
          for (; sent * 1000 / drive.rate <= now; sent += 1) {
            const row = drive.rows[sent % drive.rows.length], round = Math.floor(sent / drive.rows.length);
            if (round !== lap) [lap, course, given, mark, last] = [round, drive.before.slice(), 0, 0, null];
            far += last ? Math.hypot(row[8] - last[8], row[9] - last[9]) : 0;
            last = row;
            if (far >= mark) {
              mark = far + 5;
              course.push([row[8], row[9], row[1]]);
            }
            say("", [round * span + row[0]].concat(row.slice(1)));
          }
          if (course.length > given) {
            say("course", { run: lap + 1, from: given, metres: Math.round(5 * drive.before.length + far), rows: course.slice(given) });
            given = course.length;
          }
        }, 4);
      });
    }

    addEventListener(name, hears) { this.heard[name] = hears; }

    close() {
      clearInterval(this.timer);
      this.readyState = 2;
    }
  };
  addEventListener("DOMContentLoaded", async () => {
    const state = await file("state"), note = document.createElement("p"), link = document.createElement("a");
    note.textContent = "Demo with sample data, to look around in. ";
    note.id = "demo-note";
    note.setAttribute("style", "margin:14px 0 0;color:var(--text-secondary);font-size:14px");
    if (state.repository) {
      link.href = state.repository;
      link.textContent = "Get paceNotes";
      link.setAttribute("style", "color:var(--text-primary)");
      note.append(link);
    }
    document.querySelector("header").after(note);
  });
})();
