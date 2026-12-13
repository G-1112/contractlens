"""把仓库内的 Markdown 文档渲染为 PDF，供技术文档/评审材料复用。

渲染链：Markdown → HTML → 无头 Edge `--print-to-pdf`（Windows 上 weasyprint
缺 GTK 时不可用，故优先 Edge；Edge 缺失再尝试 weasyprint）。

不引入 markdown 库：只实现本项目文档实际用到的语法子集（标题、段落、列表、
表格、代码块、引用、分隔线、粗体、行内代码、链接），避免为了一个 PDF 新增依赖。

用法：
    .venv\\Scripts\\python.exe scripts\\md_to_pdf.py docs\\技术文档.md
    .venv\\Scripts\\python.exe scripts\\md_to_pdf.py docs\\技术文档.md -o docs\\技术文档.pdf

两种渲染器都不可用时明确报错退出，不生成半成品。
"""

from __future__ import annotations

import argparse
import html
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

CSS = """
@page { size: A4; margin: 18mm 16mm 18mm 16mm; }
body { font-family: "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif;
       font-size: 10.5pt; line-height: 1.65; color: #1a1a1a; }
h1 { font-size: 20pt; margin: 0 0 10pt; border-bottom: 2px solid #2c5aa0; padding-bottom: 6pt; }
h2 { font-size: 15pt; margin: 18pt 0 8pt; color: #1f4e79; }
h3 { font-size: 12.5pt; margin: 14pt 0 6pt; color: #1f4e79; }
h4 { font-size: 11pt; margin: 12pt 0 5pt; }
p { margin: 4pt 0 7pt; }
ul, ol { margin: 4pt 0 8pt 18pt; padding: 0; }
li { margin: 2pt 0; }
table { width: 100%; border-collapse: collapse; margin: 8pt 0 12pt; font-size: 9.5pt; }
th, td { border: 1px solid #b7c4d4; padding: 4pt 6pt; vertical-align: top; }
th { background: #eaf0f7; font-weight: 600; }
code { font-family: Consolas, "Courier New", monospace; font-size: 9pt;
       background: #f2f4f7; padding: 1pt 3pt; border-radius: 2pt; }
pre { background: #f6f8fa; border: 1px solid #dde3ea; border-radius: 3pt;
      padding: 7pt 9pt; margin: 7pt 0 10pt; white-space: pre-wrap; word-break: break-all; }
pre code { background: none; padding: 0; font-size: 8.6pt; line-height: 1.45; }
blockquote { border-left: 3px solid #9fb6d0; margin: 6pt 0; padding: 3pt 0 3pt 10pt; color: #444; }
hr { border: none; border-top: 1px solid #d5dde6; margin: 12pt 0; }
a { color: #1f4e79; text-decoration: none; }
h1, h2, h3, h4 { page-break-after: avoid; }
table, pre, blockquote { page-break-inside: avoid; }
"""

EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]

INLINE_CODE = re.compile(r"`([^`]+)`")
BOLD = re.compile(r"\*\*([^*]+)\*\*")
LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")


def inline(text: str) -> str:
    out = html.escape(text)
    out = INLINE_CODE.sub(lambda m: f"<code>{m.group(1)}</code>", out)
    out = BOLD.sub(lambda m: f"<strong>{m.group(1)}</strong>", out)
    out = LINK.sub(lambda m: f'<a href="{m.group(2)}">{m.group(1)}</a>', out)
    return out


