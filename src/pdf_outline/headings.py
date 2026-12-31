"""Finds the title and the headings of a PDF from how its font sizes are distributed."""

import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass

from .reader import Line, read_pages

NUMBERED = re.compile(
    r"(?:(?i:chapter|section|part|appendix)\s+(\d{1,3}|[A-Z]|[IVXL]{1,6})\b[.):]?\s?[—–-]?"  # Appendix B:
    r"|(\d{1,3}(?:\.\d{1,3}){0,4})[.)]?"  # 2.1
    r"|([A-Z](?:\.\d{1,3}){1,4})[.):]?"  # B.1
    r"|([A-Z])[.):])"  # B.
    r"(?:\s+|(?<=[—–]))\S"
)
CAPTION = re.compile(r"(figure|fig\.|table|listing|algorithm|exhibit|图|図|表|चित्र|तालिका)\s*([A-Z][-–.]?)?\d", re.IGNORECASE)
CONTENTS = re.compile(r"(table of )?contents$|目次$|विषय.?सूची$", re.IGNORECASE)
BULLET = re.compile(r"[•●○◦▪■□–—*·\-]\s")
LEADER = re.compile(r"(\.\s?){4,}\s*[\divxlc]+\s*$|…+\s*\d+\s*$")
LISTING = re.compile(r"\d{1,3}:\s|.*[←→∈≤≥≠∥=]")  # lines of algorithms and formulas
SENTENCE_END = re.compile(r"[a-z)]{2}\.\s+[A-Z]")
ROMAN = re.compile(r"([IVX]+)\.\s+\S")
LETTERED = re.compile(r"([A-Z])\.\s+\S")
DEEPEST = 4
REPEATED = 5


@dataclass(slots=True)
class Block:
    """Lines in one style that follow each other directly."""

    lines: list[Line]
    space_above: float  # distance to the line above, in font sizes. A large number at the top of a column.
    column_end: float  # how far to the right the text around it goes
    before: Line | None = None
    following: Line | None = None

    @property
    def first(self):
        return self.lines[0]

    @property
    def text(self):
        text = ""
        for line in self.lines:
            if text.endswith("-") and line.text[:1].islower():
                text = text[:-1] + line.text
            elif text and not (_is_cjk(text[-1]) and _is_cjk(line.text[0])):
                text += " " + line.text
            else:
                text += line.text
        return text


@dataclass(slots=True)
class Document:
    title: str
    headings: list[dict]
    pages: int
    pages_without_text: list[int]
    sections: list[dict]  # title, page and text of each part between two headings
    boxes: list[list[float]]  # left, top, right and bottom of each heading, in points from the top left corner

    def as_json(self):
        return {"title": self.title, "outline": self.headings}


def extract_outline(source, password=None):
    """Return the Document of a PDF given as path or bytes. Raises PdfError if it can't be read."""
    return outline_of(list(read_pages(source, password)))


def outline_of(pages):
    empty = [page.number for page in pages if not page.lines]
    body = _body_style(pages)
    if body is None:
        return Document("", [], len(pages), empty, [], [])
    lines_by_page = _without_furniture(pages, body)

    labels = _labels(lines_by_page)
    blocks = []
    for lines in lines_by_page:
        blocks += _blocks(_without_contents_entries(lines), labels)
    title_blocks = _title_blocks(blocks, body)
    text_size = _text_size_by_page(lines_by_page, body)
    candidates = [
        block for block in blocks
        if block not in title_blocks and _stands_out(block, body, text_size[block.first.page - 1])
    ]
    candidates = _without_text_styles(candidates, blocks, labels)
    title = " ".join(block.text for block in title_blocks)
    if len(pages) > 2:
        candidates = _without_cover_text(candidates, blocks, body)
    accepted = {id(block) for block in [*candidates, *_numbered_in_text_style(blocks, body)]}
    candidates = [block for block in blocks if id(block) in accepted and block.text != title]
    candidates = _without_repetitions(candidates)
    candidates = _without_glossary_terms(candidates)
    headings = [
        {"level": f"H{level}", "text": block.text, "page": block.first.page}
        for block, level in _with_levels(candidates, body, len(pages))
    ]
    sections = _sections(blocks, title_blocks, candidates, title)
    return Document(title, headings, len(pages), empty, sections, [_box(block) for block in candidates])


