import io
import json
from pathlib import Path

import pytest
import sample_documents
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

from pdf_outline import PdfError, extract_outline
from pdf_outline.reader import read_pages

DOCUMENTS = Path(__file__).parent / "documents"
TEXT = "The survey team visited eleven villages along the river between March and June, and"


def draw(pages, rotate=0):
    """A PDF from rows of (x, distance from the top, font, size, text)."""
    target = io.BytesIO()
    canvas = Canvas(target, pagesize=(600, 800))
    for rows in pages:
        if rotate:
            canvas.setPageRotation(rotate)
            canvas.translate(600, 0)
            canvas.rotate(90)
        height = 600 if rotate else 800
        for x, top, font, size, text in rows:
            canvas.setFont(font, size)
            canvas.drawString(x, height - top, text)
        canvas.showPage()
    canvas.save()
    return target.getvalue()


def paragraph(top, lines=5, size=10, font="Times-Roman"):
    return [(60, top + 13 * i, font, size, TEXT) for i in range(lines)]


def outline(pdf):
    return [(h["level"], h["page"], h["text"]) for h in extract_outline(pdf).headings]


@pytest.mark.parametrize("kind", sample_documents.KINDS)
def test_outline_of_generated_document(kind):
    content, expected = sample_documents.KINDS[kind](6)

    document = extract_outline(content)

    assert document.as_json() == expected


def test_hindi_printed_by_a_browser_keeps_its_syllables():
    expected = json.loads((DOCUMENTS / "hindi.expected.json").read_text(encoding="utf-8"))

    document = extract_outline(DOCUMENTS / "hindi.pdf")

    assert document.title == expected["title"]
    assert [{"level": h["level"], "text": h["text"]} for h in document.headings] == expected["headings"]
    assert "पानी के नमूने छह घंटे के भीतर प्रयोगशाला पहुँचाए गए।" in document.sections[0]["text"]


def test_box_of_a_heading_encloses_its_lines():
    pages = [[
        (60, 50, "Helvetica-Bold", 24, "Water Report"),
        (60, 100, "Helvetica-Bold", 16, "Repairs of the Older Pipes"), (60, 120, "Helvetica-Bold", 16, "in the North"),
        *paragraph(150),
    ]]

    [(left, top, right, bottom)] = extract_outline(draw(pages)).boxes

    assert (left, top) == (60, 84)
    assert 250 < right < 290
    assert 120 < bottom < 130


def test_recipe_names_above_a_label_in_the_same_style_are_found():
    names = ["Aloo Gobi", "Bhindi", "Chole", "Dal Makhani", "Idli", "Kadhi", "Malai Kofta", "Pakora", "Rajma", "Upma"]
    pages = [
        [
            row
            for top, name in ((60, names[i]), (400, names[i + 1]))
            for row in (
                (60, top, "Helvetica-Bold", 12, name), (60, top + 15, "Helvetica-Bold", 12, "Ingredients:"),
                *paragraph(top + 30, 6, 12), (60, top + 120, "Helvetica-Bold", 12, "Instructions:"), *paragraph(top + 135, 9, 12),
            )
        ]
        for i in range(0, 10, 2)
    ]

    assert [text for _, _, text in outline(draw(pages))] == names


def test_page_header_with_a_number_is_not_part_of_the_text():
    pages = [
        [(60, 40, "Helvetica", 9, "Report 800-207"), *paragraph(90, 12), (300, 770, "Helvetica", 9, str(number))]
        for number in range(1, 5)
    ]

    [section] = extract_outline(draw(pages)).sections

    assert "800-207" not in section["text"]
    assert not any(line.isdigit() for line in section["text"].splitlines())


def test_captions_of_tables_are_no_headings():
    captions = ["Table 1: Wells by district", "TABLE D-1: INPUTS", "Figure B.2 Map of the wells"]
    pages = [
        [(60, 60, "Helvetica-Bold", 14, "Water"), *paragraph(90), (60, 200, "Helvetica-Bold", 14, caption), *paragraph(230)]
        for caption in captions
    ]

    assert {text for _, _, text in outline(draw(pages))}.isdisjoint(captions)


