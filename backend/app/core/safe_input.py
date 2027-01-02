"""Limits on what strangers can send us, so one file or request cannot use up the server's memory."""
from __future__ import annotations

import io

from fastapi import HTTPException, Request

MAX_SIDE = 3000           # pixels; a poster-size page must not fill the memory
MAX_PIXELS = 50_000_000   # a 48-megapixel phone photo still passes


def page_scale(page, dpi: int) -> float:
    """What to multiply a PDF page by to draw it at `dpi`, or smaller when the page is huge."""
    return min(dpi / 72, MAX_SIDE / max(page.rect.width, page.rect.height, 1))


def draw_page(page, dpi: int = 150):
    """A PDF page in colour, without a clear background."""
    import pymupdf
    scale = page_scale(page, dpi)
    return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)


def open_picture(content: bytes):
    """A picture turned the way it was taken (phones store the turn beside it). ValueError when it is too large to open."""
    from PIL import Image, ImageOps
    im = Image.open(io.BytesIO(content))
    if im.width * im.height > MAX_PIXELS:
        raise ValueError("The picture is too large. Send one of at most 50 megapixels.")
    im.draft(None, (MAX_SIDE, MAX_SIDE))  # a JPEG is opened at a smaller size at once
    return ImageOps.exif_transpose(im)


async def read_body(request: Request, limit: int = 1_000_000) -> bytes:
    """A webhook's body; 413 before more than `limit` bytes are held."""
    parts, size = [], 0
    async for part in request.stream():
        size += len(part)
        if size > limit:
            raise HTTPException(status_code=413, detail="Request body is too large")
        parts.append(part)
    return b"".join(parts)
