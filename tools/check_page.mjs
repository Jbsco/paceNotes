// Opens the page in headless Firefox and checks what a person sees and can do.
//   node tools/check_page.mjs URL service|lan|demo
// A service is expected to get live readings meanwhile, as tools/drive.py sends them.
// Exits 1 when a check fails. Without Firefox it is skipped, or fails when E2E_REQUIRED is set.
import { hasFirefox, openFirefox, sleep } from "./firefox.mjs";

const [url, kind] = process.argv.slice(2);
if (!url || !["service", "lan", "demo"].includes(kind)) {
  console.log("usage: check_page.mjs URL service|lan|demo");
  process.exit(3);
}
if (!hasFirefox()) {
  console.log("check_page: firefox not found" + (process.env.E2E_REQUIRED ? "" : ", skipped"));
  process.exit(process.env.E2E_REQUIRED ? 1 : 0);
}
const page = await openFirefox();
let failed = 0;
const check = (name, ok, got) => {
  console.log((ok ? "ok    " : "FAIL  ") + name + (ok ? "" : ": " + JSON.stringify(got)));
  if (!ok) failed += 1;
};
const read = async (expression) => JSON.parse(await page.evaluate("(async () => JSON.stringify(await (" + expression + ")))()"));
const count = (selector) => "[...document.querySelectorAll(" + JSON.stringify(selector) + ")].filter((el) => el.offsetParent !== null).length";
const press = (selector, text) => page.evaluate("[...document.querySelectorAll(" + JSON.stringify(selector) + ")]"
  + (text ? ".find((el) => el.textContent === " + JSON.stringify(text) + ")" : "[0]") + ".click()");
