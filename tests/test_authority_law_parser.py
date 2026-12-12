"""权威法条抓取器的中文条号与正文边界回归。"""

from __future__ import annotations

import pytest

from scripts.fetch_authority_laws import cn_to_int, parse_articles


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("十", 10),
        ("十七", 17),
        ("一百二十", 120),
        ("二百零三", 203),
        ("一千二百六十", 1260),
        ("一百x", None),
    ],
)
def test_cn_to_int(text, expected):
    assert cn_to_int(text) == expected


def test_parse_articles_ignores_forward_reference_inside_body():
    text = (
        "第一条 当事人应当遵守约定。依照本法第十七条处理的，不影响本条。\n"
        "第二条 当事人可以在不违反法律规定的情况下书面补充约定。"
    )
    articles = parse_articles(text)
    assert list(articles) == ["1", "2"]
    assert "第十七条" in articles["1"]
    assert articles["2"] == "当事人可以在不违反法律规定的情况下书面补充约定。"
