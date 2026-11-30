#!/usr/bin/env python3
"""csv-audit — profile a delimited text file (CSV/TSV/XLSX) and produce JSON + HTML reports.

Standard library only; Python 3.8+.

Usage
-----
    python3 csv_audit.py data.csv
    python3 csv_audit.py data.csv --out reports/ --no-html
    python3 csv_audit.py data.tsv --delimiter '\t' --quiet

The first row is treated as a header. The input file is never modified.
"""

from __future__ import annotations

import argparse
import csv
import html
import io
import json
import os
import re
import statistics
import sys
import zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree as ET

__version__ = "0.4.1"

NULL_TOKENS = {"", "na", "n/a", "null", "none", "nan", "nil"}

INT_RE = re.compile(r"^[+-]?\d+$")
LEADING_ZERO_RE = re.compile(r"^[+-]?0\d+$")
FLOAT_RE = re.compile(r"^[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
URL_RE = re.compile(r"^https?://[^\s]+$", re.IGNORECASE)
DATE_RX = re.compile(
    r"^\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}(?:[T ]\d{1,2}:\d{2}(?::\d{2})?)?$"
)
DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%d-%m-%Y",
    "%d.%m.%Y",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d %H:%M",
)

FAMILY = {"integer": "number", "float": "number"}

FLAG_LABELS = {
    "all_missing": "全部缺失",
    "high_missing": "缺失多",
    "constant": "单一值",
    "high_cardinality": "高基数",
    "whitespace": "空白",
    "leading_zeros": "前导零",
    "mixed_types": "混合类型",
    "negatives": "含负数",
}


# --------------------------------------------------------------------------- #
# value classification
# --------------------------------------------------------------------------- #
def _is_null(s: str) -> bool:
    return s.strip().lower() in NULL_TOKENS


def _parse_date(s: str):
    if not DATE_RX.match(s):
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _classify(v: str) -> str:
    low = v.lower()
    if low in ("true", "false", "yes", "no"):
        return "boolean"
    if LEADING_ZERO_RE.match(v):
        return "text"
    if INT_RE.match(v):
        return "integer"
    if FLOAT_RE.match(v):
        return "float"
    if _parse_date(v) is not None:
        return "date"
    if EMAIL_RE.match(v):
        return "email"
    if URL_RE.match(v):
        return "url"
    return "text"


def _column_type(types: Counter) -> str:
    if not types:
        return "empty"
    fam: Counter = Counter()
    for t, c in types.items():
        fam[FAMILY.get(t, t)] += c
    total = sum(fam.values())
    dom, cnt = fam.most_common(1)[0]
    if cnt / total >= 0.9:
        if dom == "number":
            return "float" if types.get("float", 0) else "integer"
        return dom
    return "mixed"


def _pct(n: float, d: float) -> float:
    return round(100.0 * n / d, 2) if d else 0.0


# --------------------------------------------------------------------------- #
# per-column profile
# --------------------------------------------------------------------------- #
def profile_column(name: str, raw_values) -> dict:
    total = len(raw_values)
    present = []
    missing = 0
    whitespace = 0
    leading_zeros = 0
    for v in raw_values:
        s = v.strip()
        if s != v:
            whitespace += 1
        if s.lower() in NULL_TOKENS:
            missing += 1
            continue
        present.append(s)
        if LEADING_ZERO_RE.match(s):
            leading_zeros += 1

    classes = [_classify(v) for v in present]
    types = Counter(classes)
    ctype = _column_type(types)

    counts = Counter(present)
    distinct = len(counts)
    distinct_ci = len({v.casefold() for v in present})
    top = [
        {"value": v, "count": c, "pct": _pct(c, len(present))}
        for v, c in counts.most_common(5)
    ]

    numeric = None
    nums = [float(v) for v, c in zip(present, classes) if c in ("integer", "float")]
    if nums and len(nums) >= 0.9 * len(present):
        q = None
        if len(nums) >= 2:
            try:
                q = statistics.quantiles(nums, n=4, method="inclusive")
            except statistics.StatisticsError:
                q = None
        numeric = {
            "min": min(nums),
            "max": max(nums),
            "mean": statistics.fmean(nums),
            "median": statistics.median(nums),
            "p25": q[0] if q else None,
            "p75": q[2] if q else None,
            "std": statistics.pstdev(nums) if len(nums) > 1 else 0.0,
            "zeros": sum(1 for x in nums if x == 0),
            "negatives": sum(1 for x in nums if x < 0),
        }

    date_range = None
    dates = [_parse_date(v) for v, c in zip(present, classes) if c == "date"]
    dates = [d for d in dates if d is not None]
    if dates and len(dates) >= 0.9 * len(present):
        date_range = {
            "min": min(dates).isoformat(sep=" "),
            "max": max(dates).isoformat(sep=" "),
        }

    lengths = None
    if present:
        lens = [len(v) for v in present]
        lengths = {
            "min": min(lens),
            "max": max(lens),
            "mean": round(statistics.fmean(lens), 1),
        }

    flags = []
    if total and missing == total:
        flags.append("all_missing")
    if missing and 0.5 <= missing / total and missing < total:
        flags.append("high_missing")
    if distinct == 1 and missing < total:
        flags.append("constant")
    if (
        total >= 20
        and present
        and distinct / len(present) >= 0.9
        and ctype in ("text", "mixed")
    ):
        flags.append("high_cardinality")
    if whitespace:
        flags.append("whitespace")
    if leading_zeros:
        flags.append("leading_zeros")
    if ctype == "mixed":
        flags.append("mixed_types")
    if numeric and numeric["negatives"]:
        flags.append("negatives")

    return {
        "name": name,
        "type": ctype,
        "total": total,
        "missing": missing,
        "missing_pct": _pct(missing, total),
        "distinct": distinct,
        "distinct_ci": distinct_ci,
        "top": top,
        "numeric": numeric,
        "date_range": date_range,
        "length": lengths,
        "whitespace_issues": whitespace,
        "leading_zeros": leading_zeros,
        "flags": flags,
        "type_counts": dict(types),
    }


