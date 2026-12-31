"""Makes PDFs whose outline is known, for the tests, the score and the benchmark.

python scripts/sample_documents.py FOLDER [--pages 50]   writes the PDFs and their expected outlines
"""

import argparse
import io
import json
import random
from pathlib import Path

import pypdfium2 as pdfium
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate, Frame, NextPageTemplate, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle,
)

FONTS = Path(__file__).parent.parent / "tests" / "fonts"

ENGLISH = [
    "The survey team visited eleven villages along the river between March and June.",
    "Most wells are less than nine metres deep, and four of them run dry before the rain comes.",
    "Water samples were kept on ice and reached the laboratory within six hours.",
    "Households that share a pump reported longer waiting times in the morning.",
    "The older pipes were laid in 1987 and have not been replaced since.",
    "A second visit confirmed the readings, except at the school in the north.",
    "Costs are given in rupees and include transport, but not the salaries of the engineers.",
    "Two pumps failed during the study, so their values are missing after week seven.",
    "Farmers near the canal use groundwater only when the canal is closed for repairs.",
    "The council decided to publish the readings every month on the notice board.",
]
HINDI = [
    "सर्वेक्षण दल ने मार्च और जून के बीच नदी के किनारे बसे ग्यारह गाँवों का दौरा किया।",
    "अधिकतर कुएँ नौ मीटर से कम गहरे हैं और बारिश से पहले सूख जाते हैं।",
    "पानी के नमूने छह घंटे के भीतर प्रयोगशाला पहुँचाए गए।",
    "जिन घरों में एक ही पंप है, वहाँ सुबह अधिक समय तक इंतज़ार करना पड़ता है।",
]
JAPANESE = [
    "調査班は三月から六月にかけて川沿いの十一の村を訪れた。",
    "井戸の多くは深さ九メートル未満で、雨季の前に四つが枯れてしまう。",
    "水の試料は氷で冷やし、六時間以内に研究所へ届けた。",
    "同じポンプを使う家庭では、朝の待ち時間が長いという報告があった。",
]
TOPICS = [
    "Wells and Pumps", "Water Quality", "Pipes in the Old Town", "Costs", "Repairs", "The Canal", "Rainfall",
    "Storage Tanks", "School Supply", "Monthly Readings", "Leaks", "Field Work", "Laboratory Methods",
    "Complaints", "Staff Training", "Electric Supply", "Flood Damage", "Maps", "Interviews", "Next Steps",
]
HINDI_TOPICS = ["कुएँ और पंप", "पानी की गुणवत्ता", "मरम्मत का खर्च", "नहर की स्थिति", "वर्षा के आँकड़े", "भंडारण"]
JAPANESE_TOPICS = ["井戸とポンプ", "水質の検査", "修理の費用", "用水路の状態", "降雨の記録", "貯水槽"]


class Report(BaseDocTemplate):
    """Remembers title and headings, with the page on which they were drawn."""

    def __init__(self, target, columns=1, header=None, size=A4, **options):
        super().__init__(target, pagesize=size, leftMargin=56, rightMargin=56, topMargin=64, bottomMargin=64, **options)
        self.expected = {"title": "", "outline": []}
        self.header = header
        width = (self.width - 20 * (columns - 1)) / columns
        frames = [Frame(self.leftMargin + i * (width + 20), 64, width, self.height, 0, 0, 0, 0) for i in range(columns)]
        full = [Frame(self.leftMargin, 64, self.width, self.height, 0, 0, 0, 0)]
        self.addPageTemplates([
            PageTemplate("text", frames, onPage=self.furniture, pagesize=size),
            PageTemplate("full", full, onPage=self.furniture, pagesize=size),
        ])

    def furniture(self, canvas, _):
        if self.header:
            canvas.setFont("Helvetica", 8)
            canvas.drawString(56, self.pagesize[1] - 36, self.header)
            canvas.drawRightString(self.pagesize[0] - 56, 30, f"Page {canvas.getPageNumber()}")

    def afterFlowable(self, flowable):
        level = getattr(flowable, "level", None)
        if level == 0:
            self.expected["title"] = flowable.plain
        elif level:
            self.expected["outline"].append({"level": f"H{level}", "text": flowable.plain, "page": self.page})


class Author:
    """Writes one document: styles, filler text and headings."""

    def __init__(self, styles, sentences=ENGLISH, topics=TOPICS, text_font="Times-Roman", seed=7):
        self.styles = styles
        self.sentences = sentences
        self.topics = topics
        self.random = random.Random(seed)
        self.body = ParagraphStyle("body", fontName=text_font, fontSize=10, leading=13, spaceAfter=7)
        if sentences is JAPANESE:
            self.body.wordWrap = "CJK"

    def text(self, sentences=6):
        separator = "" if self.sentences is JAPANESE else " "
        return Paragraph(separator.join(self.random.choice(self.sentences) for _ in range(sentences)), self.body)

    def heading(self, level, text):
        font, size = self.styles[level]
        style = ParagraphStyle(
            f"h{level}", fontName=font, fontSize=size, leading=size * 1.25,
            spaceBefore=0 if level == 0 else 12, spaceAfter=14 if level == 0 else 6, keepWithNext=level > 0,
            alignment=TA_CENTER if level == 0 else 0,
        )
        paragraph = Paragraph(text, style)
        paragraph.level, paragraph.plain = level, text
        return paragraph

    def topic(self, number):
        name = self.topics[(number - 1) % len(self.topics)]
        turn = (number - 1) // len(self.topics)
        return f"{name} {turn + 1}" if turn else name


