"""由课程的规则优先意图路由迁移为车险业务意图。"""

import re
from datetime import timedelta

from app.models import COVERAGES, today


def parse_message(text, case):
    compact = re.sub(r"\s", "", text)
    if any(
        word in compact
        for word in ("转人工", "人工客服", "识别错", "识别不对", "OCR错误", "识别有误")
    ):
        return {"intent": "handoff", "reason": text}
    if re.fullmatch(r"(你好[呀啊]?|您好|嗨|hello|hi|谢谢|多谢|再见)[！!。~～]*", compact.lower()):
        return {"intent": "greeting"}
    if any(
        word in compact
        for word in (
            "什么是",
            "是什么",
            "什么意思",
            "区别",
            "怎么理解",
            "保什么",
            "赔不赔",
            "需要哪些",
            "要哪些",
            "怎么处理",
            "如何处理",
            "包括什么",
            "包含什么",
            "有什么用",
            "是否需要",
            "要什么材料",
            "要什么资料",
        )
    ):
        return {"intent": "knowledge"}
    if any(
        word in compact
        for word in (
            "跑滴滴",
            "营运车",
            "货运",
            "公司名下",
            "企业投保",
            "改装车",
            "租赁",
        )
    ):
        return {
            "intent": "handoff",
            "reason": "需核实实际用途、企业或专项承保材料：" + text,
        }
    if "全险" in compact:
        return {
            "intent": "clarify",
            "reply": "“全险”需要明确险种组合。你希望包含交强险、车损险、第三者责任险和座位险中的哪些？三者保额准备选多少？",
        }
    if any(word in compact for word in ("驾乘", "划痕", "节假日", "精神抚慰", "代步险", "停驶")):
        return {
            "intent": "clarify",
            "reply": "这项附加责任需要进一步确认产品配置。可在知识检索中查看对应术语，或点击转人工确认可承保方案。",
        }
    if "去年" in compact and any(w in compact for w in ("沿用", "按", "一样", "不变")):
        return {"intent": "renewal"}
    if any(word in compact for word in ("推荐", "怎么选", "怎么买")):
        return {"intent": "recommendation"}
    patch = {}
    for insurer in ("平安", "人保", "太平洋"):
        if insurer in compact:
            patch["insurer"] = insurer
    coverages = list(case.get("plan", {}).get("coverages", []))
    if any(w in compact for w in ("单交", "只买交强", "只投交强", "纯交强")):
        coverages = ["compulsory"]
        patch["coverages"] = coverages
    elif "交三" in compact or "含损" in compact:
        coverages = ["compulsory", "third_party"]
        if any(w in compact for w in ("交三损", "交三车", "含损")):
            coverages.append("damage")
        if "座" in compact:
            coverages += ["driver", "passenger"]
        patch["coverages"] = coverages
    aliases = {
        "交强": ["compulsory"],
        "三者": ["third_party"],
        "三责": ["third_party"],
        "车损": ["damage"],
        "座位": ["driver", "passenger"],
        "医保外": ["medical"],
    }
    for word, codes in aliases.items():
        if word not in compact:
            continue
        negative = re.search(r"(?:不要|去掉|不买|取消|不含)" + word, compact)
        for code in codes:
            if negative and code in coverages:
                coverages.remove(code)
            elif not negative and code not in coverages:
                coverages.append(code)
        patch["coverages"] = coverages
    for words, field in [
        (r"(?:三者|三责)", "third_party_amount"),
        (r"车损", "damage_amount"),
        (r"(?:座位|每座)", "seat_amount"),
        (r"医保外", "medical_amount"),
    ]:
        match = re.search(
            words
            + r"(?:险|保额|改为|改到|改成|修改|调整|到|为|上|买|保|选|是|提高|降低|加|额度|责任险)*([0-9]+)(万|元)?",
            compact,
        )
        if match:
            number = int(match[1])
            patch[field] = (
                number * 10000
                if match[2] == "万" or (match[2] is None and number <= 1000)
                else number
            )
    if re.fullmatch(r"\d+(万|元)", compact) and case.get("pending_fields", [])[:1] == [
        "third_party_amount"
    ]:
        patch["third_party_amount"] = int(re.search(r"\d+", compact)[0]) * (
            10000 if "万" in compact else 1
        )
    match = re.search(r"(20\d{2})[-年/](\d{1,2})[-月/](\d{1,2})日?", compact)
    if match:
        patch["start_date"] = f"{match[1]}-{int(match[2]):02}-{int(match[3]):02}"
    elif any(w in compact for w in ("明天", "次日")):
        patch["start_date"] = (today() + timedelta(days=1)).isoformat()
    elif "今天" in compact:
        patch["start_date"] = today().isoformat()
    return {"intent": "plan", "patch": patch} if patch else {"intent": "knowledge"}


def pending_fields(plan):
    fields = []
    if not plan.get("coverages"):
        fields.append("coverages")
    for code, key in [
        ("third_party", "third_party_amount"),
        ("damage", "damage_amount"),
        ("driver", "seat_amount"),
        ("passenger", "seat_amount"),
        ("medical", "medical_amount"),
    ]:
        if code in plan.get("coverages", []) and not plan.get(key) and key not in fields:
            fields.append(key)
    for key in ("start_date", "insurer"):
        if not plan.get(key):
            fields.append(key)
    if (
        plan.get("coverages")
        and "compulsory" not in plan["coverages"]
        and not plan.get("existing_compulsory_end")
    ):
        fields.append("existing_compulsory_end")
    return fields


FIELD_NAMES = {
    "coverages": "险种组合",
    "third_party_amount": "三者保额",
    "damage_amount": "车损保额",
    "seat_amount": "每座保额",
    "medical_amount": "医保外保额",
    "start_date": "起保日期",
    "insurer": "保险公司",
    "existing_compulsory_end": "现有交强险到期日",
}


def describe_plan(plan):
    labels = [COVERAGES.get(code, code) for code in plan.get("coverages", [])]
    text = f"当前方案：{plan.get('insurer') or '待选保司'}，{' + '.join(labels) or '待选险种'}。"
    if "third_party" in plan.get("coverages", []) and plan.get("third_party_amount"):
        text += f"三者保额 {plan['third_party_amount'] / 10000:g} 万元。"
    if plan.get("start_date"):
        text += f"起保日 {plan['start_date']}。"
    return text
