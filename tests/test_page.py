"""Uses the built web page in a real browser.

pip install playwright && playwright install chromium
python scripts/build_site.py && pytest tests/test_page.py
BROWSER_CHANNEL=msedge takes an installed browser instead of the downloaded one.

Most tests ask for reduced motion, so that nothing has to be waited for. The show has its own tests.
"""

import functools
import http.server
import io
import json
import os
import threading
from pathlib import Path

import pytest
from PIL import Image

import sample_documents
from pdf_outline import extract_outline

playwright_api = pytest.importorskip("playwright.sync_api")
SITE = Path(__file__).parent.parent / "_site"
pytestmark = pytest.mark.skipif(not SITE.exists(), reason="needs python scripts/build_site.py")
WAIT = 180_000  # Python takes a minute to start on a computer that is busy with other things
GUIDE = SITE.parent / "site" / "samples" / "nist-sp-800-207.pdf"
# Some headings are in the outline while others are still on their way
SOME_LANDED = "#outline:has(li:not(.waiting)):has(.waiting)"
SAVES_DATA = "Object.defineProperty(navigator, 'connection', { value: { saveData: true } });"
DONE = "#outline-view:not([hidden]) >> text=/headings? on/"
# Graphics without a graphics card, the same on every computer. They are slow, and the watchdog would end them.
SOFTWARE_GRAPHICS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--disable-gpu-watchdog"]
# With them the page rests. The tests of the show pretend that there is a card. They look at the outline and not at the
# picture, so nothing is drawn: the processor could not keep up. The other tests draw everything.
PRETEND_A_CARD = """
    const real = WebGL2RenderingContext.prototype.getParameter;
    WebGL2RenderingContext.prototype.getParameter = function (key) { return key === 0x9246 ? "A graphics card" : real.call(this, key); };
    for (const name of ["readPixels", "drawElements", "drawArrays"]) WebGL2RenderingContext.prototype[name] = () => {};
"""
FROM_THE_BROWSER = ("GPU stall due to ReadPixels", "glBlitFramebuffer: Blit feedback loop")  # about its own copies, the page calls neither


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


class PatientServer(http.server.ThreadingHTTPServer):
    request_queue_size = 64  # the page asks for eight pictures at once. With the usual 5, some are refused while Python is busy


@pytest.fixture(scope="module")
def address():
    handler = functools.partial(QuietHandler, directory=SITE)
    server = PatientServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("BROWSER_CHANNEL"), args=SOFTWARE_GRAPHICS)
        yield browser
        browser.close()


@pytest.fixture
def open_page(browser, address):
    """Opens the page. The test fails if the browser reports an error or asks another server for something."""
    contexts, problems = [], []

    def note(message):
        if message.type in ("error", "warning") and not any(text in message.text for text in FROM_THE_BROWSER):
            problems.append(message.text)

    def start(part="", *, size=(1280, 800), motion=False, card=True, script=None):
        context = browser.new_context(
            viewport={"width": size[0], "height": size[1]},
            reduced_motion="no-preference" if motion else "reduce",
            permissions=["clipboard-read", "clipboard-write"],
        )
        contexts.append(context)
        page = context.new_page()
        page.set_default_timeout(WAIT)
        page.on("console", note)
        page.on("pageerror", lambda error: problems.append(str(error)))
        page.on("request", lambda request: None if request.url.startswith((address, "blob:")) else problems.append(request.url))
        for code in ([PRETEND_A_CARD] if motion and card else []) + ([script] if script else []):
            page.add_init_script(code)
        page.goto(address + part)
        return page

    yield start
    for context in contexts:
        context.close()
    assert problems == []


@pytest.fixture
def page(open_page):
    page = open_page()
    page.wait_for_selector(DONE)
    return page


def choose(page, name, content):
    page.set_input_files("#file", {"name": name, "mimeType": "application/pdf", "buffer": content})


def wait_for_result(page, name):
    page.wait_for_selector(f"#file-name:text('{name}')")
    page.wait_for_selector("#stage[data-page]")


def outline_of(page):
    page.click("#copy")
    page.wait_for_selector("text=Copied")
    return json.loads(page.evaluate("navigator.clipboard.readText()"))


def yellow_share(page):
    """How much of the sheet on the desk is marked."""
    page.wait_for_timeout(300)
    picture = Image.open(io.BytesIO(page.screenshot(clip=page.locator("#place").bounding_box()))).convert("RGB")
    colors = picture.getcolors(maxcolors=picture.width * picture.height)
    marked = sum(count for count, (red, green, blue) in colors if red > 150 and green > 0.7 * red and blue < 0.5 * red)
    return marked / (picture.width * picture.height)


