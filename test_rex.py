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
