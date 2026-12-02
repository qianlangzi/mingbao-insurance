"""实际浏览器走通出单；需要本地 5173/8001 服务与 Playwright。"""
import json
import re
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "output"


def main():
    errors, warnings = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 1000}, locale="zh-CN")
        page = context.new_page()
        page.set_default_timeout(10000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: warnings.append(m.text) if m.type in ("error", "warning") else None)
        try:
            page.goto("http://127.0.0.1:5173")
            page.wait_for_load_state("networkidle")
            page.get_by_label("归属业务员编号").fill("UI" + str(int(time.time())))
            page.get_by_role("button", name="进入车险工作台").click()
            page.get_by_role("button", name="新建车辆会话").click()
            page.get_by_label("新会话车牌号").fill("沪A12345")
            page.get_by_role("dialog").get_by_role("button", name="开始办理", exact=True).click()
            page.get_by_role("button", name="使用演示行驶证").click()
            expect(page.get_by_role("heading", name="核对车辆信息")).to_be_visible()
            page.get_by_role("button", name="确认车辆信息，继续").click()
            expect(page.get_by_role("heading", name="把保障，配成你需要的样子")).to_be_visible()
            page.get_by_label("给车险助手发送消息").fill("平安交三，三者200万，明天起保")
            page.get_by_role("button", name="发送消息").click()
            expect(page.get_by_label("起保日期", exact=True)).not_to_have_value("")
            page.get_by_label("我已核对保司、险种、保额和起保日").check()
            page.evaluate("window.scrollTo(0, 0)")
            page.screenshot(path=str(OUTPUT / "workspace.png"), full_page=True)
            page.get_by_role("button", name="确认方案，继续").click()
            page.get_by_role("button", name="使用演示身份证").click()
            page.get_by_role("button", name="确认身份信息").click()
            expect(page.get_by_role("heading", name="报价前，最后核对一次")).to_be_visible()
            page.get_by_label("已核对以上信息及投保影像，确认用于本次演示报价").check()
            page.get_by_role("button", name="确认关键信息").click()
            page.get_by_role("button", name="获取报价并提交核保").click()
            expect(page.get_by_role("heading", name="核保通过，保障即将就绪")).to_be_visible()
            page.get_by_role("button", name="确认费用，创建支付订单").click()
            with context.expect_page() as popup:
                page.get_by_role("link", name="打开演示收银台").click()
            checkout = popup.value
            checkout.wait_for_load_state("networkidle")
            checkout.get_by_role("button", name="模拟支付成功").click()
            expect(checkout.get_by_role("heading", name="演示支付成功")).to_be_visible()
            checkout.close()
            page.get_by_role("button", name="核验支付并出单").click()
            expect(page.get_by_role("heading", name="保单已生成")).to_be_visible()
            with page.expect_download() as info:
                page.get_by_role("button", name="下载保单明细").click()
            info.value.save_as(str(OUTPUT / "demo-policy.json"))
            page.screenshot(path=str(OUTPUT / "policy.png"), full_page=True)
            page.reload()
            expect(page.get_by_role("heading", name="保单已生成")).to_be_visible()
            page.get_by_role("button", name="出单知识库").click()
            page.get_by_label("搜索知识库").fill("交三")
            page.get_by_role("button", name=re.compile(r"检\s*索")).click()
            expect(page.locator('.knowledge-result').first).to_be_visible()
            page.keyboard.press("Escape")
            expect(page.locator('.ant-drawer-content')).to_be_hidden()
            page.get_by_label("给车险助手发送消息").fill("还有粤B12345")
            page.get_by_role("button", name="发送消息").click()
            expect(page.locator('.topbar h1')).to_contain_text("粤B12345")
            page.get_by_role("button", name="转人工", exact=True).click()
            expect(page.get_by_role("heading", name="已交由人工协助")).to_be_visible()
            page.set_viewport_size({"width": 390, "height": 844})
            page.screenshot(path=str(OUTPUT / "mobile.png"), full_page=True)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "mobile horizontal overflow"
            salesperson = page.evaluate("JSON.parse(localStorage.getItem('motor-insurance-session')).user.salesperson_id")
            page.set_viewport_size({"width": 1440, "height": 1000})
            page.get_by_role("button", name="退出登录").click()
            page.get_by_role("button", name="我是业务员").click()
            page.get_by_label("归属业务员编号").fill(salesperson)
            page.get_by_role("button", name="进入车险工作台").click()
            expect(page.get_by_role("heading", name="已交由人工协助")).to_be_visible()
            page.get_by_label("人工处理结论").fill("已与客户核实，恢复材料收集流程")
            page.get_by_role("button", name="提交处理结论").click()
            page.get_by_role("button", name="恢复办理流程").click()
            expect(page.get_by_role("heading", name="先认识一下你的车")).to_be_visible()
            page.get_by_role("button", name="批量办理").click()
            expect(page.get_by_role("dialog", name="业务员 · 批量办理")).to_be_visible()
            policy = json.loads((OUTPUT / "demo-policy.json").read_text("utf-8"))
            assert policy["number"].startswith("DEMO-")
            assert not errors, errors
            print(json.dumps({"status": "passed", "checks": ["new customer", "OCR fixtures", "natural language plan", "identity", "quote and underwriting", "checkout popup", "payment verification", "policy download", "reload persistence", "knowledge search", "second vehicle routing", "handoff", "mobile layout", "salesperson handoff resolution", "batch interface"], "console_errors": errors, "console_warnings": warnings}, ensure_ascii=False, indent=2))
        except Exception:
            page.screenshot(path=str(OUTPUT / "browser-failure.png"), full_page=True)
            print(page.locator("body").inner_text()[-7000:])
            print("CONSOLE", warnings)
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    main()
