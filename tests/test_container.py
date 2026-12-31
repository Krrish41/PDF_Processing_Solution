"""Runs the built image without network and with 200 MB of memory.

docker build -t pdf-outline . && IMAGE=pdf-outline pytest tests/test_container.py
"""

import json
import os
import subprocess

import pytest

import sample_documents

IMAGE = os.environ.get("IMAGE")
pytestmark = pytest.mark.skipif(not IMAGE, reason="needs the name of a built image in IMAGE")


def run(folder, output):
    limits = ["--network", "none", "--memory", "200m", "--memory-swap", "200m"]
    volumes = ["-v", f"{folder}:/app/input:ro", "-v", f"{output}:/app/output"]
    return subprocess.run(["docker", "run", "--rm", *limits, *volumes, IMAGE], capture_output=True, text=True, encoding="utf-8")


def test_all_kinds_of_documents_without_network(tmp_path):
    folder, output = tmp_path / "input", tmp_path / "output"
    folder.mkdir()
    output.mkdir()
    output.chmod(0o777)
    expected = {}
    for name, make in sample_documents.KINDS.items():
        content, expected[name] = make(50)
        (folder / f"{name}.pdf").write_bytes(content)

    result = run(folder, output)

    assert result.returncode == 0, result.stderr
    found = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in output.glob("*.json")}
    assert found == expected


def test_broken_file_gives_an_exit_code_and_its_name(tmp_path):
    folder, output = tmp_path / "input", tmp_path / "output"
    folder.mkdir()
    output.mkdir()
    (folder / "broken.pdf").write_bytes(b"not a PDF at all")

    result = run(folder, output)

    assert result.returncode == 1
    assert "broken.pdf" in result.stderr
