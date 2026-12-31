"""Compares found outlines with known ones and prints precision and recall per heading level.

python scripts/score.py                      the generated documents
python scripts/score.py --real dev           public documents, against the bookmarks of their authors or, for
                                             three papers in two columns, against hand-made labels
python scripts/score.py --real held-out      the same for documents that were chosen after the rules were written.
                                             The first look at them was with the rules of commit e763f92. Some
                                             rules came later: for small capitals, for captions such as D-1, for
                                             chapters with Roman numbers and for headings in italics.
Add --verbose for each heading that is missing or too much, and --json FILE to save each expected heading.
"""

import argparse
import hashlib
import json
import re
import sys
import urllib.request
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pypdfium2 as pdfium

from pdf_outline import extract_outline
from sample_documents import KINDS

LEVELS = ["H1", "H2", "H3", "H4"]
CACHE = Path(__file__).parent.parent / ".cache" / "documents"
REAL = {
    "dev": {
        "NIST CSWP 29": (
            "https://nvlpubs.nist.gov/nistpubs/CSWP/NIST.CSWP.29.pdf",
            "3c31f46fee98cac0c4323453e5109291a213b4de7fef8c058af9bf67f717433c",
        ),
        "NIST SP 800-207": (
            "https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-207.pdf",
            "0290d6ece24874287316f4bf430fef770aa4ec08a2227c8f2c1e5b2ff975e03d",
        ),
        "NIST FIPS 203": (
            "https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.203.pdf",
            "fe1f12f32a7e44ec9fdebbf400cda843a40b506dee676725234dc6f7923b6cac",
        ),
        "arXiv 2005.14165v4": (
            "https://arxiv.org/pdf/2005.14165v4",
            "97fd272f1fdfc18677462d0292f5fbf26ca86b4d1b485c2dba03269b643a0e83",
        ),
        "arXiv 1703.03400v3": (
            "https://arxiv.org/pdf/1703.03400v3",
            "36e2130943089066456dc94b4af177f224a64506710a11dd35dd68b47a3acf5a",
        ),
        "NIST AI 100-1": (
            "https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.100-1.pdf",
            "7576edb531d9848825814ee88e28b1795d3a84b435b4b797d3670eafdc4a89f1",
        ),
        "NIST SP 800-190": (
            "https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-190.pdf",
            "0ebad52c4a3aba971b3a707b056e57238d1c4ad8f212dffd461ff9f5fed1bdb6",
        ),
        "NIST SP 800-218": (
            "https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-218.pdf",
            "617746e553a9e2da49bfbd4eef0dfc3094758a39b869314e4173ac36605cde22",
        ),
        "NIST SP 800-61r3": (
            "https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-61r3.pdf",
            "e5593d6bb85daecec7e8d9549400c7b3473bcc3f06e469c82218073afa7fba2d",
        ),
        "arXiv 1706.03762v7": (
            "https://arxiv.org/pdf/1706.03762v7",
            "bdfaa68d8984f0dc02beaca527b76f207d99b666d31d1da728ee0728182df697",
        ),
        "arXiv 1910.10683v4": (
            "https://arxiv.org/pdf/1910.10683v4",
            "ad07e47cedf437a4156419ce5d3076e08a3e59bbfd6dac7cc53df1009cdcbe7f",
        ),
        "arXiv 1512.03385v1": (
            "https://arxiv.org/pdf/1512.03385v1",
            "1e0651b6810ecba34a3dbc5b5b0209226f889004607c1f203540a48d64e5a93a",
        ),
        "NIST SP 800-63-4": (
            "https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-63-4.pdf",
            "2f5b107de218a0fc3fe7f7e91b2ece5babb001eda5745b7c568a3cc876002f2d",
        ),
        "NIST AI 600-1": (
            "https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.600-1.pdf",
            "6e73620ab6b64e90ef2c04bf0e0d6246185a2f4b1b13cab0df494496cff89b6a",
        ),
        "RFC 9112": (
            "https://www.rfc-editor.org/rfc/rfc9112.pdf",
            "b260bba790c2da55a7e0795f356fcd9b70743686c55250f0ef1cc993c4d1abac",
        ),
        "arXiv 2203.02155v1": (
            "https://arxiv.org/pdf/2203.02155v1",
            "c1984bb50a5b90fddb895fdc3a0f72e5bc977148c9f63ef6040cbe7a3e1f0d98",
        ),
        "ACL 2020.acl-main.703": (
            "https://aclanthology.org/2020.acl-main.703.pdf",
            "3562c723fe7bebb8b362533122b3ca5c065037c8e8d67460654cf3740652bb59",
        ),
        "NIST SP 800-171r3": (
            "https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-171r3.pdf",
            "3e4631df8b5d61f40a6e542b52779ef30ddbbfff31e09214fa94ad6e6f5e6d08",
        ),
        "NIST AI 100-2e2025": (
            "https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.100-2e2025.pdf",
            "4811fb6ad73f9c9121843ab77e029b5adc6f2c86d33c2fc5b2099ef133847646",
        ),
        "NIST FIPS 204": (
            "https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.204.pdf",
            "57239b9f84c03227eda3ca0991204dc7764c79af9ce2e6824eda774918d46b6b",
        ),
        "RFC 9110": (
            "https://www.rfc-editor.org/rfc/rfc9110.pdf",
            "60b30efa1048900833d1758440247fe8ac85a3134f2327388dcb24e07d814c89",
        ),
        "RFC 9293": (
            "https://www.rfc-editor.org/rfc/rfc9293.pdf",
            "8a941db70b484c13f684c0814292a844305fb8355ac54538d397dbf0db0c7ffa",
        ),
        "arXiv 2108.07258v3": (
            "https://arxiv.org/pdf/2108.07258v3",
            "05e867e3c710a3b0c0e13eb372d013c3511f2ee114bace5ca5c402d6341e92dd",
        ),
        "arXiv 2204.02311v5": (
            "https://arxiv.org/pdf/2204.02311v5",
            "1e88f1f3027cd1abecb1713c1c08a89137c7730582549ec7ca78ca329f3f975d",
        ),
        "arXiv 2212.08073v1": (
            "https://arxiv.org/pdf/2212.08073v1",
            "9a456a07ad346e3372f9867d346f69f5b0f68b4c65f060aca0b8a13fa9d98e83",
        ),
    },
    "held-out": {
        "NIST SP 800-37r2": (
            "https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-37r2.pdf",
            "4f75e1136bb905a654f1bcd9eefefb4108f47597276ee5eec0688f6d96f6a01d",
        ),
        "NIST SP 800-30r1": (
            "https://nvlpubs.nist.gov/nistpubs/Legacy/SP/nistspecialpublication800-30r1.pdf",
            "f214087f0bdb35932a28c16eb93932a33c67a6edfb5e6f1638866bd201c98e04",
        ),
        "NIST FIPS 205": (
            "https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.205.pdf",
            "8ef34228276f3386d23cb0da8c14592b8cfb0db3358016bba64df7a004f8d13d",
        ),
        "NIST SP 800-63B-4": (
            "https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-63B-4.pdf",
            "d9ab89576b5ae2cfb3ba37781110788dea27a85a5079496dbfc1a79834670afd",
        ),
        "RFC 9000": (
            "https://www.rfc-editor.org/rfc/rfc9000.pdf",
            "24f411581702fea968f554264a629a80aa5a03a2a959733063391575256edcc7",
        ),
        "RFC 9420": (
            "https://www.rfc-editor.org/rfc/rfc9420.pdf",
            "48ce2af8fb34c3c3b4f68599a64ebcb63c742c3966cc34b7c2d506303038e5a0",
        ),
        "arXiv 2307.09288v2": (
            "https://arxiv.org/pdf/2307.09288v2",
            "1df284ce95f783002074bfe8f21d47c646b396ceb1736ea3ec0ea212fc070d91",
        ),
        "arXiv 2303.18223v16": (
            "https://arxiv.org/pdf/2303.18223v16",
            "641410ae1454ff9f849ac430b41a57f0772cca7079ac5fbaf0c2d35df450e4a7",
        ),
        "arXiv 2010.11929v2": (
            "https://arxiv.org/pdf/2010.11929v2",
            "8ce7b83971a14508ca711a27c875c9b6914c4f6767cf3150fb1ca6c07aa056d6",
        ),
    },
}