# --------------------------------------------------------------------------- #
# XLSX reader (stdlib only): first worksheet -> rows of strings
# --------------------------------------------------------------------------- #
XLSX_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
XLSX_REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
XLSX_NS = {
    "m": XLSX_MAIN_NS,
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
XLSX_BUILTIN_DATE_IDS = set(range(14, 23)) | {45, 46, 47}


def _xlsx_text(el) -> str:
    return "".join(t.text or "" for t in el.iter("{%s}t" % XLSX_MAIN_NS))


def _xlsx_shared_strings(z):
    try:
        root = ET.fromstring(z.read("xl/sharedStrings.xml"))
    except KeyError:
        return []
    return [_xlsx_text(si) for si in root.findall("m:si", XLSX_NS)]


def _looks_like_date_format(code: str) -> bool:
    c = re.sub(r'"[^"]*"', "", code or "")
    c = re.sub(r"\[[^\]]*\]", "", c)
    return bool(re.search(r"[ymdhs]", c, re.IGNORECASE))


def _xlsx_date_styles(z):
    try:
        root = ET.fromstring(z.read("xl/styles.xml"))
    except KeyError:
        return set()
    custom = {}
    for nf in root.findall("m:numFmts/m:numFmt", XLSX_NS):
        try:
            custom[int(nf.get("numFmtId"))] = nf.get("formatCode", "")
        except (TypeError, ValueError):
            pass
    out = set()
    for i, xf in enumerate(root.findall("m:cellXfs/m:xf", XLSX_NS)):
        try:
            fid = int(xf.get("numFmtId", "0"))
        except ValueError:
            continue
        if fid in XLSX_BUILTIN_DATE_IDS or _looks_like_date_format(custom.get(fid, "")):
            out.add(i)
    return out


def _xlsx_first_sheet_path(z) -> str:
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    sheet = wb.find("m:sheets/m:sheet", XLSX_NS)
    if sheet is None:
        raise ValueError("xlsx 中没有工作表")
    rid = sheet.get(XLSX_REL_NS + "id")
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    for rel in rels:
        if rel.get("Id") == rid:
            target = (rel.get("Target") or "worksheets/sheet1.xml").lstrip("/")
            return target if target.startswith("xl/") else "xl/" + target
    return "xl/worksheets/sheet1.xml"


def _xlsx_col_index(ref: str) -> int:
    idx = 0
    for ch in ref:
        if ch.isalpha():
            idx = idx * 26 + (ord(ch.upper()) - 64)
        else:
            break
    return idx - 1


def _excel_serial_to_iso(v: str) -> str:
    try:
        serial = float(v)
    except ValueError:
        return v
    if serial < 0 or serial > 2958465:
        return v
    days = int(serial)
    frac = serial - days
    dt = datetime(1899, 12, 30) + timedelta(days=days)
    if frac > 1e-9:
        dt = dt + timedelta(seconds=round(frac * 86400))
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    return dt.strftime("%Y-%m-%d")


def read_xlsx(path: str):
    """Read the first worksheet of an .xlsx file into a list of string rows."""
    with zipfile.ZipFile(path) as z:
        shared = _xlsx_shared_strings(z)
        date_styles = _xlsx_date_styles(z)
        sheet_path = _xlsx_first_sheet_path(z)
        root = ET.fromstring(z.read(sheet_path))

    rows = []
    for row in root.findall("m:sheetData/m:row", XLSX_NS):
        cells = {}
        max_idx = -1
        for c in row.findall("m:c", XLSX_NS):
            idx = _xlsx_col_index(c.get("r", ""))
            if idx < 0:
                continue
            max_idx = max(max_idx, idx)
            t = c.get("t", "n")
            s = c.get("s")
            v = c.find("m:v", XLSX_NS)
            if t == "s" and v is not None:
                try:
                    val = shared[int(v.text)]
                except (ValueError, IndexError):
                    val = ""
            elif t == "inlineStr":
                is_el = c.find("m:is", XLSX_NS)
                val = _xlsx_text(is_el) if is_el is not None else ""
            elif t == "str" and v is not None:
                val = v.text or ""
            elif t == "b" and v is not None:
                val = "TRUE" if v.text == "1" else "FALSE"
            elif t == "e":
                val = ""
            elif v is not None:
                val = v.text or ""
                if s is not None:
                    try:
                        if int(s) in date_styles:
                            val = _excel_serial_to_iso(val)
                    except ValueError:
                        pass
            else:
                val = ""
            cells[idx] = val
        rows.append([cells.get(i, "") for i in range(max_idx + 1)])
    return rows


# --------------------------------------------------------------------------- #
# whole-file audit
# --------------------------------------------------------------------------- #
def _script_stats(text: str):
    """CJK share and private-use share of a sample, for encoding decisions."""
    sample = text[:4096]
    if not sample:
        return 0, 0.0, 0, 0.0
    cjk = pua = 0
    for ch in sample:
        o = ord(ch)
        if 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF:
            cjk += 1
        elif 0xE000 <= o <= 0xF8FF:
            pua += 1
    n = len(sample)
    return cjk, cjk / n, pua, pua / n


def _decode_info(raw: bytes) -> dict:
    """Decode bytes and explain the decision.

    Order matters, and every silent-failure trap here has been observed:
    - UTF-16LE ASCII is valid UTF-8 (NUL is U+0000), so the NUL check must run
      before the UTF-8 attempt or the text decodes to a NUL-riddled string.
    - cp1252 has five undefined bytes (0x81 0x8D 0x8F 0x90 0x9D); a strict
      cp1252 decoder raises on them. latin-1 never fails, so a pipeline that
      "guesses cp1252" and never sees an error is really testing latin-1.
    - A wrong GB18030 read lands disproportionately in the private-use area
      (U+E000-U+F8FF), so CJK density alone is not enough.
    """
    tried = []
    if raw.startswith(b"\xef\xbb\xbf"):
        return {"text": raw.decode("utf-8-sig"), "encoding": "utf-8-sig",
                "evidence": {"tried": ["utf-8-bom"], "chosen": "utf-8-sig",
                             "detail": "UTF-8 BOM present"}}
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        tried.append("utf-16-bom")
        try:
            return {"text": raw.decode("utf-16"), "encoding": "utf-16",
                    "evidence": {"tried": tried, "chosen": "utf-16",
                                 "detail": "UTF-16 BOM present"}}
        except UnicodeDecodeError:
            pass
    sample = raw[:4096]
    if b"\x00" in sample:
        zeros_even = sample[0::2].count(0)
        zeros_odd = sample[1::2].count(0)
        enc = "utf-16-le" if zeros_odd >= zeros_even else "utf-16-be"
        tried.append(enc + "-by-nul-pattern")
        try:
            return {"text": raw.decode(enc), "encoding": enc,
                    "evidence": {"tried": tried, "chosen": enc,
                                 "detail": "NUL bytes on fixed parity; UTF-16 without BOM"}}
        except UnicodeDecodeError:
            pass
    tried.append("utf-8")
    try:
        return {"text": raw.decode("utf-8"), "encoding": "utf-8",
                "evidence": {"tried": tried, "chosen": "utf-8", "detail": "strict UTF-8 decoded"}}
    except UnicodeDecodeError:
        pass
    tried.append("gb18030")
    try:
        gb = raw.decode("gb18030")
        cjk, cjk_ratio, pua, pua_ratio = _script_stats(gb)
        if cjk >= 3 and cjk_ratio >= 0.15 and pua_ratio <= 0.02:
            return {"text": gb, "encoding": "gb18030",
                    "evidence": {"tried": tried, "chosen": "gb18030",
                                 "detail": "CJK %.1f%% (>=15%%), private-use %.2f%% (<=2%%)"
                                           % (cjk_ratio * 100, pua_ratio * 100)}}
        tried[-1] = "gb18030-rejected(cjk=%.1f%%,pua=%.2f%%)" % (cjk_ratio * 100, pua_ratio * 100)
    except UnicodeDecodeError:
        tried[-1] = "gb18030-invalid"
    for enc in ("cp1252", "latin-1"):
        tried.append(enc)
        try:
            return {"text": raw.decode(enc), "encoding": enc,
                    "evidence": {"tried": tried, "chosen": enc,
                                 "detail": "fallback; earlier candidates rejected or raised"}}
        except UnicodeDecodeError:
            tried[-1] = enc + "-raised"
            continue
    return {"text": raw.decode("utf-8", "replace"), "encoding": "utf-8 (replace)",
            "evidence": {"tried": tried, "chosen": "utf-8 (replace)", "detail": "all decoders failed"}}


def _decode(raw: bytes):
    info = _decode_info(raw)
    return info["text"], info["encoding"]


def _sniff(sample: str, fallback: str) -> str:
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        return fallback


def _header_names(header):
    seen: Counter = Counter()
    names = []
    for i, h in enumerate(header):
        base = h.strip() or "column_%d" % (i + 1)
        if base in seen:
            seen[base] += 1
            names.append("%s_%d" % (base, seen[base]))
        else:
            seen[base] = 1
            names.append(base)
    return names


def _load_table(path, delimiter):
    if path.lower().endswith(".xlsx"):
        if delimiter is not None:
            raise ValueError("xlsx 文件不支持 --delimiter 参数")
        rows = [r for r in read_xlsx(path) if r]
        return rows, "xlsx", "", os.path.getsize(path), 0, {"tried": ["xlsx"], "chosen": "xlsx"}
    with open(path, "rb") as fh:
        raw = fh.read()
    info = _decode_info(raw)
    text, encoding = info["text"], info["encoding"]
    if delimiter is None:
        fallback = "\t" if path.lower().endswith((".tsv", ".tab")) else ","
        delimiter = _sniff(text[:8192], fallback)
    all_rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    blank_lines = sum(1 for r in all_rows if not r)
    rows = [r for r in all_rows if r]
    return rows, encoding, delimiter, len(raw), blank_lines, info["evidence"]


def _encoding_note(encoding: str) -> str:
    if encoding in ("utf-8", "utf-8-sig", "ascii", "xlsx"):
        return ""
    if encoding.startswith("utf-16"):
        return "输入为 UTF-16（常见于 Excel「Unicode 文本」导出）；已正常读取。"
    if encoding == "gb18030":
        return "输入不是 UTF-8，按 GB18030/GBK 读取（常见于中文 Windows Excel 导出）；如个别字符异常请告知原始导出软件。"
    if encoding in ("cp1252", "latin-1"):
        return "输入不是 UTF-8，按 %s 读取；若出现乱码，说明原文件是其他编码，请提供原始文件。" % encoding
    return "编码无法确认，个别字符可能已被替换。"



def _xlsx_col(i: int) -> str:
    name = ""
    i += 1
    while i:
        i, rem = divmod(i - 1, 26)
        name = chr(65 + rem) + name
    return name


def write_xlsx(path: str, rows) -> None:
    """Write rows to a minimal .xlsx (one sheet, inline strings).

    Only what Excel, LibreOffice and this project's own reader need: no styles,
    no shared strings, no formulas. Numeric-looking values become numbers so
    sums and sorting work after the round trip.
    """
    import re as _re
    from xml.sax.saxutils import escape
    from zipfile import ZIP_DEFLATED, ZipFile

    num_re = _re.compile(r"^-?\d+(\.\d+)?$")

    def cell(ref, value):
        v = "" if value is None else str(value)
        if num_re.match(v) and not (len(v) > 1 and v[0] == "0" and not v.startswith("0.")):
            return '<c r="%s"><v>%s</v></c>' % (ref, v)
        if v == "":
            return '<c r="%s"/>' % ref
        return '<c r="%s" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (ref, escape(v))

    body = []
    for r, row in enumerate(rows, start=1):
        cells = "".join(cell("%s%d" % (_xlsx_col(c), r), val) for c, val in enumerate(row))
        body.append('<row r="%d">%s</row>' % (r, cells))
    sheet = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>%s</sheetData></worksheet>" % "".join(body)
    )
    with ZipFile(path, "w", ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                   "</Types>")
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                   "</Relationships>")
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                   '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
                   "</Relationships>")
        z.writestr("xl/worksheets/sheet1.xml", sheet)


