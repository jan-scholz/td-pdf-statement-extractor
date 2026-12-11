.PHONY: install test test-all test-matrix coverage clean

# Versions claimed by requires-python in the script headers.
PYTHONS := 3.10 3.11 3.12 3.13 3.14 3.15

# Dependencies are declared inline (PEP 723) in each script, so there is no
# pyproject.toml to sync against -- sync each script's environment instead.
install:
	uv sync --script extract_pdf.py
	uv sync --script tests/test_docling.py
	uv sync --script tests/test_extract_pdf.py

# Fast unit tests: docling is imported lazily, so these need no heavy deps.
test:
	uv run --with pytest,pandas python -m pytest tests/test_extract_pdf.py -v

test-all:
	uv run --with pytest,pandas,"docling>=2.157.0" python -m pytest tests/ -v

# Only the fast suite: matrixing docling would pull multi-GB torch wheels per
# version, and failures there are upstream packaging rather than our code.
# Worth running because pytest.ini turns warnings into errors, and which
# warnings third-party code emits varies by interpreter version.
test-matrix:
	@for v in $(PYTHONS); do \
		echo "=== Python $$v ==="; \
		uv run --python $$v --with pytest,pandas python -m pytest \
			tests/test_extract_pdf.py -q || exit 1; \
	done

# Runs the full suite: extract_markdown is only reached with docling installed.
coverage:
	uv run --with pytest,pandas,pytest-cov,"docling>=2.157.0" python -m pytest tests/ \
		--cov=extract_pdf --cov-report=term-missing --cov-report=html
	@echo "open htmlcov/index.html"

# Note: tmp/ is deliberately left alone -- it holds real statement PDFs, and
# the *.docling.md caches next to them cost minutes to rebuild.
clean:
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	rm -rf .pytest_cache htmlcov
	rm -f .coverage
