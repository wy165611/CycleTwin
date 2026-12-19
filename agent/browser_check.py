"""Standalone UI regression. Start both loopback services with the documented commands."""
import json
import os
from shutil import which
from playwright.sync_api import sync_playwright, expect


def check(browser, width):
    context = browser.new_context(viewport={"width": width, "height": 812})
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(7000)
    page.goto("http://127.0.0.1:8765/")
    expect(page.locator("#send")).to_be_enabled()
    expect(page.locator("#mode")).to_have_text("合成演示")
    expect(page.locator("#model")).to_have_text("模拟 · 待请求")

    def fits():
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    def submit(text):
        page.fill("#question", text)
        with page.expect_response("**/ask") as response:
            page.click("#send")
        data = response.value.json()
        panel = page.locator("article").last
        expect(panel.locator(".answer")).to_have_text(data["answer"])
        assert panel.locator("details").count() == len(data["events"])
        for i, event in enumerate(data["events"]):
            item = panel.locator("details").nth(i)
            item.locator("summary").click()
            assert json.loads(item.locator("pre").inner_text()) == event["data"]
        fits()
        return panel, data

    fits()
    panel, data = submit("巡检照片")
    ref = data["events"][0]["data"]["citations"][0]
    expect(panel.locator("blockquote b").first).to_have_text("原文摘录 · " + ref["document"] + " · PDF 第 2 页")
    expect(panel.locator("blockquote div").first).to_have_text(ref["quote"])
    assert submit("再查一次")[1]["routing"] == "context"
    other = page.context.new_page()
    other.goto(page.url)
    other.fill("#question", "再查一次")
    other.click("#send")
    expect(other.locator("article strong")).to_contain_text("无证据")
    other.close()
    page.click("#reset")
    assert submit("再查一次")[1]["status"] == "no_evidence"
    panel, data = submit("巡检照片报告")
    assert len(data["events"]) == 4 and "草稿" in data["answer"]
    expect(submit("风险")[0].locator("strong")).to_contain_text("未实现")
    expect(submit("/args")[0].locator("strong")).to_contain_text("执行失败")
    expect(page.locator("#model")).to_contain_text("返回无效")
    assert submit("/down")[1]["routing"] == "model_unavailable"
    expect(page.locator("#model")).to_contain_text("上次失败")
    page.fill("#question", "/slow")
    page.click("#send")
    expect(page.locator("article").last).to_have_text("正在核对…")
    page.click("#cancel")
    expect(page.locator("article").last).to_contain_text("已取消等待")
    assert submit("骑行")[1]["status"] == "ok"
    expect(page.locator("#model")).to_contain_text("上次成功")
    page.route("**/ask", lambda route: route.abort(), times=1)
    page.fill("#question", "查询病害")
    page.click("#send")
    expect(page.locator("article").last).to_contain_text("请求未完成")
    expect(page.locator("#question")).to_have_value("查询病害")
    assert submit("查询病害")[1]["status"] == "ok"
    assert not errors, errors
    context.close()
    print(f"{width}px passed")


if __name__ == "__main__":
    chromium = os.getenv("CT_CHROMIUM") or which("chromium")
    if not chromium:
        raise SystemExit("Set CT_CHROMIUM to an installed Chromium executable")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chromium, args=["--disable-background-networking"])
        for width in (1280, 360):
            check(browser, width)
        browser.close()
