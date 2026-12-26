"""从 WorkBuddy 会话转录导出契约眼 prompt-log 原始对话件（仓库内可复现版）。

与 2026-09-30 的第一版相比，本版：
1. 脚本随仓库分发，不再依赖主工作区外的 `.workbuddy/_export_prompts.py`；
2. assistant 消息默认**全文收录**（可用 --max-assistant-chars 限制），不再是截前 1500 字；
3. 每个迭代窗口附带**工具调用索引**（工具名 + 目标文件/命令摘要），便于复核
   「提示 → 建议 → 改哪个文件 → 红测/绿测」；
4. 记录来源会话的 SHA256 与字节数，第三方可核对同一份原始件。

用法（仓库根目录）：
    .venv\\Scripts\\python.exe scripts\\export_prompts.py
    .venv\\Scripts\\python.exe scripts\\export_prompts.py --source <会话.jsonl> --out docs\\prompt-log\\raw
    .venv\\Scripts\\python.exe scripts\\export_prompts.py --verify-only   # 只打印来源指纹与窗口，不写文件

来源缺失时的行为：明确报错并列出期望路径，不生成任何伪造内容。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO_ROOT / "docs" / "prompt-log" / "raw"
DEFAULT_SOURCE = Path.home() / ".workbuddy" / "projects" / "e-项目作者-26传智" / (
    "690df99d-0c4f-48f1-a6ae-26cfae8908f7.jsonl"
)
SESSION_LABEL = "690df99d-0c4f-48f1-a6ae-26cfae8908f7"

REM = re.compile(r"<system-reminder[^>]*>.*?</system-reminder>", re.S)
CB = re.compile(r"<cb_summary>.*?</cb_summary>", re.S)
CHS = re.compile(r"<conversation_history_summary>.*?</conversation_history_summary>", re.S)
TXT = {"input_text", "output_text", "text"}
TOOL = {"tool_result", "tool_use", "toolCall"}

# (目录名, 文件签名, 主题说明)
TOPICS = [
    ("001-条款切分", "clause_splitter", "FR-03 条款切分引擎（api/parser/clause_splitter.py）"),
    ("002-双引擎融合", "api/engine/fusion.py", "FR-07 规则+LLM 双引擎融合定级（api/engine/fusion.py）"),
    ("003-谈判话术", "_TALK_TEMPLATE", "FR-10 谈判话术生成（api/report/generator.py）"),
    ("004-畸形文档兜底", "PARSE_FAILED", "SSE 流式分析畸形文档异常兜底（api/routers/analyze.py）"),
]

PATH_KEYS = ("file_path", "filePath", "path", "target_file", "filename", "notebook_path")
CMD_KEYS = ("command", "cmd", "script")


def fmt(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%d %H:%M:%S")


def extract_text(content):
    if isinstance(content, str):
        return content, False
    if isinstance(content, list):
        parts, tool = [], False
        for b in content:
            if isinstance(b, dict):
                bt = b.get("type")
                if bt in TOOL:
                    tool = True
                elif bt in TXT:
                    parts.append(b.get("text", ""))
            elif isinstance(b, str):
                parts.append(b)
        return "\n".join(parts), tool
    return "", False


def summarize_call(call: dict) -> str:
    """把一次工具调用压成一行：工具名 + 目标路径 / 命令首行。"""
    name = call.get("name") or "tool"
    raw = call.get("arguments") or ""
    args = {}
    if isinstance(raw, str):
        try:
            args = json.loads(raw)
        except Exception:
            args = {}
    elif isinstance(raw, dict):
        args = raw
    for key in PATH_KEYS:
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            return f"{name} → {val.strip()}"
    for key in CMD_KEYS:
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            head = val.strip().splitlines()[0]
            return f"{name} → `{head[:120]}`"
    return f"{name} → （无路径参数）"


def cluster(tss, gap_ms=2 * 3600 * 1000):
    tss = sorted(tss)
    wins = []
    start = prev = tss[0]
    for t in tss[1:]:
        if t - prev > gap_ms:
            wins.append([start, prev])
            start = t
        prev = t
    wins.append([start, prev])
    return wins


def load(path: Path):
    msgs, calls, sig_hits = [], [], {name: [] for name, _, _ in TOPICS}
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
            except Exception:
                continue
            ts = d.get("timestamp")
            if ts:
                for name, sig, _ in TOPICS:
                    if sig in line:
                        sig_hits[name].append(ts)
            if d.get("type") == "function_call":
                calls.append((ts, d))
                continue
            if d.get("type") != "message":
                continue
            role = d.get("role")
            text, tool = extract_text(d.get("content"))
            if tool or not text.strip():
                continue
            if role == "user":
                text = CHS.sub("", CB.sub("", REM.sub("", text))).strip()
                if not text:
                    continue
                if text.startswith("<task-notification>") or text.startswith(
                    "Please continue with the conversation"
                ):
                    continue
            msgs.append((ts, role, text))
    return msgs, calls, sig_hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=str(DEFAULT_SOURCE))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument(
        "--max-assistant-chars",
        type=int,
        default=0,
        help="0 = 全文收录（默认）；>0 时按该长度截断并在文内标注",
    )
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args()

    src = Path(args.source)
    if not src.is_file():
        print(f"[ERROR] 找不到来源会话：{src}")
        print("        本脚本需要开发机上的 WorkBuddy 原始会话文件；缺失时无法重建原始件。")
        return 2

    blob = src.read_bytes()
    sha = hashlib.sha256(blob).hexdigest()
    print(f"来源：{src}")
    print(f"字节：{len(blob)}  SHA256：{sha}")
    msgs, calls, sig_hits = load(src)
    print(f"对话文本消息 {len(msgs)} 条，工具调用 {len(calls)} 次")

    if args.verify_only:
        for name, _, _ in TOPICS:
            hits = sig_hits[name]
            print(f"  {name}: 签名命中 {len(hits)} 次")
        return 0

    out = Path(args.out)
    readme_rows = []

    for name, sig, desc in TOPICS:
        if not sig_hits[name]:
            print(f"[WARN] {name} 未在会话中找到签名 {sig}，跳过")
            continue
        wins = cluster(sig_hits[name])
        substantial = [w for w in wins if w[1] - w[0] >= 10 * 60 * 1000]
        chosen = substantial[:2] if substantial else wins[:1]
        lines = [
            f"# {name} · 原始对话导出（全文摘录）",
            "",
            f"- 主题：{desc}",
            f"- 来源会话：WorkBuddy `{SESSION_LABEL}.jsonl`（本机 ~/.workbuddy/projects/e-项目作者-26传智/）",
            f"- 来源指纹：SHA256 `{sha}` / {len(blob)} 字节",
            f"- 导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}",
            "- 提取方法：按该模块文件在会话中的写入/引用时间聚类出开发窗口，收录窗口内全部对话；",
            "  user 消息剥除 system-reminder / 摘要注入后全文收录；",
            "  assistant 消息"
            + ("全文收录，" if args.max_assistant_chars == 0 else f"截前 {args.max_assistant_chars} 字，")
            + "工具调用以「工具名 → 目标文件/命令」索引列在窗口末尾，",
            "  调用产物（文件正文）不重复贴入对话，代码以仓库对应路径与 git 提交为准。",
            "",
        ]
        total = 0
        win_rows = []
        for wi, (a, b) in enumerate(chosen):
            a -= 15 * 60 * 1000
            b += 15 * 60 * 1000
            seg = [(ts, r, t) for ts, r, t in msgs if a <= ts <= b]
            seg_calls = [c for c in calls if a <= (c[0] or 0) <= b]
            trig = [m for m in msgs if m[1] == "user" and m[0] < a]
            total += len(seg)
            win_rows.append((fmt(a + 15 * 60000), fmt(b - 15 * 60000), len(seg), len(seg_calls)))
            lines.append(
                f"## 迭代窗口 {wi + 1}：{fmt(a)} ~ {fmt(b)}（对话 {len(seg)} 条，工具调用 {len(seg_calls)} 次）"
            )
            lines.append("")
            if trig:
                ts, _, t = trig[-1]
                t_show = t if len(t) <= 6000 else t[:6000] + "\n…（截断）"
                lines.append(f"### 触发指令 [{fmt(ts)}] user")
                lines.append("")
                lines.append(t_show)
                lines.append("")
            for ts, r, t in seg:
                if (
                    r == "assistant"
                    and args.max_assistant_chars
                    and len(t) > args.max_assistant_chars
                ):
                    t = t[: args.max_assistant_chars] + "\n…（截断）"
                elif r == "user" and len(t) > 6000:
                    t = t[:6000] + "\n…（截断）"
                lines.append(f"### [{fmt(ts)}] {r}")
                lines.append("")
                lines.append(t)
                lines.append("")
            if seg_calls:
                lines.append("### 本窗口工具调用索引")
                lines.append("")
                lines.append("| 时间 | 调用 |")
                lines.append("|---|---|")
                for ts, call in seg_calls:
                    lines.append(f"| {fmt(ts)} | {summarize_call(call)} |")
                lines.append("")
        d = out / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "原始对话导出.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
        print(f"{name}: 窗口 {len(chosen)} 个，对话 {total} 条")
        readme_rows.append(
            (
                name,
                desc,
                "；".join(f"{w[0]}~{w[1]}（{w[2]} 条 / {w[3]} 次调用）" for w in win_rows),
            )
        )
        win_txt = "、".join(f"{w[0]}~{w[1]}（{w[2]} 条对话，{w[3]} 次工具调用）" for w in win_rows)
        (d / "来源说明.md").write_text(
            f"""# 来源说明

