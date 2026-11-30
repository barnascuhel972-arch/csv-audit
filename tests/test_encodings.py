"""Encoding handling: files that real Excel exports produce."""

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import csv_audit as ca
import csv_clean as cc

GBK_TEXT = "订单号,客户,金额\nA001,张伟,120.50\nA002,李娜,88.00\n"
ACCENT_TEXT = "name,city\nAndré,Zürich\nRenée,Genève\n"


def write(tmp_path, name, text, encoding):
    p = tmp_path / name
    p.write_bytes(text.encode(encoding))
    return str(p)


def test_gb18030_is_detected_not_mojibake(tmp_path):
    p = write(tmp_path, "gbk.csv", GBK_TEXT, "gb18030")
    r = ca.audit_file(p)
    assert r["encoding"] == "gb18030"
    assert r["columns"][0]["name"] == "订单号"
    assert r["dataset"]["rows"] == 2
    assert r["encoding_note"]


def test_gb18030_clean_output_is_excel_readable(tmp_path):
    p = write(tmp_path, "gbk.csv", GBK_TEXT, "gb18030")
    out = tmp_path / "o.csv"
    rep = cc.clean_file(str(p), str(out))
    raw = out.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "non-UTF-8 input should produce UTF-8 with BOM"
    text = raw.decode("utf-8-sig")
    rows = list(csv.reader(text.splitlines()))
    assert rows[0] == ["订单号", "客户", "金额"]
    assert rows[1][1] == "张伟"
    assert rep["output"]["encoding"] == "utf-8-sig"


def test_utf16_with_bom(tmp_path):
    p = write(tmp_path, "u16.csv", GBK_TEXT, "utf-16")
    r = ca.audit_file(p)
    assert r["encoding"] == "utf-16"
    assert r["columns"][0]["name"] == "订单号"
    assert r["dataset"]["rows"] == 2


def test_utf16_le_without_bom(tmp_path):
    p = tmp_path / "u16le.csv"
    p.write_bytes(GBK_TEXT.encode("utf-16-le"))
    r = ca.audit_file(str(p))
    assert r["encoding"].startswith("utf-16-le")
    assert r["columns"][1]["name"] == "客户"


def test_western_accents_stay_cp1252(tmp_path):
    p = write(tmp_path, "cp.csv", ACCENT_TEXT, "cp1252")
    r = ca.audit_file(p)
    assert r["encoding"] == "cp1252"
    assert r["columns"][0]["name"] == "name"


def test_plain_english_naive_word_not_mistaken_for_cjk(tmp_path):
    text = "word,note\nnaïve,very naïve text\ncafé,ok\n"
    p = write(tmp_path, "naive.csv", text, "cp1252")
    r = ca.audit_file(p)
    assert r["encoding"] == "cp1252"
    assert r["columns"][1]["name"] == "note"


def test_out_encoding_override_gb18030(tmp_path):
    p = write(tmp_path, "u.csv", GBK_TEXT, "utf-8")
    out = tmp_path / "o.csv"
    cc.clean_file(str(p), str(out), out_encoding="gb18030")
    rows = list(csv.reader(out.read_text(encoding="gb18030").splitlines()))
    assert rows[0][0] == "订单号"


def test_cp1252_strictness_is_real(tmp_path):
    """cp1252 must genuinely fail on its five undefined bytes; latin-1 is the silent one."""
    p = tmp_path / "undefined.csv"
    p.write_bytes(b"name\nabc\x81def\n")
    r = ca.audit_file(str(p))
    assert r["encoding"] == "latin-1", r["encoding"]
    tried = r["encoding_evidence"]["tried"]
    assert any("cp1252" in t and "raised" in t for t in tried), tried


def test_gb18030_rejected_when_it_lands_in_private_use(tmp_path):
    """A wrong GB18030 read maps to U+E000..; that must not win over cp1252."""
    p = tmp_path / "pua.csv"
    p.write_bytes(b"col_a,col_b\n" + b"\xaa\xa1" * 20 + b",x\n")
    r = ca.audit_file(str(p))
    assert r["encoding"] in ("cp1252", "latin-1"), r["encoding"]
    tried = " ".join(r["encoding_evidence"]["tried"])
    assert "pua" in tried, tried


def test_utf16_ascii_is_valid_utf8_so_nul_check_runs_first(tmp_path):
    """UTF-16LE ASCII would also decode as UTF-8; the NUL check must win."""
    p = tmp_path / "u16ascii.csv"
    p.write_bytes("a,b\n1,2\n".encode("utf-16-le"))
    r = ca.audit_file(str(p))
    assert r["encoding"].startswith("utf-16-le"), r["encoding"]
    assert r["columns"][0]["name"] == "a"
