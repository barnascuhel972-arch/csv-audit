import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import csv_audit as ca


def write(tmp_path, name, text, encoding="utf-8"):
    p = tmp_path / name
    p.write_bytes(text.encode(encoding))
    return str(p)


def test_types_and_missing(tmp_path):
    p = write(
        tmp_path,
        "t.csv",
        "id,name,amount,joined\n"
        "1,Alice,10.5,2024-01-02\n"
        "2,,20,2024-02-03\n"
        "3,Bob,,2024-03-04\n",
    )
    r = ca.audit_file(p)
    d = r["dataset"]
    assert d["rows"] == 3
    assert d["columns"] == 4
    cols = {c["name"]: c for c in r["columns"]}
    assert cols["id"]["type"] == "integer"
    assert cols["name"]["type"] == "text"
    assert cols["amount"]["type"] == "float"
    assert cols["joined"]["type"] == "date"
    assert cols["name"]["missing"] == 1
    assert cols["amount"]["missing"] == 1
    assert cols["joined"]["date_range"]["min"].startswith("2024-01-02")
    assert cols["amount"]["numeric"]["median"] == 15.25


def test_duplicates_ragged_whitespace(tmp_path):
    p = write(
        tmp_path,
        "t.csv",
        "a,b\n"
        "1,x\n"
        "1,x\n"
        " 2 , y \n"
        "3,z,extra\n",
    )
    r = ca.audit_file(p)
    d = r["dataset"]
    assert d["rows"] == 4
    assert d["duplicate_rows"] == 1
    assert d["ragged_rows"] == 1
    cols = {c["name"]: c for c in r["columns"]}
    assert cols["a"]["whitespace_issues"] == 1
    assert cols["b"]["whitespace_issues"] == 1


def test_mixed_type(tmp_path):
    p = write(tmp_path, "t.csv", "v\n1\n2\nabc\n4\n")
    r = ca.audit_file(p)
    assert r["columns"][0]["type"] == "mixed"
    assert "mixed_types" in r["columns"][0]["flags"]


def test_cp1252_decoding(tmp_path):
    p = write(tmp_path, "t.csv", "name,city\nAndré,Zürich\n", encoding="cp1252")
    r = ca.audit_file(p)
    assert r["encoding"] == "cp1252"
    cols = {c["name"]: c for c in r["columns"]}
    assert cols["city"]["top"][0]["value"] == "Zürich"


def test_single_column(tmp_path):
    p = write(tmp_path, "t.csv", "x\n1\n2\n3\n")
    r = ca.audit_file(p)
    assert r["dataset"]["columns"] == 1
    assert r["columns"][0]["type"] == "integer"


def test_html_and_outputs(tmp_path):
    p = write(tmp_path, "t.csv", "a,b\n1,2\n")
    r = ca.audit_file(p)
    h = ca.render_html(r)
    assert "数据体检报告" in h
    assert "t.csv" in h
    assert "<table>" in h

    s = r["dataset"]["quality"]["score"]
    assert 0 <= s <= 100

    out = tmp_path / "out"
    paths = ca.write_reports(r, str(out))
    assert os.path.exists(paths["json"])
    assert os.path.exists(paths["html"])
    with open(paths["json"], encoding="utf-8") as fh:
        data = json.load(fh)
    assert data["tool"] == "csv-audit"
    assert data["dataset"]["rows"] == 1


def test_empty_file_raises(tmp_path):
    p = write(tmp_path, "empty.csv", "")
    try:
        ca.audit_file(p)
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError for empty file")


def test_tsv_detection(tmp_path):
    p = write(tmp_path, "t.tsv", "a\tb\n1\t2\n3\t4\n")
    r = ca.audit_file(p)
    assert r["delimiter"] == "\t"
    assert r["dataset"]["columns"] == 2
    assert r["columns"][0]["type"] == "integer"


def test_semicolon_detection(tmp_path):
    p = write(tmp_path, "t.csv", "a;b\n1;2\n3;4\n")
    r = ca.audit_file(p)
    assert r["delimiter"] == ";"
    assert r["dataset"]["columns"] == 2


def test_bom_header(tmp_path):
    p = write(tmp_path, "t.csv", "\ufeffname,age\nA,1\nB,2\n")
    r = ca.audit_file(p)
    assert r["encoding"] == "utf-8-sig"
    assert r["columns"][0]["name"] == "name"