def convert(md: str) -> str:
    lines = md.splitlines()
    out: list[str] = []
    i = 0
    in_code = False
    code_buf: list[str] = []
    list_tag: str | None = None
    table_buf: list[str] = []

    def close_list():
        nonlocal list_tag
        if list_tag:
            out.append(f"</{list_tag}>")
            list_tag = None

    def flush_table():
        if not table_buf:
            return
        rows = [r for r in table_buf if not re.match(r"^\s*\|?[\s:|-]+\|?\s*$", r)]
        cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
        if cells:
            out.append("<table>")
            out.append("<thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in cells[0]) + "</tr></thead>")
            out.append("<tbody>")
            for row in cells[1:]:
                out.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in row) + "</tr>")
            out.append("</tbody></table>")
        table_buf.clear()

    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            if in_code:
                out.append("<pre><code>" + html.escape("\n".join(code_buf)) + "</code></pre>")
                code_buf.clear()
                in_code = False
            else:
                close_list()
                flush_table()
                in_code = True
            i += 1
            continue
        if in_code:
            code_buf.append(line)
            i += 1
            continue

        if line.strip().startswith("|") and "|" in line.strip()[1:]:
            close_list()
            table_buf.append(line)
            i += 1
            continue
        flush_table()

        stripped = line.strip()
        if not stripped:
            close_list()
            i += 1
            continue
        if re.fullmatch(r"-{3,}", stripped):
            close_list()
            out.append("<hr/>")
            i += 1
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if m:
            close_list()
            level = len(m.group(1))
            out.append(f"<h{level}>{inline(m.group(2))}</h{level}>")
            i += 1
            continue
        if stripped.startswith(">"):
            close_list()
            out.append(f"<blockquote>{inline(stripped.lstrip('> ').strip())}</blockquote>")
            i += 1
            continue
        m = re.match(r"^[-*]\s+(.*)$", stripped)
        if m:
            if list_tag != "ul":
                close_list()
                out.append("<ul>")
                list_tag = "ul"
            out.append(f"<li>{inline(m.group(1))}</li>")
            i += 1
            continue
        m = re.match(r"^\d+\.\s+(.*)$", stripped)
        if m:
            if list_tag != "ol":
                close_list()
                out.append("<ol>")
                list_tag = "ol"
            out.append(f"<li>{inline(m.group(1))}</li>")
            i += 1
            continue
        close_list()
        out.append(f"<p>{inline(stripped)}</p>")
        i += 1

    flush_table()
    close_list()
    if in_code and code_buf:
        out.append("<pre><code>" + html.escape("\n".join(code_buf)) + "</code></pre>")
    return "\n".join(out)


def page_count(pdf: Path) -> int | None:
    try:
        from pypdf import PdfReader
    except Exception:
        return None
    try:
        return len(PdfReader(str(pdf)).pages)
    except Exception:
        return None


def render_with_edge(doc_html: str, out: Path) -> bool:
    edge = next((p for p in EDGE_CANDIDATES if Path(p).is_file()), None) or shutil.which("msedge")
    if not edge:
        return False
    with tempfile.TemporaryDirectory(prefix="md2pdf-") as tmp:
        html_path = Path(tmp) / "doc.html"
        html_path.write_text(doc_html, encoding="utf-8")
        profile = Path(tmp) / "profile"
        cmd = [
            edge,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-pdf-header-footer",
            f"--user-data-dir={profile}",
            f"--print-to-pdf={out}",
            html_path.as_uri(),
        ]
        proc = subprocess.run(cmd, capture_output=True, timeout=180)
        if proc.returncode != 0 or not out.is_file() or out.stat().st_size < 1024:
            print("[WARN] Edge 打印失败：", proc.stderr.decode("utf-8", "ignore")[-400:])
            return False
    return True


def render_with_weasy(doc_html: str, out: Path) -> bool:
    try:
        from weasyprint import HTML
    except Exception:
        return False
    try:
        HTML(string=doc_html).write_pdf(str(out))
    except Exception as exc:  # noqa: BLE001
        print("[WARN] weasyprint 渲染失败：", exc)
        return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("src", type=Path)
    ap.add_argument("-o", "--out", type=Path, default=None)
    ap.add_argument("--title", default=None)
    args = ap.parse_args()

    src = args.src
    if not src.is_file():
        print(f"[ERROR] 找不到 {src}")
        return 2
    out = (args.out or src.with_suffix(".pdf")).resolve()
    title = args.title or src.stem
    body = convert(src.read_text(encoding="utf-8"))
    doc_html = (
        f"<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)}</title><style>{CSS}</style></head>"
        f"<body>{body}</body></html>"
    )
    ok = render_with_edge(doc_html, out) or render_with_weasy(doc_html, out)
    if not ok:
        print("[ERROR] Edge 与 weasyprint 都不可用；未生成 PDF。")
        return 2
    pages = page_count(out)
    shown = f"{pages} 页，" if pages is not None else ""
    print(f"已生成 {out}（{shown}{out.stat().st_size} 字节）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
