.PHONY: test install
PYTHON := /usr/bin/python3

test:
	$(PYTHON) -m unittest -v test_rex

install:
	install -d "$(HOME)/.local/bin"
	install -m 700 t3_rex.py "$(HOME)/.local/bin/t3-rex"
	install -m 700 forward.py "$(HOME)/.local/bin/t3-rex-forward"
