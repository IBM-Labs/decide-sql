# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

# Common tasks; `make help` lists them.
# Everything runs in a virtual environment in .venv, created on first use. Variables:
#   PYTHON  the Python 3.10+ that creates the environment (default python3)
#   VENV    where the environment goes (default .venv)
#   HOST    the address the web interface listens on (default 127.0.0.1); 0.0.0.0 makes it reachable from other
#           machines
#   PORT    its port (default 8765)
PYTHON ?= python3
VENV   ?= .venv
HOST   ?= 127.0.0.1
PORT   ?= 8765
BIN    := $(VENV)/bin
CLI    := $(BIN)/decide-sql
READY  := $(VENV)/.installed

.PHONY: help install live demo serve data status test lint carbon

help:     ## list the tasks
	@grep -E '^[a-z]+:.*## ' $(MAKEFILE_LIST) | sed -E 's/^([a-z]+):[^#]*## /\1\t/' | awk -F'\t' '{printf "  make %-8s %s\n", $$1, $$2}'

$(READY): pyproject.toml
	@$(PYTHON) -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null || \
	  { echo "DecideSQL needs Python 3.10 or later; '$(PYTHON)' is $$($(PYTHON) --version 2>&1). Try: make PYTHON=python3.12 ..."; exit 1; }
	@test -x $(BIN)/python || { echo "creating $(VENV) with $$($(PYTHON) --version)"; $(PYTHON) -m venv $(VENV); }
	$(BIN)/python -m pip install --quiet --upgrade pip
	$(BIN)/python -m pip install --quiet -e ".[local,dev]"
	@touch $@
	@echo "installed decide-sql in $(VENV)  (source $(BIN)/activate to run decide-sql directly)"

install: $(READY)  ## set up .venv: the engine, the web interface, the laptop decider, pytest and ruff
live: $(READY)     ## the web interface with the laptop decider, for predicates without recorded decisions
	$(CLI) demo --live --open --host $(HOST) --port $(PORT)
demo: $(READY)     ## the web interface on recorded decisions only
	$(CLI) demo --open --host $(HOST) --port $(PORT)
serve: $(READY)    ## the laptop decider alone (port 8400)
	$(CLI) serve
data: $(READY)     ## download and build the Movies and Products datasets
	$(CLI) data fetch all
status: $(READY)   ## show which datasets are ready
	$(CLI) data status
test: $(READY)     ## run the tests (no model calls, no downloads)
	$(BIN)/python -m pytest -q
lint: $(READY)     ## run ruff
	$(BIN)/python -m ruff check src tests scripts
carbon:            ## rebuild the vendored Carbon stylesheet, fonts and icons (needs Node.js)
	scripts/build_carbon.sh
