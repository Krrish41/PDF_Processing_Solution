import json

import sample_documents

from pdf_outline.cli import main


def test_folder_gives_one_json_for_each_pdf(tmp_path):
    content, expected = sample_documents.numbered_report(3)
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "Straßen Übersicht.PDF").write_bytes(content)
    (tmp_path / "in" / "notes.txt").write_text("no PDF")

    code = main([str(tmp_path / "in"), str(tmp_path / "out")])

    assert code == 0
    assert [path.name for path in (tmp_path / "out").iterdir()] == ["Straßen Übersicht.json"]
    assert json.loads((tmp_path / "out" / "Straßen Übersicht.json").read_text(encoding="utf-8")) == expected


def test_broken_file_does_not_stop_the_others(tmp_path, capsys):
    content, _ = sample_documents.numbered_report(3)
    (tmp_path / "a-broken.pdf").write_bytes(b"nothing")
    (tmp_path / "b-good.pdf").write_bytes(content)

    code = main([str(tmp_path), str(tmp_path / "out")])

    assert code == 1
    assert [path.name for path in (tmp_path / "out").iterdir()] == ["b-good.json"]
    assert "a-broken.pdf: the file is not a readable PDF" in capsys.readouterr().err


def test_missing_file_is_named(tmp_path, capsys):
    assert main([str(tmp_path / "gone.pdf"), str(tmp_path / "out")]) == 1
    assert "gone.pdf" in capsys.readouterr().err


def test_folder_without_pdf(tmp_path, capsys):
    assert main([str(tmp_path), str(tmp_path / "out")]) == 1
    assert "no PDF in" in capsys.readouterr().err
