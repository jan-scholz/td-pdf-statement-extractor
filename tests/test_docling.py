# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "docling>=2.157.0",
#     "pandas",
#     "pytest",
# ]
# ///

"""Slow integration tests that require docling."""

import shutil
import sys
from pathlib import Path

# Add parent directory to path so we can import extract_pdf
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from extract_pdf import (
    cache_path,
    extract_markdown,
    extract_table_blocks,
    parse_statement_date,
    process_pdf,
)

TESTS_DIR = Path(__file__).resolve().parent


def test_extract_markdown():
    pdf_path = str(TESTS_DIR / "doc.pdf")
    md = extract_markdown(pdf_path)
    blocks = extract_table_blocks(md)
    statement_date = parse_statement_date(blocks)

    assert statement_date.year == 2026
    assert statement_date.month == 1
    assert statement_date.day == 15

    assert "IKEA" in md
    assert "COFFEE ROASTERS" in md
    assert "GROCERY STORE" in md


def test_process_pdf_integration(tmp_path):
    # Copy the fixture out of the repo: process_pdf writes a .docling.md sidecar
    # next to the PDF, and tests must not leave one in tests/.
    pdf_path = str(shutil.copy(TESTS_DIR / "doc.pdf", tmp_path / "doc.pdf"))
    df = process_pdf(pdf_path)

    assert len(df) == 4
    assert "IKEA" in df["description"].values
    assert "COFFEE ROASTERS" in df["description"].values
    assert "GROCERY STORE" in df["description"].values

    # Second pass hits the cache, so docling never runs again.
    cached = process_pdf(pdf_path)
    assert Path(cache_path(pdf_path)).exists()
    assert cached.equals(df)
