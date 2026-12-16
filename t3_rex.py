#!/usr/bin/python3
"""Open a local T3 Code server in the browser of an existing Rex SSH session."""
import argparse
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def local_url(runtime):
    port = runtime["port"]
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid port")
    url = f"http://127.0.0.1:{port}"
    if runtime.get("host", "127.0.0.1") != "127.0.0.1" or runtime.get("origin", url) != url:
        raise ValueError("Expected local runtime")
    return url


def find_cli(home, runtime):
    launcher = home / "bin/t3"
    if launcher.is_file() and os.access(launcher, os.X_OK):
        return launcher
    # Headless T3 services may only have a versioned executable.
    pid = runtime["pid"]
    if type(pid) is not int or pid <= 0:
        raise ValueError("Invalid PID")
    path = Path(subprocess.check_output(
        ["/bin/ps", "-p", str(pid), "-o", "comm="], text=True, timeout=5
    ).strip()).resolve()
    if path.name != "t3" or (home / "runtime/versions").resolve() not in path.parents:
        raise ValueError("Missing T3 CLI")
    return path


def check_server(url):
    opener = build_opener(ProxyHandler({}), NoRedirect())
    with opener.open(url + "/.well-known/t3/environment", timeout=4) as response:
        if not json.load(response).get("environmentId"):
            raise ValueError("Unexpected server")


def link(url, label):
    return f"\033]8;;{url}\033\\\033[4;36m{label}\033[0m\033]8;;\033\\"


def show(url, pairing=None):
    print("\033[2J\033[HT3 Code · Rex\n")
    if pairing:
        print(link(pairing, "Open T3 in Rex"), "· 3 min · keep this link private\n")
    print("Already signed in?", link(url + "/", url + "/"))
    print("\nEnter: new sign-in link   q + Enter: quit", flush=True)


def wait(seconds):
    if not select.select([sys.stdin], [], [], seconds)[0]:
        return "timeout"
    line = sys.stdin.readline()
    return "quit" if not line or line.strip().lower() == "q" else "again"


def pairing(cli, url, read_only, code_only=False):
    command = [cli, "auth", "pairing"]
    args = ["--scope", "orchestration:read"]
    if not read_only:
        args += ["--scope", "orchestration:operate"]
    raw = subprocess.check_output(
        command + ["create", "--ttl", "3m", "--label", "Rex browser",
                   "--base-url", url, "--json"] + args,
        stderr=subprocess.DEVNULL, timeout=12,
    )
    data = json.loads(raw)
    try:
        target = data["pairUrl"]
        if (not target.startswith(url + "/pair#") or not target.isascii()
                or not target.isprintable() or sorted(data["scopes"]) != sorted(args[1::2])):
            raise ValueError("Unexpected T3 pairing response")
        if code_only:
            code = data["credential"]
            if not code.isascii() or not code.isalnum():
                raise ValueError("Unexpected pairing code")
            print("\033[2J\033[HT3 Code · Add environment\n")
            print("Address:", url, "\nPairing code:", code, flush=True)
            print("Private · 3 min · Enter: replace · q + Enter: quit", flush=True)
        else:
            show(url, target)
        return wait(180)
    finally:
        try:
            subprocess.run(command + ["revoke", data["id"]], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        except (OSError, subprocess.SubprocessError):
            print("Could not confirm link revocation. Unused links expire in 3 minutes.",
                  file=sys.stderr)


def interrupt(*_):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read-only", action="store_true", help="Request chat read access only")
    parser.add_argument("--code", type=int, metavar="PORT",
                        help="Show a pairing code for this Mac at the forwarded port")
    options = parser.parse_args()
    if options.code is not None and not 1024 <= options.code <= 65535:
        parser.error("Expected a forwarded port between 1024 and 65535")
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        sys.exit("Run this command in an interactive Rex terminal.")
    home = Path.home() / ".t3"
    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, interrupt)
    print("\033[?1049h", end="", flush=True)
    try:
        runtime = json.loads((home / "userdata/server-runtime.json").read_text())
        url = local_url(runtime)
        check_server(url)
        cli = find_cli(home, runtime)
        if options.code:
            url = f"http://127.0.0.1:{options.code}"
        while True:
            result = pairing(cli, url, options.read_only, bool(options.code))
            if result == "timeout":
                show(url)
                result = wait(None)
            if result == "quit":
                return
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        sys.exit("Check the local T3 server, CLI and pairing support on this Mac.")
    finally:
        print("\033[?1049l", end="", flush=True)


if __name__ == "__main__":
    main()
