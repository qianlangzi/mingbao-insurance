"""Render the issued confirmation as a printable PDF.

Without an insurer gateway this system cannot issue a statutory policy. It issues a
signed-off 投保确认书 instead: complete underwriting facts, the exact rate table used and
an explicit statement that cover starts only after the insurer accepts the case.
"""

import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.models import COVERAGES

FONT = "STSong-Light"
_registered = False


def _font():
    global _registered
    if not _registered:
        pdfmetrics.registerFont(UnicodeCIDFont(FONT))
        _registered = True
    return FONT


def _styles():
    font = _font()
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "t", parent=base["Title"], fontName=font, fontSize=20, leading=28
        ),
        "sub": ParagraphStyle(
            "s", parent=base["Normal"], fontName=font, fontSize=9, leading=14, textColor=colors.grey
        ),
        "h2": ParagraphStyle(
            "h2", parent=base["Heading2"], fontName=font, fontSize=12, leading=18, spaceBefore=8
        ),
        "body": ParagraphStyle("b", parent=base["Normal"], fontName=font, fontSize=9.5, leading=16),
        "cell": ParagraphStyle("c", parent=base["Normal"], fontName=font, fontSize=9, leading=14),
        "warn": ParagraphStyle(
            "w", parent=base["Normal"], fontName=font, fontSize=9, leading=15, textColor=colors.HexColor("#8a4b00")
        ),
    }


def _money(cents):
    return f"{cents / 100:,.2f} 元"


def _table(rows, styles, widths=None):
    data = [[Paragraph(str(cell), styles["cell"]) for cell in row] for row in rows]
    table = Table(data, colWidths=widths, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d9d9d9")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f5f5f5")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return table


def render_confirmation(case, policy, settings):
    styles = _styles()
    vehicle, identity, plan, quote = (
        policy["vehicle"],
        policy["identity"],
        policy["plan"],
        policy["quote"],
    )
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"投保确认书 {policy['number']}",
        author=settings.policy_issuer,
    )
    story = [
        Paragraph("机动车保险投保确认书", styles["title"]),
        Paragraph(
            f"编号 {policy['number']}　|　签发机构 {settings.policy_issuer}"
            f"　|　签发时间 {policy['issued_at'][:19].replace('T', ' ')}",
            styles["sub"],
        ),
        Spacer(1, 8),
        Paragraph("一、投保人与被保险人", styles["h2"]),
        _table(
            [
                ["项目", "投保人", "被保险人"],
                ["姓名", identity["applicant_name"], identity["insured_name"]],
                ["证件号码", identity["applicant_id"], identity["insured_id"]],
                ["手机号", identity["phone"], identity["phone"]],
                ["与车主关系", identity.get("relation") or "本人", identity.get("insured_relation") or "本人"],
            ],
            styles,
            [28 * mm, 65 * mm, 65 * mm],
        ),
        Paragraph("二、保险标的", styles["h2"]),
        _table(
            [
                ["项目", "内容", "项目", "内容"],
                ["车牌号", vehicle["plate"] or "—", "车架号", vehicle["vin"]],
                ["品牌型号", vehicle["brand"], "初次登记", vehicle["registration_date"]],
                ["使用性质", vehicle["use_type"], "车辆类型", vehicle["vehicle_type"]],
                ["核定座位", f"{vehicle['seats']} 座", "能源类型", vehicle["energy"]],
                ["过户车辆", "是" if vehicle["is_transfer"] else "否", "改装", "是" if vehicle["modified"] else "否"],
                ["上年出险", f"{vehicle['previous_claims']} 次", "上年承保", vehicle["previous_insurer"]],
            ],
            styles,
            [26 * mm, 62 * mm, 26 * mm, 62 * mm],
        ),
        Paragraph("三、承保方案与保费", styles["h2"]),
    ]
    rows = [["险种", "保额 / 说明", "计算依据", "保费"]]
    limits = {
        "third_party": plan.get("third_party_amount"),
        "damage": plan.get("damage_amount"),
        "driver": plan.get("seat_amount"),
        "passenger": plan.get("seat_amount"),
        "medical": plan.get("medical_amount"),
    }
    for item in quote["items"]:
        limit = limits.get(item["code"])
        rows.append(
            [
                COVERAGES[item["code"]],
                _money(limit) if limit else "法定限额",
                item.get("basis", ""),
                _money(item["premium_cents"]),
            ]
        )
    rows.append(["合计", "", "", _money(quote["premium_cents"])])
    story.append(_table(rows, styles, [34 * mm, 30 * mm, 78 * mm, 30 * mm]))
    story += [
        Spacer(1, 6),
        Paragraph(
            f"费率版本 {quote.get('rate_version', '—')}　|　保险公司 {plan['insurer']}"
            f"　|　保险期间 {policy['effective_at'][:10]} 零时起 至 {policy['expires_at'][:10]} 二十四时止",
            styles["sub"],
        ),
        Paragraph("四、核保结论", styles["h2"]),
        Paragraph(case["underwriting"].get("reason", ""), styles["body"]),
        Paragraph("五、声明", styles["h2"]),
        Paragraph(
            "1. 本确认书由出单服务台根据投保人提交的资料与本地核保规则出具，用于确认承保要素与保费计算结果。",
            styles["body"],
        ),
        Paragraph(
            "2. 保险责任自保险公司正式承保并签发保单时开始。本确认书不是保单，不单独构成保险保障。",
            styles["body"],
        ),
        Paragraph(
            "3. 车辆使用性质、改装状态、出险记录或证件信息发生变化时，须重新核保。",
            styles["body"],
        ),
        Spacer(1, 10),
        Paragraph(
            f"收款方式：{policy.get('payment', {}).get('collector', '—')}"
            f"　|　收款凭证：{policy.get('payment', {}).get('reference', '—')}"
            f"　|　收款金额：{_money(policy.get('payment', {}).get('amount_cents', 0))}",
            styles["warn"],
        ),
    ]
    doc.build(story)
    return buffer.getvalue()
