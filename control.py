#!/usr/bin/python3
import fcntl
import hashlib
import http.client
import json
import os
import plistlib
import select
import shutil
import signal
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

os.umask(0o077)
source = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd()
home = Path.home()
root = home / ".local/share/t3-mobile"
label = "local.t3.mobile"
plist = home / "Library/LaunchAgents" / (label + ".plist")
gui = "gui/" + str(os.getuid())
job = gui + "/" + label
ts = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"


def read(p):
    return json.loads(Path(p).read_text())


def save(p, v):
    tmp = Path(p + ".tmp")
    tmp.write_text(json.dumps(v))
    tmp.replace(p)


def shell(*args):
    return sp.check_output(args, timeout=12, text=True)


def ctl(*args):
    return sp.run(
        ["launchctl", *args],
        check=False,
        stdout=sp.DEVNULL,
        stderr=sp.DEVNULL,
        timeout=12,
    ).returncode


def stop():
    Path("disabled").touch()
    ctl("bootout", job)
    for _ in range(50):
        if ctl("print", job):
            break
        time.sleep(0.1)
    else:
        sys.exit("Could not stop the service")
    Path("port.json").unlink(missing_ok=True)


def start():
    if Path("disabled").exists() and not ctl("print", job):
        stop()
    Path("disabled").unlink(missing_ok=True)
    if ctl("print", job) and ctl("bootstrap", gui, str(plist)):
        sys.exit("Could not load LaunchAgent")


def restart():
    stop()
    start()


def auth(*args):
    return json.loads(shell(cfg["cli"], "auth", *args, "--json"))


def ready():
    try:
        port = read("port.json")["port"]
        fg = json.loads(shell(ts, "funnel", "status", "--json")).get("Foreground") or {}
        name = cfg["host"] + ":443"
        return any(
            v.get("AllowFunnel", {}).get(name)
            and v.get("Web", {})
            .get(name, {})
            .get("Handlers", {})
            .get("/", {})
            .get("Proxy")
            == "http://127.0.0.1:" + str(port)
            for v in fg.values()
        )
    except (OSError, ValueError, sp.SubprocessError):
        return False


def wait_ready():
    for i in range(45):
        if ready():
            return
        time.sleep(0.5)
    sys.exit("Funnel unavailable. Check T3, Tailscale and Funnel permissions.")


def resolve_cli(runtime, fallback=None):
    stable = home / ".t3/bin/t3"
    versions = home / ".t3/runtime/versions"
    try:
        pid = int(read(runtime)["pid"])
        if pid > 0:
            exe = Path(
                shell("/bin/ps", "-p", str(pid), "-o", "comm=").strip()
            ).resolve()
            if (
                exe.name == "t3"
                and exe.parent.parent == versions.resolve()
                and os.access(exe, os.X_OK)
            ):
                return str(exe)
    except (OSError, ValueError, KeyError, sp.SubprocessError):
        pass
    for path in (stable, Path(fallback) if fallback else None):
        if path and path.is_file() and os.access(path, os.X_OK):
            return str(path)
    raise FileNotFoundError("T3 CLI")


def node_version(path):
    v = shell(
        str(path), "-p", "process.release.lts ? process.version : 'unsupported'"
    ).strip()
    if not v.startswith(("v24.", "v26.")):
        raise ValueError("requires Node LTS 24 or 26")
    return v


def node_path():
    for major in ("24", "26"):
        for path in (
            home / f".local/share/mise/installs/node/{major}/bin/node",
            Path(f"/opt/homebrew/opt/node@{major}/bin/node"),
            Path(f"/usr/local/opt/node@{major}/bin/node"),
        ):
            if path.is_file():
                try:
                    node_version(path)
                    return str(path)
                except (OSError, ValueError, sp.SubprocessError):
                    pass
    for path in ("/opt/homebrew/bin/node", "/usr/local/bin/node", shutil.which("node")):
        if path:
            try:
                node_version(path)
                return path
            except (OSError, ValueError, sp.SubprocessError):
                pass
    sys.exit("Install Node.js 24 or 26 LTS with mise install node@24")


def environment():
    rt = read(cfg["runtime"])
    port = int(rt["port"])
    if not (
        rt.get("host") == "127.0.0.1"
        or (
            rt.get("host") is None
            and rt.get("serviceManaged") is True
            and rt.get("origin") == f"http://127.0.0.1:{port}"
        )
    ):
        raise ValueError("T3 address")

    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        conn.request("GET", "/.well-known/t3/environment")
        res = conn.getresponse()
        data = json.loads(res.read(1048576))
        if res.status != 200 or data["environmentId"] != cfg["environment"]:
            raise ValueError("T3 environment")
        return data["serverVersion"]
    finally:
        conn.close()


