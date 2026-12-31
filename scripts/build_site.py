"""Builds the web page into _site: page, samples, engine, and the Python that runs it in the browser.

python scripts/build_site.py [--serve 5360]

Needs the packages of the "dev" extra. Pyodide and PDFium are downloaded once into .cache/ and checked.

Download managers take files that end in .bin, .zip or .pdf away from the page, so no file that it loads ends like that.
"""

import argparse
import compileall
import functools
import hashlib
import http.server
import json
import py_compile
import re
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageChops, ImageDraw, ImageFilter

import sample_documents
from pdf_outline import extract_outline
from pdf_outline.headings import NUMBERED, _body_style, _without_furniture, outline_of
from pdf_outline.reader import read_pages

ROOT = Path(__file__).parent.parent
SITE = ROOT / "site"
PYODIDE = (
    "https://registry.npmjs.org/pyodide/-/pyodide-314.0.8.tgz",
    "9a52704e0ae5b07aaacb8e4fed9f1658e8024694a078695ea45ac79dee4cefcb",
)
PYODIDE_FILES = ["pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"]
PDFIUM = (
    "https://files.pythonhosted.org/packages/7d/20/0311a18007bf108e23c35ebe4701c580183bc3a870111be162bf917117cd/"
    "pypdfium2-5.16.1-py3-none-pyemscripten_2026_0_wasm32.whl",
    "6ab3e96d6b0607ac50c10a02a28bdd1ed40480fc94c14077aa08b1a6300597aa",
)
OPENING_PAGE = 37  # of the guide on the start page: three headings, one of them white on black
ATLAS = {"columns": 5, "rows": 4}
ATLAS_WIDTH = 360
MARKER = "#ffd43b"


def download(url, sha256):
    path = ROOT / ".cache" / "site" / url.rsplit("/", 1)[1]
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=120) as response:
            path.write_bytes(response.read())
    if hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
        path.unlink()
        raise SystemExit(f"build_site.py: {url} doesn't have the expected checksum")
    return path


# Parts of the Python library that the reader never imports
UNUSED = {
    "_pyio", "_pyrepl", "bdb", "doctest", "ftplib", "html", "http", "idlelib", "imaplib", "mailbox", "multiprocessing", "optparse",
    "pdb", "pickletools", "plistlib", "pstats", "pydoc", "smtplib", "tomllib", "trace", "unittest", "wsgiref", "xml", "xmlrpc",
}


def compile_python(archive):
    """Replace the .py files in a ZIP by compiled ones. Python starts in a third of the time then."""
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        with zipfile.ZipFile(archive) as packed:
            packed.extractall(folder)
        compileall.compile_dir(folder, quiet=1, legacy=True, stripdir=name, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as packed:
            for path in sorted(folder.rglob("*")):
                part = path.relative_to(folder)
                if path.is_file() and path.suffix != ".py" and Path(part.parts[0]).stem not in UNUSED:
                    packed.write(path, part.as_posix())


def add_engine(folder):
    folder.mkdir()
    with tarfile.open(download(*PYODIDE)) as package:
        for name in PYODIDE_FILES:
            (folder / name.replace(".zip", ".pack")).write_bytes(package.extractfile(f"package/{name}").read())
    shutil.copy(download(*PDFIUM), folder)
    with zipfile.ZipFile(folder / "pdf-outline.pack", "w", zipfile.ZIP_DEFLATED) as packed:
        packed.write(SITE / "browser.py", "browser.py")
        for path in sorted((ROOT / "src" / "pdf_outline").glob("*.py")):
            packed.write(path, f"pdf_outline/{path.name}")
    version = json.loads((folder / "pyodide-lock.json").read_text(encoding="utf-8"))["info"]["python"]
    if version.startswith("%d.%d." % sys.version_info[:2]):
        for archive in [*folder.glob("*.pack"), *folder.glob("*.whl")]:
            compile_python(archive)
    else:
        print(f"build_site.py: Pyodide has Python {version}. Built with another version, the page works but starts slower.")


def add_samples(folder):
    samples = {
        "two-columns": sample_documents.two_columns(8)[0],
        "scanned": sample_documents.scanned(2)[0],
        "encrypted": sample_documents.encrypted("wells")[0],
    }
    for name, content in samples.items():
        (folder / f"{name}.pdf").write_bytes(content)
    shutil.copy(ROOT / "tests" / "documents" / "hindi.pdf", folder)


def differences(line, body):
    """What sets a line apart from the running text."""
    found = {
        "larger": line.size > 1.05 * body.size,
        "bold": line.bold and not body.bold,
        "another font": family(line.font) != family(body.font),
        "a number in front": bool(NUMBERED.match(line.text)),
    }
    return [name for name, is_there in found.items() if is_there]


def verdict(line, is_heading, repeated):
    if is_heading:
        return "A heading."
    if repeated:
        return "It returns on page after page, so it is not a heading."
    return "A web address, so it is not a heading." if "://" in line.text else "Not a heading."


def family(font):
    """The name of a font for people: ABCDEF+TimesNewRomanPS-BoldMT is Times New Roman."""
    name = re.split(r"[-, ]", font.split("+")[-1])[0].removesuffix("MT").removesuffix("PS")
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)


