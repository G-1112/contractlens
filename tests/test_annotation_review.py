"""真实合同人工复核页与合并器的安全 / 完整性回归。"""

from __future__ import annotations

import copy
import json
import sys

import pytest

from scripts import build_review_page, merge_annotations


def _labels(*, is_risk=False, level="无"):
    return {
        "sample.docx": {
            "clauses": [
                {
                    "index": 0,
                    "text": "样例条款",
                    "is_risk": is_risk,
                    "level": level,
                    "risk_type": "其他" if is_risk else "",
                    "reviewed": True,
                }
            ]
        }
    }


def test_review_page_escapes_script_boundaries_and_dynamic_fields():
    hostile = _labels(is_risk=True, level="高")
    hostile["</script><script>alert('filename')</script>"] = hostile.pop("sample.docx")
    clause = hostile[next(iter(hostile))]["clauses"][0]
    clause["text"] = "前缀</script><script>alert('clause')</script>\u2028后缀"
    clause["risk_type"] = "<img src=x onerror=alert(1)>"

    html = build_review_page.render(hostile)

    assert "</script><script>alert('clause')" not in html
    assert "<\\/script>" in html
    assert "\u2028" not in html and "\\u2028" in html
    assert "${esc(x.fn)}" in html
    assert '" ｜ 类型：" + esc(c.risk_type)' in html


def test_merge_accepts_consistent_complete_review(monkeypatch, tmp_path):
    current = _labels()
    reviewed = copy.deepcopy(current)
    labels_path = tmp_path / "labels.json"
    input_path = tmp_path / "labels_reviewed.json"
    labels_path.write_text(json.dumps(current), encoding="utf-8")
    input_path.write_text(json.dumps(reviewed), encoding="utf-8")
    monkeypatch.setattr(merge_annotations, "LABELS", labels_path)
    monkeypatch.setattr(
        sys,
        "argv",
        ["merge_annotations", "--file", str(input_path), "--dry-run"],
    )

    assert merge_annotations.main() == 0
    assert json.loads(labels_path.read_text(encoding="utf-8")) == current


@pytest.mark.parametrize(
    "risk,level",
    [
        (True, "无"),       # 风险布尔值与等级矛盾
        (False, "高"),      # 非风险却给风险等级
        ("false", "无"),   # 字符串不得冒充布尔值
    ],
)
def test_merge_rejects_type_or_level_contradiction(monkeypatch, tmp_path, risk, level):
    current = _labels()
    invalid = _labels(is_risk=risk, level=level)
    labels_path = tmp_path / "labels.json"
    input_path = tmp_path / "labels_reviewed.json"
    labels_path.write_text(json.dumps(current), encoding="utf-8")
    before = labels_path.read_bytes()
    input_path.write_text(json.dumps(invalid), encoding="utf-8")
    monkeypatch.setattr(merge_annotations, "LABELS", labels_path)
    monkeypatch.setattr(sys, "argv", ["merge_annotations", "--file", str(input_path)])

    assert merge_annotations.main() == 1
    assert labels_path.read_bytes() == before


def test_merge_rejects_duplicate_clause_indexes(monkeypatch, tmp_path):
    current = _labels()
    duplicated = copy.deepcopy(current)
    duplicated["sample.docx"]["clauses"].append(copy.deepcopy(duplicated["sample.docx"]["clauses"][0]))
    labels_path = tmp_path / "labels.json"
    input_path = tmp_path / "labels_reviewed.json"
    labels_path.write_text(json.dumps(current), encoding="utf-8")
    before = labels_path.read_bytes()
    input_path.write_text(json.dumps(duplicated), encoding="utf-8")
    monkeypatch.setattr(merge_annotations, "LABELS", labels_path)
    monkeypatch.setattr(sys, "argv", ["merge_annotations", "--file", str(input_path)])

    assert merge_annotations.main() == 1
    assert labels_path.read_bytes() == before
