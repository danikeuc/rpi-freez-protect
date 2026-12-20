import assert from "node:assert/strict";
import { createServer } from "node:http";
import { connect } from "node:net";
import test from "node:test";

const route = "/api/v1/display/observation";
const token = "g4r_" + "ab".repeat(32);
const first = "0123456789abcdef";
const second = "1123456789abcdef";
const idle = Object.freeze({ mode: "manual_timed", command: "DRAIN", state: "MANUAL_DRAIN",
  reason: "manual_idle", action: "TIMED_SHOWER", action_enabled: false });

// Test double for an already-published control decision. Reads have no driver,
// publication callback or timer-expiration callback.
function observer(readPublication, clock) {
  let lastClock = -Infinity;
  return createServer((req, res) => {
    const send = (code, payload) => {
      const body = payload ? JSON.stringify(payload) : "";
      res.writeHead(code, { "Content-Type": "application/json", "Cache-Control": "no-store",
        "Content-Length": Buffer.byteLength(body), Connection: "close" });
      res.end(body);
    };
    if (req.url !== route) return send(404);
    if (req.method !== "GET") return send(405);
    const headers = req.headersDistinct;
    const single = (key, value) => headers[key]?.length === 1 && headers[key][0] === value;
    const allowed = ["host", "x-gen4-token", "x-gen4-request", "cache-control", "accept", "connection"];
    if (req.httpVersion !== "1.0" || Object.keys(headers).some(key => !allowed.includes(key)) ||
        !single("cache-control", "no-store")) return send(400);
    if (!single("x-gen4-token", token)) return send(401);
    const id = headers["x-gen4-request"]?.[0];
    if (!id || !single("x-gen4-request", id) || !/^[0-9a-f]{16}$/.test(id)) return send(400);

    const entry = readPublication();
    const now = clock();
    if (!Number.isFinite(now) || now < 0 || now < lastClock) return send(503);
    lastClock = now;
    if (!entry || entry.fields.state === "FAULT" || !Number.isFinite(entry.at) ||
        entry.at < 0 || now < entry.at) return send(503);
    const age = Math.ceil(now - entry.at);
    let budget = Math.min(5000, 45000 - age);
    let remaining = 0;
    if (entry.fields.state === "TIMED_SHOWER") {
      if (!Number.isFinite(entry.deadline)) return send(503);
      const timeLeft = entry.deadline - now;
      budget = Math.min(budget, Math.floor(timeLeft));
      remaining = Math.ceil(timeLeft / 1000);
    }
    if (budget <= 0) return send(503);
    send(200, { ...entry.fields, remaining_seconds: remaining, request_id: id,
      decision_age_ms: age, valid_for_ms: budget });
  });
}

function request(port, id, options = {}) {
  const headers = [options.line ?? ("GET " + route + " HTTP/1.0"), "Host: 127.0.0.1",
    "Cache-Control: no-store", "X-Gen4-Token: " + (options.token ?? token),
    "X-Gen4-Request: " + id, ...(options.extra ?? []), "", ""];
  return new Promise((resolve, reject) => {
    const socket = connect(port, "127.0.0.1", () => socket.write(headers.join("\r\n")));
    let wire = "";
    socket.setEncoding("utf8").on("data", chunk => { wire += chunk; });
    socket.on("error", reject).on("end", () => {
      const [head, body] = wire.split("\r\n\r\n");
      resolve({ code: Number(head.split(" ")[1]), head, body });
    });
  });
}

test("observation reads echo each poll and spend the original publication and timer budgets", async t => {
  let now = 100, entry = { fields: idle, at: now };
  const server = observer(() => entry, () => now);
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  t.after(() => new Promise(resolve => server.close(resolve)));
  const poll = (id = first, options) => request(server.address().port, id, options);
  const good = async (id, age, budget, remaining) => {
    const { code, head, body } = await poll(id);
    assert.equal(code, 200);
    assert.match(head, /Content-Type: application\/json\r\n/i);
    assert.match(head, /Cache-Control: no-store\r\n/i);
    assert.ok(head.includes("Content-Length: " + Buffer.byteLength(body) + "\r\n"));
    assert.deepEqual(JSON.parse(body), { ...entry.fields, remaining_seconds: remaining,
      request_id: id, decision_age_ms: age, valid_for_ms: budget });
  };
  await good(first, 0, 5000, 0);
  now += 30000;
  await good(second, 30000, 5000, 0);
  now = entry.at + 44998.5;
  await good(first, 44999, 1, 0);
  const unavailable = async () => {
    const result = await poll();
    assert.equal(result.code, 503);
    assert.equal(result.body, "");
  };
  now += 1;
  await unavailable();
  entry = Object.freeze({ at: now, deadline: now + 999.75, fields: Object.freeze({ ...idle,
    state: "TIMED_SHOWER", command: "SUPPLY", action: "CLOSE_NOW" }) });
  await good(second, 0, 999, 1);
  now += 999;
  await unavailable();
  now += 1;
  await unavailable();
  entry = { at: now, fields: { ...idle, state: "FAULT" } };
  await unavailable();
  entry = { at: now + 1, fields: idle };
  await unavailable();
  entry = { at: 100, fields: idle };
  now = 101;
  await unavailable();
  now = NaN;
  await unavailable();
});

test("observation fixture requires the dedicated route, method, credential and correlation", async t => {
  let reads = 0;
  const server = observer(() => { ++reads; return null; }, () => 0);
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  t.after(() => new Promise(resolve => server.close(resolve)));
  for (const [id, options, code] of [
    [first, { line: "GET /api/v1/display/status HTTP/1.0" }, 404],
    [first, { line: "POST " + route + " HTTP/1.0" }, 405],
    [first, { line: "GET " + route + " HTTP/1.1" }, 400],
    [first, { token: "fixture" }, 401], [first, { extra: ["X-Gen4-Token: " + token] }, 401],
    [first, { extra: ["X-Gen4-Request: " + second] }, 400],
    [first, { extra: ["Authorization: Bearer fixture"] }, 400],
    [first, { extra: ["X-Display-Token: fixture"] }, 400],
    [first.toUpperCase(), {}, 400], ["", {}, 400],
  ]) assert.equal((await request(server.address().port, id, options)).code, code);
  assert.equal(reads, 0);
  assert.equal((await request(server.address().port, first)).code, 503);
});
