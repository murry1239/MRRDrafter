"""CDMS SAE Report PDF parser with deleted-row (pink shading / strikethrough) detection.

Implements 2nd-spec practical exception rules:
1. Detects rows marked with light-pink/red cell background shading and/or
   horizontal strikethrough bars via PyMuPDF drawings and excludes them from
   active extracted tables while preserving them in `deleted_rows` for HITL audit.
2. Removes PDF control characters (`\\x01`, `\\x03`, `\\ufeff`) and repairs
   narrow-column wrapped dates (e.g. `202 6- 07- 29` -> `2026-07-29`).
3. Skips empty/placeholder table rows.
"""

from __future__ import annotations

import re
from io import BytesIO
from typing import Tuple

import pdfplumber

from app.schemas.case import DeletedRowLog, ExtractedPage

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    fitz = None


def clean_pdf_text(raw: object) -> str:
    """Clean CDMS PDF control characters and normalize whitespace."""
    if raw is None:
        return ""
    s = str(raw)
    s = s.replace("\x01", " ").replace("\x03", " ").replace("\ufeff", "")
    s = re.sub(r"[ \t]+", " ", s)
    return s.strip()


def repair_wrapped_cell(raw: object) -> str:
    """Clean cell text and fix narrow-column wrapped dates/tokens."""
    s = clean_pdf_text(raw)
    if not s:
        return ""
    # Flatten internal newlines to single space
    # 좁은 열의 글자 단위 줄바꿈: 한글-한글 경계의 줄바꿈은 단어 중간이므로 공백 없이 잇는다.
    joined = ""
    for part in (x.strip() for x in s.splitlines()):
        if not part:
            continue
        if joined and re.search(r"[가-힣]$", joined) and re.match(r"[가-힣]", part):
            joined += part
        elif (joined and re.search(r"(?<![\d-])\d{1,4}$", joined)
              and re.match(r"(?:\d{1,3}(?:\.\d+)?\s*)?(?:mg|ml|mL|g|mcg|μg|IU|U|%)(?![A-Za-z])", part)):
            joined += part  # 숫자 중간 줄바꿈('30'+'0mg')
        elif joined and re.search(r"\d(?:mg|mcg|g|IU|U)?/$", joined, re.IGNORECASE) and re.match(r"\d", part):
            joined += part  # '750mg/'+'150ml'
        elif joined and re.search(r"\d(?:mg|mcg|g|IU|U)$", joined, re.IGNORECASE) and part.startswith("/"):
            joined += part
        else:
            joined = f"{joined} {part}" if joined else part
    s = joined
    # Repair wrapped dates like "202 6- 07- 29" or "2026- 01-14" or "2013- UK-UK"
    s = re.sub(r"(\d{2,3})\s+(\d{1,2})\s*-\s*(\d{2}|UK)\s*-\s*(\d{2}|UK)", r"\1\2-\3-\4", s, flags=re.IGNORECASE)
    s = re.sub(r"(\d{4})\s*-\s*(\d{2}|UK)\s*-\s*(\d{2}|UK)", r"\1-\2-\3", s, flags=re.IGNORECASE)
    return s.strip()


def _is_pink_or_red_fill(fill: tuple[float, ...] | None) -> bool:
    if not fill or len(fill) < 3:
        return False
    r, g, b = fill[0], fill[1], fill[2]
    # CDMS deleted rows use light pink (1.0, 0.933, 0.933) or reddish tints
    return r >= 0.88 and (r - g) >= 0.04 and (r - b) >= 0.04


def _rect_overlaps_row(rx0: float, ry0: float, rx1: float, ry1: float, row_bbox: tuple[float, float, float, float]) -> bool:
    bx0, by0, bx1, by1 = row_bbox
    # Check significant overlap inside row bbox
    ox = min(rx1, bx1) - max(rx0, bx0)
    oy = min(ry1, by1) - max(ry0, by0)
    return ox > 4.0 and oy > 0.2


