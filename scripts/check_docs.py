"""文档链接与旧口径检查（本地可跑，接 CI 用）。

做两件事：
1. 扫描 README 与 docs/*.md 中的相对图片 / 链接，逐个检查文件是否存在；
2. 扫描「当前口径」文档里不应再出现的旧数字（三类合同 / 176 项 / 旧测试数），
   历史文档与评分清单通过白名单排除。

用法：
    .venv\\Scripts\\python.exe scripts\\check_docs.py
    .venv\\Scripts\\python.exe scripts\\check_docs.py --strict   # 旧口径也判失败

退出码：0 通过；1 存在缺失链接或（strict 下）旧口径。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

ROOT = Path(__file__).resolve().parents[1]
MD_IMAGE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)")
MD_LINK = re.compile(r"(?<!!)\[[^\]]+\]\(([^)\s]+)")

# 历史/审计文档允许引用旧数字（它们本身就是记录历史的）
HISTORY_WHITELIST = {
    "docs/国赛评分与优化清单.md",
    "docs/RETRO.md",
    "docs/iteration",
    "docs/真实合同脱敏报告.md",
    "docs/eval-report.md",
    "docs/可用性验证记录.md",
}
STALE_PATTERNS = [
    ("三类合同", re.compile(r"房屋租赁\s*/\s*劳动合同\s*/\s*实习协议三类")),
    ("176 项测试", re.compile(r"176\s*项")),
    ("旧测试数 248/246", re.compile(r"\b(248|246)\s*项")),
]


def iter_docs() -> list[Path]:
    files = [ROOT / "README.md"]
    files += sorted((ROOT / "docs").glob("*.md"))
    return [f for f in files if f.is_file()]


def check_links(path: Path) -> list[str]:
    problems: list[str] = []
    text = path.read_text(encoding="utf-8")
    for regex in (MD_IMAGE, MD_LINK):
        for target in regex.findall(text):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            target = target.split("#", 1)[0]
            if not target:
                continue
            candidates = [path.parent / target, ROOT / target]
            if not any(c.exists() for c in candidates):
                problems.append(f"{path.relative_to(ROOT)} → 缺失：{target}")
    return problems


def check_stale(path: Path) -> list[str]:
    rel = str(path.relative_to(ROOT)).replace("\\", "/")
    if any(rel.startswith(w) for w in HISTORY_WHITELIST):
        return []
    text = path.read_text(encoding="utf-8")
    hits = []
    for label, pat in STALE_PATTERNS:
        for m in pat.finditer(text):
            line_no = text[: m.start()].count("\n") + 1
            hits.append(f"{rel}:{line_no} 仍含旧口径「{label}」")
    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args()

    docs = iter_docs()
    link_problems: list[str] = []
    stale: list[str] = []
    for d in docs:
        link_problems += check_links(d)
        stale += check_stale(d)

    print(f"检查 {len(docs)} 份文档")
    if link_problems:
        print(f"\n[FAIL] 失效链接 {len(link_problems)} 处：")
        for p in link_problems:
            print("  -", p)
    else:
        print("[OK] 相对链接与图片全部存在")

    if stale:
        print(f"\n[{'FAIL' if args.strict else 'WARN'}] 旧口径 {len(stale)} 处：")
        for s in stale:
            print("  -", s)
    else:
        print("[OK] 当前口径文档未发现旧数字")

    if link_problems or (args.strict and stale):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