def _ragged_diagnosis(data, n_cols, limit=5):
    """Point at the rows with the wrong field count and guess the likely cause."""
    import re as _re
    samples = []
    for i, r in enumerate(data):
        if len(r) == n_cols:
            continue
        guess = "字段数不符"
        if len(r) > n_cols:
            guess = "多出的字段可能来自未加引号的逗号"
            for j in range(len(r) - 1):
                a, b = r[j].strip(), r[j + 1].strip()
                if _re.fullmatch(r"-?\d{1,3}", a) and _re.fullmatch(r"\d{3}(\.\d+)?", b):
                    guess = "疑似千分位逗号未加引号（如 1,200.00 被拆成两列）"
                    break
        else:
            guess = "字段缺失，可能是空值没有占位"
        samples.append({"line": i + 2, "fields": len(r), "guess": guess})
        if len(samples) >= limit:
            break
    return samples


def audit_file(path: str, delimiter=None) -> dict:
    rows, encoding, delimiter, nbytes, blank_lines, enc_evidence = _load_table(path, delimiter)
    if not rows:
        raise ValueError("文件为空或无法解析出任何行")

    header = rows[0]
    data = rows[1:]
    n_cols = len(header)
    names = _header_names(header)

    ragged = sum(1 for r in data if len(r) != n_cols)
    if ragged:
        norm = [(r + [""] * n_cols)[:n_cols] for r in data]
    else:
        norm = data
    n_rows = len(norm)

    columns = [
        profile_column(names[i], [r[i] for r in norm]) for i in range(n_cols)
    ]

    empty_rows = sum(1 for r in norm if all(_is_null(v) for v in r))
    nonempty = [tuple(v.strip() for v in r) for r in norm if not all(_is_null(v) for v in r)]
    duplicate_rows = len(nonempty) - len(set(nonempty))
    empty_columns = sum(
        1 for c in columns if c["total"] and c["missing"] == c["total"]
    )

    cells = n_rows * n_cols
    missing_cells = sum(c["missing"] for c in columns)
    missing_ratio = missing_cells / cells if cells else 0.0
    whitespace_cells = sum(c["whitespace_issues"] for c in columns)
    whitespace_ratio = whitespace_cells / cells if cells else 0.0
    mixed_cols = [c["name"] for c in columns if c["type"] == "mixed"]
    mixed_ratio = len(mixed_cols) / n_cols if n_cols else 0.0

    penalties = {
        "missing": 30.0 * missing_ratio,
        "duplicates": 20.0 * (duplicate_rows / n_rows if n_rows else 0.0),
        "mixed_types": 15.0 * mixed_ratio,
        "ragged": 10.0 if ragged else 0.0,
        "whitespace": 5.0 * whitespace_ratio,
    }
    score = max(0.0, min(100.0, 100.0 - sum(penalties.values())))

    quality = {
        "score": round(score, 1),
        "completeness": round(100.0 * (1.0 - missing_ratio), 1),
        "uniqueness": round(100.0 * (1.0 - duplicate_rows / n_rows), 1) if n_rows else 100.0,
        "type_consistency": round(100.0 * (1.0 - mixed_ratio), 1),
        "structure": round(100.0 - penalties["ragged"], 1),
    }

    issues = []
    if ragged:
        samples = _ragged_diagnosis(data, n_cols)
        detail = "请先修这些行，否则列会整体偏移。"
        if samples:
            detail = "例如第 %s 行：%s" % (
                "、".join(str(x["line"]) for x in samples),
                "；".join(sorted({x["guess"] for x in samples})),
            )
        issues.append({
            "severity": "high",
            "title": "%d 行的字段数与表头不一致" % ragged,
            "detail": detail,
            "samples": samples,
        })
    if duplicate_rows:
        issues.append({
            "severity": "medium",
            "title": "%d 行完全重复" % duplicate_rows,
            "detail": "完全相同的行通常是重复录入或多次导出造成的，建议去重或确认业务含义。",
        })
    if missing_ratio >= 0.20:
        issues.append({
            "severity": "high",
            "title": "缺失单元格占 %.1f%%" % (missing_ratio * 100),
            "detail": "缺失比例较高，任何基于该数据的汇总都可能失真。请确认缺失是采集遗漏还是业务上不存在。",
        })
    elif missing_ratio >= 0.05:
        issues.append({
            "severity": "medium",
            "title": "缺失单元格占 %.1f%%" % (missing_ratio * 100),
            "detail": "存在一定比例的缺失值，建议逐列确认是否可接受。",
        })
    if mixed_cols:
        issues.append({
            "severity": "medium",
            "title": "%d 列存在混合类型：%s" % (len(mixed_cols), "、".join(mixed_cols[:6])),
            "detail": "同一列里数字、文本或日期混杂，会导致排序、求和或筛选出错。建议统一格式。",
        })
    if empty_columns:
        issues.append({
            "severity": "medium",
            "title": "%d 列完全没有数据" % empty_columns,
            "detail": "整列为空，可能是导出错误或该字段已废弃。",
        })
    if whitespace_cells:
        issues.append({
            "severity": "low",
            "title": "%d 个单元格含首尾空白" % whitespace_cells,
            "detail": "首尾空格会让相同的值被当作不同值统计，建议统一去除。",
        })
    constant_cols = [c["name"] for c in columns if "constant" in c["flags"]]
    if constant_cols:
        issues.append({
            "severity": "low",
            "title": "%d 列只有一个取值：%s" % (len(constant_cols), "、".join(constant_cols[:6])),
            "detail": "单一值列通常对分析没有贡献，可确认是否为固定常量。",
        })
    lz_cols = [c["name"] for c in columns if c["leading_zeros"]]
    if lz_cols:
        issues.append({
            "severity": "low",
            "title": "%d 列存在前导零：%s" % (len(lz_cols), "、".join(lz_cols[:6])),
            "detail": "编号类字段（如 00123）被当作数字会丢失前导零，导入时请按文本处理。",
        })
    hc_cols = [c["name"] for c in columns if "high_cardinality" in c["flags"]]
    if hc_cols:
        issues.append({
            "severity": "low",
            "title": "%d 列几乎每行都不同：%s" % (len(hc_cols), "、".join(hc_cols[:6])),
            "detail": "高基数列多为编号或自由文本，适合做明细而非分组统计。",
        })

    recommendations = []
    if ragged:
        recommendations.append("先修复字段数异常的行，再重新体检。")
    if duplicate_rows:
        recommendations.append("确认业务含义后删除或合并重复行。")
    if missing_ratio >= 0.05:
        recommendations.append("对缺失率高的列，区分「没有值」与「值为空」，并记录处理规则。")
    if mixed_cols:
        recommendations.append("统一混合类型列的格式，例如数字去掉单位和千分位。")
    if whitespace_cells:
        recommendations.append("批量去除首尾空白后再做去重与匹配。")
    if lz_cols:
        recommendations.append("编号类字段按文本导入，保留前导零。")
    if not recommendations:
        recommendations.append("数据整体结构良好；仍建议在导入分析前做一次抽样人工核对。")

    report = {
        "tool": "csv-audit",
        "version": __version__,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "file": os.path.basename(path),
        "bytes": nbytes,
        "encoding": encoding,
        "encoding_note": _encoding_note(encoding),
        "encoding_evidence": enc_evidence,
        "delimiter": delimiter,
        "dataset": {
            "rows": n_rows,
            "columns": n_cols,
            "blank_lines": blank_lines,
            "empty_rows": empty_rows,
            "empty_columns": empty_columns,
            "duplicate_rows": duplicate_rows,
            "ragged_rows": ragged,
            "missing_cells": missing_cells,
            "missing_cells_pct": round(missing_ratio * 100, 2),
            "quality": quality,
            "penalties": {k: round(v, 2) for k, v in penalties.items()},
        },
        "columns": columns,
        "issues": issues,
        "recommendations": recommendations,
    }
    return report


