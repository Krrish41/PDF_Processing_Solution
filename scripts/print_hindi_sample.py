"""Prints tests/documents/hindi.pdf with Chromium, which joins Devanagari letters properly. ReportLab doesn't.

pip install playwright && playwright install chromium
python scripts/print_hindi_sample.py [--channel msedge]
"""

import argparse
import json
import random

from playwright.sync_api import sync_playwright

from sample_documents import FONTS, HINDI, HINDI_TOPICS

TARGET = FONTS.parent / "documents"
TITLE = "घाटी का भूजल सर्वेक्षण"
CHAPTERS = 9
STYLE = """
@font-face { font-family: Deva; src: url(NotoSansDevanagari-Regular.ttf); font-weight: 400 }
@font-face { font-family: Deva; src: url(NotoSansDevanagari-Bold.ttf); font-weight: 700 }
@page { size: A4; margin: 22mm 20mm }
body { font: 10.5pt/1.6 Deva; margin: 0 }
h1 { font-size: 22pt; margin: 0 0 14pt } h2 { font-size: 15pt; margin: 14pt 0 6pt } h3 { font-size: 12pt; margin: 10pt 0 4pt }
h1, h2, h3 { break-after: avoid } p { margin: 0 0 6pt }
"""


def write_html():
    choose = random.Random(7).choice
    headings = []
    parts = [f"<h1>{TITLE}</h1>"]

    def add(level, number, topic):
        text = f"{number} {HINDI_TOPICS[topic % len(HINDI_TOPICS)]}"
        headings.append({"level": f"H{level}", "text": text})
        paragraph = " ".join(choose(HINDI) for _ in range(9))
        parts.append(f"<h{level + 1}>{text}</h{level + 1}><p>{paragraph}</p>")

    for chapter in range(1, CHAPTERS + 1):
        add(1, f"{chapter}.", chapter - 1)
        for section in range(1, 3):
            add(2, f"{chapter}.{section}", chapter + section - 1)
    return f'<html lang="hi"><meta charset="utf-8"><title>{TITLE}</title><style>{STYLE}</style>{"".join(parts)}', headings


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--channel", help="use an installed browser, such as msedge or chrome")
    options = parser.parse_args()
    html, headings = write_html()
    page_file = FONTS / "hindi-sample.html"  # next to the fonts, so that the browser may load them
    page_file.write_text(html, encoding="utf-8")
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel=options.channel)
            page = browser.new_page()
            page.goto(page_file.as_uri())
            page.evaluate("document.fonts.ready")
            TARGET.mkdir(exist_ok=True)
            page.pdf(path=TARGET / "hindi.pdf", prefer_css_page_size=True, outline=False, tagged=False)
            browser.close()
    finally:
        page_file.unlink()
    expected = {"title": TITLE, "headings": headings}
    (TARGET / "hindi.expected.json").write_text(json.dumps(expected, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
