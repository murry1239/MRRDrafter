"""CDMS SAE Report PDF parser preserving text and tabular data page-by-page."""

from __future__ import annotations

from io import BytesIO
from typing import Tuple

import pdfplumber

from app.schemas.case import ExtractedPage

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    fitz = None


def _clean_cell(cell: object) -> str:
    if cell is None:
        return ""
    return " ".join(str(cell).split()).strip()


def parse_sae_pdf(pdf_bytes: bytes) -> Tuple[list[ExtractedPage], str]:
    """Extract per-page text and tables from a CDMS SAE Report PDF.

    Returns:
        (pages, combined_markdown_context)
    """
    pages: list[ExtractedPage] = []

    with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
        for idx, page in enumerate(pdf.pages, start=1):
            text = (page.extract_text(layout=False) or "").strip()

            # Fallback to PyMuPDF if pdfplumber returns empty text on a page
            if not text and fitz is not None:
                with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
                    if idx - 1 < len(doc):
                        text = (doc[idx - 1].get_text("text") or "").strip()

            raw_tables = page.extract_tables() or []
            cleaned_tables: list[list[list[str]]] = []
            for table in raw_tables:
                cleaned_rows: list[list[str]] = []
                for row in table:
                    cleaned_row = [_clean_cell(c) for c in row]
                    if any(cleaned_row):
                        cleaned_rows.append(cleaned_row)
                if cleaned_rows:
                    cleaned_tables.append(cleaned_rows)

            pages.append(
                ExtractedPage(
                    page_number=idx,
                    text=text,
                    tables=cleaned_tables,
                )
            )

    combined_blocks: list[str] = []
    for p in pages:
        block_lines = [f"=== PAGE {p.page_number} ===", p.text]
        for t_idx, table in enumerate(p.tables, start=1):
            block_lines.append(f"\n[Table {p.page_number}.{t_idx}]")
            for row in table:
                block_lines.append(" | ".join(row))
        combined_blocks.append("\n".join(block_lines))

    return pages, "\n\n".join(combined_blocks)