def small_capitals(top, text, x=60):
    """Words with a first letter in size 10 and the others in size 8. Numbers such as "II." are large as a whole."""
    for word in text.split():
        large = len(word) if word.endswith(".") else 1
        for part, size in ((word[:large], 10), (word[large:], 8)):
            yield x, top, "Times-Roman", size, part
            x += stringWidth(part, "Times-Roman", size)
        x += 4


def test_heading_in_small_capitals_is_as_large_as_its_first_letters():
    pages = [
        [(60, 60, "Times-Roman", 17, "Images as Words"), *paragraph(90), *small_capitals(180, "SETUP OF THE STUDY"), *paragraph(200)],
        [*small_capitals(60, "RESULTS BY VILLAGE"), *paragraph(80, 12)],
    ]

    assert [text for _, _, text in outline(draw(pages))] == ["SETUP OF THE STUDY", "RESULTS BY VILLAGE"]


def test_chapters_with_roman_numbers_stand_right_above_their_text():
    """As in many conference papers: centered, in the font of the text, and with letters for the level below."""
    pages = [
        [(60, 60, "Times-Roman", 20, "Wells of the Valley"), *small_capitals(110, "I. INTRODUCTION", 200), *paragraph(123), *paragraph(200)],
        [
            *small_capitals(60, "II. METHOD", 210), *paragraph(73),
            (60, 150, "Times-Italic", 10, "A. Choice of the Wells"), *paragraph(163),
            (60, 240, "Times-Italic", 10, "B. Samples"), *paragraph(253),
            *small_capitals(330, "III. LIMITS", 212), *paragraph(343),
        ],
        [*small_capitals(60, "REFERENCES", 214), *[(60, 73 + 11 * i, "Times-Roman", 8, f"[{i + 1}] {TEXT}") for i in range(8)]],
    ]

    assert outline(draw(pages)) == [
        ("H1", 1, "I. INTRODUCTION"), ("H1", 2, "II. METHOD"), ("H2", 2, "A. Choice of the Wells"), ("H2", 2, "B. Samples"),
        ("H1", 2, "III. LIMITS"), ("H1", 3, "REFERENCES"),
    ]


def test_numbered_lines_of_an_algorithm_are_no_headings():
    page = [
        (60, 60, "Helvetica-Bold", 14, "1 Signing"), *paragraph(90, 12),
        (60, 280, "Courier-Bold", 12, "10: return the signature"), (60, 320, "Courier-Bold", 12, "k = 256"), *paragraph(350, 12),
    ]

    assert [text for _, _, text in outline(draw([page, page[2:]]))] == ["1 Signing"]


def test_names_and_addresses_on_the_cover_are_no_headings():
    cover = [
        (60, 100, "Helvetica-Bold", 24, "Wells of the Valley"), (60, 300, "Helvetica", 14, "Water Council"),
        (60, 330, "Helvetica-Bold", 12, "12 Canal Road"),
    ]
    text = [
        [(60, 60, "Helvetica-Bold", 12, f"{name}"), *paragraph(90, lines=14), (60, 300, "Helvetica-Bold", 12, "Costs of " + name), *paragraph(330, lines=14)]
        for name in ("Repairs", "Pumps", "Canals")
    ]

    assert [text for _, page, text in outline(draw([cover, *text])) if page == 1] == []


def test_sections_hold_the_text_between_two_headings():
    pages = [[
        (60, 50, "Helvetica-Bold", 22, "Water Report"), (60, 80, "Times-Roman", 10, "Written in June."),
        (60, 120, "Helvetica-Bold", 14, "Costs"), (60, 145, "Times-Roman", 10, "The pumps cost 1,184.50 rupees."),
        (60, 190, "Helvetica-Bold", 14, "Staff"), (60, 215, "Times-Roman", 10, "Two people work"), (60, 228, "Times-Roman", 10, "in the office."),
    ]]

    assert extract_outline(draw(pages)).sections == [
        {"title": "Water Report", "page": 1, "text": "Written in June."},
        {"title": "Costs", "page": 1, "text": "The pumps cost 1,184.50 rupees."},
        {"title": "Staff", "page": 1, "text": "Two people work in the office."},
    ]