# --------------------------------------------------------------------------- #
# HTML rendering
# --------------------------------------------------------------------------- #
CSS = """
*{box-sizing:border-box}
body{margin:0;background:#f6f7f9;color:#1f2937;
     font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans SC","Helvetica Neue",Arial,sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding:30px 20px 64px}
header h1{font-size:24px;margin:0 0 6px;letter-spacing:.2px}
.sub{color:#6b7280;font-size:13px;word-break:break-all}
h2{font-size:16px;margin:28px 0 10px}
.muted{color:#9ca3af;font-size:12px}
code{background:#eef0f3;padding:1px 5px;border-radius:4px;font-size:12px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin:22px 0 6px}
.card{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:14px 16px}
.card .k{font-size:12px;color:#6b7280}
.card .v{font-size:24px;font-weight:700;margin-top:2px;font-variant-numeric:tabular-nums}
.v.ok{color:#15803d}.v.warn{color:#b45309}.v.bad{color:#b91c1c}
.issue{background:#fff;border:1px solid #e5e7eb;border-left:4px solid #cbd5e1;border-radius:8px;padding:10px 14px;margin:8px 0}
.issue.high{border-left-color:#dc2626}.issue.medium{border-left-color:#f59e0b}.issue.low{border-left-color:#3b82f6}
.issue b{font-size:14px}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #e5e7eb;border-radius:12px;overflow:hidden}
th,td{padding:9px 10px;border-bottom:1px solid #eef0f3;text-align:left;font-size:13px;vertical-align:top}
tr:last-child td{border-bottom:none}
th{background:#fafbfc;color:#374151;font-weight:600;white-space:nowrap}
td.n{font-variant-numeric:tabular-nums}
.badge{display:inline-block;padding:1px 7px;border-radius:999px;font-size:11px;background:#eef2ff;color:#3730a3;margin:1px 2px 1px 0;white-space:nowrap}
.badge.warn{background:#fef3c7;color:#92400e}
.badge.bad{background:#fee2e2;color:#991b1b}
.badge.ok{background:#dcfce7;color:#166534}
.bar{display:block;height:6px;background:#93c5fd;border-radius:3px;margin-top:2px;max-width:100%}
ol,ul{margin:6px 0 0;padding-left:20px}
li{margin:3px 0}
footer{color:#9ca3af;font-size:12px;margin-top:32px;border-top:1px solid #e5e7eb;padding-top:12px}
@media print{body{background:#fff}.wrap{padding:0}.card,table,.issue{border-color:#ddd}}
"""


