.PHONY: install dev lint format typecheck pyright test test-cov test-storage test-schema \
	test-nonregression test-nonregression-local test-nonregression-aws \
	test-nonregression-gcp test-nonregression-parallel \
	hooks audit ci clean help docs docs-serve docs-build

# ── Environment ────────────────────────────────────────────────────────────────
PYTHON  ?= python
PIP     ?= pip
PYTEST  ?= pytest
RUFF    ?= ruff
MYPY    ?= mypy
PYRIGHT ?= pyright
UV      ?= uv

NONREGRESSION_LOCAL_TESTS = tests/nonregression/test_local_deploy.py tests/nonregression/test_kitchen_sink_local.py
NONREGRESSION_AWS_TESTS   = tests/nonregression/test_aws_deploy.py tests/nonregression/test_kitchen_sink_aws.py
NONREGRESSION_GCP_TESTS   = tests/nonregression/test_gcp_deploy.py tests/nonregression/test_kitchen_sink_gcp.py

# Worker count for `test-nonregression-parallel`. Override on the CLI:
#   make test-nonregression-parallel NONREGRESSION_WORKERS=2
# 4 is the right default — one worker per non-regression test file, with
# `--dist=loadfile` keeping each file's tests on a single worker so docker
# / pulumi state doesn't get sharded across processes.
NONREGRESSION_WORKERS ?= 4

help:
	@echo "Skaal — common dev tasks"
	@echo ""
	@echo "  make install     install package + dev dependencies (editable)"
	@echo "  make dev         alias for install"
	@echo ""
	@echo "  make lint        run ruff check"
	@echo "  make format      run ruff format (writes changes)"
	@echo "  make typecheck   run mypy on skaal/"
	@echo "  make pyright     run pyright (strict via pyrightconfig.json)"
	@echo "  make hooks       run all pre-commit hooks against the working tree"
	@echo "  make audit       run pip-audit against installed deps"
	@echo ""
	@echo "  make test        run pytest"
	@echo "  make test-cov    run pytest with coverage (terminal + html)"
	@echo "  make test-storage|test-schema  scoped suites"
	@echo "  make test-nonregression[-local|-aws|-gcp]  deploy smoke suites"
	@echo "  make test-nonregression-parallel  run every nonregression suite in parallel"
	@echo "                                    (override workers with NONREGRESSION_WORKERS=N)"
	@echo ""
	@echo "  make ci          full local pre-flight: lint + typecheck + hooks + tests"
	@echo ""
	@echo "  make docs        alias for docs-serve"
	@echo "  make docs-serve  serve the MkDocs site locally with live reload"
	@echo "  make docs-build  build the static site into ./site"

# ── Setup ──────────────────────────────────────────────────────────────────────
install:
	$(PIP) install -e ".[dev]"

dev: install
	@echo "Dev environment ready."

# ── Quality ────────────────────────────────────────────────────────────────────
lint:
	$(RUFF) check skaal tests examples

format:
	$(RUFF) format skaal tests examples
	$(RUFF) check --fix skaal tests examples

typecheck:
	$(MYPY) skaal

pyright:
	$(PYRIGHT)

hooks:
	pre-commit run --all-files

audit:
	pip-audit --strict --skip-editable

# ── Tests ──────────────────────────────────────────────────────────────────────
test:
	$(PYTEST) tests/ -q

test-cov:
	$(PYTEST) tests/ --cov=skaal --cov-report=term-missing --cov-report=html -q

test-storage:
	$(PYTEST) tests/storage/ -q

test-schema:
	$(PYTEST) tests/schema/ -q

test-nonregression: test-nonregression-local test-nonregression-aws test-nonregression-gcp

test-nonregression-local:
	$(UV) run $(PYTHON) -c "import os, pytest, sys; os.environ.setdefault('SKAAL_RUN_NONREGRESSION', '1'); os.environ.setdefault('SKAAL_NONREGRESSION_LOCAL', '1'); sys.exit(pytest.main('$(NONREGRESSION_LOCAL_TESTS) -vv -s'.split()))"

test-nonregression-aws:
	$(UV) run $(PYTHON) -c "import os, pytest, sys; os.environ.setdefault('SKAAL_RUN_NONREGRESSION', '1'); os.environ.setdefault('SKAAL_NONREGRESSION_AWS', '1'); os.environ.setdefault('SKAAL_NONREGRESSION_DEEP_LEAK_CHECK', '1'); os.environ.setdefault('AWS_REGION', 'us-east-1'); sys.exit(pytest.main('$(NONREGRESSION_AWS_TESTS) -vv -s'.split()))"

test-nonregression-gcp:
	$(UV) run $(PYTHON) -c "import os, pytest, sys; os.environ.setdefault('SKAAL_RUN_NONREGRESSION', '1'); os.environ.setdefault('SKAAL_NONREGRESSION_GCP', '1'); os.environ.setdefault('SKAAL_NONREGRESSION_DEEP_LEAK_CHECK', '1'); os.environ.setdefault('SKAAL_NONREGRESSION_GCP_REGION', 'us-central1'); sys.exit(pytest.main('$(NONREGRESSION_GCP_TESTS) -vv -s'.split()))"

# Run every nonregression suite under one pytest invocation with xdist
# splitting tests across `NONREGRESSION_WORKERS` worker processes. Per-
# file scheduling (`--dist=loadfile`) keeps each test file on one worker
# so docker daemon / pulumi state don't get sharded mid-test. Tests that
# need AWS / GCP / local credentials read those from the ambient env; in
# practice the maintainer only opts in to the gates they have creds for
# (`SKAAL_NONREGRESSION_AWS=1`, `SKAAL_NONREGRESSION_GCP=1`,
# `SKAAL_NONREGRESSION_LOCAL=1`, or the umbrella
# `SKAAL_RUN_NONREGRESSION=1`).
test-nonregression-parallel:
	$(UV) run $(PYTEST) tests/nonregression/ -vv -n $(NONREGRESSION_WORKERS) --dist=loadfile

# Run the same checks CI runs, in roughly the same order.
ci: lint typecheck hooks test

# ── Docs ───────────────────────────────────────────────────────────────────────
docs: docs-serve

docs-serve:
	uv run --group docs mkdocs serve

docs-build:
	uv run --group docs mkdocs build --strict

# ── Cleanup ────────────────────────────────────────────────────────────────────
clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -name "*.pyc" -delete 2>/dev/null || true
	rm -rf dist/ build/ .coverage coverage.xml htmlcov/ .mypy_cache/ .ruff_cache/ .pytest_cache/