def test_scanned_pages_are_reported():
    content, _ = sample_documents.scanned(3)

    assert extract_outline(content).pages_without_text == [1, 2, 3]


def test_encrypted_pdf_needs_its_password():
    content, expected = sample_documents.encrypted("बारिश-2026")

    with pytest.raises(PdfError, match="needs a password"):
        extract_outline(content)
    with pytest.raises(PdfError, match="needs a password"):
        extract_outline(content, "wrong")
    assert extract_outline(content, "बारिश-2026").as_json() == expected


def test_encrypted_pdf_without_user_password_opens():
    content, expected = sample_documents.encrypted("")

    assert extract_outline(content).as_json() == expected


@pytest.mark.parametrize("content", [b"", b"not a PDF at all", b"%PDF-1.7\n%%EOF\n"], ids=["empty", "text", "header-only"])
def test_broken_file_is_rejected(content):
    with pytest.raises(PdfError, match="not a readable PDF"):
        extract_outline(content)


def test_file_without_its_last_quarter_still_ends_in_a_clear_result():
    content, _ = sample_documents.numbered_report(3)

    try:
        document = extract_outline(content[: len(content) * 3 // 4])
    except PdfError:
        return
    assert document.pages <= 3


def test_heading_smaller_than_the_text_is_found():
    pages = [[(60, 90, "Helvetica-Bold", 11, f"{n}.1 Tenets of Trust"), *paragraph(115, 12, 12)] for n in (1, 2, 3)]

    assert outline(draw(pages)) == [("H2", 1, "1.1 Tenets of Trust"), ("H2", 2, "2.1 Tenets of Trust"), ("H2", 3, "3.1 Tenets of Trust")]


def test_numbered_list_in_text_style_is_no_heading():
    items = [(60, 200 + 26 * i, "Times-Roman", 10, f"{i}. Close the valve") for i in range(1, 6)]

    assert outline(draw([[*paragraph(90), *items, *paragraph(400)]])) == []


def test_bold_opening_of_a_paragraph_is_no_heading():
    rows = [
        *paragraph(90),
        (60, 180, "Times-Bold", 10, "All pumps are checked every week. The readings are kept in the office"),
        *paragraph(193),
    ]

    assert outline(draw([rows])) == []


def test_header_with_page_number_is_dropped_but_numbered_heading_stays():
    pages = [
        [(60, 40, "Helvetica", 10, f"Water Council, page {n}"), (60, 80, "Helvetica-Bold", 14, f"Season {n}"), *paragraph(110)]
        for n in range(1, 6)
    ]
    pages[0].insert(1, (60, 60, "Helvetica-Bold", 22, "Pump Readings"))

    assert [text for _, _, text in outline(draw(pages))] == ["Season 1", "Season 2", "Season 3", "Season 4", "Season 5"]


def test_label_that_repeats_all_the_time_is_no_heading():
    rows = [row for i in range(5) for row in ((60, 90 + 110 * i, "Times-Bold", 14, "Input"), *paragraph(110 + 110 * i, 4))]

    assert outline(draw([[], [(60, 60, "Times-Bold", 14, "Examples"), *rows]])) == [("H1", 2, "Examples")]


def test_contents_without_page_numbers_is_left_out():
    names = [f"{chapter}.{section} Pump {chapter}{section}" for chapter in (1, 2, 3) for section in (1, 2)]
    contents = [(60, 90 + 26 * i, "Times-Roman", 10, name) for i, name in enumerate(names)]
    text = [row for i, name in enumerate(names) for row in ((60, 60 + 110 * i, "Times-Bold", 14, name), *paragraph(80 + 110 * i))]

    assert outline(draw([contents, text])) == [("H2", 2, name) for name in names]


def test_title_in_text_size_stands_above_the_first_heading():
    first = [(60, 60, "Helvetica-Bold", 10, "Guide to the Old Town"), (60, 85, "Helvetica-Bold", 10, "Introduction"), *paragraph(110)]
    second = [(60, 60, "Helvetica-Bold", 10, "Markets"), *paragraph(85)]

    document = extract_outline(draw([first, second]))

    assert document.title == "Guide to the Old Town"
    assert [h["text"] for h in document.headings] == ["Introduction", "Markets"]


def test_heading_over_two_lines_is_joined():
    pages = [[], [
        (60, 90, "Helvetica-Bold", 16, "Migrating the Old Town to the New"),
        (60, 110, "Helvetica-Bold", 16, "Water Network"),
        *paragraph(140),
    ]]

    assert outline(draw(pages)) == [("H1", 2, "Migrating the Old Town to the New Water Network")]


def test_number_and_text_apart_by_a_tab_are_joined():
    pages = [[(60, 90, "Helvetica-Bold", 14, f"{n}."), (110, 90, "Helvetica-Bold", 14, "Costs"), *paragraph(120)] for n in (1, 2, 3)]

    assert outline(draw(pages)) == [("H1", 1, "1. Costs"), ("H1", 2, "2. Costs"), ("H1", 3, "3. Costs")]


def test_level_is_not_skipped():
    pages = [[], [
        (60, 90, "Helvetica-Bold", 18, "Appendix"), *paragraph(120),
        (60, 220, "Helvetica-Bold", 14, "Pumps"), *paragraph(245),
        (60, 340, "Helvetica-Bold", 12, "Old Town"), *paragraph(365),
        (60, 460, "Helvetica-Bold", 18, "Sources"), *paragraph(485),
        (60, 580, "Helvetica-Bold", 12, "Archives"), *paragraph(605),
    ]]

    assert [(level, text) for level, _, text in outline(draw(pages))] == [
        ("H1", "Appendix"), ("H2", "Pumps"), ("H3", "Old Town"), ("H1", "Sources"), ("H2", "Archives"),
    ]


def test_page_turned_by_90_degrees_reads_like_an_upright_one():
    rows = [(60, 60, "Helvetica-Bold", 18, "Costs"), *[(60, 90 + 13 * i, "Times-Roman", 10, TEXT) for i in range(6)]]

    assert outline(draw([[], rows], rotate=90)) == [("H1", 2, "Costs")]


def test_text_drawn_twice_is_read_once():
    shadow = [(60.4, 90, "Helvetica-Bold", 16, "Leaks"), (60, 90, "Helvetica-Bold", 16, "Leaks")]

    assert outline(draw([[], [*shadow, *paragraph(120)]])) == [("H1", 2, "Leaks")]


@pytest.mark.parametrize(
    ("unicode", "text"),
    [(b"00660066", "Differences"), (b"D835DCA9", "Di𝒩erences")],
    ids=["ligature", "letter outside the basic plane"],
)
def test_one_glyph_with_two_code_units(unicode, text):
    stream = b"BT /F1 20 Tf 60 700 Td (Di\x01erences) Tj ET"
    cmap = b"1 begincodespacerange <00> <FF> endcodespacerange 1 beginbfchar <01> <%s> endbfchar 1 beginbfrange <20> <7E> <0020> endbfrange" % unicode
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >> stream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /ToUnicode 6 0 R >>",
        b"<< /Length %d >> stream\n%s\nendstream" % (len(cmap), cmap),
    ]
    pdf = b"%PDF-1.7\n" + b"".join(b"%d 0 obj %s endobj\n" % (i, item) for i, item in enumerate(objects, 1))
    pdf += b"trailer << /Root 1 0 R /Size 7 >>\n%%EOF\n"

    assert [line.text for page in read_pages(pdf) for line in page.lines] == [text]
