"""Measures time and highest memory of the container on generated PDFs of 50 pages.

docker build -t pdf-outline .
python scripts/benchmark.py [--image pdf-outline] [--pages 50] [--runs 5] [--memory 200m]

Each run is a container of its own, without network. The time includes starting it. The memory is the
highest resident size of the process (VmHWM), shared libraries included.
"""

import argparse
import json
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

import pypdfium2 as pdfium

from sample_documents import KINDS

RUN = r"""
import re, sys
from pdf_outline.cli import main
code = main()
print(re.search(r"VmHWM:\s+(\d+)", open("/proc/self/status").read())[1])
sys.exit(code)
"""


def run_once(image, folder, memory, cpus):
    command = [
        "docker", "run", "--rm", "--network", "none", "--cpus", str(cpus),
        "--memory", memory, "--memory-swap", memory,
        "-v", f"{folder}:/app/input:ro", "--entrypoint", "python",
        image, "-c", RUN, "/app/input", "/app/output",
    ]
    start = time.perf_counter()
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
    seconds = time.perf_counter() - start
    if result.returncode:
        sys.exit(f"benchmark.py: exit code {result.returncode} (137 means out of memory)\n{result.stderr}")
    return seconds, int(result.stdout.split()[-1]) / 1024


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--image", default="pdf-outline")
    parser.add_argument("--pages", type=int, default=50)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--memory", default="200m")
    parser.add_argument("--cpus", type=int, default=4)
    parser.add_argument("--pdf", type=Path, action="append", default=[], help="measure this file as well")
    parser.add_argument("--json", type=Path, help="write the numbers to this file")
    options = parser.parse_args()

    rows = []
    print(f"{'document':26}{'pages':>6}{'characters':>12}{'median s':>10}{'min-max s':>13}{'memory MB':>11}")
    with tempfile.TemporaryDirectory() as temporary:
        documents = [(name, make(options.pages)[0]) for name, make in KINDS.items()]
        documents += [(path.stem, path.read_bytes()) for path in options.pdf]
        for name, content in documents:
            folder = Path(temporary) / name
            folder.mkdir()
            (folder / "document.pdf").write_bytes(content)
            pdf = pdfium.PdfDocument(content)
            characters = sum(page.get_textpage().count_chars() for page in pdf)
            runs = [run_once(options.image, folder, options.memory, options.cpus) for _ in range(options.runs)]
            seconds = [run[0] for run in runs]
            row = {
                "document": name,
                "pages": len(pdf),
                "characters": characters,
                "seconds_median": round(statistics.median(seconds), 2),
                "seconds_min": round(min(seconds), 2),
                "seconds_max": round(max(seconds), 2),
                "memory_mb": round(max(run[1] for run in runs)),
            }
            rows.append(row)
            spread = f"{row['seconds_min']}-{row['seconds_max']}"
            print(f"{name:26}{len(pdf):6}{characters:12,}{row['seconds_median']:10.2f}{spread:>13}{row['memory_mb']:11}", flush=True)

    about = {
        "date": date.today().isoformat(),
        "processor": platform.processor(),
        "limits": {"memory": options.memory, "cpus": options.cpus, "network": "none"},
        "runs": options.runs,
        "documents": rows,
    }
    if options.json:
        options.json.write_text(json.dumps(about, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
