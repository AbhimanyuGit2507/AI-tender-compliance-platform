"""
BidBharo — Opening Word and Excel files that someone uploaded.

They are ZIP files: 50 KB can unpack to a size that exhausts the server's memory for every customer. The unpacked
size is checked from the ZIP directory first (zipfile never reads past the size stated there).
"""
from __future__ import annotations

import io
import zipfile
from typing import Any

MAX_DOCX_XML = 6 * 1024 * 1024  # a parsed Word file takes some 35 times its XML in memory
MAX_XLSX_XML = 15 * 1024 * 1024
MAX_UNPACKED = 80 * 1024 * 1024  # with pictures
MAX_PARTS = 5000


class OfficeFileTooLarge(ValueError):
    """The message is safe and useful to show to the user."""


def check_size(content: bytes, max_xml: int) -> None:
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        parts = z.infolist()
    xml = sum(p.file_size for p in parts if p.filename.lower().endswith((".xml", ".rels", ".vml")))
    if xml > max_xml or len(parts) > MAX_PARTS or sum(p.file_size for p in parts) > MAX_UNPACKED:
        raise OfficeFileTooLarge("This file is too large to read once opened. Save it as a PDF, or split it, and upload that.")


def open_docx(content: bytes) -> Any:
    from docx import Document

    check_size(content, MAX_DOCX_XML)
    return Document(io.BytesIO(content))


def open_xlsx(content: bytes, **options: Any) -> Any:
    from openpyxl import load_workbook

    check_size(content, MAX_XLSX_XML)
    return load_workbook(io.BytesIO(content), **options)
