# TD Credit Card Statement PDF Extractor

![python: 3.10 | 3.11 | 3.12 | 3.13 | 3.14 | 3.15](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13%20%7C%203.14%20%7C%203.15-blue) ![coverage: 96%](https://img.shields.io/badge/coverage-96%25-brightgreen) [![License: CC BY-NC-SA 4.0](https://img.shields.io/badge/License-CC%20BY--NC--SA%204.0-lightgrey.svg)](https://creativecommons.org/licenses/by-nc-sa/4.0/)

Extracts transactions from TD credit card statement PDFs into CSV.

## Prerequisites

- Python 3.10+
- [uv](https://github.com/astral-sh/uv)


## Usage

Run directly from GitHub (no clone needed):

```sh
uv run https://raw.githubusercontent.com/jan-scholz/td-pdf-statement-extractor/refs/heads/main/extract_pdf.py *.pdf
```

Or from a local copy:

```sh
uv run extract_pdf.py *.pdf
```

Save to a file:

```sh
uv run extract_pdf.py *.pdf --save transactions.csv
```

Print table blocks to stderr for debugging:

```sh
uv run extract_pdf.py *.pdf --debug
```

Re-runs reuse the sidecar and skip docling entirely. The cache is keyed on the
PDF's SHA-256, so an unchanged statement stays valid even if it is
re-downloaded or copied, and an edited one is re-extracted automatically.

Force re-extraction (e.g. after upgrading docling):

```sh
uv run extract_pdf.py *.pdf --refresh
```

The `*.docling.md` files contain the full statement text and are gitignored
alongside the PDFs. Deleting them is always safe — they are rebuilt on demand.

## Tests

```sh
make test        # fast unit tests, no docling required
make test-all    # everything, including the slow docling integration tests
make coverage    # full suite plus an HTML report in htmlcov/
make test-matrix # fast unit tests on every supported Python version
```

The full suite, including the docling integration tests, passes on Python
3.10–3.15 with docling 2.158.

The coverage badge reports `make coverage`. `make test` alone is lower, because
`extract_markdown` is only reached with docling installed.

Rebuild the test PDF fixture (requires [pandoc](https://pandoc.org/)):

```sh
pandoc -o tests/doc.pdf tests/doc.md
```

# Dependencies

Dependencies `docling` and `pandas` are declared inline in the script and managed automatically by `uv run`. [Docling](https://github.com/DS4SD/docling) for PDF-to-markdown conversion was the only PDF extractor that was able to extract transaction tables consistently.

## Docling configuration

`extract_markdown` runs docling's standard pipeline (Heron layout model +
TableFormer) with OCR turned off and the accelerator on `AUTO`. TD statements
are digital PDFs with a text layer, so OCR only read text inside images (logos,
ads) while taking ~85% of conversion time.

The Granite-Docling v2 500M/2B VLMs were rejected. They read text from the page
image rather than the PDF's text layer, which garbles merchant names. They also
lay out the tables differently (headers, header rows merged with data, the
balance summary as plain text), so the parser would need rework for no gain in
accuracy. The GPU helps only the layout model (1.6 s → 0.6 s); docling keeps
TableFormer on the CPU. A scanned statement without a text layer would need OCR
turned back on.