def registered():
    peer = read("device.json")
    return any(
        s["sessionId"] == peer["sessionId"]
        and sorted(s["scopes"]) == sorted(peer["scopes"])
        for s in auth("session", "list")
    )


def doctor():
    failed = []

    def check(title, fn):
        try:
            result = fn()
            if not result:
                raise ValueError(title)
            print("OK ", title, "" if result is True else result)
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            sp.SubprocessError,
            http.client.HTTPException,
            plistlib.InvalidFileException,
        ):
            failed.append(title)
            print("ERR", title)

    check("LaunchAgent", lambda: ctl("print", job) == 0)
    check(
        "Node LTS in LaunchAgent",
        lambda: node_version(plistlib.loads(plist.read_bytes())["ProgramArguments"][0]),
    )

    def live_version():
        port = read("port.json")
        os.kill(port["pid"], 0)
        expected = node_version(
            plistlib.loads(plist.read_bytes())["ProgramArguments"][0]
        )
        return port["node"] == expected and expected

    check("Running Node version", live_version)
    check("T3 on localhost", environment)
    check("CLI T3", lambda: os.access(cfg["cli"], os.X_OK))
    check("Funnel HTTPS 443 to gateway", ready)
    check("Phone registration and scopes", registered)
    check("No pending revocations", lambda: not Path("revocations.json").exists())

    def private():
        files = [
            root,
            plist,
            *root.glob("*.json"),
            *root.glob("*.log*"),
            *root.glob("*.cjs"),
            root / "control.py",
        ]
        return all(
            not f.is_symlink()
            and f.stat().st_uid == os.getuid()
            and not (f.stat().st_mode & 0o077)
            for f in files
        )

    check("Local file permissions", private)
    if Path("errors.log").exists():
        lines = Path("errors.log").read_text(errors="replace").splitlines()
        print("Lines in current error log", len(lines))
        for line in lines[-3:]:
            fields = line.split()
            if (
                len(fields) > 1
                and fields[0][:4].isdigit()
                and fields[1] in ("startup", "Funnel", "health")
            ):
                print(
                    fields[0][:24],
                    {
                        "startup": "startup failed",
                        "health": "T3 check failed",
                        "Funnel": "Funnel stopped",
                    }[fields[1]],
                )
    return int(bool(failed))


def stats():
    if not Path("stats.json").exists():
        sys.exit("No statistics yet")
    s = read("stats.json")
    live = (
        not s["stopped"]
        and Path("port.json").exists()
        and read("port.json")["pid"] == s["pid"]
        and ready()
    )
    print("Current run" if live else "Last snapshot", s["started"])
    print("Last changed", s["updated"])
    print("HTTP requests", s["requests"], "with status 4xx/5xx", s["failed"])
    print(
        "WebSocket connections", s["wsOpened"], "rejected by gateway", s["wsRejected"]
    )
    print("Active WebSockets", s["active"] if live else "unavailable")


def build_qr():
    with tempfile.TemporaryDirectory() as directory:
        exe = Path(directory) / "qr"
        sp.run(
            ["/usr/bin/xcrun", "swiftc", str(source / "qr.swift"), "-o", str(exe)],
            check=True,
            timeout=180,
        )
        return exe.read_bytes()


def update():

    node = node_path()
    files = ["gate.cjs", "service.cjs", "control.py"]
    if source == root.resolve() or Path("pending.json").exists():
        sys.exit("Close pairing and run make update from the source directory")
    for name in files:
        if not (source / name).is_file():
            sys.exit("Incomplete package")
        if name.endswith(".cjs"):
            shell(node, "--check", str(source / name))
    conf = plistlib.loads(plist.read_bytes())
    if conf["Label"] != label or Path(conf["WorkingDirectory"]) != root:
        sys.exit("Unexpected LaunchAgent")
    running = not ctl("print", job) and not Path("disabled").exists()
    paired = Path("device.json").exists()
    if running and paired:
        environment()
        if not registered():
            sys.exit("T3 session could not be verified")
    qr = build_qr()
    backup = Path(tempfile.mkdtemp(prefix="backup.", dir=root))
    targets = [root / n for n in files] + [plist]
    if (root / "qr").exists():
        targets.append(root / "qr")
    for path in targets:
        shutil.copy2(path, backup / path.name)
    print("Backup", backup, flush=True)
    conf["ProgramArguments"] = [node, str(root / "service.cjs")]

    def replace(path, data):
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            tmp.write(data)
        if path == root / "qr":
            os.chmod(tmp.name, 0o700)
        Path(tmp.name).replace(path)

    try:
        if running:
            stop()
        for name in files:
            replace(root / name, (source / name).read_bytes())
        replace(root / "qr", qr)
        replace(plist, plistlib.dumps(conf))
        if running:
            start()
            if paired:
                wait_ready()
                if (
                    read("port.json").get("node") != node_version(node)
                    or not registered()
                ):
                    sys.exit("Updated service verification failed")
    except BaseException:
        if running:
            stop()
        if root / "qr" not in targets:
            (root / "qr").unlink(missing_ok=True)
        for path in targets:
            replace(path, (backup / path.name).read_bytes())
        if running:
            start()
        print("Previous version restored", file=sys.stderr)
        raise
    print("Updated", node_version(node))


