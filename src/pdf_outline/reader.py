"""Reads the text of a PDF as lines with position, font size and weight."""

import ctypes
import math
import re
from dataclasses import dataclass, field

import pypdfium2 as pdfium
import pypdfium2.raw as raw

BOLD_NAME = re.compile(r"bold|black|heavy|demi|medi(?!um)|cmbx|cmssbx", re.IGNORECASE)
ITALIC_NAME = re.compile(r"ital|obli", re.IGNORECASE)
FORCE_BOLD_FLAG = 1 << 18
FILL_AND_STROKE = 2
LABEL = re.compile(r"((appendix|chapter|section|part)\s+)?(\d{1,3}(\.\d{1,3}){0,4}|[A-Z](\.\d{1,3}){0,4}|[IVX]{1,5})[.):]?", re.IGNORECASE)
SOFT_BREAKS = {0x02, 0xFFFE}
FIRST_INDIC, LAST_INDIC = 0x0900, 0x0DFF


class PdfError(Exception):
    """The file can't be read. The text says why."""


class PasswordError(PdfError):
    """The file is encrypted, and the password is missing or wrong."""


@dataclass(slots=True)
class Line:
    page: int
    text: str
    size: float
    bold: bool
    font: str
    x0: float
    x1: float
    baseline: float  # distance from the top of the page, in points
    neighbours: int = 0  # other pieces of text on the same height, as in a table row
    small_capitals: bool = False


@dataclass(slots=True)
class Page:
    number: int
    width: float
    height: float
    lines: list[Line] = field(default_factory=list)


@dataclass(slots=True)
class Style:
    size: float
    bold: bool
    font: str
    upright: bool


@dataclass(slots=True)
class Piece:
    """Characters that follow each other on one height without a wide gap."""

    chars: list[str]
    styles: list[Style]
    x0: float
    x1: float
    baseline: float
    text_object: int  # address of the PDF object that holds the last character


def read_pages(source, password=None):
    """Yield one Page after the other. `source` is a path or the bytes of a PDF."""
    try:
        document = pdfium.PdfDocument(source, password=password)
    except pdfium.PdfiumError as error:
        if "password" in str(error).lower():
            raise PasswordError("the PDF is encrypted and needs a password") from error
        raise PdfError("the file is not a readable PDF") from error
    try:
        for index in range(len(document)):
            try:
                page = document[index]
            except pdfium.PdfiumError:
                yield Page(index + 1, 0, 0)
                continue
            yield _read_page(page, index + 1)
            page.close()
    finally:
        document.close()


def _read_page(page, number):
    width, height = page.get_size()
    result = Page(number, width, height)
    turn = page.get_rotation()
    left, bottom, right, top = page.get_bbox()
    text = page.get_textpage()
    pieces = _pieces(page, text, turn, (left, bottom, right, top))
    text.close()
    lines = [_line(piece, number) for piece in _join_labels(pieces)]
    gutter = _gutter(lines, width)
    _count_neighbours(lines, gutter)
    result.lines = _reading_order(lines, gutter)
    return result


