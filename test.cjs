const test = require("node:test"),
  assert = require("node:assert/strict");
const fs = require("node:fs"),
  os = require("node:os"),
  http = require("node:http"),
  crypto = require("node:crypto");
const { once } = require("node:events");
const { createGate, save, read, hash, thumbprint } = require("./gate.cjs");
const proof = (type = "ec", options = { namedCurve: "P-256" }) => {
  const jwk = crypto
    .generateKeyPairSync(type, options)
    .publicKey.export({ format: "jwk" });
  return (
    Buffer.from(
      JSON.stringify({ typ: "dpop+jwt", alg: "ES256", jwk }),
    ).toString("base64url") + ".e30.test"
  );
};
const dpop = proof(),
  environment = "fake",
  host = "mobile.invalid",
  scopes = ["orchestration:read"];
const base = { "x-forwarded-for": "::1", "x-forwarded-proto": "https" };
const session = "/api/auth/session",
  info = "/.well-known/t3/environment",
  rpc = "/api/auth/websocket-ticket/rpc";
const auth = (token) => ({ authorization: "DPoP " + token, dpop });
const device = {
  key: thumbprint(dpop),
  digest: hash("old"),
  environment,
  sessionId: "id",
  scopes,
};
async function fixture(t) {
  const cwd = process.cwd(),
    dir = fs.mkdtempSync(os.tmpdir() + "/gate-");
  process.chdir(dir);
  save("device.json", device);
  let count = 0;
  const backend = http.createServer((req, res) => {
    count++;
    req.resume();
    res.end(
      JSON.stringify({
        environmentId: environment,
        ticket: "ticket" + count,
        token_type: "DPoP",
        access_token: "new" + count,
        scope: scopes.join(" "),
      }),
    );
  });
  backend.on("upgrade", (req, s) => {
    s.on("error", () => s.destroy());
    s.on("end", () => s.destroy());
    s.write(
      "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: test\r\nSet-Cookie: fake\r\n\r\n",
    );
  });
  backend.listen(0, "127.0.0.1");
  await once(backend, "listening");
  const gate = createGate({
    host,
    environment,
    port: backend.address().port,
    cli: dir + "/cli",
  });
  gate.listen(0, "127.0.0.1");
  await once(gate, "listening");
  t.after(() => {
    gate.close();
    gate.closeAllConnections();
    backend.close();
    process.chdir(cwd);
    fs.rmSync(dir, { recursive: true });
  });
  return (
    path,
    headers = {},
    body = "",
    method = body || path === rpc ? "POST" : "GET",
  ) =>
    new Promise((resolve, reject) => {
      const req = http.request(
        {
          host: "127.0.0.1",
          port: gate.address().port,
          path,
          method,
          headers: { ...base, ...headers },
        },
        (res) => {
          res.resume();
          resolve(res);
        },
      );
      req.on("upgrade", (res, s) => {
        res.clientSocket = s;
        resolve(res);
      });
      req.setTimeout(1200, () => req.destroy(Error("waited for body")));
      req.on("error", reject);
      req.end(body);
    });
}
test("ordinary discovery and session", async (t) => {
  const send = await fixture(t);
  assert.equal((await send(info)).statusCode, 200);
  assert.equal((await send(session, auth("old"))).statusCode, 200);
});
test("reject before body and close", async (t) => {
  const send = await fixture(t);
  for (const path of [info, rpc, session, "/oauth/token"]) {
    const r = await send(
      path,
      { "content-length": "100" },
      "",
      path === rpc || path === "/oauth/token" ? "POST" : "GET",
    );
    assert.equal(r.statusCode, 403);
    assert.equal(r.headers.connection, "close");
  }
});
test("only P-256", () => assert.equal(thumbprint(proof("ed25519", {})), null));
const formHeaders = {
  dpop,
  "content-type": "application/x-www-form-urlencoded; charset=utf-8",
};
const form = (token) =>
  new URLSearchParams({
    grant_type: "urn:ietf:params:oauth:grant-type:token-exchange",
    subject_token_type:
      token === "bootstrap"
        ? "urn:t3:params:oauth:token-type:environment-bootstrap"
        : "urn:ietf:params:oauth:token-type:access_token",
    subject_token: token,
  }).toString();
