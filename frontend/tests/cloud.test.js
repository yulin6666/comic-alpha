const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const crypto = require("node:crypto");
const source = name => fs.readFileSync(path.join(__dirname, "../js", name), "utf8");

function context(fetcher) {
  const data = new Map();
  const runtime = { mode: "cloud", apiBaseUrl: "/api", workspaceId: "space-a",
    csrfToken: "csrf-a", textProvider: "openai", textModel: "allowed-text",
    imageProvider: "openai", imageModel: "allowed-image", user: { id: "user-a" }, workspace: { name: "我的空间" } };
  const window = { COMIC_RUNTIME: runtime, fetch: fetcher, addEventListener() {} };
  const storage = { getItem: key => data.get(key) ?? null, setItem: (key, value) => data.set(key, value), removeItem: key => data.delete(key) };
  const ctx = vm.createContext({ window, localStorage: storage, console, URL, Headers, Response, Request,
    crypto, DOMException, location: { href: "https://app.test/", origin: "https://app.test", assign() {} },
    document: { addEventListener() {} }, setTimeout: fn => fn(), setInterval() {} });
  return { ctx, window, data, storage };
}

test("cloud requests attach CSRF and idempotency and return durable job results", async () => {
  const calls = [];
  let polls = 0;
  const { ctx, window } = context(async (input, init) => {
    const url = String(input);
    calls.push({ url, init });
    if (url === "/api/generate") return Response.json({ job_id: "job-a" }, { status: 202 });
    if (url === "/api/jobs/job-a") return Response.json(++polls === 1 ? { status: "running" } :
      { status: "succeeded", http_status: 200, result: { pages: [{ title: "done" }] } });
    if (url === "/api/me") return Response.json({ credits: 10 });
    if (url === "/api/jobs") return Response.json({ jobs: [] });
    throw new Error("unexpected request");
  });
  vm.runInContext(source("cloud.js"), ctx);
  const response = await window.fetch("/api/generate", { method: "POST", body: "{}" });
  assert.equal(response.status, 200);
  assert.equal((await response.json()).pages[0].title, "done");
  assert.equal(calls[0].init.headers.get("X-CSRF-Token"), "csrf-a");
  assert.ok(calls[0].init.headers.get("Idempotency-Key"));
  assert.equal(polls, 2);
});

test("cloud credentials never attach to external URLs", async () => {
  let seen;
  const { ctx, window } = context(async (input, init) => { seen = init; return Response.json({}); });
  vm.runInContext(source("cloud.js"), ctx);
  await window.fetch("https://external.test/api/test", { method: "POST" });
  assert.equal(seen.headers, undefined);
});

test("cloud config ignores saved API credentials and local provider overrides", () => {
  const { ctx, window, storage } = context();
  storage.setItem("comic_api_key", "old-personal-secret");
  storage.setItem("comic_google_api_key", "old-personal-google-secret");
  storage.setItem("comic_ai_config", JSON.stringify({ modelProvider: "codex", model: "private-model" }));
  vm.runInContext(source("config.js"), ctx);
  assert.equal(window.ConfigManager.loadApiKey(), "");
  assert.equal(window.ConfigManager.loadGoogleApiKey(), "");
  assert.equal(window.ConfigManager.getCurrentConfig().model, "allowed-text");
  assert.equal(window.ConfigManager.getCurrentConfig().textProvider, "openai");
});

test("cloud workspace never migrates another account or desktop legacy caches", () => {
  const { ctx, window, storage } = context();
  storage.setItem("comicperfect_console_v1", JSON.stringify({ "private-draft": { id: "private-draft", idea: "private" } }));
  storage.setItem("comic_sessions", JSON.stringify({ "old-session": { id: "old-session", prompt: "private" } }));
  vm.runInContext(source("consoleStore.js"), ctx);
  const store = new window.ConsoleStore();
  assert.equal(store.all().length, 0);
  assert.equal(store.legacyAllowed, false);
  assert.equal(store.create("single").style, "american");
  assert.equal(storage.getItem("comicperfect_console_v1:owner"), null);
});

test("public creator flow does not demand a browser API key", () => {
  const { ctx, window } = context();
  vm.runInContext(source("config.js"), ctx);
  vm.runInContext(source("consoleStore.js"), ctx);
  vm.runInContext(source("app.js"), ctx);
  const config = vm.runInContext("UIController.prototype.textConfig.call({})", ctx);
  assert.equal(config.text_provider, "openai");
  assert.equal(config.api_key, "");
  assert.equal(config.google_api_key, "");
});