def _extract_page_deletion_markers(
    pdf_bytes: bytes, page_index: int
) -> tuple[list[tuple[float, float, float, float]], list[tuple[float, float, float, float]]]:
    """Return (pink_fill_rects, true_text_strikethrough_rects) for a 0-indexed PDF page.

    A true strikethrough bar is a thin horizontal bar that passes through the
    vertical interior (25%..75%) of an actual text span's bounding box — this
    reliably separates real strikethroughs from blank form input underlines.
    """
    pink_rects: list[tuple[float, float, float, float]] = []
    strike_rects: list[tuple[float, float, float, float]] = []
    if fitz is None:
        return pink_rects, strike_rects

    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        if page_index >= len(doc):
            return pink_rects, strike_rects
        page = doc[page_index]

        # Collect actual non-whitespace text span bboxes
        text_spans: list[tuple[float, float, float, float]] = []
        for block in page.get_text("dict").get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    if span.get("text", "").strip():
                        bbox = span.get("bbox")
                        if bbox:
                            text_spans.append(tuple(bbox))  # type: ignore[arg-type]

        for d in page.get_drawings():
            rect = d.get("rect")
            if not rect:
                continue
            fill = d.get("fill")
            color = d.get("color")
            w = rect.width
            h = rect.height
            # 1. Pink/red shaded cell backgrounds (e.g. #FFEEEE -> (1.0, 0.933, 0.933))
            if h >= 10.0 and w >= 10.0 and _is_pink_or_red_fill(fill):
                pink_rects.append((rect.x0, rect.y0, rect.x1, rect.y1))

            # 2. Thin horizontal bar passing through the vertical middle of actual text spans
            if 0.4 <= h <= 2.2 and w >= 10.0:
                c = fill or color
                if c and len(c) >= 3 and max(c) < 0.75:
                    line_y = (rect.y0 + rect.y1) / 2.0
                    for sx0, sy0, sx1, sy1 in text_spans:
                        sh = sy1 - sy0
                        if sh < 4.0:
                            continue
                        # Must overlap horizontally AND sit inside vertical mid-band (20%..80%) of text
                        horiz_overlap = min(rect.x1, sx1) - max(rect.x0, sx0)
                        if horiz_overlap >= 6.0 and (sy0 + 0.2 * sh) <= line_y <= (sy1 - 0.2 * sh):
                            strike_rects.append((rect.x0, rect.y0, rect.x1, rect.y1))
                            break
    return pink_rects, strike_rects


def _is_row_deleted(
    row_bbox: tuple[float, float, float, float],
    pink_rects: list[tuple[float, float, float, float]],
    strike_rects: list[tuple[float, float, float, float]],
) -> tuple[bool, str]:
    pink_hits = sum(1 for pr in pink_rects if _rect_overlaps_row(*pr, row_bbox))
    strike_hits = sum(1 for sr in strike_rects if _rect_overlaps_row(*sr, row_bbox))

    if pink_hits >= 2 and strike_hits >= 2:
        return True, "연분홍 배경 음영 + 텍스트 취소선 (CDMS 삭제 행)"
    if pink_hits >= 2:
        return True, "연분홍/적색 배경 음영 (CDMS 삭제 행)"
    if strike_hits >= 3:
        return True, "텍스트 취소선 다수 감지 (CDMS 삭제 행)"
    return False, ""


def _is_blank_or_checkbox_only_row(cells: list[str]) -> bool:
    meaningful = [c for c in cells if c and c not in ("☑", "☐", "◉", "○", "▾", "-")]
    return len(meaningful) == 0


def _extract_page_deletion_markers_from_doc(
    fitz_doc: object | None, page_index: int
) -> tuple[list[tuple[float, float, float, float]], list[tuple[float, float, float, float]]]:
    pink_rects: list[tuple[float, float, float, float]] = []
    strike_rects: list[tuple[float, float, float, float]] = []
    if fitz_doc is None:
        return pink_rects, strike_rects
    try:
        if page_index >= len(fitz_doc):  # type: ignore[arg-type]
            return pink_rects, strike_rects
        page = fitz_doc[page_index]  # type: ignore[index]
        text_spans: list[tuple[float, float, float, float]] = []
        for block in page.get_text("dict").get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    if span.get("text", "").strip():
                        bbox = span.get("bbox")
                        if bbox:
                            text_spans.append(tuple(bbox))

        for d in page.get_drawings():
            rect = d.get("rect")
            if not rect:
                continue
            fill = d.get("fill")
            color = d.get("color")
            w = rect.width
            h = rect.height
            if h >= 10.0 and w >= 10.0 and _is_pink_or_red_fill(fill):
                pink_rects.append((rect.x0, rect.y0, rect.x1, rect.y1))

            if 0.4 <= h <= 2.2 and w >= 10.0:
                c = fill or color
                if c and len(c) >= 3 and max(c) < 0.75:
                    line_y = (rect.y0 + rect.y1) / 2.0
                    for sx0, sy0, sx1, sy1 in text_spans:
                        sh = sy1 - sy0
                        if sh < 4.0:
                            continue
                        horiz_overlap = min(rect.x1, sx1) - max(rect.x0, sx0)
                        if horiz_overlap >= 6.0 and (sy0 + 0.2 * sh) <= line_y <= (sy1 - 0.2 * sh):
                            strike_rects.append((rect.x0, rect.y0, rect.x1, rect.y1))
                            break
    except Exception:
        return [], []
    return pink_rects, strike_rects