def _box(block):
    first, last = block.first, block.lines[-1]
    left, right = min(line.x0 for line in block.lines), max(line.x1 for line in block.lines)
    return [round(value, 1) for value in (left, first.baseline - first.size, right, last.baseline + 0.3 * last.size)]


def _sections(blocks, title_blocks, headings, title):
    """Cut the text at the headings. What stands before the first one belongs to the title."""
    starts = {id(block) for block in headings}
    skipped = {id(block) for block in title_blocks}
    sections = [{"title": title, "page": 1, "text": []}]
    for block in blocks:
        if id(block) in starts:
            sections.append({"title": block.text, "page": block.first.page, "text": []})
        elif id(block) not in skipped:
            sections[-1]["text"].append(block.text)
    return [{**section, "text": "\n".join(section["text"])} for section in sections if section["text"]]


def _without_furniture(pages, body):
    """Drop headers and footers: the same text at the same height on three pages or more.

    A number that grows with the page counts as the same text, unless the line is larger than the text.
    """

    def keys(line):
        place = round(line.size), round(line.baseline / 6)
        yield line.text, *place
        if line.size <= 1.07 * body.size:
            yield re.sub(r"\d+", lambda number: f"#{int(number[0]) - line.page}", line.text), *place

    def at_edge(line, page):
        return not 0.12 * page.height < line.baseline < 0.88 * page.height

    seen = defaultdict(set)
    for page in pages:
        for line in page.lines:
            if at_edge(line, page):
                for key in keys(line):
                    seen[key].add(page.number)
    return [
        [line for line in page.lines if not (at_edge(line, page) and any(len(seen[key]) >= 3 for key in keys(line)))]
        for page in pages
    ]


def _body_style(pages):
    """The size, weight and font that most characters of the running text have.

    Running text is told from tables by its long lines. A document without any is measured as a whole.
    """
    running, everything = Counter(), Counter()
    for page in pages:
        for line in page.lines:
            style = line.size, line.bold, line.font
            everything[style] += len(line.text)
            if line.x1 - line.x0 > 0.33 * page.width and not line.neighbours:
                running[style] += len(line.text)
    characters = running if running.total() >= 500 else everything
    if not characters:
        return None
    sizes = Counter()
    for (size, _, _), count in characters.items():
        sizes[size] += count
    size = sizes.most_common(1)[0][0]
    _, bold, font = max((key for key in characters if key[0] == size), key=characters.get)
    return Line(0, "", size, bold, font, 0, 0, 0)


def _text_size_by_page(lines_by_page, body):
    """The size of the running text on each page. Appendices are often set smaller."""
    sizes = []
    for lines in lines_by_page:
        characters = Counter()
        for line in lines:
            characters[line.size] += len(line.text)
        size, count = characters.most_common(1)[0] if characters else (body.size, 0)
        sizes.append(min(size, body.size) if count >= 500 else body.size)
    return sizes


def _without_contents_entries(lines):
    """Drop the rows of a table of contents: text on the left, a page number on the right."""
    rows = defaultdict(list)
    for line in lines:
        rows[round(line.baseline / 3)].append(line)
    entries, numbers = [], []
    for row in rows.values():
        last = max(row, key=lambda line: line.x1)
        number = re.search(r"(\d{1,4})$", last.text)
        if LEADER.search(last.text) or (len(row) > 1 and last.text.isdigit()):
            entries += row
            if number:
                numbers.append((last.baseline, int(number[1])))
    numbers = [number for _, number in sorted(numbers)]
    rising = sum(a <= b for a, b in zip(numbers, numbers[1:]))
    if len(numbers) < 4 or rising < 0.8 * (len(numbers) - 1):
        return [line for line in lines if not LEADER.search(line.text)]
    dropped = {id(line) for line in entries}
    return [line for line in lines if id(line) not in dropped and not NUMBERED.match(line.text)]


