"""通过浏览器 IME 协议回归车牌输入，避免 fill() 跳过拼音组合过程。"""
import json
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900}, locale="zh-CN")
        page.set_default_timeout(10000)
        errors = []
        create_requests = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda request: create_requests.append(request.post_data_json) if request.method == "POST" and request.url.endswith("/api/v1/cases") else None)
        try:
            page.goto("http://127.0.0.1:5173")
            page.wait_for_load_state("networkidle")
            page.get_by_label("归属业务员编号").fill("IME" + str(time.time_ns()))
            page.get_by_role("button", name="进入车险工作台").click()
            page.get_by_role("button", name="新建车辆会话").click()
            field = page.get_by_label("新会话车牌号")
            field.focus()
            cdp = page.context.new_cdp_session(page)

            cdp.send("Input.imeSetComposition", {"text": "hu", "selectionStart": 2, "selectionEnd": 2})
            expect(field).to_have_value("hu")
            expect(page.get_by_role("dialog").get_by_role("button", name="开始办理")).to_be_disabled()
            field.dispatch_event("keydown", {"key": "Enter", "code": "Enter", "keyCode": 229, "isComposing": True, "bubbles": True})
            assert create_requests == [], "选择输入法候选字不应创建会话"
            cdp.send("Input.insertText", {"text": "沪"})
            field.dispatch_event("keyup", {"key": "Enter", "code": "Enter", "keyCode": 13, "isComposing": False, "bubbles": True})
            expect(field).to_have_value("沪")
            field.press_sequentially("a12345")
            expect(field).to_have_value("沪a12345")
            field.press("Enter")
            expect(page.get_by_role("dialog")).to_be_hidden()
            expect(page.locator(".topbar h1")).to_contain_text("沪A12345")
            assert create_requests == [{"identifier": "沪A12345"}]

            page.get_by_role("button", name="新建车辆会话").click()
            field.fill("huA12345")
            page.get_by_role("dialog").get_by_role("button", name="开始办理").click()
            expect(page.get_by_role("alert")).to_contain_text("请输入完整车牌号")
            assert len(create_requests) == 1, "错误输入不应请求服务端"
            expect(field).to_have_value("huA12345")
            field.fill("粤ｂＤ１２３４５")
            expect(page.get_by_role("alert")).to_have_count(0)
            field.press("Enter")
            expect(page.locator(".topbar h1")).to_contain_text("粤BD12345")
            assert create_requests[-1] == {"identifier": "粤BD12345"}

            page.get_by_role("button", name="新建车辆会话").click()
            field.fill("lsvab1234n1234567")
            field.press("Enter")
            expect(page.locator(".topbar h1")).to_contain_text("LSVAB1234N1234567")

            page.get_by_role("button", name="新建车辆会话").click()
            expect(field).to_have_value("")
            page.get_by_role("dialog").get_by_role("button", name="开始办理").click()
            expect(page.locator(".topbar h1")).to_contain_text("新车投保")
            assert len(create_requests) == 4
            assert not errors, errors
            print(json.dumps({"status": "passed", "checks": ["IME 拼音保持原样", "组合态 Enter 不提交", "中文候选字正确替换拼音", "普通车牌与小写字母", "错误在字段旁显示且保留输入", "全角输入与新能源车牌", "小写 VIN", "留空建会话"], "created_cases": len(create_requests), "page_errors": errors}, ensure_ascii=False, indent=2))
        except Exception:
            (ROOT / "output").mkdir(exist_ok=True)
            page.screenshot(path=str(ROOT / "output/vehicle-input-failure.png"), full_page=True)
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    main()
