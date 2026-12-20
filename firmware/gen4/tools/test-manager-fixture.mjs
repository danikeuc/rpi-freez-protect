import test from "node:test";
import assert from "node:assert/strict";
import https from "node:https";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createManagerFixture, FIXTURE_CREDENTIAL } from "./manager-fixture.mjs";

test("Manager fixture only serves an authenticated bounded profile GET", async () => {
  const traces = [];
  const fixture = createManagerFixture({ trace: event => traces.push(event) });
  await new Promise(resolve => fixture.listen(0, "127.0.0.1", resolve));
  const base = `http://127.0.0.1:${fixture.address().port}`;
  const request = (method, token = FIXTURE_CREDENTIAL) => fetch(`${base}/v1/devices/self/profile`, {
    method, headers: { Authorization: `Bearer ${token}` },
  });
  try {
    assert.equal((await request("GET", "wrong")).status, 401);
    const good = await request("GET");
    assert.equal(good.status, 200);
    assert.equal(good.headers.get("content-length"), String(Buffer.byteLength(await good.clone().text())));
    const body = await good.json();
    assert.equal(body.schema_version, 1);
    assert.equal(body.lease_seconds, 120);
    assert.equal(body.revision, 1);
    assert.deepEqual(body.action_features, []);
    assert.equal((await request("POST")).status, 405);
    assert.equal((await fetch(`${base}/redirect`)).status, 404);
    assert.ok(traces.every(event => !JSON.stringify(event).includes(FIXTURE_CREDENTIAL)));
  } finally {
    fixture.closeAllConnections();
    await new Promise(resolve => fixture.close(resolve));
  }
});

test("TLS fixture rejects wrong CA and never follows a redirect", async () => {
  const dir = mkdtempSync(join(tmpdir(), "gen4-manager-tls-"));
  const openssl = process.env.GEN4_OPENSSL || (process.platform === "win32"
    ? "C:\\Program Files\\Git\\mingw64\\bin\\openssl.exe" : "openssl");
  const certificate = name => {
    const key = join(dir, `${name}.key`), cert = join(dir, `${name}.crt`);
    execFileSync(openssl, ["req", "-x509", "-newkey", "rsa:2048", "-nodes",
      "-keyout", key, "-out", cert, "-subj", "/CN=127.0.0.1",
      "-addext", "subjectAltName=IP:127.0.0.1", "-days", "1"], { stdio: "ignore" });
    return { key: readFileSync(key), cert: readFileSync(cert) };
  };
  let fixture;
  try {
    const trusted = certificate("trusted"), other = certificate("other");
    fixture = createManagerFixture({ tls: trusted, scenario: "redirect" });
    await new Promise(resolve => fixture.listen(0, "127.0.0.1", resolve));
    const call = ca => new Promise((resolve, reject) => {
      const req = https.request({ hostname: "127.0.0.1", port: fixture.address().port,
        path: "/v1/devices/self/profile", method: "GET", ca,
        headers: { Authorization: `Bearer ${FIXTURE_CREDENTIAL}` } }, response => {
        response.resume();
        response.on("end", () => resolve(response.statusCode));
      });
      req.on("error", reject);
      req.end();
    });
    await assert.rejects(call(other.cert), { code: "DEPTH_ZERO_SELF_SIGNED_CERT" });
    assert.equal(await call(trusted.cert), 302);
  } finally {
    if (fixture) { fixture.closeAllConnections(); await new Promise(resolve => fixture.close(resolve)); }
    rmSync(dir, { recursive: true, force: true });
  }
});

test("fixture exposes bounded-client failure cases without accepting a command", async () => {
  for (const scenario of ["truncated", "oversized", "stale", "delayed"]) {
    const fixture = createManagerFixture({ scenario });
    await new Promise(resolve => fixture.listen(0, "127.0.0.1", resolve));
    const url = `http://127.0.0.1:${fixture.address().port}/v1/devices/self/profile`;
    const options = { headers: { Authorization: `Bearer ${FIXTURE_CREDENTIAL}` } };
    try {
      if (scenario === "truncated") {
        await assert.rejects(async () => {
          const response = await fetch(url, options);
          await response.text();
        });
      } else if (scenario === "oversized") {
        const response = await fetch(url, options);
        assert.ok(Number(response.headers.get("content-length")) > 2048);
        await response.body.cancel();
      } else if (scenario === "stale") {
        assert.equal((await (await fetch(url, options)).json()).revision, 0);
      } else {
        await assert.rejects(fetch(url, { ...options, signal: AbortSignal.timeout(2000) }));
      }
      assert.equal((await fetch(url, { ...options, method: "POST" })).status, 405);
    } finally {
      fixture.closeAllConnections();
      await new Promise(resolve => fixture.close(resolve));
    }
  }
});

test("fixture can reconnect on the same loopback identity", async () => {
  const fixture = createManagerFixture();
  const call = port => fetch(`http://127.0.0.1:${port}/v1/devices/self/profile`, {
    headers: { Authorization: `Bearer ${FIXTURE_CREDENTIAL}` },
  });
  await new Promise(resolve => fixture.listen(0, "127.0.0.1", resolve));
  const port = fixture.address().port;
  try {
    assert.equal((await call(port)).status, 200);
    fixture.closeAllConnections();
    await new Promise(resolve => fixture.close(resolve));
    await new Promise(resolve => fixture.listen(port, "127.0.0.1", resolve));
    assert.equal((await call(port)).status, 200);
  } finally {
    fixture.closeAllConnections();
    await new Promise(resolve => fixture.close(resolve));
  }
});
