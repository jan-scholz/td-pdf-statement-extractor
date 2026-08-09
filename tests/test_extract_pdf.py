# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pandas",
#     "pytest",
# ]
# ///

"""Tests for extract_pdf parsing logic."""

import importlib
import os
import sys
from datetime import datetime
from pathlib import Path

# Add parent directory to path so we can import extract_pdf
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from unittest.mock import patch

import pandas as pd
import pytest

extract_pdf = importlib.import_module("extract_pdf")
cache_path = extract_pdf.cache_path
extract_table_blocks = extract_pdf.extract_table_blocks
get_markdown = extract_pdf.get_markdown
read_cached_markdown = extract_pdf.read_cached_markdown
write_cached_markdown = extract_pdf.write_cached_markdown
parse_amount = extract_pdf.parse_amount
parse_balance_block = extract_pdf.parse_balance_block
parse_statement_date = extract_pdf.parse_statement_date
parse_transaction_table = extract_pdf.parse_transaction_table
process_pdf = extract_pdf.process_pdf



# -- Parse Statement Date --------------------
@pytest.mark.parametrize(
    "block, expected",
    [
        ("| MR JOHN DOE STATEMENT DATE: March 22, 2025 | 1 OF 4 |", (2025, 3, 22)),
        ("| MR JOHN DOE STATEMENT DATE: January 1, 1990 | 1 OF 4 |", (1990, 1, 1)),
        ("| MR JOHN DOE STATEMENT DATE: December 31, 2026 | 1 OF 4 |", (2026, 12, 31)),
    ],
)
def test_parse_statement_date(block, expected):
    blocks = [block]
    statement_date = parse_statement_date(blocks)
    assert (statement_date.year, statement_date.month, statement_date.day) == expected


def test_parse_statement_date_missing():
    blocks = [
        "| TRANSACTION DATE | POSTING DATE | ACTIVITY DESCRIPTION | AMOUNT($) |",
        "| some | other | table | data |",
    ]
    with pytest.raises(ValueError, match="Could not find STATEMENT DATE"):
        parse_statement_date(blocks)


# -- Parse Amount ----------------------------
@pytest.mark.parametrize(
    "raw, expected",
    [
        ("$19.99", 19.99),
        ("$1,524.37", 1524.37),
        ("-$10.00", -10.00),
        ("$0.00", 0.0),
        ("$666.66", 666.66),
        ("", None),
        ("  ", None),
        ("N/A", None),
    ],
)
def test_parse_amount(raw, expected):
    assert parse_amount(raw) == expected


# -- Year Transition -------------------------
YEAR_TRANSITION_MD = """\
<!-- tag -->

## Title

| MR JOHN DOE 1234 11XX XXXX 1234 STATEMENT DATE: January 15, 2026   | 1 OF 4   |
|---------------------------------------------------------------------|----------|
| PREVIOUS STATEMENT: December 15, 2025                               |          |
| STATEMENT PERIOD: December 15, 2025 to January 15, 2026             |          |

| TRANSACTION DATE   | POSTING DATE   | ACTIVITY DESCRIPTION                | AMOUNT($)   |
|--------------------|----------------|-------------------------------------|-------------|
|                    |                | PREVIOUS STATEMENT BALANCE          | $666.66     |
| DEC 20             | DEC 22         | IKEA                                | $19.99      |
| DEC 31             | JAN 2          | COFFEE ROASTERS                     | $12.34      |

Text

| CALCULATING YOUR BALANCE   | CALCULATING YOUR BALANCE   |
|----------------------------|----------------------------|
| Previous Balance           | $666.66                    |
| Payments & Credits         | $0.00                      |
| Purchases & Other Charges  | $77.33                     |
| Cash Advances              | $0.00                      |
| Interest                   | $0.00                      |
| Fees                       | $0.00                      |
| Sub-total                  | $743.99                    |
| NEW BALANCE                | $743.99                    |

| TRANSACTION DATE   | POSTING DATE   | ACTIVITY DESCRIPTION                | AMOUNT($)   |
|--------------------|----------------|-------------------------------------|-------------|
| JAN 5              | JAN 5          | GROCERY STORE                       | $45.00      |
"""