def test_start_page_shows_what_the_engine_finds_in_the_guide(page):
    expected = extract_outline(GUIDE).as_json()
    assert outline_of(page) == expected
    assert page.locator("#outline li").count() == len(expected["outline"])
    with page.expect_download() as download:
        page.click("#download")
    assert download.value.suggested_filename == "NIST SP 800-207, Zero Trust Architecture.json"
    assert json.loads(download.value.path().read_text(encoding="utf-8")) == expected
    assert yellow_share(page) > 0.005


def test_headings_land_from_the_first_to_the_last(open_page):
    headings = extract_outline(GUIDE).headings
    total = len(headings)
    page = open_page(motion=True)
    page.wait_for_selector(f"#page-number:text('Page {headings[0]['page']} of 59')")
    page.wait_for_selector(SOME_LANDED)
    while page.locator("#outline .waiting").count():
        landed = page.eval_on_selector_all("#outline li", "entries => entries.map(entry => !entry.classList.contains('waiting'))")
        assert landed == sorted(landed, reverse=True)
        page.wait_for_timeout(200)
    page.wait_for_selector(f"text={total} headings on 59 pages")
    assert page.locator("#outline .waiting").count() == 0
    page.click("text=Play again")
    page.wait_for_selector("#outline .waiting", state="attached")


def test_page_rests_if_the_processor_has_to_draw(open_page):
    page = open_page(motion=True, card=False)
    page.wait_for_selector("#stage[data-page='37']")
    assert page.locator("#outline .waiting").count() == 0
    assert page.locator("#again").is_hidden()
    assert yellow_share(page) > 0.005


def test_show_goes_on_in_a_covered_window(open_page):
    page = open_page(motion=True, script="window.requestAnimationFrame = (step) => setTimeout(() => step(performance.now()), 1000);")
    page.wait_for_selector(SOME_LANDED)