def _build(story, pages, **options):
    """Repeat the chapters of `story` until the document has the wanted length."""
    chapters = 1
    while True:
        target = io.BytesIO()
        document = Report(target, **options)
        document.build(story(chapters))
        if document.page >= pages:
            return target.getvalue(), document.expected
        chapters = max(chapters + 1, int(chapters * pages / document.page))


def numbered_report(pages):
    """Title, contents page, header, footer and headings numbered to the third level."""
    author = Author({0: ("Helvetica-Bold", 24), 1: ("Helvetica-Bold", 16), 2: ("Helvetica-Bold", 13), 3: ("Helvetica-Bold", 11)})

    def story(chapters):
        yield author.heading(0, "Groundwater Survey of the Lower Valley")
        yield author.text(4)
        yield PageBreak()
        yield author.heading(1, "Contents")
        for chapter in range(1, min(chapters, 30) + 1):
            yield Paragraph(f"{chapter}. {author.topic(chapter)} {'. ' * 40}{chapter + 2}", author.body)
        yield PageBreak()
        for chapter in range(1, chapters + 1):
            yield author.heading(1, f"{chapter}. {author.topic(chapter)}")
            yield author.text()
            for section in range(1, 4):
                yield author.heading(2, f"{chapter}.{section} {author.topic(chapter + section)}")
                yield author.text(9)
                yield author.heading(3, f"{chapter}.{section}.1 {author.topic(chapter + section + 5)}")
                yield author.text(9)

    return _build(lambda n: list(story(n)), pages, header="Lower Valley Water Council")


def headings_in_text_size(pages):
    """Bold headings without numbers, in the size of the text. Some sentences are bold as well."""
    author = Author({0: ("Times-Bold", 18), 1: ("Times-Bold", 10)})

    def story(chapters):
        yield author.heading(0, "Minutes of the Water Council")
        for chapter in range(1, 3 * chapters + 1):
            yield author.heading(1, author.topic(chapter))
            yield author.text(7)
            yield Paragraph(f"<b>{author.sentences[chapter % 10]}</b> {author.sentences[3]}", author.body)
            yield author.text(5)

    return _build(lambda n: list(story(n)), pages, header="Minutes")


def two_columns(pages):
    """A paper in two columns with small steps between the sizes."""
    author = Author({0: ("Times-Bold", 17), 1: ("Times-Bold", 12), 2: ("Times-Bold", 10.5)})

    def story(chapters):
        yield NextPageTemplate("text")
        yield author.heading(0, "Seasonal Change of Well Levels")
        yield author.text(8)
        yield PageBreak()
        yield author.heading(1, "Abstract")
        yield author.text(8)
        for chapter in range(1, chapters + 1):
            yield author.heading(1, f"{chapter} {author.topic(chapter)}")
            yield author.text(10)
            for section in range(1, 3):
                yield author.heading(2, f"{chapter}.{section} {author.topic(chapter + section + 3)}")
                yield author.text(12)

    def full_first(chapters):
        return [NextPageTemplate("text"), *story(chapters)]

    return _build(full_first, pages, columns=2)


def tables(pages):
    """Many tables with bold head rows, captions and large numbers."""
    author = Author({0: ("Helvetica-Bold", 20), 1: ("Helvetica-Bold", 14), 2: ("Helvetica-Bold", 12)})
    grid = TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 10),
        ("FONT", (0, 1), (-1, -1), "Helvetica", 9),
        ("FONT", (3, 1), (3, -1), "Helvetica-Bold", 12),
    ])

    def story(chapters):
        yield author.heading(0, "Pump Readings by Village")
        for chapter in range(1, chapters + 1):
            yield author.heading(1, author.topic(chapter))
            yield author.text(3)
            for part in ("Dry Season", "Rainy Season"):
                yield author.heading(2, f"{part} {chapter}")
                rows = [["Village", "Depth (m)", "Week", "Litres"]]
                rows += [[f"Village {i}", f"{author.random.uniform(3, 12):.1f}", str(i), str(author.random.randint(200, 900))] for i in range(1, 11)]
                yield Table(rows, colWidths=[140, 90, 70, 90], style=grid)
                yield Paragraph(f"<b>Table {chapter}: Readings, {part.lower()}</b>", author.body)
                yield Spacer(1, 8)

    return _build(lambda n: list(story(n)), pages, header="Readings")