def test_year_transition():
    blocks = extract_table_blocks(YEAR_TRANSITION_MD)
    statement_date = parse_statement_date(blocks)

    assert statement_date.year == 2026
    assert statement_date.month == 1

    frames = [parse_transaction_table(block, statement_date) for block in blocks]
    frames = [df for df in frames if not df.empty]
    combined = pd.concat(frames, ignore_index=True)

    # DEC 20 transaction should be in 2025 (prior year)
    dec20 = combined[combined["description"] == "IKEA"].iloc[0]
    assert dec20["transaction_date"] == pd.Timestamp(2025, 12, 20)

    # DEC 31 transaction date in 2025, but JAN 2 posting date in 2026
    dec31 = combined[combined["description"] == "COFFEE ROASTERS"].iloc[0]
    assert dec31["transaction_date"] == pd.Timestamp(2025, 12, 31)
    assert dec31["posting_date"] == pd.Timestamp(2026, 1, 2)

    # JAN 5 transaction stays in 2026
    jan5 = combined[combined["description"] == "GROCERY STORE"].iloc[0]
    assert jan5["transaction_date"] == pd.Timestamp(2026, 1, 5)


RAGGED_MD = """\
| TRANSACTION DATE | POSTING DATE | ACTIVITY DESCRIPTION | AMOUNT($) |
|------------------|--------------|----------------------|-----------|
| MAR 1            | MAR 2        | COFFEE SHOP          | $4.50     |
| MAR 3            | MAR 4        | NO TRAILING PIPE     | $7.25
| MAR 5            | MAR 6        | EXTRA CELLS          | $9.99     | JUNK |
| MAR 7            | MAR 8        | TRUNCATED
"""


def test_parse_transaction_table_ragged_rows():
    """Rows with too few or too many cells are handled without padding."""
    df = parse_transaction_table(RAGGED_MD, datetime(2025, 3, 22))

    # AMOUNT($) is the last column, so a truncated row always loses its amount
    # and is dropped by the parse_amount check.
    assert list(df["description"]) == ["COFFEE SHOP", "NO TRAILING PIPE", "EXTRA CELLS"]
    assert list(df["amount"]) == [4.50, 7.25, 9.99]

    # Cells past the end of the header are ignored rather than shifting columns.
    extra = df[df["description"] == "EXTRA CELLS"].iloc[0]
    assert extra["transaction_date"] == pd.Timestamp(2025, 3, 5)
    assert extra["posting_date"] == pd.Timestamp(2025, 3, 6)


UNPARSEABLE_DATE_MD = """\
| TRANSACTION DATE | POSTING DATE | ACTIVITY DESCRIPTION | AMOUNT($) |
|------------------|--------------|----------------------|-----------|
| MAR 32           | MAR 4        | IMPOSSIBLE DAY       | $7.25     |
| PAYMENT          | MAR 6        | PAYMENT - THANK YOU  | -$50.00   |
|                  | MAR 8        | BLANK DATE           | $3.00     |
"""


def test_parse_transaction_table_unparseable_dates():
    """A bad date yields None rather than raising; the row is still kept."""
    df = parse_transaction_table(UNPARSEABLE_DATE_MD, datetime(2025, 3, 22))

    # The amount gate does not filter these out -- their amounts are valid, so
    # they reach the date parser and must survive it.
    assert list(df["description"]) == ["IMPOSSIBLE DAY", "PAYMENT - THANK YOU", "BLANK DATE"]
    assert df["transaction_date"].isna().all()

    # A bad transaction date must not take the posting date down with it.
    assert list(df["posting_date"]) == [
        pd.Timestamp(2025, 3, 4),
        pd.Timestamp(2025, 3, 6),
        pd.Timestamp(2025, 3, 8),
    ]


# -- Parse Balance Block ---------------------
def test_parse_balance_block():
    blocks = extract_table_blocks(YEAR_TRANSITION_MD)
    balance = parse_balance_block(blocks)
    assert balance["Previous Balance"] == 666.66
    assert balance["NEW BALANCE"] == 743.99
    assert balance["Purchases & Other Charges"] == 77.33


def test_parse_balance_block_missing():
    blocks = ["| TRANSACTION DATE | POSTING DATE | AMOUNT($) |"]
    assert parse_balance_block(blocks) == {}


# -- Process PDF -----------------------------
SAMPLE_MD = """\
| MR JOHN DOE STATEMENT DATE: August 01, 2025 | 1 OF 4 |
|----------------------------------------------|--------|

| TRANSACTION DATE | POSTING DATE | ACTIVITY DESCRIPTION | AMOUNT($) |
|------------------|--------------|----------------------|-----------|
| JUL 20           | JUL 22       | IKEA                 | $19.99    |
| AUG 1            | AUG 2        | COFFEE ROASTERS      | $12.34    |

| CALCULATING YOUR BALANCE | CALCULATING YOUR BALANCE |
|--------------------------|--------------------------|
| Previous Balance         | $100.00                  |
| NEW BALANCE              | $132.33                  |
"""