test("unconfirmed renewal survives delayed retry, ends on acknowledgement", async (t) => {
  const send = await fixture(t);
  const renew = () => send("/oauth/token", formHeaders, form("old"));
  assert.equal((await renew()).statusCode, 200);
  save("device.json", {
    ...read("device.json"),
    prevUntil: Date.now() - 3600000,
  });
  assert.equal((await send(rpc, auth("old"))).statusCode, 403);
  assert.equal(
    (await send("/oauth/token", { ...formHeaders, dpop: proof() }, form("old")))
      .statusCode,
    403,
  );
  assert.equal((await send(session, auth("old"))).statusCode, 403);
  assert.equal((await renew()).statusCode, 200);
  assert.equal(read("device.json").prevUntil, undefined);
  assert.equal((await send(rpc, auth("new2"))).statusCode, 200);
  assert.equal(read("device.json").prevDigest, undefined);
  assert.equal((await renew()).statusCode, 403);
  assert.equal(
    (await send("/oauth/token", formHeaders, form("new1"))).statusCode,
    403,
  );
});
test("wrong form, duplicate fields, bad proof and wrong key", async (t) => {
  const send = await fixture(t);
  for (const [h, b] of [
    [{ dpop }, form("old")],
    [formHeaders, "subject_token=old"],
    [formHeaders, form("old") + "&subject_token=old"],
    [{ ...formHeaders, dpop: proof() }, form("old")],
    [{ ...formHeaders, dpop: dpop + "x".repeat(2048) }, form("old")],
  ]) {
    assert.equal((await send("/oauth/token", h, b)).statusCode, 403);
  }
  assert.deepEqual(read("device.json"), device);
});
test("IPv6 /64 shares login quota", async (t) => {
  const send = await fixture(t);
  for (let i = 1; i <= 11; i++) {
    const r = await send(
      "/oauth/token",
      { ...formHeaders, "x-forwarded-for": "2001:db8:0:1::" + i },
      form("incorrect"),
    );
    assert.equal(r.statusCode, i === 11 ? 429 : 403);
  }
  assert.equal(
    (
      await send(
        "/oauth/token",
        { ...formHeaders, "x-forwarded-for": "2001:db8:0:2::1" },
        form("old"),
      )
    ).statusCode,
    200,
  );
});
test("WS ticket name, fragment, single use, response headers and cap", async (t) => {
  const send = await fixture(t);
  const ws = (query) =>
    send("/ws?" + query, { connection: "Upgrade", upgrade: "websocket" });
  for (let i = 1; i <= 9; i++) {
    assert.equal((await send(rpc, auth("old"))).statusCode, 200);
    if (i === 1)
      for (const bad of [
        "ticket=ticket1",
        "wsTicket=ticket1#frag",
        "wsTicket=ticket1&wsTicket=ticket1",
      ]) {
        assert.equal((await ws(bad)).statusCode, 403);
      }
    const r = await ws("wsTicket=ticket" + i + "&dpop=opaque");
    if (r.clientSocket) t.after(() => r.clientSocket.destroy());
    assert.equal(r.statusCode, i === 9 ? 403 : 101);
    assert.equal(r.headers["set-cookie"], undefined);
    if (i === 1) assert.equal((await ws("wsTicket=ticket1")).statusCode, 403);
  }
});
test("pairing pins a fresh scoped session", async (t) => {
  const send = await fixture(t);
  fs.unlinkSync("device.json");
  save("pending.json", {
    environment,
    scopes,
    digest: hash("bootstrap"),
    until: Date.now() + 30000,
  });
  fs.writeFileSync(
    "cli",
    `#!/bin/sh
if test -f called; then echo '[{"sessionId":"fresh","method":"dpop-access-token","scopes":["orchestration:read"]}]'; else touch called; echo '[]'; fi
`,
    { mode: 0o700 },
  );
  assert.equal(
    (await send("/oauth/token", formHeaders, form("bootstrap"))).statusCode,
    200,
  );
  assert.equal(read("device.json").sessionId, "fresh");
  assert.equal(fs.existsSync("pending.json"), false);
});
test(
  "service closes on UI revocation, waits for Funnel and rotates log",
  { timeout: 12000 },
  async (t) => {
    const dir = fs.mkdtempSync(os.tmpdir() + "/svc-");
    const file = (name) => dir + "/" + name;
    const backend = http.createServer((req, res) =>
      res.end(JSON.stringify({ environmentId: environment })),
    );
    backend.listen(0, "127.0.0.1");
    await once(backend, "listening");
    const runtime = file("runtime"),
      cli = file("cli"),
      tailscale = file("tailscale");
    save(runtime, {
      host: "127.0.0.1",
      port: backend.address().port,
      pid: process.pid,
    });
    save(file("config.json"), { host, environment, runtime, cli, tailscale });
    save(file("device.json"), device);
    fs.writeFileSync(file("events.log"), Buffer.alloc(2100000));
    fs.writeFileSync(
      cli,
      `#!/bin/sh
if test -f revoked; then echo '[]'; else echo '[{"sessionId":"id"}]'; fi
`,
      { mode: 0o700 },
    );
    fs.writeFileSync(
      tailscale,
      `#!/bin/sh
trap 'sleep 0.6; touch stopped; exit 0' INT
touch running
while true; do sleep 0.1; done
`,
      { mode: 0o700 },
    );
    const code = fs
      .readFileSync(__dirname + "/service.cjs", "utf8")
      .replace("25000", "100")
      .replace("}, 10000);", "}, 250);");
    fs.writeFileSync(
      file("control.py"),
      'import os; print(os.path.abspath("cli"))',
    );
    fs.copyFileSync(__dirname + "/gate.cjs", file("gate.cjs"));
    const proc = require("node:child_process").spawn(
      process.execPath,
      ["-e", code],
      { cwd: dir, stdio: "inherit" },
    );
    t.after(() => {
      proc.kill();
      backend.close();
      fs.rmSync(dir, { recursive: true, force: true });
    });
    for (let i = 0; i < 100 && !fs.existsSync(file("running")); i++)
      await new Promise((resolve) => setTimeout(resolve, 50));
    assert.ok(fs.existsSync(file("running")));
    assert.equal(fs.statSync(file("events.log.1")).size, 2100000);
    const exit = once(proc, "exit");
    fs.writeFileSync(file("revoked"), "");
    await exit;
    assert.ok(fs.existsSync(file("stopped")));
    assert.equal(read(file("stats.json")).stopped, true);
    assert.ok(!fs.existsSync(file("device.json")));
    assert.ok(!fs.existsSync(file("port.json")));
  },
);
test("per-network and global limits, including mapped IPv4", async (t) => {
  const send = await fixture(t);
  for (let i = 0; i < 900; i++) {
    const ip = "192.0.2." + (1 + Math.floor(i / 90));
    assert.equal(
      (await send("/unknown", { "x-forwarded-for": ip })).statusCode,
      403,
    );
    if (i === 89)
      assert.equal(
        (await send(info, { "x-forwarded-for": "::ffff:192.0.2.1" }))
          .statusCode,
        403,
      );
  }
  assert.equal(
    (await send(info, { "x-forwarded-for": "192.0.2.11" })).statusCode,
    403,
  );
});
test(
  "cold start, loss of Funnel and recovery with unchanged registration",
  { timeout: 18000 },
  async (t) => {
    const dir = fs.mkdtempSync(os.tmpdir() + "/recovery-"),
      file = (n) => dir + "/" + n;
    let online = false,
      proc;
    const backend = http.createServer((req, res) => {
      res.statusCode = online ? 200 : 503;
      res.end(JSON.stringify({ environmentId: environment }));
    });
    backend.listen(0, "127.0.0.1");
    await once(backend, "listening");
    const runtime = file("runtime.json"),
      cli = file("cli"),
      tailscale = file("funnel");
    save(runtime, {
      host: "127.0.0.1",
      port: backend.address().port,
      pid: process.pid,
    });
    save(file("config.json"), { host, environment, runtime, cli, tailscale });
    save(file("device.json"), device);
    fs.writeFileSync(
      file("control.py"),
      'import os; print(os.path.abspath("cli"))',
    );
    fs.writeFileSync(cli, '#!/bin/sh\necho \'[{"sessionId":"id"}]\'\n', {
      mode: 0o700,
    });
    fs.writeFileSync(
      tailscale,
      '#!/bin/sh\ntrap "exit 0" INT\ntouch running\nwhile test ! -f loss; do sleep 0.1; done\nexit 1\n',
      { mode: 0o700 },
    );
    const start = () => {
      proc = require("node:child_process").spawn(
        process.execPath,
        [__dirname + "/service.cjs"],
        { cwd: dir, stdio: "ignore" },
      );
      return once(proc, "exit");
    };
    t.after(() => {
      proc?.kill();
      backend.close();
      fs.rmSync(dir, { recursive: true, force: true });
    });
    await start();
    assert.ok(!fs.existsSync(file("port.json")));
    assert.deepEqual(read(file("device.json")), device);
    online = true;
    for (const loss of [true, false]) {
      const exited = start();
      for (let i = 0; i < 100 && !fs.existsSync(file("running")); i++)
        await new Promise((resolve) => setTimeout(resolve, 50));
      assert.ok(fs.existsSync(file("running")));
      const { port } = read(file("port.json"));
      const send = (path) =>
        fetch("http://127.0.0.1:" + port + path, { headers: base });
      assert.equal((await send(info)).status, 200);
      assert.equal((await send(session)).status, 403);
      assert.equal((await send(session)).status, 403);
      fs.unlinkSync(file("running"));
      if (loss) fs.writeFileSync(file("loss"), "");
      else proc.kill("SIGTERM");
      await exited;
      fs.rmSync(file("loss"), { force: true });
      assert.ok(!fs.existsSync(file("port.json")));
      assert.deepEqual(read(file("device.json")), device);
      const stats = read(file("stats.json"));
      assert.equal(stats.requests, 3);
      assert.equal(stats.failed, 2);
      assert.equal(stats.stopped, true);
    }
  },
);