def comparable(text):
    text = re.sub(r"^((chapter|section|part|appendix)\s+)?(\d+(\.\d+)*|[A-Z](\.\d+)*|[IVX]+)[.):—–\s-]+", "", text.strip(), flags=re.IGNORECASE)
    return "".join(char for char in text.casefold() if char.isalnum())


def compare(expected, found):
    """Match headings by text and page. Return counts per level, and what is missing or too much."""
    counts = {level: Counter() for level in LEVELS}
    open_headings = [(comparable(h["text"]), h["page"], h["level"], h["text"]) for h in found]
    missing = []
    for heading in expected:
        key = comparable(heading["text"])
        match = next((h for h in open_headings if h[0] == key and abs(h[1] - heading["page"]) <= 1), None)
        counts[heading["level"]]["expected"] += 1
        if match is None:
            missing.append(heading)
            continue
        open_headings.remove(match)
        counts[heading["level"]]["found"] += 1
        counts[match[2]]["right text"] += 1
        counts[heading["level"]]["right level"] += match[2] == heading["level"]
    for _, _, level, _ in open_headings:
        counts[level]["extra"] += 1
    return counts, missing, open_headings


def bookmarks(path):
    """The author's bookmarks as an outline. A first one that stands above nearly all others, or alone on page 1, is the title."""
    document = pdfium.PdfDocument(path)
    entries = []
    for mark in document.get_toc():
        target = mark.get_dest()
        page = target.get_index() if target else None
        if page is not None:
            entries.append([mark.level, " ".join(mark.get_title().split()), page + 1])
    for index, (level, _, page) in enumerate(entries[:3]):
        end = next((i for i, entry in enumerate(entries[index + 1:], index + 1) if entry[0] <= level), len(entries))
        if end - index > 0.8 * len(entries) or (index == 0 and page == 1 and entries[1][2] > 1):
            entries = [[level - 1, text, page] for level, text, page in entries[index + 1:end]] + entries[end:]
            break
    return [{"level": f"H{level + 1}", "text": text, "page": page} for level, text, page in entries if level < len(LEVELS)]


