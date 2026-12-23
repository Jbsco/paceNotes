// Headless Firefox over WebDriver BiDi, with nothing beyond Node and Firefox.
import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

export const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
export const hasFirefox = () => spawnSync("firefox", ["--version"], { stdio: "ignore" }).status === 0;

export async function openFirefox(width = 1600, height = 1000) {
  const profile = mkdtempSync(join(tmpdir(), "pace-notes-firefox-"));
  const port = 9300 + Math.floor(Math.random() * 400);
  const firefox = spawn("firefox", ["--headless", "--no-remote", "--profile", profile, "--remote-debugging-port", String(port), "about:blank"],
    { stdio: ["ignore", "ignore", "pipe"] });
  await new Promise((ready, failed) => {
    const timer = setTimeout(() => failed(new Error("firefox did not start")), 60000);
    firefox.stderr.on("data", (text) => {
      if (String(text).includes("WebDriver BiDi listening")) { clearTimeout(timer); ready(); }
    });
  });
  const socket = new WebSocket("ws://127.0.0.1:" + port + "/session");
  await new Promise((open) => socket.addEventListener("open", open));
  const waiting = new Map(), errors = [];
  let last = 0;
  socket.addEventListener("message", (event) => {
    const message = JSON.parse(event.data);
    if (message.method === "log.entryAdded" && message.params.level === "error") errors.push(message.params.text);
    const asked = waiting.get(message.id);
    if (!asked) return;
    waiting.delete(message.id);
    if (message.type === "error") asked.failed(new Error(message.message || message.error));
    else asked.done(message.result);
  });
  const send = (method, params) => new Promise((done, failed) => {
    waiting.set(++last, { done, failed });
    socket.send(JSON.stringify({ id: last, method, params }));
  });
  await send("session.new", { capabilities: {} });
  await send("session.subscribe", { events: ["log.entryAdded"] });
  const context = (await send("browsingContext.getTree", {})).contexts[0].context;
  await send("browsingContext.setViewport", { context, viewport: { width, height } });
  const evaluate = async (expression) => {
    const got = await send("script.evaluate", { expression, target: { context }, awaitPromise: true, resultOwnership: "none" });
    if (got.type === "exception") throw new Error("page: " + (got.exceptionDetails ? got.exceptionDetails.text : "exception"));
    return got.result ? got.result.value : undefined;
  };
  return {
    errors,
    evaluate,
    resize: (wide, high = height) => send("browsingContext.setViewport", { context, viewport: { width: wide, height: high } }),
    open: (url) => send("browsingContext.navigate", { context, url, wait: "complete" }),
    until: async (expression, ms = 20000) => {
      for (const end = Date.now() + ms; Date.now() < end; await sleep(150)) {
        if (await evaluate(expression)) return;
      }
      throw new Error("timed out waiting for " + expression);
    },
    close: async () => {
      try { await send("session.end", {}); } finally {
        // Firefox writes to its profile until it has ended.
        const ended = new Promise((done) => (firefox.exitCode === null && firefox.signalCode === null ? firefox.once("exit", done) : done()));
        firefox.kill();
        const late = setTimeout(() => firefox.kill("SIGKILL"), 10000);
        await ended;
        clearTimeout(late);
        rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
      }
    },
  };
}