def _esc(x) -> str:
    return html.escape(str(x))


def _fmt_num(x) -> str:
    if x is None:
        return "—"
    try:
        x = float(x)
    except (TypeError, ValueError):
        return _esc(x)
    if x != x:
        return "—"
    if abs(x) >= 1000:
        return "{:,.0f}".format(x)
    if x == int(x):
        return str(int(x))
    return "{:.3g}".format(x)


def _score_class(score: float) -> str:
    if score >= 80:
        return "ok"
    if score >= 60:
        return "warn"
    return "bad"


def _delim_label(d: str) -> str:
    if d == "":
        return "—"
    return {"\t": "TAB", ",": "逗号", ";": "分号", "|": "竖线"}.get(d, repr(d))


def _flag_badge(flag: str) -> str:
    kind = {
        "all_missing": "bad",
        "high_missing": "warn",
        "constant": "warn",
        "high_cardinality": "warn",
        "whitespace": "warn",
        "leading_zeros": "warn",
        "mixed_types": "bad",
        "negatives": "",
    }.get(flag, "")
    cls = "badge" + ((" " + kind) if kind else "")
    return '<span class="%s">%s</span>' % (cls, _esc(FLAG_LABELS.get(flag, flag)))


def _stats_text(c: dict) -> str:
    if c["numeric"]:
        n = c["numeric"]
        return "min %s · 中位 %s · max %s" % (
            _fmt_num(n["min"]),
            _fmt_num(n["median"]),
            _fmt_num(n["max"]),
        )
    if c["date_range"]:
        return "%s → %s" % (_esc(c["date_range"]["min"][:10]), _esc(c["date_range"]["max"][:10]))
    if c["length"]:
        return "长度 %s–%s" % (c["length"]["min"], c["length"]["max"])
    return '<span class="muted">—</span>'