def download(name, url, digest):
    path = CACHE / f"{digest[:16]}.pdf"
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=60) as answer:
            content = answer.read()
        if hashlib.sha256(content).hexdigest() != digest:
            sys.exit(f"score.py: {url} has changed since the reference was written")
        path.write_bytes(content)
    return path


def ratio(part, whole):
    return f"{part / whole:6.0%}" if whole else "     -"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--real", choices=REAL)
    parser.add_argument("--pages", type=int, default=12, help="length of the generated documents")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--json", type=Path, metavar="FILE")
    options = parser.parse_args()

    documents = []
    if options.real:
        labels = json.loads((Path(__file__).parent / "hand-labels.json").read_text(encoding="utf-8"))
        for name, (url, digest) in REAL[options.real].items():
            path = download(name, url, digest)
            expected = labels.get(name) or bookmarks(path)
            if sum(len(heading["text"]) > 200 for heading in expected) > 0.1 * len(expected):
                print(f"{name}: not counted, its bookmarks hold whole paragraphs")
                continue
            documents.append((name, path, expected, None))
    else:
        for name, make in KINDS.items():
            content, expected = make(options.pages)
            documents.append((name, content, expected["outline"], expected["title"]))

    total = {level: Counter() for level in LEVELS}
    titles = Counter()
    saved = []
    print(f"{'document':28}{'expected':>9}{'found':>7}{'extra':>7}{'level right':>13}  title")
    with ProcessPoolExecutor(4) as pool:
        outlines = list(pool.map(extract_outline, [source for _, source, _, _ in documents]))
    for (name, _, expected, title), document in zip(documents, outlines):
        found = document.headings
        if options.real:
            # Many authors bookmark only the upper levels. What is deeper can't be judged.
            deepest = max(heading["level"] for heading in expected)
            found = [heading for heading in found if heading["level"] <= deepest]
        counts, missing, extra = compare(expected, found)
        for level in LEVELS:
            total[level].update(counts[level])
        saved.append({
            "name": name,
            "pages": document.pages,
            "headings": [[h["page"], int(h["level"][1]), h["text"], int(not any(h is other for other in missing))] for h in expected],
        })
        whole = sum(counts.values(), Counter())
        verdict = "-"
        if title is not None:
            verdict = "right" if document.title == title else f"wrong: {document.title!r}"
            titles[verdict == "right"] += 1
        print(f"{name:28}{whole['expected']:9}{whole['found']:7}{whole['extra']:7}{whole['right level']:13}  {verdict}")
        if options.verbose:
            for heading in missing:
                print(f"    missing {heading['level']} p{heading['page']} {heading['text']}")
            for _, page, level, text in extra:
                print(f"    extra   {level} p{page} {text}")

    print(f"\n{'level':8}{'expected':>9}{'precision':>11}{'recall':>8}   counted only if text, page and level are right")
    for level in [*LEVELS, "all"]:
        count = total[level] if level != "all" else sum(total.values(), Counter())
        given = count["right text"] + count["extra"]
        print(f"{level:8}{count['expected']:9}{ratio(count['right level'], given):>11}{ratio(count['right level'], count['expected']):>8}")
    count = sum(total.values(), Counter())
    print(f"{'any level':8} {count['expected']:7}{ratio(count['found'], count['right text'] + count['extra']):>11}{ratio(count['found'], count['expected']):>8}")
    if titles:
        print(f"titles: {titles[True]} of {titles.total()} right")
    if options.json:
        options.json.write_text(json.dumps(saved, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
