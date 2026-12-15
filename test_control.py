import json
import plistlib
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

source = Path(__file__).with_name("control.py").resolve()


class Control(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = self.home / ".local/share/t3-mobile"
        self.root.mkdir(parents=True)
        cli = self.home / "cli"
        cli.write_text("""#!/bin/sh
if test -f offline; then exit 1; fi
case "$2 $3" in
'pairing create') echo '{"id":"p","scopes":["orchestration:read","orchestration:operate"],"pairUrl":"https://fake.invalid/pair#test","credential":"fake"}';;
'pairing list') echo '[{"id":"p"}]';;
'session list') echo '[{"sessionId":"s"}]';;
*) echo "$2 $3 $4" >> actions;;
esac
""")
        cli.chmod(0o700)
        (self.root / "config.json").write_text(
            json.dumps({"host": "fake.invalid", "cli": str(cli), "environment": "fake"})
        )
        # Replace launchd and readiness checks. Never run the system service.
        self.program = source.read_text().replace(
            "cmd = sys.argv[1]",
            "def ctl(*args):return int(args[0]=='print')\ndef wait_ready():pass\ncmd = sys.argv[1]",
        )

        self.assertIn("def wait_ready():pass", self.program)

    def launch(self, *args):
        return subprocess.Popen(
            [sys.executable, "-c", self.program, *args],
            env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def cancel(self, sig):
        with self.launch("pair", "--pipe") as proc:
            try:
                self.assertTrue(select.select([proc.stdout], [], [], 4)[0])
                self.assertTrue(
                    proc.stdout.readline().startswith(b"https://fake.invalid/")
                )
                if sig:
                    proc.send_signal(sig)
                else:
                    proc.stdout.close()
                proc.wait(4)
                self.assertFalse((self.root / "pending.json").exists())
                self.assertTrue((self.root / "disabled").exists())
                self.assertIn("pairing revoke p", (self.root / "actions").read_text())
            finally:
                if proc.poll() is None:
                    proc.kill()

    def test_cli_follows_current_runtime(self):
        new = self.home / ".t3/runtime/versions/new/t3"
        new.parent.mkdir(parents=True)
        new.touch(mode=0o700)
        runtime = self.home / "runtime.json"
        runtime.write_text('{"pid":12}')
        cfg = self.root / "config.json"
        cfg.write_text(
            json.dumps({**json.loads(cfg.read_text()), "runtime": str(runtime)})
        )
        self.program = self.program.replace(
            "cmd = sys.argv[1]",
            f"def shell(*args):return {str(new)!r}\ncmd = sys.argv[1]",
        )
        with self.launch("resolve-cli") as proc:
            self.assertEqual(
                proc.communicate(timeout=5)[0].decode().strip(), str(new.resolve())
            )

    def exercise_update(self, fail):
        plist = self.home / "Library/LaunchAgents/local.t3.mobile.plist"
        plist.parent.mkdir(parents=True)
        old = plistlib.dumps(
            {
                "WorkingDirectory": str(self.root),
                "Label": "local.t3.mobile",
                "ProgramArguments": ["previous"],
            }
        )
        plist.write_bytes(old)
        for name in ("gate.cjs", "control.py", "service.cjs"):
            (self.root / name).write_text("old")
        peer = self.root / "device.json"
        peer.write_text('{"sessionId":"s"}')
        node = shutil.which("node")
        self.assertTrue(node)
        setup = f"""
source=Path({str(source.parent)!r})
def build_qr():return b"fixture"
def node_path():return {node!r}
def ctl(*args):return 0
def stop():pass
def start():pass
def registered():return True
def environment():return "fixture"
def wait_ready():
 if {fail}:raise SystemExit(1)
 save("port.json",{{"node":node_version(node_path())}})
"""
        self.program = self.program.replace(
            "cmd = sys.argv[1]", setup + "\ncmd = sys.argv[1]"
        )
        with self.launch("update") as proc:
            out, err = proc.communicate(timeout=10)
            self.assertEqual(proc.returncode, int(fail), (out, err))
        self.assertEqual(peer.read_text(), '{"sessionId":"s"}')
        self.assertEqual(
            (self.root / "gate.cjs").read_text(),
            "old" if fail else source.with_name("gate.cjs").read_text(),
        )
        self.assertEqual(plist.read_bytes() == old, fail)
        self.assertFalse(list(self.root.glob("backup.*/device.json")))

    def test_update_rollback(self):
        self.exercise_update(True)

    def test_update(self):
        self.exercise_update(False)

    def test_clean_install(self):
        (self.root / "config.json").unlink()
        runtime = self.home / ".t3/userdata"
        runtime.mkdir(parents=True)
        (runtime / "environment-id").write_text("fixture")
        (runtime / "server-runtime.json").write_text("{}")
        node = shutil.which("node")
        setup = f"""
source=Path({str(source.parent)!r})
ts="/usr/bin/true"
def shell(*args):
 if "funnel" in args:return json.dumps({{}})
 return json.dumps({{"Self":{{"DNSName":"example.invalid."}},"CertDomains":["example.invalid"]}})
def resolve_cli(path):return "/usr/bin/true"
def environment():return "fixture"
def node_path():return {node!r}
def start():pass
"""
        self.program = self.program.replace(
            "cmd = sys.argv[1]", setup + "\ncmd = sys.argv[1]"
        )
        with self.launch("install") as proc:
            _, err = proc.communicate(timeout=180)
            self.assertEqual(proc.returncode, 0, err)
        self.assertEqual((self.root / "qr").stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.root / "config.json").stat().st_mode & 0o777, 0o600)
        self.assertFalse((self.root / "device.json").exists())
        self.assertTrue((self.home / ".local/bin/t3-mobile").exists())
        with self.launch("install") as proc:
            self.assertNotEqual(proc.wait(5), 0)

    def test_hup(self):
        self.cancel(signal.SIGHUP)

    def test_term(self):
        self.cancel(signal.SIGTERM)

    def test_pipe(self):
        self.cancel(None)

    def test_offline_revoke(self):
        (self.root / "device.json").write_text('{"sessionId":"s"}')
        (self.root / "offline").touch()
        with self.launch("revoke") as proc:
            self.assertNotEqual(proc.wait(5), 0)
        self.assertFalse((self.root / "device.json").exists())
        self.assertTrue((self.root / "disabled").exists())
        (self.root / "offline").unlink()
        with self.launch("revoke") as proc:
            self.assertEqual(proc.wait(5), 0)
        self.assertIn("session revoke s", (self.root / "actions").read_text())
        self.assertFalse((self.root / "revocations.json").exists())


if __name__ == "__main__":
    unittest.main()
