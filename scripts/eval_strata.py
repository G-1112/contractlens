"""评测集分层与样本量检查（A-07 的「分层报告」部分，不改动任何标注）。

只做两件事，避免把「分析」说成「新样本」：
1. 统计真实标注集的**样本构成**：合同类型 × 风险类型 × 等级，标出小分母单元；
2. 如果存在 `--dump` 输出的逐条预测明细，则按同样分层计算 P/R/F1，
   并单列「LLM-only 误报」与「规则相关漏检」，不把两种失败混成一个数。

输出：docs/评测分层与样本量.md

用法：
    .venv\\Scripts\\python.exe scripts\\eval_strata.py
    .venv\\Scripts\\python.exe scripts\\eval_strata.py --dump data/evalset_real/pred_dump.json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "data" / "evalset_real" / "labels.json"
SMALL_N = 5  # 单元样本 <5 一律标注「不可单独引用」


def pct(a: int, b: int) -> str:
    return f"{a / b:.1%}" if b else "—"


def prf(tp: int, fp: int, fn: int) -> tuple[str, str, str]:
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return f"{p:.3f}", f"{r:.3f}", f"{f:.3f}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", type=Path, default=LABELS)
    ap.add_argument("--dump", type=Path, default=None, help="evaluate_accuracy.py --dump 的逐条明细")
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "评测分层与样本量.md")
    args = ap.parse_args()

    labels = json.loads(args.labels.read_text(encoding="utf-8"))
    by_type: dict[str, Counter] = defaultdict(Counter)
    gold_risk_types: Counter = Counter()
    level_by_type: dict[str, Counter] = defaultdict(Counter)

    for name, item in labels.items():
        ctype = item.get("contract_type", "unknown")
        by_type[ctype]["contracts"] += 1
        for c in item.get("clauses", []):
            by_type[ctype]["clauses"] += 1
            if c.get("is_risk"):
                by_type[ctype]["risk"] += 1
                gold_risk_types[c.get("risk_type") or "（未标类型）"] += 1
                level_by_type[ctype][c.get("level") or "（未标等级）"] += 1
            else:
                by_type[ctype]["neg"] += 1

    total_c = sum(v["clauses"] for v in by_type.values())
    total_r = sum(v["risk"] for v in by_type.values())

    lines = [
        "# 真实标注集的分层与样本量（A-07）",
        "",
        f"> 生成时间：{datetime.now().astimezone():%Y-%m-%d %H:%M:%S %Z}；"
        "脚本：`scripts/eval_strata.py`（可复跑）。",
        f"> 数据：`{args.labels.relative_to(ROOT)}`，"
        f"{len(labels)} 份合同 / {total_c} 条标注 / 其中风险 {total_r} 条。",
        "> **本文件只统计现有标注，没有新增任何样本**；模型指标只在你提供逐条预测明细时计算。",
        "",
        "## 1. 合同类型分布",
        "",
        "| 合同类型 | 合同数 | 标注条款 | 风险条款 | 非风险 | 风险占比 | 样本量提示 |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for ctype, c in sorted(by_type.items(), key=lambda kv: -kv[1]["clauses"]):
        flag = "⚠️ 风险条款 <5，不可单独引用" if c["risk"] < SMALL_N else "可用"
        lines.append(
            f"| {ctype} | {c['contracts']} | {c['clauses']} | {c['risk']} | {c['neg']} | "
            f"{pct(c['risk'], c['clauses'])} | {flag} |"
        )

    lines += [
        "",
        "## 2. 风险类型分布（金标）",
        "",
        "| 风险类型 | 条款数 | 占比 | 样本量提示 |",
        "|---|---:|---:|---|",
    ]
    for rtype, n in gold_risk_types.most_common():
        flag = "⚠️ <5，只能作定性说明" if n < SMALL_N else "可用"
        lines.append(f"| {rtype} | {n} | {pct(n, total_r)} | {flag} |")

    lines += ["", "## 3. 风险等级 × 合同类型（金标）", "", "| 合同类型 | 高 | 中 | 低 |", "|---|---:|---:|---:|"]
    for ctype in sorted(level_by_type):
        lv = level_by_type[ctype]
        lines.append(f"| {ctype} | {lv.get('高', 0)} | {lv.get('中', 0)} | {lv.get('低', 0)} |")

    if args.dump and args.dump.is_file():
        rows = json.loads(args.dump.read_text(encoding="utf-8"))
        strata: dict[tuple[str, str], Counter] = defaultdict(Counter)
        fp_source: Counter = Counter()
        for r in rows:
            gold = bool(r.get("gold_risk"))
            pred = r.get("pred_level") not in (None, "无")
            ctype = r.get("type") or "unknown"
            rtype = (r.get("risk_type") or "（未标类型）") if gold else "（非风险）"
            for key in ((ctype, "*"), ("*", rtype)):
                s = strata[key]
                if gold and pred:
                    s["tp"] += 1
                elif not gold and pred:
                    s["fp"] += 1
                    fp_source[r.get("pred_source") or "unknown"] += 1
                elif gold and not pred:
                    s["fn"] += 1
                else:
                    s["tn"] += 1
        lines += ["", "## 4. 分层的模型指标（来自逐条预测明细）", "",
                  f"> 明细：`{args.dump}`，{len(rows)} 条。", "",
                  "| 分层 | 维度 | TP | FP | FN | P | R | F1 |", "|---|---|---:|---:|---:|---|---|---|"]
        for (ctype, rtype), s in sorted(strata.items()):
            p, r_, f = prf(s["tp"], s["fp"], s["fn"])
            label = ctype if ctype != "*" else "全部类型"
            dim = rtype if rtype != "*" else "全部风险类型"
            warn = " ⚠️" if (s["tp"] + s["fn"]) < SMALL_N else ""
            lines.append(f"| {label} | {dim}{warn} | {s['tp']} | {s['fp']} | {s['fn']} | {p} | {r_} | {f} |")
        lines += ["", "### 误报来源", "", "| 判定来源 | FP |", "|---|---:|"]
        for src, n in fp_source.most_common():
            lines.append(f"| {src} | {n} |")
        lines += ["", "> `llm_only` 是模型单独判风险、没有规则或检索佐证；`rule_override` 是规则抬级。"
                  "两者失败机理不同，不能合并成一个「误报率」对外表述。"]
    else:
        lines += [
            "",
            "## 4. 分层的模型指标",
            "",
            "未提供逐条预测明细，故本节不计算任何模型指标。补测方式：",
            "",
            "```powershell",
            ".venv\\Scripts\\python.exe scripts\\evaluate_accuracy.py --real --dump data\\evalset_real\\pred_dump.json",
            ".venv\\Scripts\\python.exe scripts\\eval_strata.py --dump data\\evalset_real\\pred_dump.json",
            "```",
            "",
            "> 真实 LLM 评测会产生 API 费用，且需要项目外密钥；本仓库不内置 Key，也不预置预测结果。",
        ]

    lines += [
        "",
        "## 5. 结论边界",
        "",
        f"- 当前标注集共 {total_c} 条，风险 {total_r} 条；**多数风险类型的单元样本 <{SMALL_N}**，"
        "分类型 P/R/F1 波动主要来自小分母，不能当作稳定能力估计。",
        "- 合同类型之间严重不均衡（借款/保证占比高，劳动仅个位数），"
        "因此「总体 F1」不能外推到五类合同的平均水平。",
        "- 本文件不改变 `docs/eval-accuracy-real.md` 的历史指标；两者引用时必须同时给出口径与日期。",
        "",
    ]
    args.out.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(f"已生成 {args.out}（{len(labels)} 份 / {total_c} 条 / 风险 {total_r} 条）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
