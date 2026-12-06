import logging
import re
from contextlib import ExitStack
from dataclasses import dataclass
from io import BytesIO
from typing import Any, Literal

import pdfplumber
from pdfminer.pdfexceptions import PDFException
from pdfplumber.page import Page
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.documents import PARAGRAPH_BREAK
from app.models import DocumentBlock

BlockKind = Literal["text", "table_row"]
LAYOUT_ERRORS = (PDFException, ValueError, KeyError, TypeError, IndexError, NotImplementedError)
logger = logging.getLogger(__name__)


class PdfExtractionError(Exception):
    pass


@dataclass(frozen=True)
class ExtractedPdf:
    text: str
    blocks: list[DocumentBlock]


def clean_cell(cell: str | None) -> str:
    if not cell:
        return ""
    # A narrow cell can wrap an identifier such as CC-312- followed by W.
    joined = re.sub(r"(?<=[A-Z0-9])-[ \t]*\r?\n[ \t]*(?=[A-Z0-9])", "-", cell)
    return " ".join(joined.split())


def table_aware_blocks(page: Page) -> list[tuple[BlockKind, str]]:
    rows: list[tuple[float, float, float, BlockKind, str]] = []
    boxes = []
    for table in page.find_tables():
        cells = [[clean_cell(cell) for cell in row] for row in table.extract()]
        if sum(sum(bool(cell) for cell in row) >= 2 for row in cells) < 2:
            continue
        boxes.append(table.bbox)
        for geometry, row in zip(table.rows, cells, strict=True):
            if any(row):
                left, top, _, bottom = geometry.bbox
                rows.append((top, left, bottom, "table_row", " | ".join(row)))

    if not rows:
        return []

    # Remove table characters from the surrounding text because their rows are already represented.
    def outside_tables(obj: dict[str, Any]) -> bool:
        if obj["object_type"] != "char":
            return False
        x = (obj["x0"] + obj["x1"]) / 2
        y = (obj["top"] + obj["bottom"]) / 2
        return not any(left <= x <= right and top <= y <= bottom for left, top, right, bottom in boxes)

    lines = page.filter(outside_tables).extract_text_lines(return_chars=False)
    events = rows + [(line["top"], line["x0"], line["bottom"], "text", line["text"]) for line in lines]
    blocks: list[tuple[BlockKind, str]] = []
    paragraph: list[str] = []
    last_bottom = 0.0
    for top, _, bottom, kind, text in sorted(events):
        if paragraph and (kind == "table_row" or top - last_bottom > 8):
            blocks.append(("text", "\n".join(paragraph)))
            paragraph.clear()
        if kind == "table_row":
            blocks.append((kind, text))
        else:
            paragraph.append(text)
        last_bottom = bottom
    if paragraph:
        blocks.append(("text", "\n".join(paragraph)))
    return blocks


def extract_pdf(contents: bytes) -> ExtractedPdf:
    chunks = []
    blocks: list[DocumentBlock] = []
    offset = 0
    try:
        with ExitStack() as resources:
            reader = resources.enter_context(PdfReader(BytesIO(contents)))
            if reader.is_encrypted:
                raise PdfExtractionError("Upload an unencrypted PDF.")
            try:
                layout = resources.enter_context(pdfplumber.open(BytesIO(contents)))
                layout_pages = layout.pages
            except LAYOUT_ERRORS:
                logger.info("PDF table extraction unavailable. Using plain text.")
                layout_pages = []

            for index, page in enumerate(reader.pages):
                page_blocks: list[tuple[BlockKind, str]] = []
                if index < len(layout_pages):
                    layout_page = layout_pages[index]
                    try:
                        page_blocks = table_aware_blocks(layout_page)
                    except LAYOUT_ERRORS:
                        logger.info("PDF table detection failed on page %d. Using plain text.", index + 1)
                    finally:
                        layout_page.close()
                if not page_blocks:
                    page_blocks = [
                        ("text", paragraph) for paragraph in re.split(PARAGRAPH_BREAK, page.extract_text())
                    ]

                for kind, paragraph in page_blocks:
                    text = paragraph.strip().replace("\x00", "")
                    if not text.strip():
                        continue
                    if chunks:
                        offset += 2
                    chunks.append(text)
                    blocks.append({
                        "page": index + 1, "kind": kind,
                        "start_offset": offset, "end_offset": offset + len(text),
                    })
                    offset += len(text)
    except (PyPdfError, ValueError, KeyError, TypeError, NotImplementedError) as error:
        raise PdfExtractionError("Could not read the PDF.") from error

    if not chunks:
        raise PdfExtractionError("The PDF has no extractable text. Upload a text-based PDF.")
    return ExtractedPdf("\n\n".join(chunks), blocks)
