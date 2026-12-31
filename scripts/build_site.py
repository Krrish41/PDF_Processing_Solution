"""Builds the web page into _site: page, samples, engine, and the Python that runs it in the browser.

python scripts/build_site.py [--serve 5360]

Needs the packages of the "dev" extra. Pyodide and PDFium are downloaded once into .cache/ and checked.
"""

import argparse
import functools
import hashlib
import http.server
import shutil
import tarfile
import urllib.request
import zipfile
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageChops, ImageDraw

import sample_documents
from pdf_outline import extract_outline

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
PREVIEW_PAGE = 20
MARKER = "#ffe04a"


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


def add_engine(folder):
    folder.mkdir()
    with tarfile.open(download(*PYODIDE)) as package:
        for name in PYODIDE_FILES:
            (folder / name).write_bytes(package.extractfile(f"package/{name}").read())
    shutil.copy(download(*PDFIUM), folder)
    with zipfile.ZipFile(folder / "pdf-outline.zip", "w", zipfile.ZIP_DEFLATED) as packed:
        packed.write(SITE / "browser.py", "browser.py")
        for path in sorted((ROOT / "src" / "pdf_outline").glob("*.py")):
            packed.write(path, f"pdf_outline/{path.name}")


def add_samples(folder):
    samples = {
        "two-columns": sample_documents.two_columns(8)[0],
        "scanned": sample_documents.scanned(2)[0],
        "encrypted": sample_documents.encrypted("wells")[0],
    }
    for name, content in samples.items():
        (folder / f"{name}.pdf").write_bytes(content)
    shutil.copy(ROOT / "tests" / "documents" / "hindi.pdf", folder)


def draw_preview(pdf, target):
    """The picture on the start page: one page with the headings that the engine found."""
    found = extract_outline(pdf)
    scale = 1.5
    picture = pdfium.PdfDocument(pdf)[PREVIEW_PAGE - 1].render(scale=scale).to_pil().convert("RGB")
    marks = Image.new("RGB", picture.size, "white")
    for heading, box in zip(found.headings, found.boxes):
        if heading["page"] == PREVIEW_PAGE:
            ImageDraw.Draw(marks).rectangle([value * scale for value in box], fill=MARKER)
    ImageChops.multiply(picture, marks).quantize(64).save(target, optimize=True)


def build(target):
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(SITE, target, ignore=shutil.ignore_patterns("browser.py"))
    add_engine(target / "engine")
    add_samples(target / "samples")
    draw_preview(SITE / "samples" / "nist-sp-800-207.pdf", target / "preview.png")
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