def parse_sae_pdf_detailed(pdf_bytes: bytes) -> Tuple[list[ExtractedPage], list[DeletedRowLog], str]:
    """Extract per-page text, active tables (deleted/blank rows removed), deleted_rows log, and combined markdown."""
    pages: list[ExtractedPage] = []
    deleted_rows: list[DeletedRowLog] = []
    current_section = "Unknown"

    section_re = re.compile(r"^([A-H]\.\s*[^\n]+|연구책임자\s*서명)")

    fitz_doc = None
    if fitz is not None:
        try:
            fitz_doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        except Exception:
            fitz_doc = None

    try:
        with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
            for idx, page in enumerate(pdf.pages, start=1):
                try:
                    raw_text = clean_pdf_text(page.extract_text(layout=False) or "")
                except Exception:
                    raw_text = ""
                if not raw_text and fitz_doc is not None and idx - 1 < len(fitz_doc):
                    try:
                        raw_text = clean_pdf_text(fitz_doc[idx - 1].get_text("text") or "")
                    except Exception:
                        raw_text = ""

                pink_rects, strike_rects = _extract_page_deletion_markers_from_doc(fitz_doc, idx - 1)

                cleaned_tables: list[list[list[str]]] = []
                try:
                    found_tables = page.find_tables() or []
                except Exception:
                    found_tables = []

                for tbl_obj in found_tables:
                    try:
                        raw_rows = tbl_obj.extract() or []
                        row_objs = tbl_obj.rows or []
                    except Exception:
                        continue
                    active_rows: list[list[str]] = []

                    for r_i, raw_row in enumerate(raw_rows):
                        cells = [repair_wrapped_cell(c) for c in (raw_row or [])]
                        if _is_blank_or_checkbox_only_row(cells):
                            continue

                        first_nonempty = next((c for c in cells if c), "")
                        sm = section_re.match(first_nonempty)
                        if sm:
                            current_section = sm.group(1).strip()

                        row_bbox = row_objs[r_i].bbox if r_i < len(row_objs) else None
                        if row_bbox:
                            is_del, reason = _is_row_deleted(row_bbox, pink_rects, strike_rects)
                            if is_del:
                                row_no = cells[0] if cells else ""
                                deleted_rows.append(
                                    DeletedRowLog(
                                        page_number=idx,
                                        section=current_section,
                                        row_no=row_no,
                                        raw_cells=[c for c in cells if c],
                                        reason=reason,
                                    )
                                )
                                continue

                        active_rows.append(cells)

                    if active_rows:
                        cleaned_tables.append(active_rows)

                for line in raw_text.splitlines():
                    m = section_re.match(line.strip())
                    if m:
                        last_heading = m.group(1).strip()
                        if last_heading != "연구책임자 서명":
                            current_section = last_heading

                pages.append(
                    ExtractedPage(
                        page_number=idx,
                        text=raw_text,
                        tables=cleaned_tables,
                    )
                )
    finally:
        if fitz_doc is not None:
            try:
                fitz_doc.close()
            except Exception:
                pass

    combined_blocks: list[str] = []
    for p in pages:
        block_lines = [f"## Page {p.page_number}", "", p.text]
        for t_idx, table in enumerate(p.tables, start=1):
            if not table:
                continue
            col_count = max(len(r) for r in table)
            block_lines.append("")
            block_lines.append(f"### Table {p.page_number}.{t_idx}")
            for r_i, row in enumerate(table):
                padded = [(c.replace("|", "\\|") if c else "") for c in row] + [""] * (col_count - len(row))
                block_lines.append("| " + " | ".join(padded) + " |")
                if r_i == 0:
                    block_lines.append("| " + " | ".join(["---"] * col_count) + " |")
        combined_blocks.append("\n".join(block_lines))

    if deleted_rows:
        del_lines = [
            "## EXCLUDED DELETED ROWS (Strikethrough / Pink Shaded — DO NOT EXTRACT)",
            "",
        ]
        for dr in deleted_rows:
            del_lines.append(
                f"- Page {dr.page_number} [{dr.section}] No.{dr.row_no}: {' | '.join(dr.raw_cells)} ({dr.reason})"
            )
        combined_blocks.append("\n".join(del_lines))

    return pages, deleted_rows, "\n\n".join(combined_blocks)


def parse_sae_pdf(pdf_bytes: bytes) -> Tuple[list[ExtractedPage], str]:
    """Backward-compatible wrapper returning (pages, combined_markdown_context)."""
    pages, _, combined = parse_sae_pdf_detailed(pdf_bytes)
    return pages, combined