def render_html(report: dict) -> str:
    d = report["dataset"]
    q = d["quality"]
    out = []
    out.append(
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>数据体检报告 · %s</title><style>%s</style></head><body><div class=\"wrap\">"
        % (_esc(report["file"]), CSS)
    )
    out.append(
        "<header><h1>数据体检报告</h1><div class=\"sub\">%s · %s · %s 字节 · 编码 %s · 分隔符 %s</div></header>"
        % (
            _esc(report["file"]),
            _esc(report["generated_at"]),
            format(report["bytes"], ","),
            _esc(report["encoding"]),
            _esc(_delim_label(report["delimiter"])),
        )
    )
    if report.get("encoding_note"):
        out.append('<p class="note">%s</p>' % _esc(report["encoding_note"]))

    cards = [
        ("数据质量分", "%s" % q["score"], _score_class(q["score"])),
        ("行数", format(d["rows"], ","), ""),
        ("列数", format(d["columns"], ","), ""),
        ("缺失单元格", "%s%%" % d["missing_cells_pct"], ""),
        ("完全重复行", format(d["duplicate_rows"], ","), ""),
        ("字段数异常行", format(d["ragged_rows"], ","), ""),
    ]
    out.append('<section class="cards">')
    for k, v, cls in cards:
        out.append('<div class="card"><div class="k">%s</div><div class="v %s">%s</div></div>' % (_esc(k), cls, _esc(v)))
    out.append("</section>")

    out.append("<h2>发现的问题</h2>")
    if report["issues"]:
        for it in report["issues"]:
            out.append(
                '<div class="issue %s"><b>%s</b><div class="muted">%s</div></div>'
                % (_esc(it["severity"]), _esc(it["title"]), _esc(it["detail"]))
            )
    else:
        out.append('<div class="issue"><b>未发现显著问题</b><div class="muted">结构与完整性检查通过。</div></div>')

    out.append("<h2>字段概况</h2>")
    out.append(
        "<table><thead><tr><th>列名</th><th>类型</th><th>缺失</th><th>唯一值</th>"
        "<th>常见值</th><th>统计</th><th>标记</th></tr></thead><tbody>"
    )
    for c in report["columns"]:
        if c["top"]:
            top_html = "<br>".join(
                '%s <span class="muted">%d</span><span class="bar" style="width:%s%%"></span>'
                % (_esc(t["value"][:40]), t["count"], max(2, min(100, t["pct"])))
                for t in c["top"][:3]
            )
        else:
            top_html = '<span class="muted">—</span>'
        missing = (
            '%s%% <span class="muted">(%s)</span>' % (c["missing_pct"], c["missing"])
            if c["missing"]
            else "0"
        )
        flags = " ".join(_flag_badge(f) for f in c["flags"]) or '<span class="muted">—</span>'
        out.append(
            "<tr><td><b>%s</b></td><td>%s</td><td class=\"n\">%s</td><td class=\"n\">%s</td>"
            "<td>%s</td><td>%s</td><td>%s</td></tr>"
            % (
                _esc(c["name"]),
                _esc(c["type"]),
                missing,
                format(c["distinct"], ","),
                top_html,
                _stats_text(c),
                flags,
            )
        )
    out.append("</tbody></table>")

    out.append("<h2>建议</h2><ul>")
    for r in report["recommendations"]:
        out.append("<li>%s</li>" % _esc(r))
    out.append("</ul>")

    out.append(
        '<footer>由 csv-audit v%s 生成。报告只含统计与示例值，不含完整原始数据。</footer>'
        "</div></body></html>" % _esc(report["version"])
    )
    return "".join(out)


