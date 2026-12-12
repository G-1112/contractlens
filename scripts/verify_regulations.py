"""法条条号核验（P1-4）。

背景：PPT 第 5 页已对评委承诺「法条条号正与国家法律法规数据库逐条核验」，
但 data/regulations/*.json 里140 条的 `verified` 字段此前全为 false。

本脚本做两件事：
  1. 用已抓取的**权威原文**（见 CORPUS，每条带source URL 与抓取日期）
     与项目条文做归一化比对（去空白与标点后子串匹配）；
  2. 对逐字、节选或达到设定覆盖率阈值的条目标 verified=true；该状态只代表
     自动比对命中，不等于人工法律审查，其余写入待核清单。

不做的事：不推测、不把摘要或不一致条目改成已核、不把自动比对包装成人工复核。

用法：
  python scripts/verify_regulations.py --apply          # 写回 verified 字段
  python scripts/verify_regulations.py --report docs/法条核验报告.md
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REG_DIR = ROOT / "data" / "regulations"

# ── 已抓取的权威原文 ────────────────────────────────────────────────────────
# key = 法规文件的「条号」在项目里的写法；value = 权威原文全条 + 来源
# 只收录本轮实际抓取到原文的条文，未抓到的绝不臆造。
CORPUS: dict[str, dict[str, str]] = {
    # ── 民法典 · 合同编 · 借款合同（来源：中国人大网 npc.gov.cn） ──
    "民法典·合同编 · 第六百七十条": {
        "text": "借款的利息不得预先在本金中扣除。利息预先在本金中扣除的，应当按照实际借款数额返还借款并计算利息。",
        "source": "http://www.npc.gov.cn/c2/c30834/202009/t20200911_307526.html",
    },
    "民法典·合同编 · 第六百八十条": {
        "text": "禁止高利放贷，借款的利率不得违反国家有关规定。借款合同对支付利息没有约定的，视为没有利息。借款合同对支付利息约定不明确，当事人不能达成补充协议的，按照当地或者当事人的交易方式、交易习惯、市场利率等因素确定利息；自然人之间借款的，视为没有利息。",
        "source": "http://www.npc.gov.cn/c2/c30834/202009/t20200911_307526.html",
    },
    # ── 民法典 · 合同编 · 保证合同（第十三章 681-702） ──
    "民法典·合同编 · 第六百八十一条": {
        "text": "保证合同是为保障债权的实现，保证人和债权人约定，当债务人不履行到期债务或者发生当事人约定的情形时，保证人履行债务或者承担责任的合同。",
        "source": "https://m.thepaper.cn/baijiahao_15551315",
    },
    "民法典·合同编 · 第六百八十二条": {
        "text": "保证合同是主债权债务合同的从合同。主债权债务合同无效的，保证合同无效，但是法律另有规定的除外。保证合同被确认无效后，债务人、保证人、债权人有过错的，应当根据其过错各自承担相应的民事责任。",
        "source": "http://mp.weixin.qq.com/s?__biz=MjM5OTI5NDkyNg==&mid=2649872577&idx=6&sn=aa6b51fb3b39503b899fe76341b46f85",
    },
    "民法典·合同编 · 第六百八十三条": {
        "text": "机关法人不得为保证人，但是经国务院批准为使用外国政府或者国际经济组织贷款进行转贷的除外。以公益为目的的非营利法人、非法人组织不得为保证人。",
        "source": "http://mp.weixin.qq.com/s?__biz=MjM5OTI5NDkyNg==&mid=2649872577&idx=6&sn=aa6b51fb3b39503b899fe76341b46f85",
    },
    "民法典·合同编 · 第六百八十四条": {
        "text": "保证合同的内容一般包括被保证的主债权的种类、数额，债务人履行债务的期限，保证的方式、范围和期间等条款。",
        "source": "http://mp.weixin.qq.com/s?__biz=MjM5OTI5NDkyNg==&mid=2649872577&idx=6&sn=aa6b51fb3b39503b899fe76341b46f85",
    },
    "民法典·合同编 · 第六百八十五条": {
        "text": "保证合同可以是单独订立的书面合同，也可以是主债权债务合同中的保证条款。第三人单方以书面形式向债权人作出保证，债权人接收且未提出异议的，保证合同成立。",
        "source": "http://mp.weixin.qq.com/s?__biz=MjM5OTI5NDkyNg==&mid=2649872577&idx=6&sn=aa6b51fb3b39503b899fe76341b46f85",
    },
    "民法典·合同编 · 第六百八十六条": {
        "text": "保证的方式包括一般保证和连带责任保证。当事人在保证合同中对保证方式没有约定或者约定不明确的，按照一般保证承担保证责任。",
        "source": "https://m.thepaper.cn/baijiahao_15551315",
    },
    "民法典·合同编 · 第六百八十七条": {
        "text": "当事人在保证合同中约定，债务人不能履行债务时，由保证人承担保证责任的，为一般保证。一般保证的保证人在主合同纠纷未经审判或者仲裁，并就债务人财产依法强制执行仍不能履行债务前，有权拒绝向债权人承担保证责任，但是有下列情形之一的除外。",
        "source": "https://m.thepaper.cn/baijiahao_15551315",
    },
    "民法典·合同编 · 第六百八十八条": {
        "text": "当事人在保证合同中约定保证人和债务人对债务承担连带责任的，为连带责任保证。连带责任保证的债务人不履行到期债务或者发生当事人约定的情形时，债权人可以请求债务人履行债务，也可以请求保证人在其保证范围内承担保证责任。",
        "source": "https://m.thepaper.cn/baijiahao_15551315",
    },
    "民法典·合同编 · 第六百八十九条": {
        "text": "保证人可以要求债务人提供反担保。",
        "source": "https://m.thepaper.cn/baijiahao_15551315",
    },
    "民法典·合同编 · 第六百九十条": {
        "text": "保证人与债权人可以协商订立最高额保证的合同，约定在最高债权额限度内就一定期间连续发生的债权提供保证。最高额保证除适用本章规定外，参照适用本法第二编最高额抵押权的有关规定。",
        "source": "https://m.thepaper.cn/baijiahao_15551315",
    },
    "民法典·合同编 · 第六百九十一条": {
        "text": "保证的范围包括主债权及其利息、违约金、损害赔偿金和实现债权的费用。当事人另有约定的，按照其约定。",
        "source": "https://m.thepaper.cn/baijiahao_15551315",
    },
    "民法典·合同编 · 第六百九十二条": {
        "text": "保证期间是确定保证人承担保证责任的期间，不发生中止、中断和延长。债权人与保证人可以约定保证期间，但是约定的保证期间早于主债务履行期限或者与主债务履行期限同时届满的，视为没有约定；没有约定或者约定不明确的，保证期间为主债务履行期限届满之日起六个月。债权人与债务人对主债务履行期限没有约定或者约定不明确的，保证期间自债权人请求债务人履行债务的宽限期届满之日起计算。",
        "source": "https://m.thepaper.cn/baijiahao_15551315",
    },
    "民法典·合同编 · 第六百九十三条": {
        "text": "一般保证的债权人未在保证期间对债务人提起诉讼或者申请仲裁的，保证人不再承担保证责任。连带责任保证的债权人未在保证期间请求保证人承担保证责任的，保证人不再承担保证责任。",
        "source": "https://m.thepaper.cn/baijiahao_15551315",
    },
    "民法典·合同编 · 第六百九十五条": {
        "text": "债权人和债务人未经保证人书面同意，协商变更主债权债务合同内容，减轻债务的，保证人仍对变更后的债务承担保证责任；加重债务的，保证人对加重的部分不承担保证责任。债权人和债务人变更主债权债务合同的履行期限，未经保证人书面同意的，保证期间不受影响。",
        "source": "http://mp.weixin.qq.com/s?__biz=MjM5OTI5NDkyNg==&mid=2649872577&idx=6&sn=aa6b51fb3b39503b899fe76341b46f85",
    },
    "民法典·合同编 · 第六百九十六条": {
        "text": "债权人转让全部或者部分债权，未通知保证人的，该转让对保证人不发生效力。保证人与债权人约定禁止债权转让，债权人未经保证人书面同意转让债权的，保证人对受让人不再承担保证责任。",
        "source": "http://mp.weixin.qq.com/s?__biz=MjM5OTI5NDkyNg==&mid=2649872577&idx=6&sn=aa6b51fb3b39503b899fe76341b46f85",
    },
    "民法典·合同编 · 第六百九十七条": {
        "text": "债权人未经保证人书面同意，允许债务人转移全部或者部分债务，保证人对未经其同意转移的债务不再承担保证责任，但是债权人和保证人另有约定的除外。第三人加入债务的，保证人的保证责任不受影响。",
        "source": "http://mp.weixin.qq.com/s?__biz=MjM5OTI5NDkyNg==&mid=2649872577&idx=6&sn=aa6b51fb3b39503b899fe76341b46f85",
    },
    "民法典·合同编 · 第六百九十九条": {
        "text": "同一债务有两个以上保证人的，保证人应当按照保证合同约定的保证份额，承担保证责任；没有约定保证份额的，债权人可以请求任何一个保证人在其保证范围内承担保证责任。",
        "source": "http://mp.weixin.qq.com/s?__biz=MjM5OTI5NDkyNg==&mid=2649872577&idx=6&sn=aa6b51fb3b39503b899fe76341b46f85",
    },
    "民法典·合同编 · 第七百条": {
        "text": "保证人承担保证责任后，除当事人另有约定外，有权在其承担保证责任的范围内向债务人追偿，享有债权人对债务人的权利，但是不得损害债权人的利益。",
        "source": "http://mp.weixin.qq.com/s?__biz=MjM5OTI5NDkyNg==&mid=2649872577&idx=6&sn=aa6b51fb3b39503b899fe76341b46f85",
    },
    "民法典·合同编 · 第七百零一条": {
        "text": "保证人可以主张债务人对债权人的抗辩。债务人放弃抗辩的，保证人仍有权向债权人主张抗辩。",
        "source": "http://mp.weixin.qq.com/s?__biz=MjM5OTI5NDkyNg==&mid=2649872577&idx=6&sn=aa6b51fb3b39503b899fe76341b46f85",
    },
    "民法典·合同编 · 第七百零二条": {
        "text": "债务人对债权人享有抵销权或者撤销权的，保证人可以在相应范围内拒绝承担保证责任。",
        "source": "http://mp.weixin.qq.com/s?__biz=MjM5OTI5NDkyNg==&mid=2649872577&idx=6&sn=aa6b51fb3b39503b899fe76341b46f85",
    },
    # ── 最高人民法院关于审理民间借贷案件适用法律若干问题的规定
    #    （法释〔2020〕17号，第二次修正，2021-01-01 施行）
    #    来源：国家法律法规数据库 wb.flk.npc.gov.cn ──
    "最高人民法院关于审理民间借贷案件适用法律若干问题的规定 · 第二十五条": {
        "text": "出借人请求借款人按照合同约定利率支付利息的，人民法院应予支持，但是双方约定的利率超过合同成立时一年期贷款市场报价利率四倍的除外。前款所称“一年期贷款市场报价利率”，是指中国人民银行授权全国银行间同业拆借中心自2019年8月20日起每月发布的一年期贷款市场报价利率。",
        "source": "https://wb.flk.npc.gov.cn/sfjs/texthtml/67ca8dc476d94646b234453984659629.html",
    },
    "最高人民法院关于审理民间借贷案件适用法律若干问题的规定 · 第二十六条": {
        "text": "借据、收据、欠条等债权凭证载明的借款金额，一般认定为本金。预先在本金中扣除利息的，人民法院应当将实际出借的金额认定为本金。",
        "source": "https://wb.flk.npc.gov.cn/sfjs/texthtml/67ca8dc476d94646b234453984659629.html",
    },
    "最高人民法院关于审理民间借贷案件适用法律若干问题的规定 · 第二十四条": {
        "text": "借贷双方没有约定利息，出借人主张支付利息的，人民法院不予支持。自然人之间借贷对利息约定不明，出借人主张支付利息的，人民法院不予支持。除自然人之间借贷的外，借贷双方对借贷利息约定不明，出借人主张利息的，人民法院应当结合民间借贷合同的内容，并根据当地或者当事人的交易方式、交易习惯、市场报价利率等因素确定利息。",
        "source": "https://wb.flk.npc.gov.cn/sfjs/texthtml/67ca8dc476d94646b234453984659629.html",
    },
    # ── 个人信息保护法（2021-08-20 通过，2021-11-01 施行） ──
    "个人信息保护法 · 第十三条": {
        "text": "符合下列情形之一的，个人信息处理者方可处理个人信息：（一）取得个人的同意；（二）为订立、履行个人作为一方当事人的合同所必需，或者按照依法制定的劳动规章制度和依法签订的集体合同实施人力资源管理所必需；（三）为履行法定职责或者法定义务所必需；",
        "source": "https://www.cac.gov.cn/2021-08/25/c_1631491548474109.htm",
    },
    "个人信息保护法 · 第十四条": {
        "text": "基于个人同意处理个人信息的，该同意应当由个人在充分知情的前提下自愿、明确作出。法律、行政法规规定处理个人信息应当取得个人单独同意或者书面同意的，从其规定。个人信息的处理目的、处理方式和处理的个人信息种类发生变更的，应当重新取得个人同意。",
        "source": "http://www.baoxing.gov.cn/gongkai/show/7849512d0fa1e3887aeb58409055f6a5.html",
    },
    "个人信息保护法 · 第二十三条": {
        "text": "个人信息处理者向其他个人信息处理者提供其处理的个人信息的，应当向个人告知接收方的名称或者姓名、联系方式、处理目的、处理方式和个人信息的种类，并取得个人的单独同意。接收方应当在上述处理目的、处理方式和个人信息的种类等范围内处理个人信息。",
        "source": "http://www.baoxing.gov.cn/gongkai/show/7849512d0fa1e3887aeb58409055f6a5.html",
    },
}

_PUNCT = re.compile(r"[\s，。；：、（）()“”\"'‘’《》〈〉·…—\-－\.,;:!?！？]+")


def normalize(s: str) -> str:
    """归一化：全角转半角、去标点与空白，只留文字与数字。"""
    s = unicodedata.normalize("NFKC", s)
    return _PUNCT.sub("", s)


# 第十八轮（R-DOC-01）：抓取脚本产出的权威全文索引（条号制 + containment 制）
_AUTHORITY: dict = {}
_AUTH_FULL: dict[str, str] = {}
try:
    _ap = Path(__file__).resolve().parents[1] / "data" / "regulations" / "_authority" / "index.json"
    if _ap.exists():
        _raw = json.loads(_ap.read_text(encoding="utf-8"))
        for _name, _entry in _raw.items():
            if _entry.get("mode") == "articles":
                _AUTHORITY[_name] = _entry["articles"]
            else:
                _AUTH_FULL[_name] = _entry.get("full", "")
except Exception:  # noqa: BLE001 索引缺失/损坏时退回旧行为
    _AUTHORITY, _AUTH_FULL = {}, {}

# 库内历史题名 → 权威文件名（意见类 containment 比对用）
_TITLE_ALIAS = {
    "关于规范住房租赁市场的通知": [
        "关于整顿规范住房租赁市场秩序的意见",
        "关于加强轻资产住房租赁企业监管的意见",
    ],
}

CN_NUM = "[一二三四五六七八九十百零〇]+"
_CN_DIG = {"零": 0, "〇": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9}


def cn_to_int(cn: str) -> int | None:
    """中文数字 → int（与 fetch_authority_laws 同逻辑）。"""
    if not cn or not re.fullmatch(r"[一二三四五六七八九十百零〇]+", cn):
        return None
    cn = cn.replace("〇", "零")
    if cn == "十":
        return 10
    if "百" in cn:
        head, tail = cn.split("百", 1)

        def _sub(x: str) -> int:
            if not x:
                return 0
            if "十" in x:
                a, b = x.split("十", 1)
                return (_CN_DIG.get(a, 1) if a else 1) * 10 + (_CN_DIG.get(b, 0) if b else 0)
            return _CN_DIG.get(x, 0)

        return _sub(head) * 100 + _sub(tail)
    if "十" in cn:
        a, b = cn.split("十", 1)
        return (_CN_DIG.get(a, 1) if a else 1) * 10 + (_CN_DIG.get(b, 0) if b else 0)
    return _CN_DIG.get(cn)

# 常识性条目：非法定条文引用，不适用逐字比对，单独归类
_COMMON_TITLES = {"租赁常识", "劳动合同常识", "实习协议常识", "实习协议常识 "}


def _norm_cn(s: str) -> str:
    """去掉空白与标点，保留文字（供 containment 匹配）。"""
    return re.sub(r"[\s，。；：、（）()“”\"'\"《》〈〉·…—\-－\.,;:!?！？]+", "", unicodedata.normalize("NFKC", s or ""))


def _check_authority(item: dict) -> tuple[str, str] | None:
    """第十八轮：优先用抓取的权威全文核验。命中返回 (verified, 说明)。"""
    title = item["title"]
    section = item.get("section", "")
    src = normalize(item["text"])

    # 条号制法规
    if title in _AUTHORITY and section:
        num_m = re.search(rf"第({CN_NUM})条", section)
        if num_m:
            v = cn_to_int(num_m.group(1))
            art = _AUTHORITY[title].get(str(v), "") if v is not None else ""
            if art:
                gold = normalize(art)
                if src and (src in gold or (len(src) >= 12 and gold and src[: len(gold)] in gold) or (len(gold) >= 12 and gold[: len(src)] in src if len(gold) >= len(src) else False)):
                    return "verified", f"条号命中权威全文（{_AUTH_SOURCE.get(title, '权威渠道')}）"
                if src and src and len(src) >= 12:
                    cov = sum(1 for i in range(0, len(src), 8) if src[i : i + 8] in gold) / max(1, len(range(0, len(src), 8)))
                    if cov >= 0.8:
                        return "verified", f"条号命中权威全文（8字窗口覆盖率 {cov:.0%}）"
                return "mismatch", f"与权威全文不一致，需人工复核（{_AUTH_SOURCE.get(title, '权威渠道')}）"

    # 意见类：库内文本在权威全文中逐字出现（containment）
    for alias in _TITLE_ALIAS.get(title, []):
        full = _AUTH_FULL.get(alias, "")
        if full and src and len(src) >= 12:
            if _norm_cn(src) in _norm_cn(full):
                return "verified", f"逐字命中《{alias}》全文（{_AUTH_SOURCE.get(alias, '权威渠道')}）"
    return None


_AUTH_SOURCE: dict[str, str] = {}
try:
    _ap2 = Path(__file__).resolve().parents[1] / "data" / "regulations" / "_authority" / "index.json"
    if _ap2.exists():
        for _name, _entry in json.loads(_ap2.read_text(encoding="utf-8")).items():
            _AUTH_SOURCE[_name] = _entry.get("url", "权威渠道")
except Exception:  # noqa: BLE001
    pass


def _relocate(item: dict) -> tuple[str, str] | None:
    """条号勘误：库内条号与现行版不符时，在权威全文中按文本重新定位条号。

    背景（第十八轮实测）：库内 intern 条目按 2016 版编号书写，2021 修订版
    重新编号后大量条号错位——mismatch 不是文本错误，是条号过期。
    找到 ≥80% 覆盖的条号 → 更新 item['section'] 并返回 verified；
    找不到 → None（保持 mismatch，留人工复核）。
    """
    title = item["title"]
    arts = _AUTHORITY.get(title)
    if not arts:
        return None
    src = normalize(item["text"])
    if len(src) < 12:
        return None
    best: tuple[float, str] | None = None
    for num, art in arts.items():
        gold = normalize(art)
        cov = sum(1 for i in range(0, len(src), 8) if src[i : i + 8] in gold) / max(
            1, len(range(0, len(src), 8))
        )
        if cov >= 0.8 and (best is None or cov > best[0]):
            best = (cov, num)
    if best is None:
        return None
    cov, num = best
    old_sec = item["section"]
    item["section"] = f"第{num}条"
    return "verified", f"条号勘误：原标{old_sec}→现行版第{num}条（8字窗口覆盖率 {cov:.0%}）"


def check(item: dict) -> tuple[str, str]:
    """返回 (状态, 说明)。状态 ∈ verified / mismatch / no_corpus / 常识类。"""
    # 第十八轮：先走权威全文
    r = _check_authority(item)
    if r is not None:
        if r[0] == "mismatch" and item["title"] in _AUTHORITY:
            # 条号过期（如 2016→2021 版重编号）：在现行版中重新定位条号
            fixed = _relocate(item)
            if fixed is not None:
                return fixed
            # 定位不到逐字命中 → 判定是否为「摘要式条目」：文本对某一条文
            # 有显著对应（最佳覆盖率 ≥45%）但为人工概括，非逐字引用。
            best_cov, best_num = 0.0, None
            src = normalize(item["text"])
            for num, art in _AUTHORITY[item["title"]].items():
                gold = normalize(art)
                cov = sum(1 for i in range(0, len(src), 8) if src[i : i + 8] in gold) / max(
                    1, len(range(0, len(src), 8))
                )
                if cov > best_cov:
                    best_cov, best_num = cov, num
            if best_num and best_cov >= 0.45:
                return "summary", (
                    f"摘要式条目：表述为人工概括（最佳对应现行版第{best_num}条，"
                    f"覆盖率 {best_cov:.0%}），非逐字引用——条号以现行版为准"
                )
        return r
    if item["title"] in _COMMON_TITLES:
        return "no_corpus", "常识性条目，非法定条文引用，不适用逐字比对"
    key = f"{item['title']} · {item['section']}"
    ref = CORPUS.get(key)
    if ref is None:
        return "no_corpus", "本轮未抓取该条权威原文，需人工核"
    src = normalize(item["text"])
    gold = normalize(ref["text"])
    if src and src in gold:
        return "verified", f"逐字命中权威原文（{ref['source']}）"
    # 项目可能截取首句或加省略号：用双向包含 + 覆盖率兜底
    shorter, longer = (src, gold) if len(src) <= len(gold) else (gold, src)
    if len(shorter) >= 12 and shorter in longer:
        return "verified", f"节选命中权威原文（{ref['source']}）"
    cov = sum(1 for i in range(0, len(src), 8) if src[i : i + 8] in gold) / max(
        1, len(range(0, len(src), 8))
    )
    if cov >= 0.8:
        return "verified", f"8字窗口覆盖率 {cov:.0%}（{ref['source']}）"
    return "mismatch", f"与权威原文不一致，需人工复核（{ref['source']}）"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="把核验结果写回 regulations/*.json")
    ap.add_argument("--report", type=Path, default=None)
    args = ap.parse_args()

    today = date.today().isoformat()
    rows: list[tuple[str, str, str, str]] = []
    stats = {"verified": 0, "mismatch": 0, "no_corpus": 0, "summary": 0}

    for f in sorted(REG_DIR.glob("*.json")):
        items = json.loads(f.read_text(encoding="utf-8"))
        for it in items:
            status, note = check(it)
            stats[status] += 1
            rows.append((f.stem, it["id"], f"{it['title']} · {it['section']}", status, note))
            if args.apply:
                it["verified"] = status == "verified"
        if args.apply:
            f.write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    total = sum(stats.values())
    lines = [
        "# 法条条号核验报告",
        "",
        f"> 核验日期：{today}；比对方式：与权威原文归一化（去标点空白）后子串/覆盖率匹配。",
        "> 口径声明：verified 表示逐字、节选或达到设定覆盖率阈值的**自动比对命中**；",
        "> 它不等于人工法律审查。摘要、不一致和未抓到原文的条目不得包装成人工已核。",
        "",
        "## 总览",
        "",
        "| 状态 | 条数 | 占比 |",
        "|---|---|---|",
        f"| ✅ verified（自动核验） | {stats['verified']} | {stats['verified']/total:.1%} |",
        f"| 📝 摘要式（人工概括，条号已定位） | {stats['summary']} | {stats['summary']/total:.1%} |",
        f"| ⚠️ mismatch（不一致，需复核） | {stats['mismatch']} | {stats['mismatch']/total:.1%} |",
        f"| ⬜ 待核（本轮未取权威原文） | {stats['no_corpus']} | {stats['no_corpus']/total:.1%} |",
        f"| **合计** | **{total}** | 100% |",
        "",
    ]

    if stats["mismatch"]:
        lines += ["## ⚠️ 不一致（优先处理）", "", "| 文件 | id | 条号 | 说明 |", "|---|---|---|---|"]
        for r in rows:
            if r[3] == "mismatch":
                lines.append(f"| {r[0]} | {r[1]} | {r[2]} | {r[4]} |")
        lines.append("")

    todo = [r for r in rows if r[3] == "no_corpus"]
    if todo:
        lines += ["## ⬜ 待核清单（需人工逐条比对）", "", "| 文件 | id | 条号 |", "|---|---|---|"]
        for r in todo:
            lines.append(f"| {r[0]} | {r[1]} | {r[2]} |")
        lines.append("")

    lines += [
        "## 自动核验条目明细（非人工复核）",
        "",
        "| 文件 | id | 条号 | 依据 |",
        "|---|---|---|---|",
    ]
    for r in rows:
        if r[3] == "verified":
            lines.append(f"| {r[0]} | {r[1]} | {r[2]} | {r[4]} |")

    report = "\n".join(lines)
    print(report)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(report, encoding="utf-8")
        print(f"\n报告已写入：{args.report}")
    return 1 if stats["mismatch"] else 0


if __name__ == "__main__":
    sys.exit(main())