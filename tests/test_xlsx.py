import csv
import sys
import zipfile
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import csv_audit as ca
import csv_clean as cc

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"


def _serial(d):
    return (d - date(1899, 12, 30)).days


def _col(i):
    out = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        out = chr(65 + r) + out
    return out


def make_xlsx(path, table, shared=False):
    """Write a minimal single-sheet .xlsx for tests (no external deps)."""
    sst = []
    index = {}

    def cell(ref, val):
        if isinstance(val, date):
            return '<c r="%s" s="1"><v>%d</v></c>' % (ref, _serial(val))
        if isinstance(val, bool):
            return '<c r="%s" t="b"><v>%d</v></c>' % (ref, 1 if val else 0)
        if isinstance(val, (int, float)):
            return '<c r="%s"><v>%s</v></c>' % (ref, val)
        s = str(val)
        if shared:
            if s not in index:
                index[s] = len(sst)
                sst.append(s)
            return '<c r="%s" t="s"><v>%d</v></c>' % (ref, index[s])
        return '<c r="%s" t="inlineStr"><is><t>%s</t></is></c>' % (ref, escape(s))

    rows_xml = []
    for ri, row in enumerate(table, start=1):
        cells = "".join(cell("%s%d" % (_col(ci), ri), v) for ci, v in enumerate(row))
        rows_xml.append('<row r="%d">%s</row>' % (ri, cells))

    sheet = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="%s"><sheetData>%s</sheetData></worksheet>'
        % (MAIN, "".join(rows_xml))
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="%s" xmlns:r="%s"><sheets>'
        '<sheet name="Sheet1" sheetId="1" r:id="rId1"/>'
        "</sheets></workbook>" % (MAIN, REL)
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="%s">'
        '<Relationship Id="rId1" Type="%s/worksheet" Target="worksheets/sheet1.xml"/>'
        "</Relationships>" % (PKG, REL)
    )
    styles = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<styleSheet xmlns="%s"><cellXfs count="2">'
        '<xf numFmtId="0"/><xf numFmtId="14" applyNumberFormat="1"/>'
        "</cellXfs></styleSheet>" % MAIN
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
        z.writestr("xl/styles.xml", styles)
        if shared:
            sst_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<sst xmlns="%s" count="%d" uniqueCount="%d">%s</sst>'
                % (
                    MAIN,
                    len(sst),
                    len(sst),
                    "".join("<si><t>%s</t></si>" % escape(s) for s in sst),
                )
            )
            z.writestr("xl/sharedStrings.xml", sst_xml)


def test_xlsx_shared_strings(tmp_path):
    p = tmp_path / "s.xlsx"
    make_xlsx(str(p), [["city", "n"], ["Zürich", 1], ["Oslo", 2]], shared=True)
    r = ca.audit_file(str(p))
    cols = {c["name"]: c for c in r["columns"]}
    assert cols["city"]["type"] == "text"
    assert {t["value"] for t in cols["city"]["top"]} == {"Zürich", "Oslo"}


def test_xlsx_read_and_audit(tmp_path):
    p = tmp_path / "t.xlsx"
    make_xlsx(str(p), [
        ["name", "amount", "joined", "active"],
        ["Alice", 10.5, date(2024, 1, 2), True],
        [" Bob ", 20, date(2024, 2, 3), False],
    ])
    r = ca.audit_file(str(p))
    assert r["encoding"] == "xlsx"
    assert r["dataset"]["rows"] == 2
    assert r["dataset"]["columns"] == 4
    cols = {c["name"]: c for c in r["columns"]}
    assert cols["name"]["type"] == "text"
    assert cols["amount"]["type"] == "float"
    assert cols["joined"]["type"] == "date"
    assert cols["joined"]["date_range"]["min"].startswith("2024-01-02")
    assert cols["active"]["type"] == "boolean"
    assert cols["name"]["whitespace_issues"] == 1


def test_xlsx_clean_to_csv(tmp_path):
    p = tmp_path / "t.xlsx"
    make_xlsx(str(p), [["a", "b"], [" 1 ", "x"], ["1", "x"]])
    out = tmp_path / "o.csv"
    rep = cc.clean_file(str(p), str(out), dedupe=True)
    with open(out, encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows == [["a", "b"], ["1", "x"]]
    assert rep["input"]["encoding"] == "xlsx"
    assert rep["output"]["rows"] == 1


def test_xlsx_delimiter_rejected(tmp_path):
    p = tmp_path / "t.xlsx"
    make_xlsx(str(p), [["a"], ["1"]])
    try:
        ca.audit_file(str(p), delimiter=",")
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError for xlsx with delimiter")


def test_clean_writes_xlsx(tmp_path):
    import csv_clean as cc

    p = tmp_path / "in.csv"
    p.write_text("id,amount\n1, 12.50 \n2,N/A\n", encoding="utf-8")
    out = tmp_path / "out.xlsx"
    rep = cc.clean_file(str(p), str(out))
    assert rep["output"]["format"] == "xlsx"
    assert rep["output"]["encoding"] == "xlsx"
    rows = list(ca.read_xlsx(str(out)))
    assert rows[0] == ["id", "amount"]
    assert rows[1] == ["1", "12.50"]
    assert rows[2] == ["2", ""]
