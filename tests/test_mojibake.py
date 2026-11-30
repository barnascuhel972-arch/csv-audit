"""Tests for mojibake repair: each failure mode plus the cases it must not touch."""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import mojibake  # noqa: E402


def _mangle(text, real_encoding, wrong="cp1252"):
    return mojibake._decode_strict(text.encode(real_encoding), wrong)


def test_gbk_read_as_cp1252_is_repaired():
    original = "姓名,城市,金额\n张三,北京,1200\n李四,上海,3400\n"
    broken = _mangle(original, "gb18030")
    fixed, report = mojibake.repair(broken)
    assert report["verdict"] == "repairable"
    assert report["best"]["transform"] == "cp1252->gb18030"
    assert fixed == original


def test_big5_read_as_cp1252_is_repaired():
    original = "姓名,城市\n"
    fixed, report = mojibake.repair(_mangle(original, "big5"))
    assert report["verdict"] == "repairable"
    assert fixed == original


def test_utf8_read_as_latin1_is_repaired():
    original = "café,naïve\n"
    fixed, report = mojibake.repair(_mangle(original, "utf-8", "latin-1"))
    assert report["verdict"] == "repairable"
    assert fixed == original


def test_double_encoded_utf8_is_repaired():
    original = "价格：1200 元"
    broken = original.encode("utf-8").decode("latin-1").encode("utf-8").decode("latin-1")
    fixed, report = mojibake.repair(broken)
    assert report["verdict"] == "repairable"
    assert fixed == original


def test_accented_latin_text_is_not_touched():
    # These look "high-latin" but have no bytes in the 0xA1-0xBF band, which is
    # what real CJK mojibake always carries.
    for text in ["café,naïve,élève\n", "Grüße aus München\n", "id,name\n1,Alice\n"]:
        fixed, report = mojibake.repair(text)
        assert report["verdict"] == "clean", text
        assert fixed == text


def test_mixing_score_punishes_glued_scripts():
    # "caf茅" is what a wrong GB18030 repair of "cafÃ©" produces.
    assert mojibake.score_text("caf茅,na茂ve")["mixing"] >= 2
    assert mojibake.score_text("姓名,城市")["mixing"] == 0


def test_cli_writes_repaired_file(tmp_path):
    original = "姓名,城市\n张三,北京\n"
    src = tmp_path / "broken.csv"
    src.write_bytes(original.encode("gb18030"))
    # Read the GBK bytes as cp1252 first, so the file really is mojibake text.
    src.write_text(mojibake._decode_strict(original.encode("gb18030"), "cp1252"),
                   encoding="utf-8")
    out = tmp_path / "fixed.csv"
    code = mojibake.main([str(src), "--fix", str(out)])
    assert code == 0
    assert out.read_text(encoding="utf-8") == original


def test_xlsx_cells_are_repaired(tmp_path):
    import csv_audit

    rows = [["订单号", "客户", "金额"], ["A1001", "张三", "1,200.00"]]
    good = tmp_path / "good.xlsx"
    csv_audit.write_xlsx(str(good), rows)
    garbled = [[mojibake._decode_strict(str(c).encode("gb18030"), "cp1252") for c in r]
               for r in rows]
    bad = tmp_path / "bad.xlsx"
    csv_audit.write_xlsx(str(bad), garbled)
    out = tmp_path / "fixed.xlsx"
    result = mojibake.repair_xlsx(str(bad), str(out))
    assert result["verdict"] == "repairable"
    assert result["changed_cells"] == 4  # ASCII cells were never broken
    assert csv_audit.read_xlsx(str(out)) == rows
