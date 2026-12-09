# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "docling>=2.157.0",
#     "pandas",
# ]
# ///

"""Extract transactions from TD credit card statement PDFs to CSV."""

import hashlib
import re
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

# distinct suffix from plain .md so a single .gitignore rule can exclude these
CACHE_SUFFIX = ".docling.md"
CACHE_HEADER_RE = re.compile(r"<!-- docling-cache sha256:([0-9a-f]{64}) -->$")


def extract_markdown(pdf_path: str) -> str:
    # Imported lazily so the parsing logic can be imported and tested without docling.
    from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    # No OCR: statements are digital PDFs with a text layer, so OCR only reads text
    # inside images (logos, ads) yet takes ~85% of conversion time.
    # AUTO picks MPS on Apple Silicon; the float64 problem that once forced CPU for the
    # layout model is gone as of docling 2.157 (TableFormer stays on CPU regardless).
    pipeline_options = PdfPipelineOptions(do_ocr=False)
    pipeline_options.accelerator_options = AcceleratorOptions(device=AcceleratorDevice.AUTO)
    converter = DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)}
    )
    result = converter.convert(pdf_path)
    return result.document.export_to_markdown()


def cache_path(pdf_path: str) -> Path:
    """Sidecar cache file for a PDF: statement.pdf -> statement.docling.md."""
    path = Path(pdf_path)
    return path.with_name(path.stem + CACHE_SUFFIX)