def test_scrolling_ends_the_show_and_measures_the_lines(open_page):
    page = open_page(motion=True)
    page.wait_for_selector("#outline .waiting", state="attached")
    page.evaluate("scrollTo(0, innerHeight * 1.6)")
    page.wait_for_selector("#stage[data-page='37']")
    assert page.locator("#relief h2").is_visible()
    page.wait_for_timeout(1500)
    size = page.viewport_size
    told = set()
    for x in range(size["width"] // 2, size["width"], 40):
        for y in range(80, size["height"], 24):
            page.mouse.move(x, y)
            told.add(page.inner_text("#measured"))
    assert any("5.1 Subversion of ZTA Decision Process" in text and "A heading." in text for text in told)
    assert any("web address" in text for text in told)


def test_reader_is_loaded_ahead_on_a_computer(page):
    while not page.workers:
        page.wait_for_timeout(50)


def test_first_file_waits_for_the_reader_and_says_so(open_page):
    page = open_page(script=SAVES_DATA)
    page.wait_for_selector(DONE)
    page.wait_for_timeout(1000)
    assert page.workers == []
    held = []
    page.route("**/engine/python_stdlib.pack", held.append)
    choose(page, "report.pdf", sample_documents.numbered_report(3)[0])
    page.wait_for_selector("text=Loading the PDF reader, about 10 MB")
    page.wait_for_selector("#reading-bar[value]")
    while not held:
        page.wait_for_timeout(50)
    page.unroute("**/engine/python_stdlib.pack")  # lets it go on
    page.wait_for_selector("text=Starting the PDF reader")
    wait_for_result(page, "report.pdf")


def test_own_pdf_is_read_shown_and_copied(page):
    content, expected = sample_documents.numbered_report(12)
    choose(page, "report.pdf", content)
    wait_for_result(page, "report.pdf")
    assert outline_of(page) == expected
    assert yellow_share(page) > 0.002

    weights = page.eval_on_selector_all("#another, #back", "all => all.map(one => getComputedStyle(one).fontWeight)")
    assert len(weights) == 2 and len(set(weights)) == 1
    page.click("text=Back to the examples")
    page.wait_for_selector("#document-title:text('Zero Trust Architecture')", state="attached")
    assert page.evaluate("Math.abs(document.getElementById('cases').getBoundingClientRect().top)") < 2


def test_own_pdf_gets_the_same_show(open_page):
    page = open_page(motion=True)
    content, expected = sample_documents.numbered_report(12)
    choose(page, "report.pdf", content)
    page.wait_for_selector("#file-name:text('report.pdf')")
    page.wait_for_selector(SOME_LANDED)
    page.wait_for_selector("#stage[data-page]")
    assert page.locator("#outline .waiting").count() == 0
    assert outline_of(page) == expected


def test_click_on_a_heading_shows_its_page(open_page):
    page = open_page("#two-columns")
    wait_for_result(page, "two-columns.pdf")
    entry = page.locator("#outline button").last
    entry.click()
    page.wait_for_selector(f"#stage[data-page='{entry.locator('.page').inner_text()}']")
    assert page.locator("#outline button[aria-current]").count() == 1
    assert yellow_share(page) > 0.002
    page.click("#previous")
    page.wait_for_selector("#page-number:text('Page 7 of 8')")


@pytest.mark.parametrize("width", [1024, 1440, 1920])
def test_parts_of_the_first_screen_do_not_touch(open_page, width):
    page = open_page(size=(width, 800))
    page.wait_for_selector(DONE)
    button, outline = page.locator("#next").bounding_box(), page.locator("#outline-view").bounding_box()
    assert page.locator(".lead").bounding_box()["x"] < page.locator("#previous").bounding_box()["x"]
    ends = page.eval_on_selector_all("#headline span", "spans => spans.map(span => { const text = document.createRange(); text.selectNodeContents(span); return text.getBoundingClientRect().right; })")
    assert max(ends) < page.locator("#place").bounding_box()["x"]
    assert button["x"] + button["width"] < outline["x"]
    assert outline["x"] + outline["width"] <= width
    heights = page.eval_on_selector_all(".front .main, .front .plain", "buttons => buttons.filter(button => button.offsetHeight).map(button => button.offsetHeight)")
    assert len(heights) == 5 and len(set(heights)) == 1


def test_encrypted_pdf_asks_for_its_password(page):
    page.click("text=Encrypted")
    page.wait_for_selector("#password")  # a click that has to wait would scroll the page to and fro
    page.click("text=Open the PDF")
    assert page.inner_text("#password-problem") == "Type the password of this PDF."
    assert page.get_attribute("#password", "aria-invalid") == "true"
    assert page.evaluate("document.activeElement.id") == "password"
    page.keyboard.type("wrong")
    assert page.is_hidden("#password-problem")
    assert page.get_attribute("#password", "aria-invalid") is None
    page.click("text=Open the PDF")
    page.wait_for_selector("#password-problem:text(\"This password doesn't open encrypted.pdf.\")")
    page.fill("#password", "wells")
    page.keyboard.press("Enter")
    page.wait_for_selector("text=Confidential Well Report")


def test_scan_is_explained(page):
    page.locator("text=A scan").scroll_into_view_if_needed()
    label = page.locator("text=A scan").bounding_box()
    page.mouse.move(label["x"] + 40, label["y"] + 90)
    page.mouse.move(label["x"] + 40, label["y"] + 50, steps=8)  # the lower edge of the card, which moves away from under the pointer
    page.mouse.down()
    page.mouse.up()
    page.wait_for_selector("text=this is probably a scan")
    assert page.locator("#outline-view").is_hidden()


def test_no_file_has_an_ending_that_download_managers_take():
    assert not [path.name for path in SITE.rglob("*") if path.suffix in (".bin", ".pdf", ".zip")]


def test_sample_that_a_download_manager_took_is_named(page):
    page.route("**/samples/*", lambda route: route.fulfill(status=204))
    page.click("text=Encrypted")
    page.wait_for_selector("text=encrypted.pdf could not be loaded")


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
    wait_for_result(page, "short.pdf")


def test_works_without_webgl(open_page):
    page = open_page(script="""
        const real = HTMLCanvasElement.prototype.getContext;
        HTMLCanvasElement.prototype.getContext = function (kind, ...rest) { return kind.startsWith("webgl") ? null : real.call(this, kind, ...rest); };
    """)
    page.wait_for_selector(DONE)
    assert yellow_share(page) > 0.01
    choose(page, "report.pdf", sample_documents.numbered_report(5)[0])
    wait_for_result(page, "report.pdf")
    assert yellow_share(page) > 0.005


def test_field_of_headings_tells_what_was_found(page):
    documents = json.loads((SITE / "first-look.json").read_text(encoding="utf-8"))
    found = [heading[3] for document in documents for heading in document["headings"]]
    assert f"{sum(found)} of {len(found)} headings" in page.inner_text("#proof h2")
    page.locator("#strips").scroll_into_view_if_needed()
    page.wait_for_selector("#strips[style*=height]")
    page.focus("#strips")
    page.keyboard.press("ArrowRight")
    page.wait_for_selector("#strip strong")
    assert documents[0]["headings"][0][2] in page.inner_text("#strip")


@pytest.mark.parametrize("part", ["", "#two-columns", "#encrypted", "#scanned"])
def test_phone_shows_everything_without_scrolling_sideways(open_page, part):
    page = open_page(part, size=(360, 740))
    page.wait_for_selector({"": "#stage[data-page]", "#encrypted": "#password"}.get(part, "#result"))
    assert page.evaluate("document.documentElement.scrollWidth") == 360
    low = page.evaluate("""[...document.querySelectorAll('button, .main, .bar a, .fan a')]
        .filter(e => e.offsetHeight && e.offsetHeight < 44).map(e => e.textContent)""")
    assert low == []
    smallest = page.evaluate("Math.min(...[...document.querySelectorAll('body *')].map(e => parseFloat(getComputedStyle(e).fontSize)))")
    assert smallest >= 14