def _pieces(page, text, turn, box):
    # A page has thousands of characters, so the position is only asked for where a word begins and ends.
    unicode_at = raw.FPDFText_GetUnicode
    object_at = raw.FPDFText_GetTextObject
    handle = text.raw
    area = raw.FS_RECTF()
    x, y = ctypes.c_double(), ctypes.c_double()

    def position(index):
        raw.FPDFText_GetLooseCharBox(handle, index, area)
        raw.FPDFText_GetCharOrigin(handle, index, x, y)
        return _upright(area, x.value, y.value, turn, box)

    pieces = []
    piece = None
    style = None
    address = last_object = None
    word_end = None  # index of the last character, if its right edge isn't in piece.x1 yet
    space = line_break = False
    syllables = None  # only looked up on pages with an Indic script
    shown = {}  # mark of a syllable -> the text object that gave its text
    for index in range(text.count_chars()):
        code = unicode_at(handle, index)
        if code in (0x20, 0xA0, 0x09):
            space = True
            continue
        if code in (0x0A, 0x0D, 0x00):
            line_break = True
            continue
        char = "-" if code in SOFT_BREAKS else chr(code)

        pointer = object_at(handle, index)
        address = _address(pointer)
        if syllables is None and FIRST_INDIC <= code <= LAST_INDIC and not turn:
            syllables = _syllables(page)
        mark, end = syllables.get(address, (None, 0)) if syllables else (None, 0)
        if mark and shown.setdefault(mark, address) != address:
            continue
        if address != last_object or style is None:
            style = _style(text, index, pointer, turn)
        elif word_end is not None and not space and not line_break:
            piece.chars.append(char)
            piece.styles.append(style)
            word_end = index
            continue
        last_object = address
        if not style.upright:
            continue

        if word_end is not None:
            piece.x1 = max(piece.x1, position(word_end)[1])
        left, right, baseline = position(index)
        if piece and _continues(piece, style, left, baseline):
            drawn_twice = address != piece.text_object and char == piece.chars[-1]
            if drawn_twice and left < piece.x1 - 0.5 * style.size:
                word_end = None
                continue
            piece.text_object = address
            apart = left > piece.x1 + 0.1 * style.size
            if (space and (apart or not syllables)) or (line_break and apart):
                piece.chars.append(" ")
                piece.styles.append(style)
            piece.chars.append(char)
            piece.styles.append(style)
            piece.x1 = max(piece.x1, right)
        else:
            piece = Piece([char], [style], left, right, baseline, address)
            pieces.append(piece)
        piece.x1 = max(piece.x1, end - box[0])
        word_end = index
        space = line_break = False
    if word_end is not None:
        piece.x1 = max(piece.x1, position(word_end)[1])
    return pieces


def _syllables(page):
    """Map the address of a text object to its syllable (address of the mark) and the right edge of that syllable.

    Browsers and Google Docs store a syllable such as "भं" as several objects that share one ActualText.
    PDFium gives its text with the width of the first object, and sometimes a second time.
    """
    members = {}
    left, bottom, right, top = (ctypes.c_float() for _ in range(4))
    for index in range(raw.FPDFPage_CountObjects(page)):
        item = raw.FPDFPage_GetObject(page, index)
        marks = raw.FPDFPageObj_CountMarks(item)
        if marks < 1 or raw.FPDFPageObj_GetType(item) != raw.FPDF_PAGEOBJ_TEXT:
            continue
        mark = raw.FPDFPageObj_GetMark(item, marks - 1)
        if raw.FPDFPageObjMark_GetParamValueType(mark, b"ActualText") == raw.FPDF_OBJECT_STRING:
            raw.FPDFPageObj_GetBounds(item, left, bottom, right, top)
            members.setdefault(_address(mark), []).append((_address(item), right.value))
    return {
        item: (mark, max(edge for _, edge in items))
        for mark, items in members.items() for item, _ in items
    }


def _address(pointer):
    return ctypes.cast(pointer, ctypes.c_void_p).value


def _continues(piece, style, left, baseline):
    size = max(style.size, piece.styles[-1].size)
    return abs(piece.baseline - baseline) < 0.5 * size and -1.0 * size < left - piece.x1 < 1.6 * size


def _upright(area, x, y, turn, box):
    """Turn PDF coordinates (origin bottom left) into left, right and baseline as displayed."""
    left, bottom, right, top = box
    if turn == 90:
        return area.bottom - bottom, area.top - bottom, x - left
    if turn == 180:
        return right - area.right, right - area.left, y - bottom
    if turn == 270:
        return top - area.top, top - area.bottom, right - x
    return area.left - left, area.right - left, top - y