- **原始件**：`原始对话导出.md`（本目录）
- **来源**：WorkBuddy 桌面端本机会话缓存（开发契约眼实际使用的 AI 工具）
  - 会话文件：`~/.workbuddy/projects/e-项目作者-26传智/{SESSION_LABEL}.jsonl`
  - 会话指纹：SHA256 `{sha}`，{len(blob)} 字节
  - 提取时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}
- **提取窗口**（按 `{sig}` 在会话中的写入/引用时间聚类）：{win_txt}
- **真实性声明**：内容为会话转录逐字摘录（user 全文；assistant
  {"全文" if args.max_assistant_chars == 0 else f"前 {args.max_assistant_chars} 字"}），
  未改写、未补写；工具调用以索引形式列出目标文件/命令，调用产物本身见仓库对应路径与 git 提交。
  本项目真实开发模式为「用户下指令 → Agent 实现」，故原始件以任务指令 + 实现说明的
  往返呈现，与整理版 `docs/prompt-log/{name}.md` 的叙事结论一致。
- **可复核性**：导出脚本 `scripts/export_prompts.py` 在仓库内，可重复执行：

  ```powershell
  .venv\\Scripts\\python.exe scripts\\export_prompts.py --verify-only
  ```
""",
            encoding="utf-8",
            newline="\n",
        )

    readme = f"""# Prompt 历史原始件归档（raw/）

