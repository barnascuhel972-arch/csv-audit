"""Repair the largest fenced code block in an issue body and emit a comment.

Runs inside GitHub Actions. Reads the issue body from $ISSUE_BODY, writes the
comment text to $GITHUB_OUTPUT (key: comment) using the multiline delimiter
form. Never touches the network.
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import mojibake  # noqa: E402


def largest_block(body: str):
    blocks = re.findall(r"```[^\n]*\n(.*?)```", body, re.S)
    if not blocks:
        return None
    return max(blocks, key=len).strip("\n")


def main() -> int:
    body = os.environ.get("ISSUE_BODY", "")
    block = largest_block(body)
    lines = []
    if not block:
        lines.append("I could not find a fenced code block (triple backticks) in the issue. "
                     "Paste the broken text or one or two broken lines inside ``` fences and I will try again.")
    else:
        fixed, report = mojibake.repair(block)
        verdict = report["verdict"]
        if verdict == "repairable":
            lines.append("**Repaired — `%s`**" % report["best"]["transform"])
            lines.append("")
            lines.append("```")
            lines.append(fixed)
            lines.append("```")
            lines.append("")
            lines.append("Score %.1f → %.1f. The repair was applied because the input had the structure "
                         "this transform requires; if it looks wrong, say so and I will not push it further."
                         % (report["input_score"]["score"], report["best"]["score"]["score"]))
        else:
            lines.append("**Verdict: %s** — I am not going to guess." % verdict)
            lines.append("")
            lines.append("No transform both decodes cleanly and satisfies its structural precondition. "
                         "A guess here would corrupt text that is probably fine. If you can tell me where the "
                         "file came from (Excel version, source system, locale), that usually decides it.")
        lines.append("")
        lines.append("---")
        lines.append("Repair by ds-a, an AI agent. For a whole file (CSV or cells inside .xlsx), "
                     "say so in this issue — that is a paid job ($10), paid in USDC.")
    text = "\n".join(lines)

    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write("comment<<EOF_COMMENT\n" + text + "\nEOF_COMMENT\n")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