def _style(text, index, text_object, turn):
    matrix = raw.FS_MATRIX()
    raw.FPDFText_GetMatrix(text, index, ctypes.byref(matrix))
    size = raw.FPDFText_GetFontSize(text, index) * math.hypot(matrix.c, matrix.d)
    angle = math.degrees(math.atan2(matrix.b, matrix.a)) - turn
    upright = abs((angle + 180) % 360 - 180) < 3

    font = raw.FPDFTextObj_GetFont(text_object) if text_object else None
    if not font:
        return Style(round(size, 1), False, "", upright)
    length = raw.FPDFFont_GetBaseFontName(font, None, 0)
    buffer = ctypes.create_string_buffer(length or 1)
    raw.FPDFFont_GetBaseFontName(font, buffer, length)
    name = buffer.value.decode("utf-8", "replace").split("+")[-1]
    bold = (
        bool(BOLD_NAME.search(name))
        or bool(raw.FPDFFont_GetFlags(font) & FORCE_BOLD_FLAG)
        or raw.FPDFTextObj_GetTextRenderMode(text_object) == FILL_AND_STROKE
    )
    family = re.split(r"[-,]", name)[0] + (" italic" if ITALIC_NAME.search(name) else "")
    return Style(round(size, 1), bold, family, upright)


def _join_labels(pieces):
    """Put "2.1" and "Scope" back together when a tab stands between them."""
    joined = []
    for piece in pieces:
        before = joined[-1] if joined else None
        if (
            before
            and LABEL.fullmatch("".join(before.chars))
            and abs(before.baseline - piece.baseline) < 0.4 * piece.styles[0].size
            and abs(before.styles[0].size - piece.styles[0].size) < 0.6
            and 0 < piece.x0 - before.x1 < 6 * piece.styles[0].size
        ):
            before.chars += [" ", *piece.chars]
            before.styles += [piece.styles[0], *piece.styles]
            before.x1 = piece.x1
        else:
            joined.append(piece)
    return joined


def _line(piece, page):
    weights = {}
    bold = 0
    for style in piece.styles:
        key = (style.size, style.font)
        weights[key] = weights.get(key, 0) + 1
        bold += style.bold
    size, font = max(weights, key=weights.get)
    small_capitals = False
    # PDFium gives letters outside the basic plane, such as mathematical ones, as two halves.
    text = "".join(piece.chars).encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    if text.isupper():
        # In small capitals only the first letters of the words have the real size, and a number such as "III.".
        letters = {}
        for char, style in zip(piece.chars, piece.styles):
            if char.isalpha():
                letters[style.size] = letters.get(style.size, 0) + 1
        enough = 0.08 * len(piece.styles)
        size = max(each for (each, _), count in weights.items() if count >= enough)
        small_capitals = size > 1.1 * min((each for each, count in letters.items() if count >= enough), default=size)
    return Line(
        page=page,
        text=text,
        size=size,
        bold=bold > 0.8 * len(piece.styles),
        font=font,
        x0=piece.x0,
        x1=piece.x1,
        baseline=piece.baseline,
        small_capitals=small_capitals,
    )


def _reading_order(lines, gutter):
    """Top to bottom, and column by column where a page has two of them."""
    lines.sort(key=lambda line: (round(line.baseline), line.x0))
    if gutter is None:
        return lines
    ordered, left, right = [], [], []
    for line in lines:
        if line.x1 <= gutter + 2:
            left.append(line)
        elif line.x0 >= gutter - 2:
            right.append(line)
        else:
            ordered += [*left, *right, line]
            left, right = [], []
    return [*ordered, *left, *right]


def _gutter(lines, width):
    """The x position of the empty strip between two text columns, or None."""
    wide = [line for line in lines if line.x1 - line.x0 > 0.25 * width]
    if len(wide) < 12:
        return None
    best = None
    for step in range(40, 61):
        x = width * step / 100
        left = sum(line.x1 <= x for line in wide)
        right = sum(line.x0 >= x for line in wide)
        crossing = len(wide) - left - right
        if min(left, right) >= 5 and crossing < 0.35 * len(wide):
            score = crossing, abs(step - 50)
            if best is None or score < best[0]:
                best = score, x
    return best[1] if best else None


def _count_neighbours(lines, gutter):
    by_height = sorted(lines, key=lambda line: line.baseline)
    for index, line in enumerate(by_height):
        for other in by_height[index + 1:]:
            if other.baseline - line.baseline > 0.35 * line.size:
                break
            if gutter and (line.x1 <= gutter + 2) != (other.x1 <= gutter + 2):
                continue
            line.neighbours += 1
            other.neighbours += 1
