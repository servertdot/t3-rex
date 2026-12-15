"""Inspect staged bytes without printing any matched credentials."""

import re
import subprocess
import sys

FILES = {
    ".gitignore",
    "README.md",
    "README.ru.md",
    "Makefile",
    "control.py",
    "gate.cjs",
    "service.cjs",
    "qr.swift",
    "test.cjs",
    "test_control.py",
    "check_package.py",
}
PATTERNS = {
    "home path": r"/(?:Users|home)/[^/\s]+/",
    "tailnet domain": r"\b[\w.-]+\.ts\.net\b",
    "device ID": r"\b[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}\b",
    "long hex value": r"\b[\da-f]{40,}\b",
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "credential": r"(?:gh[pousr]_|github_pat_|tskey-|sk-)[\w-]{16,}",
    "JWT": r"\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{8,}",
    "pairing URL": r"https://[^\s/]+/pair#[\w%.-]{12,}",
    "secret assignment": r"""(?:password|access_token|secret|credential|digest)["']?\s*[:=]\s*["'][^"'\s]{14,}""",
}


def git(*args):
    return subprocess.check_output(["git", *args])


def main():
    paths = set()
    failures = []
    for entry in git("ls-files", "--stage", "-z").split(b"\0"):
        if not entry:
            continue
        header, name = entry.decode().split("\t", 1)
        mode, oid, stage = header.split()
        if name not in FILES or mode not in ("100644", "100755") or stage != "0":
            sys.exit("Unexpected file, symlink or unresolved merge in Git index")
        paths.add(name)
        data = git("cat-file", "blob", oid)
        if b"\0" in data:
            sys.exit("Binary data in package")
        for number, line in enumerate(data.decode().splitlines(), 1):
            for label, pattern in PATTERNS.items():
                if re.search(pattern, line, re.IGNORECASE):
                    failures.append(f"{name} line {number} ({label})")
    if paths != FILES:
        sys.exit("Incomplete package in Git index")
    if failures:
        sys.exit("\n".join(failures))
    print(f"Checked {len(paths)} staged files")


if __name__ == "__main__":
    main()
