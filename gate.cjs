"use strict";
const http = require("node:http");
const fs = require("node:fs");
const crypto = require("node:crypto");
const net = require("node:net");
const { execFile } = require("node:child_process");
const run = require("node:util").promisify(execFile);
const hash = (value) => crypto.createHash("sha256").update(value).digest("hex");
const read = (file) => JSON.parse(fs.readFileSync(file, "utf8"));
function save(file, value) {
  const tmp = file + "." + crypto.randomUUID();
  fs.writeFileSync(tmp, JSON.stringify(value), { mode: 0o600, flag: "wx" });
  fs.renameSync(tmp, file);
}
// T3 verifies the DPoP signature, nonce, method and URL. Only pin a key
// after a successful scoped exchange. Never persist an access token.
function equal(a, b) {
  return (
    typeof a === "string" &&
    typeof b === "string" &&
    /^[a-f0-9]{64}$/.test(a) &&
    /^[a-f0-9]{64}$/.test(b) &&
    crypto.timingSafeEqual(Buffer.from(a), Buffer.from(b))
  );
}
function network(ip) {
  if (!net.isIP(ip) || ip.includes("%")) return null;
  if (net.isIPv4(ip)) return ip;
  const canonical = new URL("http://[" + ip + "]/").hostname.slice(1, -1);
  if (canonical.startsWith("::ffff:")) {
    const [hi, lo] = canonical
      .slice(7)
      .split(":")
      .map((x) => parseInt(x, 16));
    if (Number.isInteger(lo))
      return [hi >> 8, hi & 255, lo >> 8, lo & 255].join(".");
  }
  const [left, right] = canonical.split("::");
  const a = left ? left.split(":") : [],
    b = right ? right.split(":") : [];
  return (
    [...a, ...Array(8 - a.length - b.length).fill("0"), ...b]
      .slice(0, 4)
      .join(":") + "::/64"
  );
}
function thumbprint(proof) {
  if (
    typeof proof !== "string" ||
    proof.length > 2048 ||
    proof.split(".").length !== 3
  )
    return null;
  const { jwk, alg, typ } = JSON.parse(
    Buffer.from(proof.split(".")[0], "base64url"),
  );
  if (
    alg !== "ES256" ||
    typ !== "dpop+jwt" ||
    !jwk ||
    "d" in jwk ||
    jwk.kty !== "EC" ||
    jwk.crv !== "P-256"
  )
    return null;
  return hash(
    crypto
      .createPublicKey({ key: jwk, format: "jwk" })
      .export({ format: "der", type: "spki" }),
  );
}
function sameScopes(a, b) {
  return (
    Array.isArray(a) &&
    Array.isArray(b) &&
    [...a].sort().join(" ") === [...b].sort().join(" ")
  );
}
function createGate({ host, port, cli, environment }) {
  const peerFile = "device.json",
    pendingFile = "pending.json";
  const tickets = new Map(),
    buckets = new Map(),
    clients = new Set();
  let busy = false;
  const counters = {
    requests: 0,
    failed: 0,
    wsOpened: 0,
    wsRejected: 0,
    active: 0,
  };
  const logs = new Map();
  let nextSweep = 0;
  function report(event, req, status) {
    if (event === "upgrade") counters.wsRejected++;
    else {
      counters.requests++;
      if (status >= 400) counters.failed++;
    }
    const category = event + (status >= 400 ? " denied" : " ok");
    if (Date.now() < logs.get(category)) return;
    logs.set(category, Date.now() + 1000);
    console.log(
      new Date().toISOString(),
      event,
      status,
      status >= 400 ? req.failureStage || "rejected" : "",
    );
  }
  function allow(id, max) {
    const now = Date.now();
    let bucket = buckets.get(id);
    if (!bucket || bucket.until <= now) {
      if (now >= nextSweep) {
        nextSweep = now + 10000;
        for (const [k, v] of buckets) if (v.until <= now) buckets.delete(k);
      }
      if (buckets.size >= 4096) return false;
      bucket = { count: 0, until: now + 60000 };
      buckets.set(id, bucket);
    }
    return ++bucket.count <= max;
  }
  function state() {
    if (fs.existsSync("disabled")) return null;
    if (fs.existsSync(peerFile)) return read(peerFile);
    if (!fs.existsSync(pendingFile)) return null;
    const p = read(pendingFile);
    return p.until > Date.now() ? p : null;
  }
  async function sessions() {
    return JSON.parse(
      (await run(cli, ["auth", "session", "list", "--json"], { timeout: 5000 }))
        .stdout,
    );
  }
  function admit(req) {
    const ip = req.headers["x-forwarded-for"];
    if (
      !(req.network = network(ip)) ||
      req.headers["x-forwarded-proto"] !== "https" ||
      req.headers.cookie !== undefined ||
      (req.headers.origin &&
        !(
          req.headers.upgrade &&
          [
            "https://" + host,
            "wss://" + host,
            "https://" + host + ":443",
          ].includes(req.headers.origin)
        )) ||
      req.headers["transfer-encoding"]
    )
      return false;
    // Keep existing clients' counters when the global quota is exhausted.
    if (
      buckets.get("all")?.until > Date.now() &&
      buckets.get("all").count >= 900
    )
      return false;
    return allow(req.network, 90) && allow("all", 900);
  }
  function upstream(req, body) {
    const headers = {
      host,
      "x-forwarded-host": host,
      "x-forwarded-proto": "https",
    };
    for (const k of [
      "authorization",
      "dpop",
      "content-type",
      "user-agent",
      "sec-websocket-extensions",
      "sec-websocket-key",
      "sec-websocket-version",
      "sec-websocket-protocol",
    ]) {
      if (req.headers[k] && (body === null || !k.startsWith("sec-websocket-")))
        headers[k] = req.headers[k];
    }
    if (body === null) {
      headers.connection = "Upgrade";
      headers.upgrade = "websocket";
    } else if (req.method === "POST")
      headers["content-length"] = String(body.length);
    return http.request({
      host: "127.0.0.1",
      port,
      method: req.method,
      path: req.url,
      headers,
      agent: false,
    });
  }
  async function exchange(req, body) {
    const up = upstream(req, body);
    up.setTimeout(12000, () => up.destroy());
    const response = new Promise((resolve, reject) => {
      up.once("response", resolve);
      up.once("error", reject);
      up.once("close", () => reject(Error("closed")));
    });
    up.end(body);
    const r = await response;
    const data = await collect(r, 1024 * 1024);
    return { r, data };
  }
  async function collect(stream, limit) {
    let size = 0;
    const chunks = [];
    for await (const b of stream) {
      size += b.length;
      if (size > limit) throw Error("limit");
      chunks.push(b);
    }
    return Buffer.concat(chunks);
  }
  const server = http.createServer(
    {
      requestTimeout: 6000,
      headersTimeout: 4000,
      connectionsCheckingInterval: 500,
      keepAliveTimeout: 2000,
    },
    async (req, res) => {
      const deny = (n = 403) =>
        res
          .writeHead(n, { "cache-control": "no-store", connection: "close" })
          .end();
      let locked = false;
      try {
        const route = req.method + " " + req.url;
        const login = route === "POST /oauth/token",
          rpc = route === "POST /api/auth/websocket-ticket/rpc",
          info = route === "GET /.well-known/t3/environment",
          session = route === "GET /api/auth/session";
        const event = login
          ? "auth"
          : rpc
            ? "ticket"
            : info
              ? "discovery"
              : session
                ? "session"
                : "route";
        res.on("finish", () => report(event, req, res.statusCode));
        req.failureStage = "headers";
        if (!admit(req) || (!login && !rpc && !info && !session)) return deny();
        const size = Number(req.headers["content-length"] || 0);
        if (
          req.headers.upgrade ||
          size > 16384 ||
          (req.method === "GET" && size)
        )
          return deny();
        req.failureStage = "state";
        const st = state();
        if (!st || st.environment !== environment) return deny();
        let key, prior, digest;
        let renewal = false;
        let body = Buffer.alloc(0);
        if (info) {
          if (req.headers.authorization || req.headers.dpop) return deny();
        } else {
          req.failureStage = "proof-format";
          const proof = req.headers.dpop;
          if (!proof || proof.length > 2048 || proof.split(".").length !== 3)
            return deny();
          if (login) {
            if (
              busy ||
              !allow("login:" + req.network, 10) ||
              !allow("login", 60)
            )
              return deny(429);
            req.failureStage = "form-headers";
            if (
              !size ||
              req.headers.authorization ||
              req.headers["content-type"]
                ?.split(";")[0]
                .trim()
                .toLowerCase() !== "application/x-www-form-urlencoded"
            )
              return deny();
            req.failureStage = "form-body";
            body = await collect(req, 16384);
            const form = new URLSearchParams(body.toString());
            if (
              new Set(form.keys()).size !== [...form].length ||
              form.get("grant_type") !==
                "urn:ietf:params:oauth:grant-type:token-exchange" ||
              !form.get("subject_token") ||
              (form.has("scope") &&
                !sameScopes(form.get("scope").split(" "), st.scopes))
            )
              return deny();
            renewal =
              form.get("subject_token_type") ===
              "urn:ietf:params:oauth:token-type:access_token";
            if (Boolean(st.key) !== renewal) return deny();
            digest = hash(form.get("subject_token"));
          } else {
            const auth = req.headers.authorization || "";
            if (!st.key || !auth.startsWith("DPoP ")) return deny();
            digest = hash(auth.slice(5));
          }
          req.failureStage = equal(digest, st.prevDigest)
            ? "previous-token"
            : "token";
          if (
            !equal(digest, st.digest) &&
            !(
              // T3 checks expiry and DPoP. Keep only the last unconfirmed
              // exchange retryable, never session access or ticket issuance.
              (login && renewal && st.sessionId && equal(digest, st.prevDigest))
            )
          )
            return deny();
          req.failureStage = "key";
          key = thumbprint(proof);
          if (!key || (st.key && !equal(st.key, key))) return deny();
          if (login) {
            const latest = state();
            if (busy || !equal(latest?.digest, st.digest)) return deny(429);
            if (
              !equal(digest, latest.digest) &&
              !equal(digest, latest.prevDigest)
            )
              return deny();
            busy = locked = true;
            if (!st.key)
              prior = new Set((await sessions()).map((s) => s.sessionId));
          } else if (size) body = await collect(req, 16384);
          if (!equal(state()?.digest, st.digest)) return deny();
        }
        req.failureStage = "upstream";
        const { r, data } = await exchange(req, body);
        if (r.statusCode === 200) {
          req.failureStage = "response";
          const result = JSON.parse(data);
          if (info && result.environmentId !== environment) return deny(503);
          if (login) {
            if (
              result.token_type !== "DPoP" ||
              !result.access_token ||
              !sameScopes(result.scope.split(" "), st.scopes)
            )
              return deny();
            let sessionId = st.sessionId;
            if (!st.key) {
              const fresh = (await sessions()).filter(
                (s) =>
                  !prior.has(s.sessionId) &&
                  s.method === "dpop-access-token" &&
                  sameScopes(s.scopes, st.scopes),
              );
              if (fresh.length !== 1) return deny();
              sessionId = fresh[0].sessionId;
            }
            const current = state();
            if (!equal(current?.digest, st.digest)) return deny();
            if (
              !equal(digest, current.digest) &&
              !equal(current.prevDigest, digest)
            )
              return deny();
            save(peerFile, {
              environment,
              key,
              sessionId,
              digest: hash(result.access_token),
              ...(st.key && {
                prevDigest: digest,
              }),
              scopes: st.scopes,
            });
            fs.rmSync(pendingFile, { force: true });
            console.log(st.key ? "renewed" : "paired");
          }
          if (session || rpc) {
            const current = state();
            if (!equal(current?.digest, digest) || !equal(current.key, key))
              return deny();
            if (
              current.prevDigest &&
              (rpc ? result.ticket : result.authenticated === true)
            ) {
              delete current.prevDigest;
              delete current.prevUntil;
              save(peerFile, current);
            }
          }
          if (rpc) {
            if (!result.ticket) return deny();
            for (const [k, v] of tickets)
              if (v.until < Date.now()) tickets.delete(k);
            if (tickets.size >= 32) return deny(429);
            tickets.set(hash(result.ticket), {
              until: Date.now() + 30000,
              sessionId: st.sessionId,
            });
          }
        }
        const headers = {
          "cache-control": "no-store",
          "content-type": r.headers["content-type"] || "application/json",
        };
        for (const k of ["www-authenticate", "dpop-nonce"])
          if (r.headers[k]) headers[k] = r.headers[k];
        res.writeHead(r.statusCode, headers);
        res.end(data);
      } catch {
        if (!res.headersSent) deny();
        else res.destroy();
      } finally {
        if (locked) busy = false;
      }
    },
  );
  server.on("upgrade", (req, s, head) => {
    s.on("error", () => s.destroy());
    const deny = () => {
      report("upgrade", req, 403);
      s.setTimeout(1000, () => s.destroy());
      s.end("HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n");
    };
    try {
      if (
        !admit(req) ||
        clients.size >= 8 ||
        req.url.includes("#") ||
        req.method !== "GET" ||
        !req.url.startsWith("/ws?") ||
        req.headers.upgrade?.toLowerCase() !== "websocket" ||
        req.headers.authorization ||
        Number(req.headers["content-length"] || 0) !== 0
      )
        return deny();
      const params = [
        ...new URL(req.url, "https://" + host).searchParams.entries(),
      ];
      const st = state();
      if (
        !st?.key ||
        st.environment !== environment ||
        new Set(params.map(([k]) => k)).size !== params.length
      )
        return deny();
      const ticket = params.find(([k]) => k === "wsTicket")?.[1];
      if (!ticket) return deny();
      const id = hash(ticket),
        entry = tickets.get(id);
      if (
        !(entry?.until > Date.now()) ||
        entry.sessionId !== st.sessionId ||
        !tickets.delete(id)
      )
        return deny();
      const up = upstream(req, null);
      clients.add(s);
      s.once("close", () => {
        clients.delete(s);
        up.destroy();
      });
      up.on("error", () => s.destroy());
      up.on("response", (r) => {
        console.log("Upgrade status", r.statusCode);
        r.resume();
        s.destroy();
      });
      const timer = setTimeout(() => {
        up.destroy();
        s.destroy();
      }, 12000);
      s.once("close", () => clearTimeout(timer));
      up.on("upgrade", (r, t, buf) => {
        clearTimeout(timer);
        if (s.destroyed || r.statusCode !== 101) {
          t.destroy();
          s.destroy();
          return;
        }
        counters.wsOpened++;
        counters.active++;
        console.log(
          "ws connected, compression",
          !!r.headers["sec-websocket-extensions"],
        );
        t.on("error", () => s.destroy());
        s.on("close", () => {
          t.destroy();
          counters.active--;
          console.log("ws closed");
        });
        t.on("close", () => s.destroy());
        s.write(
          "HTTP/1.1 101 Switching Protocols\r\n" +
            Object.entries(r.headers)
              .filter(([k]) =>
                [
                  "upgrade",
                  "connection",
                  "sec-websocket-accept",
                  "sec-websocket-protocol",
                  "sec-websocket-extensions",
                ].includes(k),
              )
              .map(([k, v]) => k + ": " + v)
              .join("\r\n") +
            "\r\n\r\n",
        );
        if (buf.length) s.write(buf);
        if (head.length) t.write(head);
        t.pipe(s);
        s.pipe(t);
      });
      up.end();
    } catch {
      deny();
    }
  });
  server.on("checkContinue", (req, res) => {
    report("route", req, 417);
    res.writeHead(417, { connection: "close" }).end();
  });
  server.snapshot = () => ({ ...counters });
  server.closeClients = () => {
    tickets.clear();
    for (const socket of clients) socket.destroy();
  };
  server.maxConnections = 128;
  server.on("clientError", (_, s) => s.destroy());
  return server;
}
module.exports = { createGate, hash, read, save, thumbprint };