def small_steps(pages):
    """Numbered headings in the font and size of the text, set apart only by space. The hardest kind."""
    author = Author({0: ("Times-Roman", 16), 1: ("Times-Roman", 10), 2: ("Times-Roman", 10)})

    def story(chapters):
        yield author.heading(0, "Rules for the Use of Public Wells")
        for chapter in range(1, chapters + 1):
            yield author.heading(1, f"{chapter}. {author.topic(chapter)}")
            for section in range(1, 4):
                yield author.heading(2, f"{chapter}.{section} {author.topic(chapter + section)}")
                yield author.text(8)

    return _build(lambda n: list(story(n)), pages)


def landscape_slides(pages):
    """Slides: large text, few words, one heading on each."""
    author = Author({0: ("Helvetica-Bold", 36), 1: ("Helvetica-Bold", 28)})
    author.body.fontSize, author.body.leading, author.body.fontName = 18, 24, "Helvetica"

    def story(chapters):
        yield author.heading(0, "Water Council Briefing")
        for chapter in range(1, 2 * chapters + 1):
            yield PageBreak()
            yield author.heading(1, author.topic(chapter))
            for _ in range(3):
                yield Paragraph(f"• {author.random.choice(author.sentences)}", author.body)

    return _build(lambda n: list(story(n)), pages, size=landscape(A4))


def hindi(pages):
    """Devanagari, with an embedded font."""
    pdfmetrics.registerFont(TTFont("Deva", FONTS / "NotoSansDevanagari-Regular.ttf"))
    pdfmetrics.registerFont(TTFont("Deva-Bold", FONTS / "NotoSansDevanagari-Bold.ttf"))
    author = Author({0: ("Deva-Bold", 22), 1: ("Deva-Bold", 15), 2: ("Deva-Bold", 12)}, HINDI, HINDI_TOPICS, "Deva")
    return _build(lambda n: list(_two_levels(author, "घाटी का भूजल सर्वेक्षण", n)), pages)


def japanese(pages):
    """Japanese, without spaces and with a font that isn't embedded."""
    pdfmetrics.registerFont(UnicodeCIDFont("HeiseiMin-W3"))
    pdfmetrics.registerFont(UnicodeCIDFont("HeiseiKakuGo-W5"))
    author = Author(
        {0: ("HeiseiKakuGo-W5", 22), 1: ("HeiseiKakuGo-W5", 15), 2: ("HeiseiKakuGo-W5", 12)},
        JAPANESE, JAPANESE_TOPICS, "HeiseiMin-W3",
    )
    return _build(lambda n: list(_two_levels(author, "谷の地下水調査", n)), pages)


def _two_levels(author, title, chapters):
    yield author.heading(0, title)
    for chapter in range(1, chapters + 1):
        yield author.heading(1, f"{chapter}. {author.topic(chapter)}")
        yield author.text(8)
        for section in range(1, 3):
            yield author.heading(2, f"{chapter}.{section} {author.topic(chapter + section)}")
            yield author.text(10)


def letter(pages):
    """A document without any heading."""
    author = Author({})
    return _build(lambda n: [author.text(7) for _ in range(6 * n)], pages)


def scanned(pages):
    """Pictures of pages, without a text layer."""
    source, _ = numbered_report(min(pages, 3))
    pictures = [page.render(scale=1).to_pil().convert("L") for page in pdfium.PdfDocument(source)]
    target = io.BytesIO()
    canvas = Canvas(target, pagesize=A4)
    for number in range(pages):
        canvas.drawImage(ImageReader(pictures[number % len(pictures)]), 0, 0, *A4)
        canvas.showPage()
    canvas.save()
    return target.getvalue(), {"title": "", "outline": []}


KINDS = {
    "numbered-report": numbered_report,
    "headings-in-text-size": headings_in_text_size,
    "two-columns": two_columns,
    "tables": tables,
    "small-steps": small_steps,
    "landscape-slides": landscape_slides,
    "hindi": hindi,
    "japanese": japanese,
    "letter": letter,
    "scanned": scanned,
}


def encrypted(user_password):
    """A short report that needs `user_password`. With an empty one, every reader can open it."""
    target = io.BytesIO()
    author = Author({0: ("Helvetica-Bold", 24), 1: ("Helvetica-Bold", 16)})
    document = Report(target, encrypt=StandardEncryption(user_password, ownerPassword="owner", strength=128))
    document.build(list(_two_levels_short(author)))
    return target.getvalue(), document.expected


def _two_levels_short(author):
    yield author.heading(0, "Confidential Well Report")
    for chapter in range(1, 4):
        yield author.heading(1, f"{chapter}. {author.topic(chapter)}")
        yield author.text(8)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--pages", type=int, default=10)
    options = parser.parse_args()
    options.folder.mkdir(parents=True, exist_ok=True)
    for name, make in KINDS.items():
        content, expected = make(options.pages)
        (options.folder / f"{name}.pdf").write_bytes(content)
        (options.folder / f"{name}.expected.json").write_text(
            json.dumps(expected, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(f"{len(KINDS)} documents of about {options.pages} pages in {options.folder}")