try {
  await page.open(url);
  await page.until("!!document.querySelector('#deck .col') && !!document.querySelector('#lookback table')");
  await sleep(800);
  const seen = await read(`{ title: document.title, name: document.querySelector("h1").textContent,
    sections: document.querySelectorAll("#deck .col section").length, runs: document.querySelectorAll("#runs tr:not(.under)").length,
    days: document.querySelectorAll("#heat svg rect").length, steps: document.querySelectorAll("#plan li").length,
    rallies: document.querySelectorAll(".rally").length, notes: document.querySelectorAll("#notes li").length,
    changes: document.querySelectorAll("#changes tr.more, #changes tr:not(.under):not(.more)").length,
    sitting: document.querySelectorAll("#lookback tr.against").length, chart: document.querySelectorAll("#progress svg circle").length,
    total: document.querySelector("#trip-total").getAttribute("aria-label"), wide: document.documentElement.scrollWidth <= innerWidth }`);
  check("page is named paceNotes", seen.title === "paceNotes" && seen.name === "paceNotes", seen);
  check("seven sections stand in columns", seen.sections === 7, seen.sections);
  check("runs, days, plan, rallies, notes and changes are drawn",
    seen.runs > 10 && seen.days > 300 && seen.steps === 9 && seen.rallies === 4 && seen.notes === 5 && seen.changes > 7, seen);
  check("latest sitting sets runs against earlier ones", seen.sitting >= 2, seen.sitting);
  check("stage chart has its runs", seen.chart > 5, seen.chart);
  check("seat time counter has a value", /hours and minutes/.test(seen.total || ""), seen.total);
  check("nothing is wider than the window", seen.wide, seen.wide);
  // Widths where two and three columns are at their narrowest, and a common one, in the page's font and in its fallback.
  // Dates have a year once it has passed.
  await page.evaluate(`(() => { window.shortWhen = fmtWhen; fmtWhen = (at) => shortWhen(at).replace(/(?=\\s\\d\\d:)/, " 2025"); render(); })()`);
  const scrolling = [];
  for (const wide of [1740, 1920, 2400]) {
    await page.resize(wide);
    await page.until("innerWidth === " + wide);
    await sleep(300);
    for (const font of ["", "Arial"]) {
      await page.evaluate(`(() => { document.documentElement.style.setProperty("--body", "${font}"); fitTables(); })()`);
      scrolling.push(...await read(`[...document.querySelectorAll("#deck .wrap")].filter((el) => el.scrollWidth > el.clientWidth)
        .map((el) => el.closest("[data-section]").dataset.section + " at ${wide}${font && " in " + font}: " + (el.scrollWidth - el.clientWidth) + " px over")`));
    }
    await page.evaluate(`document.documentElement.style.removeProperty("--body"), 1`);
  }
  const dated = await read(`[...document.querySelectorAll("#runs td.t")].every((el) => el.textContent.includes(" 2025"))`);
  check("no table scrolls sideways in its column", dated && scrolling.length === 0, { dated, scrolling });
  await page.evaluate("(() => { fmtWhen = window.shortWhen; render(); })()");
  await page.resize(1600);
  await page.until("innerWidth === 1600");
  await sleep(300);
  const air = await read(`[...document.querySelectorAll("#runs tr:not(.under) td")].map((el) => el.textContent).filter((text) => /(^|, )air\\s/.test(text))`);
  check("runs show air temperature at their start", air.length > 3 && air.every((text) => /(^|, )air\s\u2212?\d+\.\d\s\u00b0C$/.test(text)), air.slice(0, 3));
  const skies = air.filter((text) => /^[a-z ]+\s\d\d:\d\d, air\s/.test(text));
  check("runs show weather and time of day from the save", skies.length > 3 && skies.length < air.length, skies.slice(0, 3));
  const fills = await read(`(() => {
    const step = (title) => [...document.querySelectorAll("#plan li")].find((el) => (el.querySelector("h3") || {}).textContent?.startsWith(title));
    const look = (li) => li && { which: li.querySelector("p.which").textContent,
      lit: [...li.querySelectorAll(".pulse rect")].filter((rect) => rect.getAttribute("fill") !== "var(--heat-0)").length };
    return { seat: look(step("Regular seat time")), change: look(step("One change at a time")) };
  })()`);
  check("plan steps fill their calendars from seat time and from changes", !!fills.seat && fills.seat.lit > 0
    && /^Counts seat time of /.test(fills.seat.which) && !!fills.change && /^Counts setup and rig changes/.test(fills.change.which), fills);

  await press("#lookback button.quiet");
  await page.until("document.querySelectorAll('#trace .trace-body svg').length === 2");
  const trace = await read(`{ map: document.querySelectorAll("#trace .trace-body div svg line").length,
    facts: document.querySelector("#trace p.empty").textContent, picks: ${count("#trace .trace-head select")} }`);
  check("a run's trace opens with its map", trace.map > 300 && /brake applications/.test(trace.facts), trace);
  const slid = await read(`{ band: [...document.querySelectorAll("#trace .trace-body svg text")].some((el) => /Heading against travel/.test(el.textContent)),
    facts: /Heading over 10\u00b0 from travel for \\d+ %/.test(document.querySelector("#trace p.empty").textContent),
    column: [...document.querySelectorAll("#lookback th")].some((el) => el.textContent === "Sliding") }`);
  check("trace and look back show heading against travel", slid.band && slid.facts && slid.column, slid);
  const speedPaint = await read(`document.querySelector("#trace .trace-body div svg line").getAttribute("stroke")`);
  await press("#trace .trace-body .seg button", "Sliding");
  await page.until(`/heading against travel/.test(document.querySelector("#trace .trace-body div svg").getAttribute("aria-label"))`);
  const painted = await read(`[...document.querySelectorAll("#trace .trace-body div svg line")].map((el) => el.getAttribute("stroke"))`);
  check("its map is coloured by sliding on request", new Set(painted).size >= 2 && painted.join() !== speedPaint, new Set(painted).size);
  await press("#trace .trace-body .seg button", "Speed");
  await press("#trace .trace-head .seg button", "All runs");
  await page.until("/runs with a trace/.test((document.querySelector('#trace p.empty') || {}).textContent || '')");
  const all = await read(`{ bars: document.querySelectorAll("#trace .trace-body svg rect").length,
    facts: document.querySelector("#trace p.empty").textContent,
    rings: [...document.querySelectorAll("#trace .trace-body div svg circle")].filter((el) => el.getAttribute("fill") === "none").length }`);
  check("all runs of a stage show time to gain", all.bars > 20 && /add up to/.test(all.facts), all);
  check("all runs mark where the car slides", all.rings > 0 && /Most sliding:/.test(all.facts), { rings: all.rings });
  await press("#trace .trace-head .seg button", "One run");
  await page.until(count("#trace .trace-head select") + " > 0");
  const hurt = await read(`(() => { const run = ui.doc.runs.find((r) => (ui.doc.traced[r.id] || {}).lost_s && r.offs); return run && { id: run.id, stage: run.stage, car: run.car }; })()`);
  const choose = (selector, value) => page.evaluate(`(() => { const el = document.querySelector(${JSON.stringify(selector)});
    el.value = ${JSON.stringify(String(value))}; el.dispatchEvent(new Event("change")); })()`);
  if (hurt) {
    await choose("#pick-stage", hurt.stage);
    await choose("#pick-car", hurt.car);
    await page.until(`[...document.querySelectorAll("#trace .trace-head select option")].some((el) => el.value === "${hurt.id}")`);
    await choose("#trace .trace-head select", hurt.id);
    await page.until("/Incidents cost about/.test((document.querySelector('#trace p.empty') || {}).textContent || '')");
  }
  const cost = hurt && await read(`{ facts: document.querySelector("#trace p.empty").textContent,
    labels: [...document.querySelectorAll("#trace .trace-body > svg text")].filter((el) => /^(off|spin|roll).*, \\d+\\.\\d s$/.test(el.textContent)).length,
    rings: [...document.querySelectorAll("#trace .trace-body div svg circle")].filter((el) => el.getAttribute("fill") === "none").length,
    without: [...document.querySelectorAll("#progress svg line")].filter((el) => el.getAttribute("stroke-dasharray") === "2 3").length }`);
  check("a run's trace shows the seconds each incident cost", !!cost && cost.labels >= 1 && cost.rings >= 1
    && /Incidents cost about \d+\.\d s against the run of .*: \d+\.\d s for the (off|spin|roll)/.test(cost.facts), cost);
  check("stage chart marks a run's time without its incidents", !!cost && cost.without >= 1, cost && cost.without);
  const backwards = await read(`[...document.querySelectorAll("#lookback th")].some((el) => el.textContent === "Backwards")`);
  check("trace and look back say when the car went backwards", backwards && !!cost
    && /Went backwards (once|twice|\d+ times), \d+ (m|ft) in all\./.test(cost.facts), { backwards, facts: cost && cost.facts });
  const wheel = await read(`(async () => {
    for (const run of ui.doc.runs.filter((r) => ui.doc.traced[r.id] && r.game === "dr2")) {
      if (((await traceOf(run)).wheels || []).length) return { id: run.id, stage: run.stage, car: run.car };
    }
    return null; })()`);
  if (wheel) {
    await choose("#pick-stage", wheel.stage);
    await choose("#pick-car", wheel.car);
    await page.until(`[...document.querySelectorAll("#trace .trace-head select option")].some((el) => el.value === "${wheel.id}")`);
    await choose("#trace .trace-head select", wheel.id);
    await page.until("/wheel stopped turning/.test((document.querySelector('#trace p.empty') || {}).textContent || '')");
  }
  const crossed = `{ facts: document.querySelector("#trace p.empty").textContent, crosses: document.querySelectorAll("#trace path.wheel").length,
    labels: [...document.querySelectorAll("#trace .trace-body > svg text")].filter((el) => / (wheel stopped|flat)$/.test(el.textContent)).length }`;
  const stopped = wheel && await read(crossed);
  check("a run's trace and map mark a wheel that stopped and a flat tyre", !!stopped && stopped.crosses === 2 && stopped.labels === 2
    && /Rear left wheel stopped turning at [\d.]+ (km|mi) and dragged for/.test(stopped.facts)
    && /Front right tyre looked flat from [\d.]+ (km|mi) to [\d.]+ (km|mi)\./.test(stopped.facts), stopped);
  await press("#trace .trace-head .seg button", "All runs");
  await page.until("/runs with a trace/.test((document.querySelector('#trace p.empty') || {}).textContent || '')");
  const everywhere = await read(crossed);
  check("all runs mark each wheel that stopped and each flat tyre", everywhere.crosses === 2 && /Wheels stopped turning at/.test(everywhere.facts)
    && /Tyres looked flat from/.test(everywhere.facts), everywhere);
  await press("#trace .trace-head .seg button", "One run");
  await page.until(count("#trace .trace-head select") + " > 0");
  if (hurt) {
    await choose("#pick-stage", hurt.stage);
    await choose("#pick-car", hurt.car);
    await page.until(`[...document.querySelectorAll("#trace .trace-head select option")].some((el) => el.value === "${hurt.id}")`);
    await choose("#trace .trace-head select", hurt.id);
    await page.until("/Incidents cost about/.test((document.querySelector('#trace p.empty') || {}).textContent || '')");
  }
  // Phone widths, in the page's font and in its fallback, with a trace that has a second incident 100 m after its first.
  if (hurt) await page.evaluate(`(async () => { const doc = await traceOf(ui.doc.runs.find((r) => r.id === ${hurt.id})), first = doc.incidents.items[0];
    doc.incidents.items.splice(1, 0, { ...first, metres: first.metres + 100, kinds: ["roll"], seconds: 1.8 }); })()`);
  const narrow = [];
  for (const [wide, font] of [[360, ""], [390, ""], [360, "Arial"], [390, "Arial"]]) {
    await page.evaluate(`document.documentElement.style.setProperty("--body", "${font}"), 1`);
    await page.resize(wide, 844);
    await page.until(`innerWidth === ${wide} && document.querySelector("#trace").dataset.sig.split("|").includes(String(document.querySelector("#trace").clientWidth))`);
    await sleep(300);
    narrow.push(...await read(`(() => { const root = document.documentElement, out = [], texts = [];
      if (root.scrollWidth > root.clientWidth) out.push("page " + (root.scrollWidth - root.clientWidth) + " px too wide: "
        + [...document.querySelectorAll("body *")].filter((el) => el.getBoundingClientRect().right > root.clientWidth && !el.closest(".wrap, #heat"))
          .map((el) => el.tagName.toLowerCase() + (el.id && "#" + el.id) + " " + el.textContent.trim().slice(0, 20)).slice(-3).join(", "));
      for (const el of document.querySelectorAll("#deck .said")) {
        const past = el.getBoundingClientRect().right - el.closest(".wrap").getBoundingClientRect().right;
        if (past > 0.5) out.push(el.closest("[data-section]").dataset.section + " text cut by " + Math.round(past) + " px");
      }
      const tall = Math.max(...[...document.querySelectorAll("#plan li > .seg button")].map((el) => el.offsetHeight));
      if (tall > 30) out.push("plan state buttons " + tall + " px high");
      for (const el of document.querySelectorAll("#trace .trace-body > svg text")) texts.push([el.textContent, el.getBoundingClientRect()]);
      texts.forEach(([one, a], i) => texts.slice(i + 1).forEach(([two, b]) => {
        if (Math.min(a.right, b.right) > Math.max(a.left, b.left) && Math.abs(a.bottom - b.bottom) < 10) out.push(one + " over " + two);
      }));
      return { out: [...new Set(out)].map((text) => text + " at ${wide}${font && " in " + font}"), said: document.querySelectorAll("#deck .said").length,
        lost: texts.filter(([text]) => /^(off|spin|roll).*, \\d+\\.\\d s$/.test(text)).length }; })()`).then((got) => got.lost > 1 && got.said > 5 ? got.out : [got]));
  }
  check("a phone shows the page in its width, with each text whole", !!hurt && narrow.length === 0, narrow);
  await page.evaluate(`document.documentElement.style.removeProperty("--body"), 1`);
  await page.resize(1600);
  await page.until("innerWidth === 1600");
  await sleep(300);
  const shared = await read(`(() => { const by = {};
    ui.doc.runs.filter((r) => ui.doc.traced[r.id] && r.finished).forEach((r) => { (by[r.stage] = by[r.stage] || new Set()).add(r.car); });
    return Number(Object.keys(by).find((stage) => by[stage].size > 1)) || null; })()`);
  if (shared) {
    await choose("#pick-stage", shared);
    await choose("#pick-car", 0);
    await page.until(`document.querySelectorAll("#progress table tr").length > 2 && document.querySelectorAll("#trace .trace-head select option:checked").length === 2`);
  }
  const across = shared && await read(`{ rows: document.querySelectorAll("#progress table tr").length - 1,
    fastest: [...document.querySelectorAll("#progress td.gap")].filter((el) => el.textContent === "fastest").length,
    behind: [...document.querySelectorAll("#progress td.gap")].filter((el) => /^\\+\\d+\\.\\d{3} s, \\+\\d+\\.\\d %$/.test(el.textContent)).length,
    cars: new Set([...document.querySelectorAll("#trace .trace-head select option:checked")].map((el) => el.textContent.replace(/^Against /, "").split(",")[0])).size }`);
  check("one stage shows its cars side by side, and traces of two cars together", !!across && across.rows >= 2 && across.fastest === 1
    && across.behind >= 1 && across.cars === 2, across);
  const titled = await read(`(() => { const stage = ui.doc.stages.find((s) => s.id === ui.stage) || {};
    return { head: (document.querySelector("#progress > h3") || {}).textContent, name: stage.name, km: stage.km }; })()`);
  check("stage progress names its stage with the stage's length", titled.km > 0 && !!titled.head && titled.head.startsWith(titled.name + ", ")
    && /^, \d+\.\d\d (km|mi), /.test(titled.head.slice(titled.name.length)), titled);
  const sectorRows = (title) => `(([...document.querySelectorAll("#progress .sectors")].find((el) => el.querySelector("h3").textContent === "${title}")
    || { querySelectorAll: () => [] }).querySelectorAll("tr").length - 1)`;
  const byCar = shared && await read(sectorRows("Best sectors by car"));
  if (shared) {
    await choose("#pick-car", await read(`[...document.querySelectorAll("#pick-car option")].find((el) => el.value !== "0").value`));
    await page.until(sectorRows("Sector times") + " > 1");
  }
  const sectors = shared && await read(`{ rows: ${sectorRows("Sector times")},
    best: document.querySelectorAll("#progress .sectors td.best").length,
    facts: (document.querySelector("#progress .sectors p") || {}).textContent }`);
  check("sector times show the best of each sector, for one car and by car", byCar >= 2 && !!sectors && sectors.rows >= 3
    && sectors.best >= 2 && /^Best sectors add up to \d+:\d\d\.\d{3}, \d+\.\d{3} s under the best run/.test(sectors.facts || ""), { byCar, sectors });

  await press('[data-fold="notes"]');
  check("a section collapses", await read(`document.querySelector('[data-section="notes"]').classList.contains("folded")`), false);
  await press('[data-fold="notes"]');

  const before = await read("getComputedStyle(document.documentElement).getPropertyValue('--lamp')");
  await press("#settings-open");
  await page.until("document.querySelector('#settings').open");
  const rows = await read("document.querySelectorAll('#settings .prow').length");
  await press("#settings .seg button", "Green");
  await sleep(200);
  const after = await read("getComputedStyle(document.documentElement).getPropertyValue('--lamp')");
  check("settings list seven sections and change colours at once", rows === 7 && before !== after, { rows, before, after });
  await page.until("document.querySelectorAll('#settings .source').length >= 2");
  const files = await read(`{ rows: document.querySelectorAll("#settings .source").length,
    marks: [...document.querySelectorAll("#settings .source-head svg")].map((el) => el.getAttribute("aria-label")),
    inputs: document.querySelectorAll("#settings .source-set input").length }`);
  if (kind === "service") {
    await page.evaluate(`{ const row = document.querySelector("#settings .source"), input = row.querySelector("input");
      input.value = "/nowhere/gameprocess_log.txt"; [...row.querySelectorAll("button")].find((el) => el.textContent === "Check").click(); }`);
    await page.until("/^Not read: not found/.test((document.querySelector('#settings .source-check') || {}).textContent || '')");
    await page.evaluate(`[...document.querySelector("#settings .source").querySelectorAll("button")].find((el) => el.textContent === "Use").click()`);
    await page.until("/set here$/.test((document.querySelector('#settings .source-path') || {}).textContent || '')");
    await page.evaluate(`[...document.querySelector("#settings .source").querySelectorAll("button")].find((el) => el.textContent === "Find it again").click()`);
    await page.until("(document.querySelector('#settings .source-path') || {}).textContent === 'Off in the config'");
    check("settings show each game file, check a path and set one", files.rows >= 2 && files.inputs === files.rows, files);
  } else {
    check("settings show each game file with a mark and no change where read only", files.rows >= 2 && files.inputs === 0
      && files.marks.every((mark) => mark === (kind === "demo" ? "Done" : mark)), files);
  }
  await press("#settings .seg button", "Amber");
  await page.evaluate("document.querySelector('#settings').close()");

  await press("#setups-open");
  await page.until("document.querySelector('#setups').open");
  const setups = await read(`{ cars: document.querySelectorAll("#setups .fits").length, first: document.querySelector("#setups .lib-item").textContent,
    values: document.querySelectorAll("#setups .values dt").length, writes: ${count("#setups .fits button")},
    runs: [...document.querySelectorAll("#runs td:nth-child(2) .sub")].map((el) => el.textContent) }`);
  const staged = await read(`(() => { const item = ui.doc.by_setup[0]; ui.stage = item.stage; ui.car = item.car; renderProgress();
    return [...document.querySelectorAll("#progress .by-setup tr")].map((tr) => [...tr.cells].map((el) => el.textContent)); })()`);
  check("stage progress shows a car's runs by setup", staged.length === 3 && staged[1][0] === "Gravel base" && staged[2][0] === "Gravel, freer rear"
    && staged.slice(1).every((row) => /^\d+/.test(row[2]) && /^\d:\d\d\.\d{3}$/.test(row[5])), staged);
  const rally = await read(`(() => { const card = document.querySelector(".rally"), fold = card.querySelector("details.around");
    fold.open = true;
    return { head: [...card.querySelector("table").rows[0].cells].map((el) => el.textContent), fold: fold.querySelector("summary").textContent,
      places: [...card.querySelector("table").rows].slice(1).map((tr) => tr.cells[[...card.querySelector("table").rows[0].cells].findIndex((el) => el.textContent === "Rally place")].textContent),
      around: [...fold.querySelectorAll("tr")].slice(1).map((tr) => [...tr.cells].map((el) => el.textContent)) }; })()`);
  check("a rally weekend shows its place after each leg and the cars around it", rally.places.join() === "3 of 31,2 of 31," && rally.fold === "Cars around after leg 2"
    && rally.around.length === 4 && rally.around[1][1] === "You" && rally.around[1][5] === "" && /^\u2212\d+\.\d{3}$/.test(rally.around[0][5])
    && /^\+\d+\.\d{3}$/.test(rally.around[2][5]) && rally.around[0][4] === "" && /^\d+:\d\d\.\d{3}$/.test(rally.around[3][3]), rally);
  check("setups list each car's values and the one in use, and runs name theirs", setups.cars === 2 && /in use since .*, [1-9]\d* runs/.test(setups.first)
    && setups.values >= 7 && new Set(setups.runs).size >= 2, setups);
  await page.evaluate(`[...document.querySelectorAll("#setups summary")].find((el) => el.textContent === "Compare two setups").click()`);
  await page.until("!!document.querySelector('#setups details[open] table.pair')");
  const mini = `[...document.querySelectorAll("#setups table.pair")].find((el) => /Gravel base/.test(el.textContent))`;
  const paired = `[...${mini}.rows].map((tr) => [...tr.cells].map((el) => el.querySelector("select") ? el.querySelector("select").selectedOptions[0].text : el.textContent))`;
  const pair = await read(paired);
  await page.evaluate(`(() => { const el = ${mini}.querySelector("select"); el.value = [...el.options].find((one) => !one.selected).value;
    el.dispatchEvent(new Event("change")); })()`);
  const turned = await read(paired);
  check("two setups stand side by side with the values that differ and each stage's median", pair[0][1] === "Gravel base" && pair[0][2] === "Gravel, freer rear"
    && pair.some((row) => row.join() === "Rear anti-roll bar,soft,medium,") && !pair.some((row) => row[0] === "Ride height")
    && pair.some((row) => /, median$/.test(row[0]) && /\d+ runs, \d+ of \d+ clean, sliding \d+ %/.test(row[2]) && /^\u2212\d+\.\d{3} s, \u2212\d+\.\d %$/.test(row[3])), pair);
  check("choosing the other setup turns the pair around", turned[0][1] === pair[0][2] && turned[0][2] === pair[0][1] && /^\+/.test(turned[turned.length - 1][3]), turned);
  if (kind === "service") {
    await press("#setups .buttons:last-child button", "New setup");
    await page.until("document.querySelector('#form').open");
    await page.evaluate(`(() => { const set = (key, value) => { const el = document.querySelector("#f-" + key); el.value = value; el.dispatchEvent(new Event("change")); };
      set("car", ui.doc.cars.find((car) => car.name === "Alpine A110").id); set("name", "End to end"); set("values", "Camber: -2 deg");
      set("at", "2020-01-01T10:00"); document.querySelector("#form button.primary").click(); })()`);
    await page.until(`document.querySelector('#setups').open && /End to end/.test(document.querySelector('#setups').textContent)`);
    const made = await read(`(() => { const setup = ui.doc.setups.find((one) => one.name === "End to end");
      return { values: setup.values, runs: setup.runs, all: ui.doc.runs.filter((run) => run.car === setup.car).length }; })()`);
    check("a new setup in use from an earlier time has the runs since then", made.values.join() === "Camber,-2 deg" && made.runs > 0 && made.runs === made.all, made);
  } else {
    check("setups offer no change where the page is read only", setups.writes === 0, setups);
  }
  await page.evaluate("document.querySelector('#setups').close()");
  await press("#open-library");
  await page.until("document.querySelector('#library').open && document.querySelectorAll('#library details.lib-top').length > 2");
  const lib = await read(`(async () => {
    const tops = document.querySelectorAll("#library details.lib-top").length, all = document.querySelector("#library .lib-count").textContent;
    const find = document.querySelector("#library input[type=search]");
    find.value = "flick";
    find.dispatchEvent(new Event("input"));
    await new Promise((go) => setTimeout(go, 100));
    const items = [...document.querySelectorAll("#library .lib-item")].filter((el) => el.offsetParent !== null);
    return { tops, all, found: items.length, marked: /, \\d+ done$/.test(all), title: items[0] && items[0].querySelector("b").textContent,
      adds: [...document.querySelectorAll("#library button.write")].filter((el) => el.offsetParent !== null && el.textContent === "Add to plan").length,
      writes: [...document.querySelectorAll("#library .write")].filter((el) => el.offsetParent !== null).length };
  })()`);
  check("library opens in categories and finds a drill", lib.tops >= 3 && /^\d+ of \d+(, \d+ done)?$/.test(lib.all) && lib.found === 1
    && lib.title === "Scandinavian flick", lib);
  if (kind === "service") {
    check("a library drill can be added to the plan", lib.adds === 1, lib);
    const steps = await read("document.querySelectorAll('#plan li').length");
    await press("#library button.write", "Add to plan");
    await page.until("document.querySelector('#form').open && document.querySelector('#form input').value === 'Scandinavian flick'");
    await page.evaluate("document.querySelector('#form button.primary').click()");
    await page.until(`document.querySelectorAll('#plan li').length === ${steps + 1}`);
    check("its step shows in the plan from the library", await read("[...document.querySelectorAll('#plan h3')].some((el) => /Scandinavian flick.*from the library/.test(el.textContent))"), true);
  } else {
    check("library shows done marks where the page is read only", lib.marked, lib.all);
    check("library offers no change where the page is read only", lib.writes === 0, lib);
    await page.evaluate("document.querySelector('#library').close()");
  }
  if (kind === "service") {
    const text = (sel) => `[...document.querySelectorAll(${JSON.stringify(sel)})]`;
    await press("#open-library");
    await page.until("document.querySelector('#library').open");
    await press("#library .seg button", "Items");
    await page.evaluate(`{ const find = document.querySelector('#library input[type=search]'); find.value = ''; find.dispatchEvent(new Event('input')); }`);
    await press("#library button.write", "New item");
    await page.until("document.querySelector('#form').open");
    await page.evaluate(`{ const f = document.querySelector('#form'), set = (key, value) => { const el = f.querySelector('#f-' + key); el.value = value; el.dispatchEvent(new Event('input')); };
      set('top', 'My drills'); set('sub', 'Hafren'); set('title', 'Two hairpin exits'); set('text', 'Full throttle out of both hairpins.');
      f.querySelector('button.primary').click(); }`);
    await page.until("document.querySelector('#library').open && /My drills/.test(document.querySelector('#library .lib-body').textContent)");
    await page.evaluate(`{ const find = document.querySelector('#library input[type=search]'); find.value = 'brake bias'; find.dispatchEvent(new Event('input')); }`);
    await page.until(`${text("#library .lib-item")}.filter((el) => el.offsetParent).length === 1`);
    await press("#library button.write", "Hide");
    await page.until(`${text("#library .lib-item")}.filter((el) => el.offsetParent).length === 0`);
    await page.evaluate(`{ const box = document.querySelector('#library .lib-hidden input'); box.checked = true; box.dispatchEvent(new Event('change')); }`);
    await page.until(`/hidden/.test((${text("#library .lib-item")}.find((el) => el.offsetParent) || {}).textContent || '')`);
    await press("#library button.write", "Show");
    await page.until(`!/, hidden/.test((${text("#library .lib-item")}.find((el) => el.offsetParent) || {}).textContent || '')`);
    check("library takes items of your own, and hides and shows any item", true, null);
    await page.evaluate("document.querySelector('#library').close()");
    const flickStep = `[...document.querySelectorAll("#plan li")].find((el) => /Scandinavian flick/.test(el.querySelector("h3").textContent))`;
    await page.evaluate(`[...${flickStep}.querySelectorAll(".seg button")].find((el) => el.textContent === "Done").click()`);
    await page.until(`ui.doc.plan.some((row) => row.lesson === "scandinavian-flick" && row.status === "done")`);
    const search = (words) => page.evaluate(`{ const find = document.querySelector('#library input[type=search]'); find.value = ${JSON.stringify(words)}; find.dispatchEvent(new Event('input')); }`);
    const seen = `${text("#library .lib-item")}.filter((el) => el.offsetParent)`;
    await press("#open-library");
    await page.until("document.querySelector('#library').open");
    await search("flick");
    await page.until(`${seen}.length === 1 && ${seen}[0].classList.contains("done")`);
    const fromPlan = await read(`${seen}[0].textContent`);
    await search("brake bias");
    await page.until(`${seen}.length === 1 && !${seen}[0].classList.contains("done")`);
    await press("#library button.write", "Done");
    await page.until(`${seen}.length === 1 && ${seen}[0].classList.contains("done")`);
    check("a plan step done marks its library item done, and an item can be marked by hand", /done .* with its plan step/.test(fromPlan), fromPlan);
    await press("#library button.write", "Clear done marks");
    await page.until("document.querySelector('#form').open && /marked done/.test(document.querySelector('#form').textContent)");
    await page.evaluate("document.querySelector('#form button.primary').click()");
    await page.until("document.querySelector('#library').open && ui.library && !ui.library.items.some((one) => one.done)");
    await search("");
    await page.until(`${text("#library .lib-item.done")}.length === 0 && !/done/.test(document.querySelector("#library .lib-count").textContent)`);
    check("done marks clear all at once after a confirmation", true, null);
    await page.evaluate(`{ const top = document.querySelector('#library details.lib-top'); if (!top.open) top.querySelector('summary').click();
      const sub = top.querySelector('details.lib-sub'); if (!sub.open) sub.querySelector('summary').click(); }`);
    await page.until("document.querySelector('#library details.lib-top details.lib-sub').open");
    const item = "document.querySelector('#library details.lib-top details.lib-sub .lib-item')";
    const before = await read(`(() => { const box = document.querySelector('#library'); box.scrollTop = 120;
      return { scroll: box.scrollTop, title: ${item}.querySelector('b').textContent }; })()`);
    await page.evaluate(`[...${item}.querySelectorAll('button')].find((el) => el.textContent === 'Done').click()`);
    await page.until(`ui.library && ui.library.items.some((one) => one.title === ${JSON.stringify(before.title)} && one.done)`);
    const after = await read(`{ open: document.querySelector('#library details.lib-top details.lib-sub').open,
      scroll: document.querySelector('#library').scrollTop }`);
    await page.evaluate(`[...${item}.querySelectorAll('button')].find((el) => el.textContent === 'Not done').click()`);
    await page.until(`ui.library && !ui.library.items.some((one) => one.title === ${JSON.stringify(before.title)} && one.done)`);
    check("library keeps its open categories and place after a change", after.open && Math.abs(after.scroll - before.scroll) < 2, { before, after });
    await page.evaluate("document.querySelector('#library').close()");
  }
  await press("#open-library");
  await page.until("document.querySelector('#library').open");
  await press("#library .seg button", "Regimens");
  await page.until("document.querySelectorAll('#library .lib-steps').length > 0");
  const regimens = await read(`{ cards: document.querySelectorAll("#library .lib-item").length,
    exports: [...document.querySelectorAll("#library button")].filter((el) => el.textContent === "Export" && el.offsetParent !== null).length,
    adds: [...document.querySelectorAll("#library .write")].filter((el) => el.offsetParent !== null).length,
    first: document.querySelector("#library .lib-steps").children.length }`);
  check("included regimens are listed and each can be exported", regimens.cards >= 10 && regimens.exports === regimens.cards, regimens);
  if (kind === "service") {
    const steps = await read("document.querySelectorAll('#plan li').length");
    await page.evaluate("[...document.querySelectorAll('#library button.write')].find((el) => el.textContent === 'Add to plan').click()");
    await page.until("document.querySelector('#form').open");
    await page.evaluate("document.querySelector('#form button.primary').click()");
    await page.until(`document.querySelectorAll('#plan li').length === ${steps + regimens.first}`);
    await press("#open-library");
    await page.until("document.querySelectorAll('#library .lib-steps').length > 0");
    await page.evaluate("[...document.querySelectorAll('#library button.write')].find((el) => el.textContent === 'Save plan as regimen').click()");
    await page.until("document.querySelector('#form').open");
    await page.evaluate("const box = document.querySelector('#form input'); box.value = 'End to end week'; box.dispatchEvent(new Event('input')); document.querySelector('#form button.primary').click()");
    await page.until("(ui.doc.regimens || []).some((row) => row.title === 'End to end week')");
    check("a regimen adds its steps to the plan, and the plan saves as a regimen", true, null);
  } else {
    check("regimens offer no change where the page is read only", regimens.adds === 0, regimens);
    await page.evaluate("document.querySelector('#library').close()");
  }
  if (kind === "service") {
    const stepAt = await read("[...document.querySelectorAll('#plan li')].findIndex((li) => li.querySelector('.pulse svg'))");
    await page.evaluate(`[...document.querySelectorAll('#plan li')][${stepAt}].querySelector('.tools button.write').click()`);
    await page.until("document.querySelector('#form').open");
    await page.evaluate("const runs = [...document.querySelectorAll('#form select')].find((el) => [...el.options].some((o) => o.value === 'clean')); runs.value = 'clean'; runs.dispatchEvent(new Event('change')); document.querySelector('#form button.primary').click()");
    await page.until(`/Counts clean runs in the /.test([...document.querySelectorAll('#plan li')][${stepAt}].textContent)`);
    check("a plan step's calendar counts the runs chosen for it", true, null);
    const warmUp = "[...document.querySelectorAll('#plan li')].find((li) => /warm-up/.test(li.textContent))";
    const named = await read(`{ calendar: !!${warmUp}.querySelector('.pulse svg'), text: ${warmUp}.querySelector('p.which').textContent }`);
    const row = `[...document.querySelectorAll('#runs tr')].find((tr) => [...tr.querySelectorAll('button')].some((b) => b.textContent === 'Step'
      && b.title === 'Plan step: Two calm warm-up runs'))`;
    await page.evaluate(`[...${row}.querySelectorAll('button')].find((b) => b.textContent === 'Step').click()`);
    await page.until("document.querySelector('#form').open");
    await page.evaluate("const pick = document.querySelector('#form select'); pick.value = 'none'; pick.dispatchEvent(new Event('change')); document.querySelector('#form button.primary').click()");
    await page.until(`ui.doc.runs.filter((run) => run.step && /warm-up/.test((ui.doc.plan.find((step) => step.id === run.step) || {}).title || '')).length === 2`);
    check("a step without a car gets a calendar of the runs that name it, and a run's step can change",
      named.calendar && /^Counts runs that name this step/.test(named.text), named);
  }
  if (kind === "service") {
    const writes = await read(`{ forms: ${count("[data-form]")}, counts: ${count("#runs button.write")} }`);
    check("write controls are shown", writes.forms >= 6 && writes.counts >= 10, writes);
    const added = await read("(async () => { await call('/api/notes', { kind: 'note', text: 'Added by the end to end check.' }); await load(true); return document.querySelectorAll('#notes li').length })()");
    check("a note added through the API shows on the page", added === 6, added);
  } else if (kind === "lan") {
    const lan = await read(`{ readonly: document.body.classList.contains("readonly"), forms: ${count("[data-form]")},
      dels: ${count("button.del")}, counts: ${count("button.write")}, update: ${count("#update")}, demo: !!document.querySelector("#demo-note") }`);
    check("another device sees the page read only", lan.readonly && lan.forms === 0 && lan.dels === 0 && lan.counts === 0 && lan.update === 0 && !lan.demo, lan);
    const refused = await read("call('/api/notes', { kind: 'note', text: 'x' }).then(() => 'kept', (error) => error.message)");
    check("another device cannot write", /change nothing/.test(refused), refused);
  } else {
    const demo = await read(`{ readonly: document.body.classList.contains("readonly"), forms: ${count("[data-form]")},
      note: (document.querySelector("#demo-note") || {}).textContent, live: !document.querySelector("#live").hidden,
      clock: (document.querySelector(".live-clock b") || {}).textContent }`);
    check("demo is read only and says what it is", demo.readonly && demo.forms === 0 && /sample data/.test(demo.note || ""), demo);
    const refused = await read("call('/api/notes', { kind: 'note', text: 'x' }).then(() => 'kept', (error) => error.message)");
    check("demo refuses a write", /keeps nothing/.test(refused), refused);
  }
  await page.until("!document.querySelector('#live').hidden && /frames a second/.test(document.querySelector('#lamp-telemetry').textContent)");
  const strip = await read(`new Promise((done) => {
    const bar = document.querySelector(".live-rpm i"), clock = document.querySelector(".live-clock b"), seen = [];
    const began = performance.now();
    const frame = () => {
      seen.push([bar.style.transform, clock.textContent]);
      if (seen.length < 121) return requestAnimationFrame(frame);
      const rates = document.querySelector("#lamp-telemetry").textContent.match(/(\\d+) values and (\\d+) frames a second/) || [];
      done({ bars: seen.filter((now, at) => at && now[0] !== seen[at - 1][0]).length, clocks: new Set(seen.map((now) => now[1])).size,
        ms: Math.round(performance.now() - began),
        values: Number(rates[1]), drawn: Number(rates[2]), clock: clock.textContent, gear: document.querySelector(".live-gear b").textContent,
        stage: document.querySelector(".live-progress span").textContent });
    };
    requestAnimationFrame(frame);
  })`);
  check("live strip shows gear, clock and share of the stage", /^\d$/.test(strip.gear) && /^\d:\d\d\.\d\d$/.test(strip.clock) && /^\d+ % of stage$/.test(strip.stage), strip);
  // Its clock reads to 10 ms, so it can show a new time on each frame that comes 10 ms or more after the last.
  check("live strip gets its game's readings and draws between them",
    strip.values >= 60 && strip.drawn >= 20 && strip.bars >= 40 && strip.clocks >= 0.8 * Math.min(121, strip.ms / 10), strip);
  await page.until("live.course && live.course.shown > 10 && live.view && live.view.rows > 10", 20000);
  const inked = (canvas) => { const pen = canvas.getContext("2d"), data = pen.getImageData(0, 0, canvas.width, canvas.height).data;
    let lit = 0; for (let i = 3; i < data.length; i += 4) if (data[i]) lit += 1; return lit; };
  const course = await read(`(async () => {
    const box = document.querySelector(".live-course canvas");
    let small, lit, large;
    for (let tries = 0; tries < 3 && !(large && large.lit > lit); tries++) {
      small = box.clientHeight;
      lit = (${inked})(box);
      document.querySelector(".live-foot button").click();
      await new Promise((go) => setTimeout(go, 600));
      large = { on: document.querySelector("#live").classList.contains("large"), high: box.clientHeight, lit: (${inked})(box),
        label: document.querySelector(".live-foot button").textContent };
      document.querySelector(".live-foot button").click();
      await new Promise((go) => setTimeout(go, 300));
    }
    return { small, lit, large, driven: document.querySelector(".live-foot span").textContent, kept: localStorage.getItem("pn-course") };
  })()`);
  check("course so far is drawn beside the live values", course.lit > 200 && / driven$/.test(course.driven), course);
  check("course opens larger below the live values, and back", course.large.on && course.large.high > 2 * course.small
    && course.large.lit > course.lit && course.large.label === "Smaller" && course.kept === "small", course);
  await press("#storage-open");
  await page.until("document.querySelector('#storage').open && !!document.querySelector('#storage .store-meter')");
  const store = await read(`{ kept: [...document.querySelectorAll("#storage .store-files td:first-child")].map((el) => el.textContent),
    use: document.querySelector("#storage .store-use").textContent, inputs: document.querySelectorAll("#storage input").length,
    downloads: document.querySelectorAll("#storage a[download]").length, rows: document.querySelector("#storage .store-rows").textContent }`);
  check("storage shows where the data is kept and how much of the capture limit is in use",
    store.kept.includes("Database") && store.kept.includes("Captures") && /% of the \d+ MB kept/.test(store.use) && /runs \d+/.test(store.rows), store);
  if (kind === "service") {
    await page.evaluate("{ const box = document.querySelector('#storage .store-limit input'); box.value = '1500'; [...document.querySelectorAll('#storage button')].find((el) => el.textContent === 'Set limit').click(); }");
    await page.until("/of the 1500 MB kept/.test((document.querySelector('#storage .store-use') || {}).textContent || '')");
    await page.evaluate("{ const box = document.querySelector('#storage .store-limit input'); box.value = '2000'; [...document.querySelectorAll('#storage button')].find((el) => el.textContent === 'Set limit').click(); }");
    await page.until("/of the 2000 MB kept/.test((document.querySelector('#storage .store-use') || {}).textContent || '')");
    check("storage sets the capture limit", store.inputs >= 1, store);
    const backup = await read(`{ link: (document.querySelector("#storage a.button[download]") || {}).getAttribute?.("href"),
      import: !!document.querySelector("#storage input[type=file]"), box: !!document.querySelector('#storage input[aria-label="Include captures"]') }`);
    await page.evaluate("{ const box = document.querySelector('#storage input[aria-label=\"Include captures\"]'); box.checked = true; box.dispatchEvent(new Event('change')); }");
    const withCaptures = await read(`document.querySelector("#storage a.button[download]").getAttribute("href")`);
    await page.evaluate("{ const box = document.querySelector('#storage input[aria-label=\"Days whole traces are kept\"]'); box.value = '30'; [...document.querySelectorAll('#storage button')].find((el) => el.textContent === 'Save keeping').click(); }");
    await page.until("document.querySelector('#form').open && /traces are thinned to one row every 25 m/.test(document.querySelector('#form').textContent)");
    const asked = await read("document.querySelector('#form').textContent");
    await page.evaluate("[...document.querySelectorAll('#form button')].find((el) => el.textContent === 'Cancel').click()");
    const untouched = await read("fetch('/api/storage').then((r) => r.json()).then((doc) => [doc.traces.thinned, doc.ageing.trace_days])");
    await page.evaluate("document.querySelector('#storage-open').click()");
    await page.until("document.querySelector('#storage').open && !!document.querySelector('#storage .store-keep')");
    await page.evaluate("{ const box = document.querySelector('#storage input[aria-label=\"Days captures are kept\"]'); box.value = '30'; [...document.querySelectorAll('#storage button')].find((el) => el.textContent === 'Save keeping').click(); }");
    await page.until("/until 30 days old/.test((document.querySelector('#storage .store-keep') || {}).previousElementSibling?.textContent || '')");
    await page.evaluate("{ const box = document.querySelector('#storage input[aria-label=\"Days captures are kept\"]'); box.value = ''; [...document.querySelectorAll('#storage button')].find((el) => el.textContent === 'Save keeping').click(); }");
    await page.until("/Captures are kept until the size limit\\./.test((document.querySelector('#storage .store-keep') || {}).previousElementSibling?.textContent || '')");
    check("storage asks before thinning old traces, and sets how long captures are kept",
      /cannot come back/.test(asked) && untouched[0] === 0 && untouched[1] === null, { asked, untouched });
    check("storage exports a backup, with captures on request, and imports one", backup.link === "/api/storage/backup" && backup.import
      && withCaptures === "/api/storage/backup?captures=1", { backup, withCaptures });
    const restored = await read(`(async () => {
      const archive = await (await fetch("/api/storage/backup")).blob();
      const answer = await fetch("/api/storage/restore", { method: "POST", body: archive, headers: { "X-Pace-Notes": "1", "Content-Type": "application/gzip" } });
      return (await answer.json()).kept_before;
    })()`);
    await page.evaluate("document.querySelector('#storage').close(); document.querySelector('#storage-open').click()");
    await page.until(`[...document.querySelectorAll("#storage td.path")].some((el) => el.textContent === ${JSON.stringify(restored)})`);
    await page.evaluate(`[...document.querySelectorAll("#storage button")].find((el) => el.textContent === "Delete").click()`);
    await page.until("document.querySelector('#form').open && /goes for good/.test(document.querySelector('#form').textContent)");
    await page.evaluate("document.querySelector('#form button.primary').click()");
    await page.until(`document.querySelector('#storage').open && !!document.querySelector('#storage .store-meter')
      && ![...document.querySelectorAll("#storage td.path")].some((el) => el.textContent === ${JSON.stringify(restored)})`);
    check("an import keeps the data from before, and that backup can be deleted after a confirmation", /^pace-notes-before-restore-/.test(restored || ""), restored);
  } else {
    check("storage offers no change or download where the page is read only", store.inputs === 0 && store.downloads === 0, store);
  }
  await page.evaluate("document.querySelector('#storage').close()");
  check("no script error", page.errors.length === 0, page.errors.slice(0, 3));
} catch (error) {
  check("check ran to its end", false, String(error.message || error));
} finally {
  await page.close();
}
console.log(failed ? "check_page: " + failed + " failed" : "check_page: " + kind + " page passes");
process.exit(failed ? 1 : 0);