def _labels(lines_by_page):
    """Bold lines that repeat all the time, such as "Ingredients:" in a book of recipes."""
    bold = Counter(line.text for lines in lines_by_page for line in lines if line.bold)
    return {text for text, count in bold.items() if count >= REPEATED}


def _blocks(lines, labels):
    blocks = []
    before = None
    ends = defaultdict(float)
    for line in lines:
        ends[line.x0 // 40] = max(ends[line.x0 // 40], line.x1)

    def column_end(line):
        end = ends[line.x0 // 40]
        if not _is_in_capitals(line):
            return end
        # A centered line starts where no other line does. The ones around it show how far the column goes.
        return max([end, *(other.x1 for other in lines if other.x0 < line.x0 < other.x1)])

    for line in lines:
        gap = (line.baseline - before.baseline) / line.size if before and line.size else 0
        if before is None or gap <= 0:
            blocks.append(Block([line], 99, column_end(line)))
        elif (
            abs(line.size - before.size) < 0.3
            and line.bold == before.bold
            and line.font == before.font
            and gap < 1.7
            and not NUMBERED.match(line.text)
            and not (line.bold and line.text in labels)
            and not line.neighbours
            and not before.neighbours
            and not (_is_in_capitals(before) and not line.text.isupper())
        ):
            blocks[-1].lines.append(line)
        else:
            blocks[-1].following = line
            blocks.append(Block([line], gap, column_end(line), before))
        before = line
    return blocks


def _is_in_capitals(line):
    return line.text.isupper() and _letters(line.text) >= 4


def _title_blocks(blocks, body):
    """The largest text of the first page, if it is larger than the rest of the text."""
    first_page = [block for block in blocks if block.first.page == 1 and _letters(block.text) >= 3]
    if not first_page:
        return []
    size = max(block.first.size for block in first_page)
    if size <= 1.07 * body.size:
        # All in one size: a bold first line right above another heading is the title.
        bold = [_stands_out(block, body, body.size) and block.first.bold for block in first_page[:2]]
        return first_page[:1] if bold == [True, True] and not NUMBERED.match(first_page[0].text) else []
    start = next(i for i, block in enumerate(first_page) if block.first.size == size)
    if NUMBERED.match(first_page[start].text):
        return []
    title = [first_page[start]]
    for block in first_page[start + 1:]:
        if abs(block.first.size - size) > 0.3 or block.space_above > 3:
            break
        title.append(block)
    if sum(len(block.text) for block in title) > 300:
        return []
    return title


def _stands_out(block, body, text_size):
    line, text = block.first, block.text
    if _letters(text) < 2 or len(text) > 200 or len(block.lines) > 4:
        return False
    if BULLET.match(text) or CAPTION.match(text) or LISTING.match(text) or text[-1] in ",;" or SENTENCE_END.search(text):
        return False
    numbered = NUMBERED.match(text)
    if "://" in text:
        return False
    if text[-1] in ".。।" and not (numbered and len(text.split()) <= 8):
        return False

    larger = line.size > 1.07 * body.size
    if line.neighbours:
        return larger and line.neighbours == 1 and line.size > 1.3 * body.size
    if larger:
        return True
    smallest = 0.85 if line.bold and line.font != body.font else 0.95
    if line.size < smallest * text_size or len(text) > 120 or _runs_on(block):
        return False
    separate = block.space_above > 1.5
    if line.bold and not body.bold:
        after_paragraph = block.before is not None and block.before.text[-1] in ".:!?" and not block.before.bold
        return separate or after_paragraph or bool(numbered)
    if text.isupper() and _letters(text) >= 4:
        return separate
    return bool(numbered) and separate and line.font != body.font


def _runs_on(block):
    """True for the bold beginning of a paragraph."""
    last, following = block.lines[-1], block.following
    if following is None or following.bold or following.baseline - last.baseline > 1.45 * last.size:
        return False
    indented = following.x0 > last.x0 + 0.5 * last.size
    return (following.text[0].islower() and not indented) or last.x1 > 0.93 * block.column_end


def _numbered_in_text_style(blocks, body):
    """Headings that look like the text and are set apart only by a number and some space.

    "3.1 Scope" is accepted. "3. Use" could be a list, so it needs a "3.1" somewhere.
    """
    found = {}
    for block in blocks:
        match = NUMBERED.match(block.text)
        label = match and match[2]
        if (
            label
            and _style(block) == _style(body)
            and block.space_above > 1.5
            and len(block.lines) == 1
            and not block.first.neighbours
            and 2 < len(block.text) <= 80
            and not block.text[match.end() - 1].islower()
            and block.text[-1] not in ".,;:?"
        ):
            found.setdefault(label, []).append(block)
    parents = {label.rsplit(".", 1)[0] for label in found if "." in label}
    if len(parents) < 2:
        return []
    return [block for label, group in found.items() if "." in label or label in parents for block in group]


def _without_text_styles(candidates, blocks, labels):
    """Drop styles that are mostly used for running text, such as a large introduction."""
    text = [block for block in blocks if not block.first.neighbours and block.text not in labels]
    total, as_heading = Counter(), Counter()
    for counter, group in ((total, text), (as_heading, candidates)):
        for block in group:
            counter[_style(block)] += len(block.text)
            if block.text.isupper():
                counter["capitals", _style(block)] += len(block.text)

    def for_headings(use):
        return as_heading[use] >= 0.4 * total[use]

    def is_set_apart(block):
        """Small capitals and numbered capitals count even if running text has the same size and font."""
        return block.first.small_capitals or (block.text.isupper() and _label(block.text))

    return [
        block for block in candidates
        if for_headings(_style(block)) or (is_set_apart(block) and for_headings(("capitals", _style(block))))
    ]

def _without_cover_text(candidates, blocks, body):
    """Drop author, address, date and publisher from the pages before the text."""
    paragraphs = (block for block in blocks if len(block.lines) >= 4 and block.first.size <= 1.07 * body.size)
    first_paragraph = min((block.first.page for block in paragraphs), default=1)
    if first_paragraph > 5 or _is_slides(blocks):
        first_paragraph = 1
    later = Counter(_style(block) for block in candidates if block.first.page >= max(2, first_paragraph))

    # Names of authors stand between the title and the first paragraph, in any style.
    first = next((i for i, block in enumerate(blocks) if len(block.lines) > 1 and not _stands_out(block, body, body.size)), 0)
    names = {id(block) for block in blocks[:max(0, first - 1)] if block.first.page == 1}

    def belongs_to_cover(block):
        if block.first.page >= max(2, first_paragraph):
            return False
        if block.first.page < first_paragraph and not (NUMBERED.match(block.text) or CONTENTS.match(block.text)):
            return True
        return id(block) in names or not later[_style(block)]

    return [block for block in candidates if not belongs_to_cover(block)]


def _is_slides(blocks):
    """Slides have little text on each page, so a page without a paragraph is no cover."""
    characters = Counter()
    for block in blocks:
        characters[block.first.page] += len(block.text)
    return statistics.median(characters.values()) < 800

def _without_repetitions(candidates):
    """Drop labels that repeat all the time, and entries of a table of contents without page numbers."""
    repeated = Counter(block.text for block in candidates)
    last = {block.text: id(block) for block in candidates}
    return [
        block for block in candidates
        if repeated[block.text] < REPEATED and (not NUMBERED.match(block.text) or last[block.text] == id(block))
    ]


def _without_glossary_terms(candidates):
    """Drop eight or more headings of one style in alphabetical order, if they stand close together."""
    kept, run = [], []

    def close():
        if len(run) < 8 or len(run) < 3 * (run[-1].first.page - run[0].first.page + 1):
            kept.extend(run)
        run.clear()

    for block in candidates:
        numbered = NUMBERED.match(block.text) or re.match(r"[A-Z] ", block.text)
        fits = run and _style(block) == _style(run[-1]) and block.text.casefold() >= run[-1].text.casefold()
        if numbered or not fits:
            close()
        if numbered:
            kept.append(block)
        else:
            run.append(block)
    close()
    return kept


def _style(block):
    line = block.first if isinstance(block, Block) else block
    return round(line.size * 2) / 2, line.bold, line.font


def _with_levels(candidates, body, pages):
    """Pair each heading with its level.

    Where the numbering runs through the document, the number decides: "2.1" is H2. Elsewhere the size decides.
    """
    def size_of(block):
        # Bold headings in the size of the text form one level, even if that size varies between pages.
        size = _style(block)[0]
        return size if size > 1.07 * body.size else 0

    uses = Counter(size_of(block) for block in candidates)
    ranks = _ranks(uses)
    depth_of = _depths(candidates)
    depths, numbered_pages = defaultdict(Counter), defaultdict(list)
    for block in candidates:
        depth = depth_of[id(block)]
        if depth:
            depths[size_of(block)][depth] += 1
            numbered_pages[size_of(block)].append(block.first.page)

    parents = {label.rsplit(".", 1)[0] for label in map(_label, (b.text for b in candidates)) if "." in label}
    chapters = {size_of(block) for block in candidates if _label(block.text) in parents}

    anchors, deepest = {}, 0
    for size in sorted(depths, reverse=True):
        # A second "1." in smaller type is a list inside a chapter, not a chapter.
        numbered = sum(depths[size].values())
        covered = (max(numbered_pages[size]) - min(numbered_pages[size]) + 1) / pages
        throughout = numbered >= 0.5 * uses[size] or covered >= 0.33 or size in chapters
        if numbered > 1 and throughout and min(depths[size]) > deepest:
            deepest = min(depths[size])
            anchors[size] = deepest

    levels, level, rank = {}, 0, 0
    for size in sorted(uses, reverse=True):
        if ranks[size] != rank:
            level, rank = level + 1, ranks[size]
        smaller = [anchors[other] for other in anchors if other <= size]
        level = anchors.get(size, min([level, *smaller]))
        levels[size] = level

    result = []
    above = []  # the headings this one stands under, as (level by style, level in the outline)
    for block in candidates:
        size, depth = size_of(block), depth_of[id(block)]
        by_style = levels[size]
        if depth:
            by_style = depth if size in anchors else by_style + depth - min(depths[size])
        while above and above[-1][0] >= by_style:
            above.pop()
        # An outline doesn't skip a level: a small heading right below an H1 is an H2.
        level = by_style if depth and size in anchors else (above[-1][1] + 1 if above else 1)
        above.append((by_style, level))
        result.append((block, min(level, DEEPEST)))
    return result


def _ranks(uses):
    """Number the sizes from large to small. Neighbouring sizes that occur only once share a number."""
    ranks, rank, before = {}, 0, None
    for size in sorted(uses, reverse=True):
        if before is None or uses[size] > 1 or uses[before] > 1:
            rank += 1
        ranks[size] = rank
        before = size
    return ranks


def _label(text):
    """"3.1" for "3.1 Scope", empty without a number. "Appendix B" says nothing about the depth."""
    match = NUMBERED.match(text)
    return (match and (match[2] or match[3])) or ""


def _depths(candidates):
    """How deep the number of each heading is, 0 without a number: "2.1" is 2, and so is the "B." below "II."."""
    chapters = {match[1] for match in (ROMAN.match(block.text) for block in candidates) if match}
    roman = {"II", "III"} <= chapters
    depths, letter = {}, ""
    for block in candidates:
        label = _label(block.text)
        depth = label.count(".") + 1 if label else 0
        if roman and not depth:
            lettered = LETTERED.match(block.text)
            if lettered and (lettered[1] not in "IVX" or ord(lettered[1]) - 1 == ord(letter or " ")):
                depth, letter = 2, lettered[1]
            elif ROMAN.match(block.text):
                depth, letter = 1, ""
        depths[id(block)] = depth
    return depths


def _letters(text):
    return sum(char.isalpha() for char in text)


def _is_cjk(char):
    return "\u3040" <= char <= "\u30ff" or "\u3400" <= char <= "\u9fff" or "\uff00" <= char <= "\uffef"
