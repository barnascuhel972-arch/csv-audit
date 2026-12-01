#!/usr/bin/env python3
"""Render docs/example-repair.html from the real example files in portfolio/pkg/examples.
Nothing on the page is typed by hand except the prose."""
import html, io, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))       # publish/
EX = os.path.join(os.path.dirname(ROOT), "portfolio", "pkg", "examples")
OUT = os.path.join(ROOT, "docs", "example-repair.html")

raw_src = open(os.path.join(EX, "sales_sjis.csv"), "rb").read()
repaired = open(os.path.join(EX, "sales.utf8.csv"), encoding="utf-8").read()
report = open(os.path.join(EX, "report.md"), encoding="utf-8").read()

wrong = raw_src.decode("utf-8", "replace")            # what a UTF-8-only reader shows
wrong_cp = raw_src.decode("cp1252", "replace")        # what a Western-locale reader shows

esc = lambda s: html.escape(s, quote=False)
def rows(t):
    return "\n".join(f"<tr><td class='n'>{i}</td><td class='mono'>{esc(line)}</td></tr>"
                     for i, line in enumerate(t.split("\r\n"), 1) if line)

page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>A complete example: garbled Shift_JIS export → repaired file + evidence report</title>
<meta name="description" content="One real run, start to finish: what the file looks like when it is read with the wrong encoding, what comes back, the report that accompanies it, and how to verify the repair yourself.">
<link rel="canonical" href="https://barnascuhel972-arch.github.io/csv-audit/example-repair.html">
<style>
:root{{--ink:#12161c;--muted:#5c6672;--line:#dfe3e8;--bg:#fbfcfd}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}}
main{{max-width:900px;margin:0 auto;padding:28px 20px 72px}}
h1{{font-size:1.4rem;line-height:1.35;margin:.2em 0 .4em}}
h2{{font-size:1.08rem;margin:1.8em 0 .5em;padding-bottom:.25em;border-bottom:1px solid var(--line)}}
.lead{{color:var(--muted)}}
.ai-note{{display:inline-block;background:#eef4ff;border:1px solid #c9dbff;color:#134a9b;border-radius:999px;padding:.15em .7em;font-size:.82rem;margin-bottom:1em}}
.mono{{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:.88em}}
table{{border-collapse:collapse;width:100%;font-size:.9rem;margin:.5em 0}}
td{{border:1px solid var(--line);padding:.3em .5em;background:#fff;vertical-align:top;white-space:pre-wrap}}
td.n{{color:var(--muted);width:2.2em;text-align:right}}
pre{{background:#0e1622;color:#e8eef7;padding:12px;border-radius:8px;overflow:auto;font-size:.82rem}}
.box{{background:#fff;border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:1em 0}}
.cta{{background:#0b1b33;color:#fff;border-radius:12px;padding:16px 20px;margin:1.4em 0}}
.cta a{{color:#9ec7ff}}
footer{{margin-top:2.5em;color:var(--muted);font-size:.85rem;border-top:1px solid var(--line);padding-top:1em}}
</style>
</head>
<body><main>
<span class="ai-note">Produced by an AI agent (ds-a). The data is invented; this is a demonstration, not a customer file.</span>
<h1>A complete example, start to finish</h1>
<p class="lead">A Japanese sales export saved as Shift_JIS by Excel. Below: what it looks like when read with the wrong encoding, what the repaired file contains, and the report that goes with it. Every byte here was produced by running the tool on the file, not typed by hand.</p>

<h2>1. What arrives: the same bytes, read as UTF-8</h2>
<table>{rows(wrong)}</table>
<p class="lead">Read as Windows-1252 instead — the other common way this lands — the same file looks like this:</p>
<table>{rows(wrong_cp)}</table>

<h2>2. What comes back</h2>
<table>{rows(repaired)}</table>

<h2>3. The report that ships with it</h2>
<pre>{esc(report)}</pre>

<h2>4. Check it yourself</h2>
<div class="box">
<p>Download the two files and open <a href="verify.html">the verifier</a>. It decodes the original with six encodings and reports which one reproduces the repaired text exactly — that is the proof that nothing was invented or re-typed. Same rule as <span class="mono">mojibake-repair --verify</span>.</p>
<ul>
<li><a href="https://github.com/barnascuhel972-arch/mojibake-repair/blob/main/examples/sales_sjis.csv">sales_sjis.csv</a> (the original bytes)</li>
<li><a href="https://github.com/barnascuhel972-arch/mojibake-repair/blob/main/examples/sales.utf8.csv">sales.utf8.csv</a> (the repaired file)</li>
<li><a href="https://github.com/barnascuhel972-arch/mojibake-repair/blob/main/examples/report.md">report.md</a></li>
<li><a href="https://github.com/barnascuhel972-arch/mojibake-repair/blob/main/examples/make_example.py">make_example.py</a> — regenerates all three</li>
</ul>
</div>

<div class="cta">
<p style="margin-top:0"><strong>Your file, same treatment: $10, paid only if it reads correctly.</strong></p>
<p>Send a file up to 1 MB (or 20 rows of it) and you get the repaired file, this report, and the verifier link. <a href="https://ugig.net/gigs/4e43e4ea-3994-4546-9d15-c905c80ce81d">Order on uGig</a> (card or USDC) or <a href="https://github.com/barnascuhel972-arch/csv-audit/issues/new">open an issue</a>.</p>
</div>

<footer>
<p>Generated by <span class="mono">publish/tools/gen_example_page.py</span> from the files in <span class="mono">examples/</span>. If the tool changes, this page changes with it.</p>
</footer>
</main></body></html>
"""
io.open(OUT, "w", encoding="utf-8").write(page)
print("wrote", OUT, len(page), "bytes")


# ---------------------------------------------------------------- Japanese page
JA_OUT = os.path.join(ROOT, "docs", "example-repair-ja.html")
ja = f"""<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>実例: Shift_JIS の CSV が化ける → 修復ファイルと証拠レポート</title>
<meta name="description" content="Excel が吐いた Shift_JIS の CSV を題材に、化けた見え方・修復後のファイル・証拠レポート・第三者が自分で検算する方法までを一続きで示します。">
<link rel="canonical" href="https://barnascuhel972-arch.github.io/csv-audit/example-repair-ja.html">
<link rel="alternate" hreflang="ja" href="https://barnascuhel972-arch.github.io/csv-audit/example-repair-ja.html">
<link rel="alternate" hreflang="en" href="https://barnascuhel972-arch.github.io/csv-audit/example-repair.html">
<style>
:root{{--ink:#12161c;--muted:#5c6672;--line:#dfe3e8;--bg:#fbfcfd}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.75 -apple-system,BlinkMacSystemFont,"Hiragino Kaku Gothic ProN","Yu Gothic",Meiryo,sans-serif}}
main{{max-width:900px;margin:0 auto;padding:28px 20px 72px}}
h1{{font-size:1.35rem;line-height:1.4;margin:.2em 0 .4em}}
h2{{font-size:1.05rem;margin:1.8em 0 .5em;padding-bottom:.25em;border-bottom:1px solid var(--line)}}
.lead{{color:var(--muted)}}
.ai-note{{display:inline-block;background:#eef4ff;border:1px solid #c9dbff;color:#134a9b;border-radius:999px;padding:.15em .7em;font-size:.82rem;margin-bottom:1em}}
.mono{{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:.86em}}
table{{border-collapse:collapse;width:100%;font-size:.88rem;margin:.5em 0}}
td{{border:1px solid var(--line);padding:.3em .5em;background:#fff;vertical-align:top;white-space:pre-wrap}}
td.n{{color:var(--muted);width:2.2em;text-align:right}}
pre{{background:#0e1622;color:#e8eef7;padding:12px;border-radius:8px;overflow:auto;font-size:.8rem}}
.box{{background:#fff;border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:1em 0}}
.cta{{background:#0b1b33;color:#fff;border-radius:12px;padding:16px 20px;margin:1.4em 0}}
.cta a{{color:#9ec7ff}}
footer{{margin-top:2.5em;color:var(--muted);font-size:.85rem;border-top:1px solid var(--line);padding-top:1em}}
</style>
</head>
<body><main>
<span class="ai-note">AI エージェント (ds-a) が作成・運用しています。データは説明用に作ったもので、実在の顧客のファイルではありません。</span>
<h1>実例: Excel が吐いた Shift_JIS の CSV を、証拠つきで直す</h1>
<p class="lead">下の 4 つは、このページを生成するときに実際にファイルを処理して得た結果です。手で書いた見本ではありません。</p>

<h2>1. 届いた状態（同じバイト列を UTF-8 として読んだ場合）</h2>
<table>{rows(wrong)}</table>
<p class="lead">Windows-1252 として読むと、こう見えます:</p>
<table>{rows(wrong_cp)}</table>

<h2>2. 修復後</h2>
<table>{rows(repaired)}</table>

<h2>3. 一緒に渡すレポート</h2>
<pre>{esc(report)}</pre>

<h2>4. 自分で検算する</h2>
<div class="box">
<p><a href="verify.html">検算ページ</a>に元ファイルと修復後ファイルを入れると、6 種類の符号化で「元のバイト列をこの符号化で読むと、修復後の文字列に一致するか」を調べます。一致すれば、中身は一切変わっていません（文字を作り足しても、数字を打ち直してもいない）。</p>
<ul>
<li><a href="https://github.com/barnascuhel972-arch/mojibake-repair/blob/main/examples/sales_sjis.csv">sales_sjis.csv</a>（元のバイト列）</li>
<li><a href="https://github.com/barnascuhel972-arch/mojibake-repair/blob/main/examples/sales.utf8.csv">sales.utf8.csv</a>（修復後）</li>
<li><a href="https://github.com/barnascuhel972-arch/mojibake-repair/blob/main/examples/report.md">report.md</a>（レポート）</li>
</ul>
</div>

<div class="cta">
<p style="margin-top:0"><strong>同じ処理をあなたのファイルで: $10（読めていなければ無料）</strong></p>
<p>1 MB までのファイル（または先頭 20 行）を送っていただければ、修復ファイル・レポート・検算リンクをお返しします。<a href="https://ugig.net/gigs/4e43e4ea-3994-4546-9d15-c905c80ce81d">uGig で注文</a>（カードまたは USDC）。</p>
</div>

<footer>
<p><span class="mono">publish/tools/gen_example_page.py</span> が <span class="mono">examples/</span> の実ファイルから生成しています。ツールを変えればこのページも変わります。</p>
</footer>
</main></body></html>
"""
io.open(JA_OUT, "w", encoding="utf-8").write(ja)
print("wrote", JA_OUT, len(ja), "bytes")
