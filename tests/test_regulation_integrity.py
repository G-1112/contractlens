"""法规数据完整性回归：已定位的权威原文不一致不得回流。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("verify_regulations", ROOT / "scripts" / "verify_regulations.py")
assert SPEC and SPEC.loader
VERIFY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VERIFY)


def _rows() -> list[dict]:
    rows: list[dict] = []
    for path in sorted((ROOT / "data" / "regulations").glob("*.json")):
        if path.name.startswith("_"):
            continue
        rows.extend(json.loads(path.read_text(encoding="utf-8")))
    return rows


def test_no_known_regulation_mismatch() -> None:
    mismatches = [row["id"] for row in _rows() if VERIFY.check(row)[0] == "mismatch"]
    assert mismatches == []


def test_internship_corrections_keep_current_sections() -> None:
    expected = {
        "intern-001": "第十四条",
        "intern-004": "第十八条",
        "intern-005": "第十六条",
        "intern-006": "第二十条",
        "intern-007": "第十七条",
        "intern-011": "第十五条",
        "intern-012": "第二十七条",
        "intern-021": "第三十六条",
    }
    rows = {row["id"]: row for row in _rows()}
    for row_id, section in expected.items():
        assert rows[row_id]["section"] == section
        assert rows[row_id]["verified"] is True
        assert VERIFY.check(rows[row_id])[0] == "verified"
