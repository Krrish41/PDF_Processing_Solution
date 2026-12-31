"""Uses the built web page in a real browser.

pip install playwright && playwright install chromium
python scripts/build_site.py && pytest tests/test_page.py
BROWSER_CHANNEL=msedge takes an installed browser instead of the downloaded one.
"""

import functools
import http.server
import json
import os
import threading
from pathlib import Path

import pytest

import sample_documents
from pdf_outline import extract_outline

playwright_api = pytest.importorskip("playwright.sync_api")
SITE = Path(__file__).parent.parent / "_site"
pytestmark = pytest.mark.skipif(not SITE.exists(), reason="needs python scripts/build_site.py")
WAIT = 60_000


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


@pytest.fixture(scope="module")
def address():
    handler = functools.partial(QuietHandler, directory=SITE)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("BROWSER_CHANNEL"))
        yield browser
        browser.close()


@pytest.fixture
def page(browser, address):
    """The start page. Fails the test if the browser reports an error or asks another server for something."""
    context = browser.new_context(viewport={"width": 1280, "height": 800}, permissions=["clipboard-read", "clipboard-write"])
    page = context.new_page()
    page.set_default_timeout(WAIT)
    problems = []
    page.on("console", lambda message: problems.append(message.text) if message.type in ("error", "warning") else None)
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.on("request", lambda request: None if request.url.startswith((address, "blob:")) else problems.append(request.url))
    page.goto(address)
    yield page
    context.close()
    assert problems == []


def choose(page, name, content):
    page.set_input_files("#file", {"name": name, "mimeType": "application/pdf", "buffer": content})


def downloaded_json(page):
    with page.expect_download() as download:
        page.click("#download")
    return download.value.suggested_filename, json.loads(download.value.path().read_text(encoding="utf-8"))


def test_sample_gives_the_same_outline_as_the_command_line(page):
    page.click("text=Zero Trust Architecture")
    page.wait_for_selector(".mark")
    name, outline = downloaded_json(page)
    assert name == "NIST SP 800-207, Zero Trust Architecture.json"
    assert outline == extract_outline(SITE / "samples" / "nist-sp-800-207.pdf").as_json()
    assert page.locator("#outline li").count() == len(outline["outline"])


def test_first_file_waits_for_the_reader_and_says_so(page):
    address, held = page.url, []
    page.goto("about:blank")
    page.route("**/engine/python_stdlib.zip", held.append)
    page.goto(address + "#two-columns")
    page.wait_for_selector("text=Loading the PDF reader, about 9 MB")
    while not held:
        page.wait_for_timeout(50)
    held[0].continue_()
    page.wait_for_selector(".mark")


def test_own_pdf_is_read_and_copied(page):
    content, expected = sample_documents.numbered_report(12)
    choose(page, "report.pdf", content)
    page.wait_for_selector(".mark")
    page.click("#copy")
    page.wait_for_selector("text=Copied")
    copied = json.loads(page.evaluate("navigator.clipboard.readText()"))
    assert copied == expected


def test_click_on_a_heading_shows_it_on_its_page(page):
    page.goto(page.url + "#two-columns")
    page.wait_for_selector(".mark")
    entry = page.locator("#outline button").last
    entry.click()
    number = entry.locator(".page").inner_text()
    page.wait_for_function(f"document.getElementById('page-number').textContent.startsWith('Page {number} ')")
    page.wait_for_selector(".mark[data-selected]")
    mark, sheet = page.locator(".mark[data-selected]").bounding_box(), page.locator("#canvas").bounding_box()
    assert sheet["x"] < mark["x"] < mark["x"] + mark["width"] < sheet["x"] + sheet["width"]
    assert sheet["y"] < mark["y"] < sheet["y"] + sheet["height"]


def test_encrypted_pdf_asks_for_its_password(page):
    page.click("text=Encrypted report")
    page.fill("#password", "wrong")
    page.click("text=Open the PDF")
    page.wait_for_selector("text=This password doesn't open encrypted.pdf.")
    page.fill("#password", "wells")
    page.keyboard.press("Enter")
    page.wait_for_selector("text=Confidential Well Report")


def test_scan_is_explained(page):
    page.click("text=Scan without text")
    page.wait_for_selector("text=this is probably a scan")
    assert page.locator("#outline-view").is_hidden()


def test_broken_file_is_named_and_the_next_one_opens(page):
    choose(page, "broken.pdf", b"not a PDF at all")
    page.wait_for_selector("text=broken.pdf is not a PDF, or it is damaged.")
    choose(page, "letter.pdf", sample_documents.letter(1)[0])
    page.wait_for_selector("text=there is no outline")


def test_reading_can_be_cancelled(page):
    choose(page, "long.pdf", sample_documents.numbered_report(150)[0])
    page.click("#cancel")
    page.wait_for_selector("#start:not([hidden])")
    choose(page, "short.pdf", sample_documents.numbered_report(4)[0])
    page.wait_for_selector("#file-name:text('short.pdf')")
    page.wait_for_selector(".mark")


@pytest.mark.parametrize("address_part", ["", "#nist-sp-800-207", "#encrypted", "#scanned"])
def test_phone_shows_everything_without_scrolling_sideways(page, address_part):
    page.set_viewport_size({"width": 360, "height": 740})
    page.goto(page.url + address_part)
    if address_part:
        page.wait_for_selector("#reading", state="hidden")
    assert page.evaluate("document.documentElement.scrollWidth") == 360
    low = page.evaluate("""[...document.querySelectorAll('button, .main, .bar a, .samples a, .back')]
        .filter(e => e.offsetHeight && e.offsetHeight < 44).map(e => e.textContent)""")
    assert low == []
    smallest = page.evaluate("Math.min(...[...document.querySelectorAll('body *')].map(e => parseFloat(getComputedStyle(e).fontSize)))")
    assert smallest >= 14
