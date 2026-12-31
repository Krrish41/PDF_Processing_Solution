"""Command line: outlines of all PDFs in a folder, one JSON file each."""

import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import PdfError, extract_outline


def main(arguments=None):
    parser = argparse.ArgumentParser(prog="pdf-outline", description="Write the title and the headings of PDFs as JSON.")
    parser.add_argument("input", type=Path, help="a PDF, or a folder with PDFs")
    parser.add_argument("output", type=Path, help="folder for the JSON files, one for each PDF")
    parser.add_argument("--password", help="for encrypted PDFs")
    options = parser.parse_args(arguments)

    if options.input.is_dir():
        files = sorted(path for path in options.input.iterdir() if path.suffix.lower() == ".pdf")
    else:
        files = [options.input]
    if not files:
        print(f"pdf-outline: no PDF in {options.input}", file=sys.stderr)
        return 1

    options.output.mkdir(parents=True, exist_ok=True)
    failed = 0
    for path in files:
        start = time.perf_counter()
        try:
            document = extract_outline(path, options.password)
        except (PdfError, OSError) as error:
            print(f"{path.name}: {error}", file=sys.stderr)
            failed += 1
            continue
        _write(options.output / f"{path.stem}.json", document.as_json())
        seconds = time.perf_counter() - start
        print(f"{path.name}: {len(document.headings)} headings, {document.pages} pages, {seconds:.2f} s")
        if document.pages_without_text:
            count = len(document.pages_without_text)
            print(f"{path.name}: {count} of {document.pages} pages have no text layer, they may be scans", file=sys.stderr)
    return 1 if failed else 0


def _write(path, outline):
    part = path.with_suffix(".part")
    part.write_text(json.dumps(outline, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(part, path)
