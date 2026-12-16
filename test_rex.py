import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import t3_rex as rex


class RexTests(unittest.TestCase):
    def test_loopback(self):
        self.assertEqual(rex.local_url({"port": 3773}), "http://127.0.0.1:3773")
        for override in ({"port": 0}, {"host": "0.0.0.0"}, {"origin": "https://example.org"}):
            with self.assertRaises(ValueError):
                rex.local_url({"port": 3773, **override})

    def test_service_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            binary = home / "runtime/versions/example/t3"
            with patch.object(rex.subprocess, "check_output", return_value=str(binary)):
                self.assertEqual(rex.find_cli(home, {"pid": 99}), binary)
            with patch.object(rex.subprocess, "check_output", return_value="/tmp/t3"):
                with self.assertRaises(ValueError):
                    rex.find_cli(home, {"pid": 99})

    def simulate(self, read_only, suffix="/pair#fixture", extra_scope=False):
        url = "http://127.0.0.1:3773"
        scopes = ["orchestration:read"]
        if not read_only:
            scopes.append("orchestration:operate")
        response = {"id": "example", "pairUrl": url + suffix,
                    "scopes": scopes + (["access:write"] if extra_scope else [])}
        output = io.StringIO()
        with patch.object(rex.subprocess, "check_output", return_value=json.dumps(response)) as create, \
                patch.object(rex.subprocess, "run") as revoke, \
                patch.object(rex, "wait", return_value="quit"), patch("sys.stdout", output):
            try:
                self.assertEqual(rex.pairing("t3", url, read_only), "quit")
            finally:
                self.assertEqual(revoke.call_args.args[0], ["t3", "auth", "pairing", "revoke", "example"])
            args = create.call_args.args[0]
            self.assertEqual([args[i+1] for i, a in enumerate(args) if a == "--scope"], scopes)
            self.assertIn(url + suffix, output.getvalue())
            self.assertIn("3m", args)

    def test_links(self):
        self.simulate(True)
        self.simulate(False)

    def test_reject_unexpected_pairing(self):
        for suffix in ("/other", "/pair#bad\033"):
            with self.assertRaises(ValueError):
                self.simulate(True, suffix)
        with self.assertRaises(ValueError):
            self.simulate(True, extra_scope=True)

    def test_second_environment_code(self):
        target = "http://127.0.0.1:3774"
        data = {"id": "fixture", "pairUrl": target + "/pair#fixture",
                "credential": "EXAMPLE", "scopes": ["orchestration:read"]}
        with patch.object(rex.subprocess, "check_output", return_value=json.dumps(data)), \
                patch.object(rex.subprocess, "run") as revoke, \
                patch.object(rex, "wait", return_value="quit"), \
                patch("sys.stdout", io.StringIO()) as output:
            rex.pairing("t3", target, True, code_only=True)
            self.assertIn(target, output.getvalue())
            self.assertIn("EXAMPLE", output.getvalue())
            self.assertNotIn("/pair#", output.getvalue())
            revoke.assert_called_once()


class ForwardTests(unittest.TestCase):
    def test_private_peer_and_ports(self):
        import argparse
        import forward
        self.assertEqual(forward.peer("100.64.1.2"), "100.64.1.2")
        self.assertEqual(forward.port("3774"), 3774)
        with self.assertRaises(argparse.ArgumentTypeError):
            forward.peer("192.0.2.1")
        for value in ["0", "65536"]:
            with self.assertRaises(argparse.ArgumentTypeError):
                forward.port(value)

    def test_duplex(self):
        import forward
        import socket
        import threading
        with tempfile.TemporaryDirectory() as directory:
            program = Path(directory) / "fake-nc"
            program.write_text('#!/bin/sh\n[ "$*" = "nc 100.64.1.2 3773" ] || exit 1\nexec /bin/cat\n')
            program.chmod(0o700)
            with patch.object(forward, "TS", str(program)), \
                    forward.Server(("127.0.0.1", 0), forward.Forward) as server:
                server.peer, server.remote_port = "100.64.1.2", 3773
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    with socket.create_connection(server.server_address, timeout=3) as client:
                        for data in [b"hello", b"\x00\xff\n"]:
                            client.sendall(data)
                            self.assertEqual(client.recv(len(data), socket.MSG_WAITALL), data)
                finally:
                    server.shutdown()
                    thread.join()
