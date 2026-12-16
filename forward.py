#!/usr/bin/python3
"""Forward one loopback port to T3 on a private Tailscale peer."""
import argparse
import ipaddress
import os
from pathlib import Path
import plistlib
import shutil
import socketserver
import subprocess
import sys

TS = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
LABEL = "local.t3-rex.forward"
AGENT = Path.home() / "Library/LaunchAgents" / (LABEL + ".plist")
PROGRAM = Path.home() / ".local/share/t3-rex/forward.py"
DOMAIN = f"gui/{os.getuid()}"


def peer(value):
    ip = ipaddress.IPv4Address(value)
    if ip not in ipaddress.IPv4Network("100.64.0.0/10"):
        raise argparse.ArgumentTypeError("Expected a Tailscale IPv4 address")
    return str(ip)


def port(value):
    number = int(value)
    if not 1024 <= number <= 65535:
        raise argparse.ArgumentTypeError("Use a port between 1024 and 65535")
    return number


class Forward(socketserver.StreamRequestHandler):
    def handle(self):
        # nc handles the duplex stream directly, including WebSocket upgrades.
        subprocess.run([TS, "nc", self.server.peer, str(self.server.remote_port)],
                       stdin=self.request, stdout=self.request, stderr=subprocess.DEVNULL,
                       env={**os.environ, "TAILSCALE_BE_CLI": "1"})


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def unload():
    job = DOMAIN + "/" + LABEL
    if subprocess.run(["launchctl", "print", job], stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode == 0:
        subprocess.run(["launchctl", "bootout", job], check=True)


def install(args):
    if not os.access(TS, os.X_OK):
        sys.exit("Install Tailscale.app in /Applications first.")
    PROGRAM.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    AGENT.parent.mkdir(parents=True, exist_ok=True)
    command = ["/usr/bin/python3", str(PROGRAM), "run", args.peer,
               "--listen", str(args.listen), "--remote", str(args.remote)]
    unload()
    if Path(__file__).resolve() != PROGRAM.resolve():
        shutil.copyfile(__file__, PROGRAM)
    with AGENT.open("wb") as stream:
        plistlib.dump(dict(Label=LABEL, ProgramArguments=command, RunAtLoad=True,
                           KeepAlive=True, ThrottleInterval=10), stream)
    subprocess.run(["launchctl", "bootstrap", DOMAIN, str(AGENT)], check=True)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("remove")
    for action in ("install", "run"):
        sub = actions.add_parser(action)
        sub.add_argument("peer", type=peer)
        sub.add_argument("--listen", type=port, default=3774)
        sub.add_argument("--remote", type=port, default=3773)
    args = parser.parse_args()
    if args.action == "remove":
        unload()
        AGENT.unlink(missing_ok=True)
        PROGRAM.unlink(missing_ok=True)
    elif args.action == "install":
        install(args)
    else:
        with Server(("127.0.0.1", args.listen), Forward) as server:
            server.peer, server.remote_port = args.peer, args.remote
            server.serve_forever()


if __name__ == "__main__":
    main()