def file_digest(path: str | Path) -> str:
    """SHA-256 of a file's contents, read in chunks."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_cached_markdown(pdf_path: str) -> str | None:
    """Return cached markdown for a PDF, or None if absent or stale.

    Staleness is keyed on the PDF's content hash rather than its mtime, so
    re-downloading or copying an unchanged statement is still a cache hit.
    """
    path = cache_path(pdf_path)
    if not path.exists():
        return None
    try:
        header, _, body = path.read_text().partition("\n")
    except OSError:
        return None
    match = CACHE_HEADER_RE.match(header.strip())
    if not match or match.group(1) != file_digest(pdf_path):
        return None
    return body


def write_cached_markdown(pdf_path: str, markdown: str) -> None:
    """Write the sidecar cache. A failure here must not fail the extraction."""
    path = cache_path(pdf_path)
    try:
        header = f"<!-- docling-cache sha256:{file_digest(pdf_path)} -->"
        path.write_text(f"{header}\n{markdown}")
    except OSError as exc:
        print(f"  Warning: could not write {path}: {exc}", file=sys.stderr)


def get_markdown(pdf_path: str, refresh: bool = False) -> str:
    """Markdown for a PDF, from the sidecar cache when it is still valid."""
    if not refresh:
        cached = read_cached_markdown(pdf_path)
        if cached is not None:
            print(f"  Using cached {cache_path(pdf_path).name}", file=sys.stderr)
            return cached
    markdown = extract_markdown(pdf_path)
    write_cached_markdown(pdf_path, markdown)
    return markdown


def extract_table_blocks(markdown: str) -> list[str]:
    """Split on empty lines, keep blocks where first char is '|'."""
    blocks = re.split(r"\n\s*\n", markdown)
    return [b.strip() for b in blocks if b.strip().startswith("|")]


def parse_statement_date(blocks: list[str]) -> datetime:
    """Find and parse 'STATEMENT DATE: Month DD, YYYY' from table blocks."""
    for block in blocks:
        m = re.search(r"STATEMENT DATE:\s*(\w+ \d{1,2},\s*\d{4})", block)
        if m:
            return datetime.strptime(m.group(1), "%B %d, %Y")
    raise ValueError("Could not find STATEMENT DATE in any table block")


def parse_transaction_date(raw: str, statement_date: datetime) -> pd.Timestamp | None:
    """Parse 'MON DD' like 'DEC 23' into a full date using statement year."""
    raw = raw.strip()
    if not raw:
        return None
    # Insert space between month and day if missing (e.g. "MAY1" -> "MAY 1")
    raw = re.sub(r"^([A-Za-z]{3})(\d)", r"\1 \2", raw)
    try:
        parsed = datetime.strptime(f"{raw} 2000", "%b %d %Y")
    except ValueError:
        return None
    year = statement_date.year
    # If statement is in Jan/Feb/Mar and transaction is in Oct/Nov/Dec, use prior year
    if statement_date.month <= 3 and parsed.month >= 10:
        year -= 1
    return pd.Timestamp(year=year, month=parsed.month, day=parsed.day)


def parse_amount(raw: str) -> float | None:
    """Parse '$1,524.37' or '-$10.00' into a float."""
    raw = raw.strip()
    if not raw:
        return None
    cleaned = raw.replace("$", "").replace(",", "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_transaction_table(block: str, statement_date: datetime) -> pd.DataFrame:
    """Parse a markdown transaction table into a DataFrame."""
    lines = block.strip().splitlines()
    rows = []
    for line in lines:
        # Skip separator rows
        if re.match(r"\|[-\s|]+\|$", line):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        rows.append(cells)

    if not rows:
        return pd.DataFrame()

    # First row is header
    header = [h.upper().strip() for h in rows[0]]
    if "TRANSACTION DATE" not in header:
        return pd.DataFrame()

    data_rows = []
    for row in rows[1:]:
        # Ragged rows need no padding: zip truncates to the shorter sequence and
        # every field below is read with a "" default.
        record = dict(zip(header, row))

        amount = parse_amount(record.get("AMOUNT($)", ""))
        if amount is None:
            continue

        data_rows.append(
            {
                "transaction_date": parse_transaction_date(
                    record.get("TRANSACTION DATE", ""), statement_date
                ),
                "posting_date": parse_transaction_date(
                    record.get("POSTING DATE", ""), statement_date
                ),
                "description": record.get("ACTIVITY DESCRIPTION", "").strip(),
                "amount": amount,
            }
        )

    return pd.DataFrame(data_rows)


def parse_balance_block(blocks: list[str]) -> dict[str, float]:
    """Parse the CALCULATING YOUR BALANCE table, return label->amount mapping."""
    for block in blocks:
        if "CALCULATING YOUR BALANCE" not in block:
            continue
        result = {}
        for line in block.strip().splitlines():
            if re.match(r"\|[-\s|]+\|$", line):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) < 2 or "CALCULATING YOUR BALANCE" in cells[0]:
                continue
            amount = parse_amount(cells[1])
            if amount is not None:
                result[cells[0]] = amount
        return result
    return {}


def process_pdf(pdf_path: str, debug: bool = False, refresh: bool = False) -> pd.DataFrame:
    """Extract and parse all transactions from a single PDF."""
    print(f"Processing {pdf_path} ...", file=sys.stderr)
    markdown = get_markdown(pdf_path, refresh=refresh)
    blocks = extract_table_blocks(markdown)
    statement_date = parse_statement_date(blocks)
    print(f"  Statement date: {statement_date.date()}", file=sys.stderr)

    frames = []
    for i, block in enumerate(blocks):
        if debug:
            print(f"\n--- Table block {i} ---\n{block}\n", file=sys.stderr)
        df = parse_transaction_table(block, statement_date)
        if not df.empty:
            frames.append(df)

    if not frames:
        return pd.DataFrame()
    combined = pd.concat(frames, ignore_index=True)

    balance = parse_balance_block(blocks)
    if balance:
        combined["previous_balance"] = balance.get("Previous Balance")
        combined["new_balance"] = balance.get("NEW BALANCE")

    return combined


def main():  # pragma: no cover
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf_files", nargs="+", help="PDF files to process")
    parser.add_argument("--save", metavar="FILE", help="save CSV to FILE")
    parser.add_argument(
        "--debug", action="store_true", help="print table blocks to stderr"
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help=f"re-run docling and rewrite the *{CACHE_SUFFIX} caches",
    )
    args = parser.parse_args()

    all_frames = []
    for pdf_path in args.pdf_files:
        if not Path(pdf_path).exists():
            print(f"Error: {pdf_path} not found", file=sys.stderr)
            continue
        df = process_pdf(pdf_path, debug=args.debug, refresh=args.refresh)
        if not df.empty:
            df["source_file"] = Path(pdf_path).name
            all_frames.append(df)

    if not all_frames:
        print("No transactions found.", file=sys.stderr)
        sys.exit(1)

    combined = pd.concat(all_frames, ignore_index=True)
    for col in ("transaction_date", "posting_date"):
        combined[col] = pd.to_datetime(combined[col]).dt.date

    if args.save:
        out = Path(args.save)
        combined.to_csv(out)
        print(f"\nSaved {len(combined)} transactions to {out}", file=sys.stderr)
    else:
        print(combined.to_csv())


if __name__ == "__main__":
    main()
