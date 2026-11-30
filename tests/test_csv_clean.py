import csv
import io
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import csv_clean as cc


def write(tmp_path, name, text, encoding="utf-8"):
    p = tmp_path / name
    p.write_bytes(text.encode(encoding))
    return str(p)


def read_rows(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.reader(fh))


def ops(report):
    return {c["operation"]: c for c in report["changes"]}


def test_trim_and_nulls(tmp_path):
    p = write(tmp_path, "t.csv", "a,b\n  x ,N/A\n y ,null\n")
    out = tmp_path / "o.csv"
    rep = cc.clean_file(str(p), str(out))
    assert read_rows(str(out)) == [["a", "b"], ["x", ""], ["y", ""]]
    o = ops(rep)
    assert o["trim"]["cells_changed"] == 2
    assert o["normalize_nulls"]["cells_changed"] == 2
    assert rep["changed"] is True


def test_ragged_row_is_padded(tmp_path):
    p = write(tmp_path, "t.csv", "a,b\n1,2,3\n4\n")
    out = tmp_path / "o.csv"
    rep = cc.clean_file(str(p), str(out))
    assert read_rows(str(out)) == [["a", "b"], ["1", "2"], ["4", ""]]
    o = ops(rep)
    assert o["normalize_shape"]["rows_padded_or_truncated"] == 2


def test_dedupe(tmp_path):
    p = write(tmp_path, "t.csv", "a,b\n1,x\n1,x\n2,y\n")
    out = tmp_path / "o.csv"
    rep = cc.clean_file(str(p), str(out), dedupe=True)
    assert read_rows(str(out)) == [["a", "b"], ["1", "x"], ["2", "y"]]
    assert ops(rep)["dedupe"]["rows_removed"] == 1


def test_drop_empty(tmp_path):
    p = write(tmp_path, "t.csv", "a,b,c\n1,,x\n,, \n")
    out = tmp_path / "o.csv"
    rep = cc.clean_file(str(p), str(out), drop_empty=True)
    assert read_rows(str(out)) == [["a", "c"], ["1", "x"]]
    o = ops(rep)
    assert o["drop_empty_rows"]["rows_removed"] == 1
    assert o["drop_empty_columns"]["columns_removed"] == ["b"]


def test_numbers(tmp_path):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["v"])
    w.writerow(["1,200"])
    w.writerow(["$1,200.50"])
    w.writerow(["12"])
    p = tmp_path / "t.csv"
    p.write_bytes(buf.getvalue().encode("utf-8"))
    out = tmp_path / "o.csv"
    rep = cc.clean_file(str(p), str(out), numbers=True)
    assert read_rows(str(out)) == [["v"], ["1200"], ["1200.50"], ["12"]]
    assert ops(rep)["normalize_numbers"]["cells_changed"] == 2


def test_idempotent(tmp_path):
    p = write(tmp_path, "t.csv", "a,b\n 1 ,x\n1, x \n2,y\n")
    out1 = tmp_path / "o1.csv"
    cc.clean_file(str(p), str(out1), dedupe=True)
    out2 = tmp_path / "o2.csv"
    rep2 = cc.clean_file(str(out1), str(out2), dedupe=True)
    assert rep2["changes"] == []
    assert rep2["changed"] is False
    assert read_rows(str(out1)) == read_rows(str(out2))


def test_refuses_to_overwrite_input(tmp_path):
    p = write(tmp_path, "t.csv", "a\n1\n")
    try:
        cc.clean_file(str(p), str(p))
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError when output equals input")


def test_change_log_written(tmp_path):
    p = write(tmp_path, "t.csv", "a\n 1 \n")
    out = tmp_path / "o.csv"
    rep = cc.clean_file(str(p), str(out))
    log = tmp_path / "o.changes.json"
    assert log.exists()
    assert rep["output"]["changes_file"] == "o.changes.json"


def test_dry_run_writes_nothing(tmp_path):
    p = write(tmp_path, "t.csv", "a\n 1 \n")
    out = tmp_path / "o.csv"
    rep = cc.clean_file(str(p), str(out), dry_run=True)
    assert not out.exists()
    assert rep["changed"] is True
    assert "changes_file" not in rep["output"]


def test_merge_split_thousands(tmp_path):
    p = write(tmp_path, "t.csv", "id,amount\nA1,1,200.00\nA2,30.00\n")
    out = tmp_path / "o.csv"
    rep = cc.clean_file(str(p), str(out), merge_split_numbers=True)
    assert read_rows(str(out))[1] == ["A1", "1200.00"]
    ops2 = {c["operation"]: c for c in rep["changes"]}
    assert ops2["merge_split_numbers"]["rows_merged"] == 1


def test_split_thousands_left_alone_by_default(tmp_path):
    p = write(tmp_path, "t.csv", "id,amount\nA1,1,200.00\n")
    out = tmp_path / "o.csv"
    rep = cc.clean_file(str(p), str(out))
    assert read_rows(str(out))[1] == ["A1", "1"]  # truncated, and the warning says so
    assert any("字段数异常" in w for w in rep["warnings"])
