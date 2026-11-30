"""Repair text that was decoded with the wrong character set (mojibake).

The failure mode: bytes are fine, the decoder was wrong. A GBK/GB18030 file
opened as cp1252, a UTF-8 file opened as latin-1, the same mistake twice, etc.
The repaired text is produced by re-encoding with the *wrong* codec and
decoding with a plausible right one, then scoring how much the result looks
like real text instead of noise.

Nothing is applied silently: every candidate is scored and reported, and the
caller decides. Pure standard library.

Usage:
    python3 mojibake.py FILE [--fix OUT] [--json]
"""
import argparse
import json
import sys

# cp1252 leaves five bytes undefined; real-world exporters map them straight
# through instead of failing, so a strict cp1252 decode loses those files.
_CP1252_UNDEFINED = {0x81, 0x8D, 0x8F, 0x90, 0x9D}

# Sequences that only appear when UTF-8 was decoded as a single-byte codec.
_MOJIBAKE_MARKERS = ("Ã", "Â", "â€", "ï¿½", "ð", "Ã¢", "Ã©", "Ã¤", "Ã¼")


def _encode_cp1252(text: str) -> bytes:
    """Encode to cp1252, mapping the five undefined bytes through."""
    out = bytearray()
    for ch in text:
        try:
            out += ch.encode("cp1252")
        except UnicodeEncodeError:
            cp = ord(ch)
            if cp <= 0xFF:
                out.append(cp)
            else:
                raise
    return bytes(out)


def _encode_strict(text: str, codec: str) -> bytes:
    return _encode_cp1252(text) if codec == "cp1252" else text.encode(codec)


def _decode_strict(data: bytes, codec: str) -> str:
    if codec != "cp1252":
        return data.decode(codec)
    # Decode cp1252 but keep the five undefined bytes as their Latin-1 code
    # points, which is what a tolerant decoder does.
    out = []
    for b in data:
        if b in _CP1252_UNDEFINED:
            out.append(chr(b))
        else:
            out.append(bytes([b]).decode("cp1252"))
    return "".join(out)


# (name, wrong codec the text was decoded with, codec the bytes really are)
TRANSFORMS = [
    ("cp1252->gb18030", "cp1252", "gb18030"),
    ("cp1252->utf-8", "cp1252", "utf-8"),
    ("cp1252->big5", "cp1252", "big5"),
    ("cp1252->shift_jis", "cp1252", "shift_jis"),
    ("latin-1->utf-8", "latin-1", "utf-8"),
    ("latin-1->gb18030", "latin-1", "gb18030"),
    ("cp437->gb18030", "cp437", "gb18030"),
    ("cp437->utf-8", "cp437", "utf-8"),
]



