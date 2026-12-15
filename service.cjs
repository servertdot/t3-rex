"use strict";
const { createGate, read, save } = require("./gate.cjs");
const fs = require("node:fs"),
  run = require("node:util").promisify(require("node:child_process").execFile);
const { spawn } = require("node:child_process");
process.umask(0o077);
const cfg = read("config.json");
let funnel,
  server,
  ending = false;
function quit() {
  if (ending) return;
  ending = true;

  if (server) {
    writeStats(true);
    server.closeClients();
    server.close();
    server.closeAllConnections();
  }
  fs.rmSync("port.json", { force: true });
  if (!funnel?.pid || funnel.exitCode !== null || funnel.signalCode)
    process.exit(0);
  funnel.once("exit", () => process.exit(0));
  funnel.kill("SIGINT");
  setTimeout(() => funnel.kill("SIGKILL"), 2500);
  setTimeout(() => process.exit(1), 4000);
}
process.on("SIGTERM", quit);
process.on("SIGINT", quit);
function rotateLogs() {
  for (const file of ["events.log", "errors.log"]) {
    if (!fs.existsSync(file)) continue;
    fs.chmodSync(file, 0o600);
    if (fs.statSync(file).size >= 2 * 1024 * 1024) {
      // launchd holds the original file descriptor.
      fs.copyFileSync(file, file + ".1");
      fs.truncateSync(file);
    }
  }
}
let nextSessionCheck = 0;
async function checkSession() {
  if (!fs.existsSync("device.json") || Date.now() < nextSessionCheck) return;
  const peer = read("device.json");
  const { stdout } = await run(cfg.cli, ["auth", "session", "list", "--json"], {
    timeout: 5000,
  });
  const sessions = JSON.parse(stdout);
  if (
    !Array.isArray(sessions) ||
    sessions.some((s) => typeof s.sessionId !== "string")
  )
    throw Error("sessions");
  if (!sessions.some((s) => s.sessionId === peer.sessionId)) {
    if (
      !ending &&
      fs.existsSync("device.json") &&
      read("device.json").sessionId === peer.sessionId
    ) {
      fs.rmSync("device.json");
      console.log("session removed");
    }
    throw Error("revoked");
  }
  nextSessionCheck = Date.now() + 25000;
}
const started = new Date().toISOString();
let lastStats;
function writeStats(stopped = false) {
  const counts = server.snapshot();
  if (stopped) counts.active = 0;
  const snapshot = JSON.stringify(counts);
  if (!stopped && snapshot === lastStats) return;
  try {
    save("stats.json", {
      pid: process.pid,
      started,
      updated: new Date().toISOString(),
      stopped,
      ...counts,
    });
    lastStats = snapshot;
  } catch {
    if (lastStats !== null) console.error("stats unavailable");
    lastStats = null;
  }
}
async function main() {
  const runtime = read(cfg.runtime);
  if (
    !Number.isInteger(runtime.port) ||
    (runtime.host ??
      (runtime.serviceManaged === true &&
      runtime.origin === "http://127.0.0.1:" + runtime.port
        ? "127.0.0.1"
        : null)) !== "127.0.0.1"
  )
    throw Error();
  // Resolve once per T3 process. A changed PID or port restarts this service.
  const { stdout } = await run(
    "/usr/bin/python3",
    ["control.py", "resolve-cli"],
    { timeout: 5000 },
  );
  cfg.cli = stdout.trim();
  if (!cfg.cli) throw Error("T3 CLI");
  const url =
    "http://127.0.0.1:" + runtime.port + "/.well-known/t3/environment";
  const check = async () => {
    rotateLogs();
    const r = await fetch(url, {
      redirect: "error",
      signal: AbortSignal.timeout(3000),
    });
    if (!r.ok || (await r.json()).environmentId !== cfg.environment)
      throw Error();
    await checkSession();
  };
  await check();
  if (ending) return;
  server = createGate({ ...cfg, port: runtime.port });
  server.listen(0, "127.0.0.1", () => {
    const port = server.address().port;
    save("port.json", { port, pid: process.pid, node: process.version });
    writeStats();
    setInterval(() => {
      if (!ending) writeStats();
    }, 1000).unref();
    funnel = spawn(
      cfg.tailscale,
      ["funnel", "--https=443", "http://127.0.0.1:" + port],
      {
        stdio: "ignore",
        env: { ...process.env, TAILSCALE_BE_CLI: "1" },
      },
    );
    funnel.once("exit", (code) => {
      if (!ending) console.error(new Date().toISOString(), "Funnel exit", code);
      quit();
    });
    funnel.once("error", quit);
  });
  setInterval(async () => {
    try {
      const current = read(cfg.runtime);
      if (
        fs.existsSync("disabled") ||
        current.pid !== runtime.pid ||
        current.port !== runtime.port ||
        (!fs.existsSync("device.json") &&
          (!fs.existsSync("pending.json") ||
            read("pending.json").until < Date.now()))
      )
        return quit();
      await check();
    } catch (e) {
      console.error(new Date().toISOString(), "health check", e.name, e.code);
      quit();
    }
  }, 10000);
}
if (fs.existsSync("disabled")) {
  setInterval(() => {}, 60000);
} else if (
  fs.existsSync("device.json") ||
  (fs.existsSync("pending.json") && read("pending.json").until > Date.now())
) {
  main().catch((e) => {
    console.error(new Date().toISOString(), "startup", e.name, e.code);
    quit();
  });
} else {
  // A disabled or unpaired service has no listening socket.
  setInterval(() => {
    if (
      fs.existsSync("device.json") ||
      (fs.existsSync("pending.json") && read("pending.json").until > Date.now())
    )
      quit();
  }, 3000);
}
