# Phantom FS - developer shortcuts
MNT ?= /tmp/phantom
PY  ?= python3

.PHONY: help setup test test-all demo run unmount clean

help:
	@echo "make setup      - create .venv and install dependencies"
	@echo "make test       - run unit tests (no FUSE needed)"
	@echo "make test-all   - run unit + live mount integration tests"
	@echo "make demo       - run the Phase 1 milestone demo (needs FUSE)"
	@echo "make run         - mount at MNT=$(MNT)"
	@echo "make unmount    - unmount MNT=$(MNT)"
	@echo "make clean      - remove caches and .venv"

setup:
	$(PY) -m venv .venv
	. .venv/bin/activate && pip install --upgrade pip && pip install -r requirements.txt
	@echo "Done. Activate with: source .venv/bin/activate"

test:
	$(PY) -m pytest -q

test-all:
	$(PY) -m pytest -q -rs

demo:
	./scripts/demo_phase1.sh $(MNT)

run:
	mkdir -p $(MNT)
	$(PY) phantom_fs.py $(MNT)

unmount:
	-fusermount -u $(MNT)

clean:
	rm -rf .venv .pytest_cache **/__pycache__ __pycache__