@pytest.fixture
def fake_pdf(tmp_path):
    """A real file standing in for a PDF, so the sidecar cache can be written."""
    pdf = tmp_path / "statement.pdf"
    pdf.write_bytes(b"%PDF-1.4 not really a pdf")
    return pdf


@patch.object(extract_pdf, "extract_markdown", return_value=SAMPLE_MD)
def test_process_pdf(mock_extract, fake_pdf):
    df = process_pdf(str(fake_pdf))
    mock_extract.assert_called_once_with(str(fake_pdf))
    assert len(df) == 2
    assert list(df["description"]) == ["IKEA", "COFFEE ROASTERS"]
    assert list(df["amount"]) == [19.99, 12.34]
    assert df.iloc[0]["transaction_date"] == pd.Timestamp(2025, 7, 20)
    assert df.iloc[1]["posting_date"] == pd.Timestamp(2025, 8, 2)
    assert df.iloc[0]["previous_balance"] == 100.00
    assert df.iloc[0]["new_balance"] == 132.33


@patch.object(extract_pdf, "extract_markdown", return_value="No tables here.")
def test_process_pdf_no_tables(mock_extract, fake_pdf):
    with pytest.raises(ValueError, match="Could not find STATEMENT DATE"):
        process_pdf(str(fake_pdf))


# -- Markdown cache --------------------------
def test_cache_path():
    assert cache_path("/stmts/statement1.pdf") == Path("/stmts/statement1.docling.md")


@patch.object(extract_pdf, "extract_markdown", return_value=SAMPLE_MD)
def test_cache_hit_skips_docling(mock_extract, fake_pdf):
    """The second run must not call extract_markdown at all."""
    first = get_markdown(str(fake_pdf))
    assert mock_extract.call_count == 1
    assert cache_path(str(fake_pdf)).exists()

    second = get_markdown(str(fake_pdf))
    assert mock_extract.call_count == 1
    assert second == first == SAMPLE_MD


@patch.object(extract_pdf, "extract_markdown", return_value=SAMPLE_MD)
def test_cache_invalidated_when_pdf_changes(mock_extract, fake_pdf):
    get_markdown(str(fake_pdf))
    fake_pdf.write_bytes(b"%PDF-1.4 a different statement")

    get_markdown(str(fake_pdf))
    assert mock_extract.call_count == 2


@patch.object(extract_pdf, "extract_markdown", return_value=SAMPLE_MD)
def test_cache_survives_touch(mock_extract, fake_pdf):
    """Hashing, not mtime: re-writing identical bytes stays a cache hit."""
    get_markdown(str(fake_pdf))
    original = fake_pdf.read_bytes()
    fake_pdf.write_bytes(original)
    os.utime(fake_pdf, (0, 0))

    get_markdown(str(fake_pdf))
    assert mock_extract.call_count == 1


@patch.object(extract_pdf, "extract_markdown", return_value=SAMPLE_MD)
def test_refresh_bypasses_cache(mock_extract, fake_pdf):
    get_markdown(str(fake_pdf))
    get_markdown(str(fake_pdf), refresh=True)
    assert mock_extract.call_count == 2


@patch.object(extract_pdf, "extract_markdown", return_value=SAMPLE_MD)
def test_corrupt_cache_is_ignored(mock_extract, fake_pdf):
    """A cache file without a valid header is treated as a miss, not a crash."""
    cache_path(str(fake_pdf)).write_text("garbage, no header\n| some | table |\n")

    assert get_markdown(str(fake_pdf)) == SAMPLE_MD
    assert mock_extract.call_count == 1


def test_cached_markdown_round_trips_exactly(fake_pdf):
    """Body must survive verbatim -- trailing newlines matter to block splitting."""
    markdown = "| a |\n\n| b |\n\n"
    write_cached_markdown(str(fake_pdf), markdown)
    assert read_cached_markdown(str(fake_pdf)) == markdown


def test_write_cache_failure_is_not_fatal(tmp_path, capsys):
    """An unwritable directory warns; extraction still returns its markdown."""
    read_only = tmp_path / "ro"
    read_only.mkdir()
    pdf = read_only / "statement.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    read_only.chmod(0o500)
    try:
        with patch.object(extract_pdf, "extract_markdown", return_value=SAMPLE_MD):
            assert get_markdown(str(pdf)) == SAMPLE_MD
    finally:
        read_only.chmod(0o700)
    assert "could not write" in capsys.readouterr().err.lower()
