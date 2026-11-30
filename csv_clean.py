#!/usr/bin/env python3
"""csv-clean — apply safe, recorded cleanups to a CSV/TSV/XLSX file.

Conservative by design: only mechanical, explainable operations.
No imputation, no guessing, no silent data loss. The input file is never
overwritten, and every change is written to a JSON change log next to the
output.

Usage
-----
    python3 csv_clean.py messy.csv
    python3 csv_clean.py messy.csv --out cleaned.csv
    python3 csv_clean.py messy.csv --out cleaned.csv --dedupe --drop-empty --numbers
    python3 csv_clean.py messy.csv --out cleaned.csv --dry-run
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import sys
from datetime import datetime, timezone

import csv_audit as audit

__version__ = "0.4.1"

THOUSANDS_RE = re.compile(r"^([+-]?)(\d{1,3}(?:,\d{3})+)(\.\d+)?$")
CURRENCY_RE = re.compile(r"^([+-]?)[$€£¥]\s?(\d[\d,]*(?:\.\d+)?)$")


def _normalize_number(v: str):
    """Return a plain-number string, or None when the value is not a simple number."""
    m = THOUSANDS_RE.match(v)
    if m:
        return m.group(1) + m.group(2).replace(",", "") + (m.group(3) or "")
    m = CURRENCY_RE.match(v)
    if m:
        return m.group(1) + m.group(2).replace(",", "")
    return None


def clean_file(
    path: str,
    out_path: str,
    trim: bool = True,
    normalize_nulls: bool = True,
    numbers: bool = False,
    dedupe: bool = False,
    drop_empty: bool = False,
    dry_run: bool = False,
    out_encoding: str | None = None,
    out_format: str | None = None,
    merge_split_numbers: bool = False,
) -> dict:
    if os.path.abspath(out_path) == os.path.abspath(path):
        raise ValueError("输出路径不能与输入相同（不会覆盖原文件）")

    if path.lower().endswith(".xlsx"):
        rows = [r for r in audit.read_xlsx(path) if r]
        encoding = "xlsx"
        delimiter = ""
        nbytes = os.path.getsize(path)
    else:
        with open(path, "rb") as fh:
            raw = fh.read()
        text, encoding = audit._decode(raw)
        fallback = "\t" if path.lower().endswith((".tsv", ".tab")) else ","
        delimiter = audit._sniff(text[:8192], fallback)
        rows = [r for r in csv.reader(io.StringIO(text), delimiter=delimiter) if r]
        nbytes = len(raw)
    if not rows:
        raise ValueError("文件为空或无法解析出任何行")

    header = list(rows[0])
    n_cols = len(header)
    names = audit._header_names(header)
    input_rows = len(rows) - 1
    input_cols = n_cols

    import re as _re

    split_pairs = []  # (line, merged_value) for the change log
    data = []
    for line_no, r in enumerate(rows[1:], start=2):
        row = list(r)
        if merge_split_numbers and len(row) > n_cols:
            merged = True
            while merged and len(row) > n_cols:
                merged = False
                for j in range(len(row) - 1):
                    a, b = row[j].strip(), row[j + 1].strip()
                    if _re.fullmatch(r"-?\d{1,3}", a) and _re.fullmatch(r"\d{3}(\.\d+)?", b):
                        row[j:j + 2] = [a + b]
                        split_pairs.append((line_no, a + b))
                        merged = True
                        break
        data.append((row + [""] * n_cols)[:n_cols] if len(row) != n_cols else row)
    ragged = sum(1 for r in rows[1:] if len(r) != n_cols)

    changes = []
    warnings = []
    if split_pairs:
        changes.append({
            "operation": "merge_split_numbers",
            "rows_merged": len(split_pairs),
            "examples": [{"line": ln, "value": v} for ln, v in split_pairs[:5]],
            "note": "把被未加引号的千分位逗号拆开的两列合并回一个值；请核对原值。",
        })

    if ragged:
        changes.append({
            "operation": "normalize_shape",
            "rows_padded_or_truncated": ragged,
            "note": "字段数与表头不一致的行已补齐或截断；被截断的多余字段会丢失。",
        })
        warnings.append("有 %d 行字段数异常，已按表头补齐/截断，请人工核对。" % ragged)

    if trim:
        total = 0
        by_col = {}
        for r in data:
            for j in range(n_cols):
                s = r[j].strip()
                if s != r[j]:
                    total += 1
                    by_col[names[j]] = by_col.get(names[j], 0) + 1
                    r[j] = s
        if total:
            changes.append({
                "operation": "trim",
                "cells_changed": total,
                "by_column": by_col,
            })

    if normalize_nulls:
        total = 0
        by_col = {}
        for r in data:
            for j in range(n_cols):
                v = r[j]
                if v and v.lower() in audit.NULL_TOKENS:
                    total += 1
                    by_col[names[j]] = by_col.get(names[j], 0) + 1
                    r[j] = ""
        if total:
            changes.append({
                "operation": "normalize_nulls",
                "cells_changed": total,
                "by_column": by_col,
                "note": "N/A、null、none 等占位符统一为空值。",
            })

    if numbers:
        total = 0
        by_col = {}
        examples = []
        for r in data:
            for j in range(n_cols):
                v = r[j]
                if not v:
                    continue
                nv = _normalize_number(v)
                if nv is not None and nv != v:
                    total += 1
                    by_col[names[j]] = by_col.get(names[j], 0) + 1
                    if len(examples) < 5:
                        examples.append({"column": names[j], "from": v, "to": nv})
                    r[j] = nv
        if total:
            changes.append({
                "operation": "normalize_numbers",
                "cells_changed": total,
                "by_column": by_col,
                "examples": examples,
                "note": "去掉千分位与货币符号；不做四舍五入或单位换算。",
            })

    if drop_empty:
        keep = [r for r in data if not all(audit._is_null(v) for v in r)]
        removed = len(data) - len(keep)
        if removed:
            changes.append({"operation": "drop_empty_rows", "rows_removed": removed})
        data = keep

    if dedupe:
        seen = set()
        keep = []
        for r in data:
            key = tuple(r)
            if key in seen:
                continue
            seen.add(key)
            keep.append(r)
        removed = len(data) - len(keep)
        if removed:
            changes.append({
                "operation": "dedupe",
                "rows_removed": removed,
                "note": "只删除清洗后完全相同的行，保留首次出现。",
            })
            if input_rows and removed > 0.5 * input_rows:
                warnings.append("去重移除了超过一半的行，请确认重复是否是业务上合理的。")
        data = keep

    if drop_empty and data:
        keep_idx = [j for j in range(n_cols) if any(not audit._is_null(r[j]) for r in data)]
        dropped = [names[j] for j in range(n_cols) if j not in keep_idx]
        if dropped:
            data = [[r[j] for j in keep_idx] for r in data]
            header = [header[j] for j in keep_idx]
            names = [names[j] for j in keep_idx]
            n_cols = len(keep_idx)
            changes.append({"operation": "drop_empty_columns", "columns_removed": dropped})
            warnings.append("删除了空列：%s。如有下游依赖请确认。" % "、".join(dropped))

    report = {
        "tool": "csv-clean",
        "version": __version__,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "input": {
            "file": os.path.basename(path),
            "bytes": nbytes,
            "encoding": encoding,
            "delimiter": delimiter,
            "rows": input_rows,
            "columns": input_cols,
        },
        "output": {
            "file": os.path.basename(out_path),
            "rows": len(data),
            "columns": len(header),
            "encoding": out_encoding or ("utf-8" if encoding in ("utf-8", "ascii", "xlsx") else "utf-8-sig"),
        },
        "options": {
            "trim": trim,
            "normalize_nulls": normalize_nulls,
            "numbers": numbers,
            "dedupe": dedupe,
            "drop_empty": drop_empty,
            "dry_run": dry_run,
        },
        "changed": bool(changes),
        "changes": changes,
        "warnings": warnings,
    }

    if not dry_run:
        outdir = os.path.dirname(os.path.abspath(out_path))
        os.makedirs(outdir, exist_ok=True)
        if out_format is None:
            out_format = "xlsx" if out_path.lower().endswith(".xlsx") else "csv"
        if out_format == "xlsx":
            if out_encoding:
                raise ValueError("--out-encoding 只适用于 CSV 输出")
            audit.write_xlsx(out_path, [header] + data)
        if out_format == "xlsx":
            pass
        elif out_encoding is None:
            if encoding in ("utf-8", "ascii", "xlsx"):
                out_encoding = "utf-8"
            else:
                # Non-UTF-8 input: write UTF-8 with BOM so Excel opens it correctly.
                out_encoding = "utf-8-sig"
            if encoding not in ("utf-8", "utf-8-sig", "ascii", "xlsx"):
                warnings.append(
                    "输出已转为 %s（原始编码 %s），以便 Excel 直接打开；如下游系统要求原编码，请用 --out-encoding 指定。"
                    % (out_encoding, encoding)
                )
        try:
            if out_format != "xlsx":
                with open(out_path, "w", encoding=out_encoding, newline="") as fh:
                    writer = csv.writer(fh, lineterminator="\n")
                    writer.writerow(header)
                    writer.writerows(data)
        except UnicodeEncodeError as exc:
            try:
                os.remove(out_path)
            except OSError:
                pass
            raise ValueError(
                "输出编码 %s 无法表示某些字符（%s）；请改用 --out-encoding utf-8-sig。"
                % (out_encoding, exc)
            )
        report["output"]["format"] = out_format
        if out_format == "xlsx":
            report["output"]["encoding"] = "xlsx"
        change_path = os.path.splitext(out_path)[0] + ".changes.json"
        with open(change_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
        report["output"]["changes_file"] = os.path.basename(change_path)

    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Apply safe, recorded cleanups to a CSV/TSV/.xlsx file (output is CSV)."
    )
    ap.add_argument("input", help="CSV/TSV/.xlsx file to clean")
    ap.add_argument("--out", default=None, help="output CSV path")
    ap.add_argument("--no-trim", action="store_true", help="do not strip whitespace")
    ap.add_argument("--keep-nulls", action="store_true", help="keep N/A/null tokens")
    ap.add_argument("--numbers", action="store_true", help="strip thousands separators and currency symbols")
    ap.add_argument("--dedupe", action="store_true", help="remove exact duplicate rows")
    ap.add_argument("--drop-empty", action="store_true", help="drop empty rows and columns")
    ap.add_argument("--dry-run", action="store_true", help="report changes without writing")
    ap.add_argument(
        "--merge-split-thousands",
        action="store_true",
        help="merge 1,200.00-style values that an unquoted comma split into two columns",
    )
    ap.add_argument(
        "--out-format",
        default=None,
        choices=("csv", "xlsx"),
        help="output format (default: xlsx when the output path ends in .xlsx, else csv)",
    )
    ap.add_argument(
        "--out-encoding",
        default=None,
        choices=("utf-8", "utf-8-sig", "gb18030", "cp1252"),
        help="output encoding (default: utf-8, or utf-8-sig when the input was not UTF-8)",
    )
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--version", action="version", version="csv-clean %s" % __version__)
    args = ap.parse_args(argv)

    out_path = args.out or (os.path.splitext(args.input)[0] + ".cleaned.csv")

    try:
        report = clean_file(
            args.input,
            out_path,
            trim=not args.no_trim,
            normalize_nulls=not args.keep_nulls,
            numbers=args.numbers,
            dedupe=args.dedupe,
            drop_empty=args.drop_empty,
            dry_run=args.dry_run,
            out_encoding=args.out_encoding,
            out_format=args.out_format,
            merge_split_numbers=args.merge_split_thousands,
        )
    except (OSError, ValueError) as exc:
        print("csv-clean: %s" % exc, file=sys.stderr)
        return 2

    if not args.quiet:
        i, o = report["input"], report["output"]
        suffix = " (dry-run)" if args.dry_run else ""
        print(
            "%s: %s 行 × %s 列 -> %s 行 × %s 列%s"
            % (i["file"], i["rows"], i["columns"], o["rows"], o["columns"], suffix)
        )
        if report["changes"]:
            for c in report["changes"]:
                extra = {
                    k: v
                    for k, v in c.items()
                    if k not in ("operation", "note", "by_column", "examples")
                }
                print("  - %s: %s" % (c["operation"], extra))
        else:
            print("  未发现需要修改的内容")
        for w in report["warnings"]:
            print("  ! %s" % w)
        if not args.dry_run:
            print("  out: %s" % out_path)
            print("  log: %s" % report["output"]["changes_file"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