def install():
    global cfg
    entry = home / ".local/bin/t3-mobile"
    if (
        plist.exists()
        or entry.exists()
        or entry.is_symlink()
        or (root.exists() and any(root.iterdir()))
    ):
        sys.exit(
            "Existing installation or file conflict. Use make update for an installed gateway."
        )
    runtime = home / ".t3/userdata/server-runtime.json"
    if not runtime.is_file():
        sys.exit("Start the local T3 Code server first.")
    if not os.access(ts, os.X_OK):
        sys.exit("Install Tailscale.app in /Applications first.")
    app = resolve_cli(runtime)
    status = json.loads(shell(ts, "status", "--json"))
    host = status["Self"]["DNSName"].rstrip(".")
    if not host or host not in (status.get("CertDomains") or []):
        sys.exit("Enable HTTPS in your tailnet first.")
    routes = json.loads(shell(ts, "funnel", "status", "--json"))
    for route in [routes, *(routes.get("Foreground") or {}).values()]:
        if "443" in (route.get("TCP") or {}):
            sys.exit(
                "Tailscale port 443 is already in use. Existing routes were left unchanged."
            )
    node = node_path()
    cfg = {
        "host": host,
        "environment": (home / ".t3/userdata/environment-id").read_text().strip(),
        "runtime": str(runtime),
        "cli": str(app),
        "tailscale": ts,
    }
    environment()
    qr = build_qr()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    root.chmod(0o700)
    for name in ["service.cjs", "gate.cjs", "control.py"]:
        shutil.copyfile(source / name, root / name)
    (root / "qr").write_bytes(qr)
    (root / "qr").chmod(0o700)
    os.chdir(root)
    save("config.json", cfg)
    plist.parent.mkdir(exist_ok=True, parents=True)
    conf = {
        "Label": label,
        "ProgramArguments": [node, str(root / "service.cjs")],
        "WorkingDirectory": str(root),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 5,
        "StandardOutPath": str(root / "events.log"),
        "StandardErrorPath": str(root / "errors.log"),
        "EnvironmentVariables": {
            "HOME": str(home),
            "PATH": "/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin",
            "T3CODE_HOME": str(home / ".t3"),
        },
    }
    with plist.open("wb") as f:
        plistlib.dump(conf, f)
    b = home / ".local/bin"
    b.mkdir(parents=True, exist_ok=True)
    tmp = b / ".t3-mobile.tmp"
    tmp.write_text(
        '#!/bin/sh\nexec /usr/bin/python3 "$HOME/.local/share/t3-mobile/control.py" "$@"\n'
    )
    tmp.chmod(0o700)
    tmp.replace(entry)
    start()
    print("Installed. Run ~/.local/bin/t3-mobile pair --read-only to pair.")


def revoke(kind, ident):
    if any(
        s.get("sessionId" if kind == "session" else "id") == ident
        for s in auth(kind, "list")
    ):
        sp.run(
            [cfg["cli"], "auth", kind, "revoke", ident],
            stdout=sp.DEVNULL,
            timeout=8,
            check=True,
        )


def cancel(signum, frame):
    raise SystemExit(128 + signum)


def revoke_all():
    # Remove local authorization even when launchctl or T3 is unavailable.
    Path("disabled").touch()
    pending = read("revocations.json") if Path("revocations.json").exists() else []
    for name, key, kind in [
        ("pending.json", "id", "pairing"),
        ("device.json", "sessionId", "session"),
    ]:
        if Path(name).exists():
            item = [kind, read(name)[key]]
            if item not in pending:
                pending.append(item)
            save("revocations.json", pending)
            Path(name).unlink(missing_ok=True)
    stop()
    for kind, ident in pending:
        try:
            revoke(kind, ident)
        except (OSError, ValueError, sp.SubprocessError):
            sys.exit("Local access closed. Run t3-mobile revoke again after T3 starts.")
    Path("revocations.json").unlink(missing_ok=True)
    print("Access revoked")


