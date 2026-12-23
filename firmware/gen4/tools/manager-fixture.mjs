import http from "node:http";
import https from "node:https";

export const FIXTURE_CREDENTIAL = "gen4-fixture-device-only";

// Loopback protocol fixture; TLS mode tests host trust, not the ESP32 client.
export function createManagerFixture({ trace = () => {}, tls, scenario = "valid" } = {}) {
  const handler = (request, response) => {
    const profilePath = request.url === "/v1/devices/self/profile";
    const authorized = request.headers.authorization === `Bearer ${FIXTURE_CREDENTIAL}`;
    const code = !profilePath ? 404 : !authorized ? 401 : request.method !== "GET" ? 405
      : scenario === "redirect" ? 302 : 200;
    const payload = code === 200 ? {
      schema_version: 1, revision: scenario === "stale" ? 0 : 1,
      lease_seconds: 120, room: "Fixture",
      features: ["light"], action_features: [], roon_zone_id: null, blocked: {},
    } : { error: code };
    const body = scenario === "oversized" && code === 200 ? "x".repeat(4097)
      : JSON.stringify(payload);
    response.writeHead(code, {
      "Content-Type": "application/json",
      "Content-Length": scenario === "truncated" && code === 200 ? Buffer.byteLength(body) + 1
        : Buffer.byteLength(body),
      "Cache-Control": "no-store", "Connection": "close",
      ...(code === 302 ? { Location: "/v1/devices/self/profile" } : {}),
    });
    trace({ method: request.method, route: profilePath ? "profile" : "other", status: code });
    if (scenario === "truncated" && code === 200) {
      response.write(body);
      response.socket.destroy();
    } else if (scenario === "delayed" && code === 200) {
      setTimeout(() => response.end(body), 2300);
    } else response.end(body);
  };
  return tls ? https.createServer({ ...tls, maxHeaderSize: 2048 }, handler)
    : http.createServer({ maxHeaderSize: 2048 }, handler);
}