# --------------------------------------------------------------------------- #
# outputs
# --------------------------------------------------------------------------- #
def write_reports(report: dict, outdir: str, make_html: bool = True) -> dict:
    os.makedirs(outdir, exist_ok=True)
    base = os.path.splitext(os.path.basename(report["file"]))[0]
    paths = {}
    jp = os.path.join(outdir, base + ".audit.json")
    with open(jp, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    paths["json"] = jp
    if make_html:
        hp = os.path.join(outdir, base + ".audit.html")
        with open(hp, "w", encoding="utf-8") as fh:
            fh.write(render_html(report))
        paths["html"] = hp
    return paths


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Profile a CSV/TSV/XLSX file and write JSON + HTML data-quality reports."
    )
    ap.add_argument("input", help="CSV/TSV/XLSX file to audit")
    ap.add_argument("--out", default="csv_audit_out", help="output directory")
    ap.add_argument("--delimiter", default=None, help="override delimiter detection")
    ap.add_argument("--no-html", action="store_true", help="write JSON only")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--version", action="version", version="csv-audit %s" % __version__)
    args = ap.parse_args(argv)

    try:
        report = audit_file(args.input, delimiter=args.delimiter)
    except (OSError, ValueError) as exc:
        print("csv-audit: %s" % exc, file=sys.stderr)
        return 2

    paths = write_reports(report, args.out, make_html=not args.no_html)
    if not args.quiet:
        d = report["dataset"]
        print(
            "%s: %s 行 × %s 列，质量分 %s/100"
            % (report["file"], d["rows"], d["columns"], d["quality"]["score"])
        )
        print(
            "  缺失 %s%% · 重复行 %s · 字段数异常行 %s"
            % (d["missing_cells_pct"], d["duplicate_rows"], d["ragged_rows"])
        )
        for k, v in paths.items():
            print("  %s: %s" % (k, v))
    return 0


if __name__ == "__main__":
    sys.exit(main())