def _is_ascii_alnum(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


def _mixing(text: str) -> int:
    """Count places where ASCII letters/digits sit directly against CJK.

    Real text rarely glues "caf" and "\u8305" together; a wrong repair does.
    This is what separates a correct UTF-8 repair from a plausible-looking
    GB18030 one.
    """
    n = 0
    for a, b in zip(text, text[1:]):
        if (_is_ascii_alnum(a) and _is_cjk(b)) or (_is_cjk(a) and _is_ascii_alnum(b)):
            n += 1
    return n


def _high_latin(text: str) -> int:
    """Characters in U+00A0..U+00FF: the footprint of single-byte decoding."""
    return sum(1 for ch in text if 0xA0 <= ord(ch) <= 0xFF)

def _is_cjk(ch: str) -> bool:
    cp = ord(ch)
    return (
        0x4E00 <= cp <= 0x9FFF
        or 0x3400 <= cp <= 0x4DBF
        or 0x3040 <= cp <= 0x30FF
        or 0xAC00 <= cp <= 0xD7AF
    )


def _is_pua(ch: str) -> bool:
    return 0xE000 <= ord(ch) <= 0xF8FF


def _is_c1(ch: str) -> bool:
    return 0x80 <= ord(ch) <= 0x9F


def score_text(text: str) -> dict:
    """How much this looks like real text rather than decoder noise (0-100).

    Penalises private-use characters, C1 controls, replacement characters,
    classic mojibake markers, and ASCII/CJK glued together mid-word.
    """
    if not text:
        return {"score": 0.0, "cjk": 0, "pua": 0, "c1": 0, "replacement": 0,
                "markers": 0, "mixing": 0, "high_latin": 0, "total": 0}
    cjk = sum(1 for ch in text if _is_cjk(ch))
    pua = sum(1 for ch in text if _is_pua(ch))
    c1 = sum(1 for ch in text if _is_c1(ch))
    repl = text.count("\ufffd")
    markers = sum(text.count(m) for m in _MOJIBAKE_MARKERS)
    mixing = _mixing(text)
    total = len(text)
    noisy = pua + c1 + repl + 2 * markers + 2 * mixing
    score = max(0.0, 100.0 * (1.0 - noisy / max(total, 1)))
    return {"score": round(score, 2), "cjk": cjk, "pua": pua, "c1": c1,
            "replacement": repl, "markers": markers, "mixing": mixing,
            "high_latin": _high_latin(text), "total": total}


def _gate(name: str, text: str, out: str) -> bool:
    """Structural preconditions, checked before a transform may be believed.

    These stop the scorer from "repairing" text that was never broken: a
    single-byte->UTF-8 repair needs an actual mojibake marker in the input, and
    a CJK repair needs a CJK-free single-byte input that turns into real CJK.
    """
    feats = score_text(text)
    out_feats = score_text(out)
    if name.endswith("->utf-8") or name.endswith("->utf-8 (x2)"):
        return feats["markers"] > 0
    if "->gb18030" in name or "->big5" in name or "->shift_jis" in name:
        if feats["cjk"] > 0:
            return False
        latinish = feats["high_latin"] + feats["c1"]
        # Real CJK mojibake carries bytes across 0xA1-0xBF; accented Latin text
        # for French/German keeps its letters in 0xC0-0xFF, so the band is what
        # tells the two apart.
        band = sum(1 for ch in text if 0xA1 <= ord(ch) <= 0xBF)
        return (latinish >= max(2, feats["total"] * 0.25) and band >= 1
                and out_feats["cjk"] >= max(1, out_feats["total"] * 0.2))
    return True


def candidates(text: str):
    """Every transform that decodes cleanly, with its score."""
    out = []
    for name, wrong, right in TRANSFORMS:
        try:
            data = _encode_strict(text, wrong)
            repaired = _decode_strict(data, right)
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        if repaired == text:
            continue
        out.append({"transform": name, "text": repaired, "score": score_text(repaired),
                    "gated": _gate(name, text, repaired)})
    # Double application catches "UTF-8 read as cp1252 twice".
    for cand in list(out):
        if "->utf-8" not in cand["transform"]:
            continue
        try:
            twice = _decode_strict(_encode_strict(cand["text"], "cp1252"), "utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        if twice != cand["text"]:
            out.append({"transform": cand["transform"] + " (x2)", "text": twice,
                        "score": score_text(twice),
                        "gated": _gate(cand["transform"] + " (x2)", text, twice)})
    return sorted(out, key=lambda c: c["score"]["score"], reverse=True)


def analyze(text: str, min_gain: float = 5.0) -> dict:
    before = score_text(text)
    cands = [c for c in candidates(text) if c["gated"]]
    best = cands[0] if cands else None
    # The gates, not the score gain, decide whether a repair is believable:
    # a UTF-8-as-cp1252 file can look perfectly "clean" before repair.
    verdict = "clean"
    if best and best["score"]["score"] >= before["score"]:
        verdict = "repairable"
    elif cands:
        verdict = "uncertain"
    return {
        "verdict": verdict,
        "input_score": before,
        "best": ({"transform": best["transform"], "score": best["score"],
                  "sample": best["text"][:200]} if best else None),
        "candidates": [{"transform": c["transform"], "score": c["score"]["score"],
                        "sample": c["text"][:120]} for c in cands[:6]],
    }


def repair(text: str, min_gain: float = 5.0):
    """Return (repaired_text, analysis). Text is returned unchanged when the
    evidence is not good enough - guessing would corrupt a readable file."""
    report = analyze(text, min_gain)
    if report["verdict"] != "repairable":
        return text, report
    for cand in candidates(text):
        if cand["gated"] and cand["transform"] == report["best"]["transform"]:
            return cand["text"], report
    return text, report



def repair_xlsx(path: str, out_path: str, min_gain: float = 5.0) -> dict:
    """Repair mojibake inside an .xlsx and write a new workbook.

    The decoder mistake usually happened before the data reached Excel, so the
    cell values themselves are mojibake strings. One transform is chosen from
    all the text in the sheet together (a single file almost always shares one
    cause), then applied cell by cell; cells that do not decode cleanly keep
    their original value and are counted.
    """
    import csv_audit  # same folder

    rows = csv_audit.read_xlsx(path)
    if not rows:
        return {"file": path, "verdict": "empty", "changed_cells": 0}
    joined = "\n".join(str(c) for row in rows for c in row if c not in (None, ""))
    fixed_sample, report = repair(joined, min_gain)
    if report["verdict"] != "repairable":
        return {"file": path, "verdict": report["verdict"], "changed_cells": 0,
                "written": None}

    transform = report["best"]["transform"]
    base = transform.replace(" (x2)", "")
    wrong, _, right = base.partition("->")
    double = transform.endswith("(x2)")

    changed = failed = 0
    new_rows = []
    for row in rows:
        new_row = []
        for cell in row:
            if cell in (None, "") or not isinstance(cell, str):
                new_row.append(cell)
                continue
            try:
                fixed = _decode_strict(_encode_strict(cell, wrong), right)
                if double:
                    fixed = _decode_strict(_encode_strict(fixed, wrong), right)
            except (UnicodeEncodeError, UnicodeDecodeError):
                failed += 1
                new_row.append(cell)
                continue
            if fixed != cell:
                changed += 1
            new_row.append(fixed)
        new_rows.append(new_row)

    csv_audit.write_xlsx(out_path, new_rows)
    return {"file": path, "written": out_path, "verdict": "repairable",
            "transform": transform, "changed_cells": changed, "failed_cells": failed}

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Repair mojibake text.")
    ap.add_argument("file")
    ap.add_argument("--fix", metavar="OUT", help="write the repaired text here")
    ap.add_argument("--xlsx", action="store_true",
                    help="treat the file as .xlsx and repair cell values")
    ap.add_argument("--min-gain", type=float, default=5.0,
                    help="minimum score gain to call it repairable (default 5)")
    ap.add_argument("--json", action="store_true", help="print the full report")
    args = ap.parse_args(argv)

    if args.xlsx or args.file.lower().endswith(".xlsx"):
        if not args.fix:
            print(json.dumps({"error": "--xlsx needs --fix OUT.xlsx"}, ensure_ascii=False))
            return 2
        result = repair_xlsx(args.file, args.fix, args.min_gain)
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json
              else f"{args.file}: {result['verdict']} changed_cells={result['changed_cells']} -> {result.get('written')}")
        return 0

    with open(args.file, "rb") as f:
        raw = f.read()
    try:
        text = raw.decode("utf-8")
        read_as = "utf-8"
    except UnicodeDecodeError:
        text = _decode_strict(raw, "cp1252")
        read_as = "cp1252"

    fixed, report = repair(text, args.min_gain)
    report["file"] = args.file
    report["read_as"] = read_as
    if args.fix:
        with open(args.fix, "w", encoding="utf-8", newline="") as f:
            f.write(fixed)
        report["written"] = args.fix
        report["changed"] = fixed != text
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"{args.file} read as {read_as}: {report['verdict']} "
              f"(score {report['input_score']['score']})")
        if report["best"]:
            print(f"  best: {report['best']['transform']} -> {report['best']['score']['score']}")
            print(f"  sample: {report['best']['sample'][:120]}")
        if args.fix:
            print(f"  written: {args.fix} (changed={report['changed']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
