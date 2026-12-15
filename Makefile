.PHONY: test install update check
PYTHON := /usr/bin/python3

test:
	node --test test.cjs
	$(PYTHON) test_control.py -v
	@set -eu; tmp=$$(mktemp -d); trap 'rm -rf "$$tmp"' EXIT; \
	xcrun swiftc qr.swift -o "$$tmp/qr"; \
	printf '%s\n' 'https://example.invalid/pair#fixture' | "$$tmp/qr" --check

check:
	$(PYTHON) check_package.py

install:
	$(PYTHON) control.py install

update:
	$(PYTHON) control.py update
