"""The Python side of the web page. worker.js calls read() and draw()."""

import json

import pypdfium2 as pdfium

from pdf_outline.headings import outline_of
from pdf_outline.reader import PasswordError, PdfError, read_pages

LARGEST_SIDE = 3000  # pixels

opened = None


def read(data, password, report):
    """Return the outline as JSON and keep the PDF open for draw(). `report` gets the number of pages read so far."""
    global opened
    content = data.to_bytes()
    try:
        pages = []
        for page in read_pages(content, password or None):
            pages.append(page)
            if page.number == 1:
                opened = pdfium.PdfDocument(content, password=password or None)
            if page.number % 5 == 0:
                report(page.number, len(opened))
    except PasswordError:
        return json.dumps({"problem": "password"})
    except PdfError:
        return json.dumps({"problem": "unreadable"})
    if not pages:
        return json.dumps({"problem": "unreadable"})
    found = outline_of(pages)
    return json.dumps({
        "json": found.as_json(),
        "boxes": found.boxes,
        "pages": found.pages,
        "pagesWithoutText": found.pages_without_text,
        "sizes": [[page.width, page.height] for page in pages],
    })


def draw(number, width):
    """Return page `number` as RGBA pixels, `width` pixels wide, with its size in points."""
    page = opened[number - 1]
    points = page.get_size()
    scale = min(width / points[0], LARGEST_SIDE / max(points))
    bitmap = page.render(scale=scale, rev_byteorder=True, force_bitmap_format=pdfium.raw.FPDFBitmap_BGRA)
    pixels = bytes(bitmap.buffer)
    size = bitmap.width, bitmap.height
    bitmap.close()
    page.close()
    return pixels, *size, *points
