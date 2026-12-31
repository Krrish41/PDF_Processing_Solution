# PDF outline

Finds the title and the headings of a PDF, with level and page number, also if the file has no bookmarks.

**[Open a PDF in the browser](https://krrish41.github.io/PDF_Processing_Solution/)**. The page reads it on your computer and uploads nothing.

![A page of a NIST guide under a strip of light. Its headings are cut out and fly into the outline on the right](docs/page.jpg)

It is for everyone who searches, splits or indexes PDFs and needs their structure. It began as an entry for round 1A of the Adobe India Hackathon 2025. The engine was written anew in December 2026.

## Use it

With Docker, without a network:

```bash
docker build -t pdf-outline .
docker run --rm --network none -v "$PWD/input:/app/input:ro" -v "$PWD/output:/app/output" pdf-outline
```

With Python 3.12 or newer, for one file or a folder:

```bash
pip install https://github.com/Krrish41/PDF_Processing_Solution/archive/main.zip
pdf-outline report.pdf output
```

Each PDF gets a JSON file. `--password` opens encrypted ones.

```json
{
  "title": "Zero Trust Architecture",
  "outline": [
    { "level": "H1", "text": "1 Introduction", "page": 10 },
    { "level": "H2", "text": "1.2 Structure of This Document", "page": 11 }
  ]
}
```

## How it finds headings

A PDF holds letters with position, size and font, but no headings. The engine measures which size, weight and font the running text has. Lines that are larger, bolder or set apart, or that carry a number such as 3.1, become candidates. Page headers, tables, captions, contents pages and glossaries are taken out. The level comes from the numbering where it runs through the document, and from the size elsewhere. It reads two columns, and Hindi and Japanese too.

## How well it works

Compared with the bookmarks that the authors put into their files, last run on 2027-01-01:

| Documents | Headings | Found | Found with the right level | Reported headings that are bookmarks |
| :--- | ---: | ---: | ---: | ---: |
| 8 it had never seen, first run | 706 | 95% | 94% | 74% |
| The same 8 after four more rules | 706 | 98% | 96% | 79% |
| 25 used to write the rules | 1452 | 98% | 97% | 80% |

![The first row as strips of paper, one for each heading: 672 yellow ones were found, 34 hollow ones were missed](docs/first-test.jpg)

The first row is the one to expect for a new document. The last column counts headings without a bookmark, such as Abstract, as wrong, and also real mistakes, such as a line of a title page. `python scripts/score.py --real held-out` and `--real dev` load the documents and print the result for each one.

## Speed and memory

50 pages take 0.7 to 1.9 seconds and at most 27 MB of memory. That is the median of five runs for each of ten kinds of generated PDF, with the start of the container, on a laptop with an Intel i7-12700H on 2026-12-31. The container had 200 MB, four processors and no network. The slowest single run took 2.5 seconds, the hackathon allowed 10. `python scripts/benchmark.py` repeats it.

## Tests

```bash
pip install ".[dev,page]"
playwright install chromium
python scripts/build_site.py
IMAGE=pdf-outline pytest
```

## What it can't do

- Text in pictures is not recognized, so a scan gives no outline.
- Text that stands on its side is skipped.
- A heading that looks like the running text and has no number is not found.

[Section ranking](https://github.com/Krrish41/adobe_1b) builds on this package and finds the sections in a set of PDFs that help with a task.

## License

[MIT](LICENSE). The web page also contains Pyodide (MPL-2.0), pypdfium2 with PDFium (BSD-3-Clause, Apache-2.0), three.js (MIT) and the fonts Source Sans 3 and Archivo (OFL-1.1). NIST SP 800-207 is a sample document.