docs/prompt-log/001~004 四条链的原始对话件归档，脚本随仓库分发。

## 归档方式

契约眼开发使用的 AI 工具为 **WorkBuddy 桌面端**，会话历史保留在本机：

`~/.workbuddy/projects/e-项目作者-26传智/{SESSION_LABEL}.jsonl`

- 来源指纹（本次导出时实测）：SHA256 `{sha}`，{len(blob)} 字节
- 会话缺失时的处理：脚本直接报错退出，不生成替代内容

| 步骤 | 状态 | 说明 |
|---|---|---|
| 1. 回到 AI 工具历史 | ✅ | 本机 jsonl 即原始会话列表 |
| 2. 逐条导出 4 个核心迭代 | ✅ | 按开发时间窗口逐字摘录，含 assistant 全文与工具调用索引 |
| 3. 录屏兜底 | ☑️ 不需要 | 该步骤前提是"会话已丢失"，本例不成立 |
| 4. 归档入库 | ✅ | 即本目录 |

## 各链导出窗口（实测，含对话条数与工具调用次数）

| 链 | 主题 | 导出窗口（本地时间，对话条数 / 工具调用次数） |
|---|---|---|
""" + "\n".join(f"| {n} | {d} | {w} |" for n, d, w in readme_rows) + """

## 真实性口径

- `原始对话导出.md`：user 消息剥除上下文注入后全文收录；assistant 消息全文收录
  （不再截前 1500 字）；每个窗口末尾附工具调用索引，说明改了哪个文件或跑了什么命令。
- 调用产物（源码全文）不重复贴入，代码以仓库路径与 git 提交为准；
  链路级对应关系见 `../迭代链路.md`。
- 每份附带 `来源说明.md`：会话文件、SHA256、提取窗口、提取规则，可独立复核。
- 整理版 `../001~004.md` 为叙事化梳理，与原始件的结论一致。

## 复现

```powershell
.venv\\Scripts\\python.exe scripts\\export_prompts.py --verify-only   # 只校验来源与命中
.venv\\Scripts\\python.exe scripts\\export_prompts.py                # 重新导出全部
```

`--source` 可指向其他机器的同会话文件；`--max-assistant-chars N` 可限制单条长度。
"""
    out.mkdir(parents=True, exist_ok=True)
    (out / "README.md").write_text(readme, encoding="utf-8", newline="\n")
    print("完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
