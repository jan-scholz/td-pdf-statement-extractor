.PHONY: install clean

# Dependencies are declared inline (PEP 723) in each script, so there is no
# pyproject.toml to sync against -- sync each script's environment instead.
install:
	uv sync --script extract_pdf.py
	uv sync --script tests/test_docling.py
	uv sync --script tests/test_extract_pdf.py

# Note: tmp/ is deliberately left alone -- it holds real statement PDFs.
clean:
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	rm -rf .pytest_cache htmlcov
	rm -f .coverage