def pair():
    if Path("revocations.json").exists():
        sys.exit("Retry t3-mobile revoke")
    pipe = None
    if "--pipe" in sys.argv:
        if sys.stdout.isatty():
            sys.exit("QR output requires a pipe")
        pipe = select.poll()
        pipe.register(sys.stdout.fileno(), select.POLLERR | select.POLLHUP)
    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, cancel)
    if Path("device.json").exists():
        sys.exit("Run t3-mobile revoke first")
    if Path("pending.json").exists():
        revoke("pairing", read("pending.json")["id"])
        Path("pending.json").unlink()
    scopes = ["orchestration:read", "orchestration:operate"]
    if "--read-only" in sys.argv:
        scopes = scopes[:1]
    args = [item for scope in scopes for item in ("--scope", scope)]
    url = "https://" + cfg["host"]
    pair = auth(
        "pairing",
        "create",
        *args,
        "--ttl",
        "3m",
        "--label",
        "T3 mobile private",
        "--base-url",
        url,
    )
    qr = None
    try:
        if sorted(pair["scopes"]) != sorted(scopes) or not pair["pairUrl"].startswith(
            url + "/pair#"
        ):
            sys.exit("Unexpected pairing URL or permissions")
        save(
            "pending.json",
            {
                "id": pair["id"],
                "until": int(time.time() * 1000) + 178000,
                "environment": cfg["environment"],
                "scopes": scopes,
                "digest": hashlib.sha256(pair["credential"].encode()).hexdigest(),
            },
        )
        restart()
        wait_ready()
        if pipe is not None:
            print(pair["pairUrl"], flush=True)
        else:
            qr = sp.Popen([str(root / "qr")], stdin=sp.PIPE)
            qr.stdin.write(pair["pairUrl"].encode() + b"\n")
            qr.stdin.close()
        while (
            not Path("disabled").exists()
            and Path("pending.json").exists()
            and (not qr or qr.poll() is None)
        ):
            try:
                if read("pending.json")["until"] < time.time() * 1000:
                    break
            except FileNotFoundError:
                break
            if pipe is None:
                time.sleep(0.5)
            elif pipe.poll(500):
                break
    finally:
        for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, signal.SIG_IGN)
        if qr and qr.poll() is None:
            try:
                qr.terminate()
            except ProcessLookupError:
                pass
        Path("pending.json").unlink(missing_ok=True)
        try:
            if not Path("device.json").exists():
                stop()
        finally:
            try:
                revoke("pairing", pair["id"])
            except (OSError, ValueError, sp.SubprocessError):
                if not Path("device.json").exists():
                    save("revocations.json", [["pairing", pair["id"]]])
                sys.exit("Check T3 status and retry revocation if needed")
    print(
        "Paired" if Path("device.json").exists() else "Pairing cancelled",
        file=sys.stderr,
    )


cmd = sys.argv[1] if len(sys.argv) > 1 else "help"
if cmd in ("help", "--help", "-h"):
    print(
        "t3-mobile status | doctor | stats | pair [--read-only] | revoke | start | stop | restart"
    )
    print("Default pairing grants control of agents. Use --read-only for viewing.")
    sys.exit()
if cmd == "pair" and set(sys.argv[2:]) - {"--read-only", "--pipe"}:
    sys.exit("Usage: t3-mobile pair [--read-only] [--pipe]")
if cmd == "install":
    try:
        install()
    except (
        OSError,
        ValueError,
        KeyError,
        sp.SubprocessError,
        http.client.HTTPException,
    ) as err:
        sys.exit(
            f"Installation failed ({type(err).__name__}). Check T3, Tailscale, Node LTS and Xcode Command Line Tools."
        )
    sys.exit()
if not (root / "config.json").exists():
    sys.exit("Run make install first.")
os.chdir(root)
cfg = read("config.json")
if "runtime" in cfg:
    try:
        cfg["cli"] = resolve_cli(cfg["runtime"], cfg.get("cli"))
    except FileNotFoundError:
        cfg["cli"] = "/nonexistent/t3"
if cmd == "resolve-cli":
    if not os.access(cfg["cli"], os.X_OK):
        sys.exit(1)
    print(cfg["cli"])
    sys.exit()
if cmd == "doctor":
    sys.exit(doctor())
if cmd == "stats":
    stats()
    sys.exit()
if cmd == "status":
    print("Funnel", "on" if ready() else "off")
    print("LaunchAgent", "stopped" if ctl("print", job) else "loaded")
    print(
        "Access",
        read("device.json")["scopes"] if Path("device.json").exists() else "unpaired",
    )
    sys.exit()
if cmd in ("pair", "revoke", "update"):
    with open("control.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("Close the pairing window first")
        if cmd == "update":
            update()
        elif cmd == "pair":
            pair()
        else:
            revoke_all()
elif cmd == "stop":
    stop()
elif cmd in ("start", "restart"):
    if cmd == "restart":
        restart()
    else:
        start()
    if Path("device.json").exists():
        wait_ready()
else:
    sys.exit(
        "t3-mobile status|doctor|stats|pair [--read-only]|stop|start|restart|revoke"
    )