def add_show(folder, pdf):
    """The guide as the start page shows it: outline, pictures of all pages, and the measured lines of one page."""
    folder.mkdir()
    pages = list(read_pages(pdf))
    found = outline_of(pages)
    body = _body_style(pages)
    kept = {id(line) for line in _without_furniture(pages, body)[OPENING_PAGE - 1]}
    headings = [box for heading, box in zip(found.headings, found.boxes) if heading["page"] == OPENING_PAGE]
    lines = []
    for line in pages[OPENING_PAGE - 1].lines:
        box = [round(value, 1) for value in (line.x0, line.baseline - line.size, line.x1, line.baseline + 0.3 * line.size)]
        is_heading = any(left - 1 <= box[0] and top - 1 <= box[1] and box[3] <= bottom + 1 for left, top, _, bottom in headings)
        lines.append({
            "box": box, "text": line.text, "size": round(line.size, 1), "bold": line.bold, "font": family(line.font),
            "steps": differences(line, body), "heading": is_heading, "verdict": verdict(line, is_heading, id(line) not in kept),
        })

    document = pdfium.PdfDocument(pdf)
    width, height = document[0].get_size()
    draw(document, OPENING_PAGE, 1300).save(folder / "opening.webp", quality=58, method=6)
    cell = ATLAS_WIDTH, round(ATLAS_WIDTH * height / width)
    each = ATLAS["columns"] * ATLAS["rows"]
    for start in range(0, len(document), each):
        sheet = Image.new("L", (cell[0] * ATLAS["columns"], cell[1] * ATLAS["rows"]), "white")
        for place, index in enumerate(range(start, min(start + each, len(document)))):
            sheet.paste(draw(document, index + 1, cell[0]).resize(cell), (place % ATLAS["columns"] * cell[0], place // ATLAS["columns"] * cell[1]))
        sheet.save(folder / f"pages-{start // each}.webp", quality=45, method=6)
    show = {
        "answer": {
            "json": found.as_json(),
            "boxes": found.boxes,
            "pages": found.pages,
            "pagesWithoutText": found.pages_without_text,
            "sizes": [[page.width, page.height] for page in pages],
        },
        "engineSize": sum(path.stat().st_size for path in (folder.parent / "engine").iterdir() if path.name not in ("pyodide.mjs", "pyodide-lock.json")),
        "opening": OPENING_PAGE,
        "atlas": ATLAS,
        "lines": lines,
    }
    (folder / f"{pdf.stem}.json").write_text(json.dumps(show, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def draw(document, number, width):
    page = document[number - 1]
    return page.render(scale=width / page.get_width()).to_pil().convert("L")


def add_cards(folder, samples):
    """One page of each sample, marked by the engine. The encrypted one stays unreadable."""
    for name, page in {"two-columns": 2, "hindi": 1, "scanned": 1}.items():
        draw_marked(samples / f"{name}.pdf", page, 480 / 612, folder / f"{name}.webp")
    with pdfium.PdfDocument(samples / "encrypted.pdf", password="wells") as document:
        draw(document, 1, 480).filter(ImageFilter.GaussianBlur(9)).save(folder / "encrypted.webp", quality=60)


def draw_marked(pdf, number, scale, target):
    """One page with the headings that the engine found marked in yellow."""
    found = extract_outline(pdf)
    picture = pdfium.PdfDocument(pdf)[number - 1].render(scale=scale).to_pil().convert("RGB")
    marks = Image.new("RGB", picture.size, "white")
    for heading, box in zip(found.headings, found.boxes):
        if heading["page"] == number:
            ImageDraw.Draw(marks).rectangle([value * scale for value in box], fill=MARKER)
    ImageChops.multiply(picture, marks).save(target, quality=70)

def build(target):
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(SITE, target, ignore=shutil.ignore_patterns("browser.py"))
    add_engine(target / "engine")
    add_samples(target / "samples")
    add_show(target / "show", SITE / "samples" / "nist-sp-800-207.pdf")
    add_cards(target / "show", target / "samples")
    for path in (target / "samples").glob("*.pdf"):
        path.rename(path.with_suffix(".sample"))
    files = [path for path in target.rglob("*") if path.is_file()]
    print(f"{len(files)} files, {sum(path.stat().st_size for path in files) / 1e6:.1f} MB in {target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--serve", type=int, metavar="PORT", help="show the page at http://localhost:PORT afterwards")
    options = parser.parse_args()
    build(ROOT / "_site")
    if options.serve:
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=ROOT / "_site")
        http.server.ThreadingHTTPServer(("localhost", options.serve), handler).serve_forever()
