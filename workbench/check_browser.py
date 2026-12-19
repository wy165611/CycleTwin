"""Optional end-to-end checks. Uses disposable synthetic data and a random loopback port."""
import argparse
from contextlib import contextmanager
from dataclasses import replace
import json
from threading import Thread

from playwright.sync_api import expect, sync_playwright

from agent.server import make_server, session
from . import api


@contextmanager
def serving(ctx, demo=True):
    with make_server(ctx, 0, demo, workbench=api) as server:
        thread = Thread(target=server.serve_forever, args=(.02,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def check_layout(page):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), page.url
    assert page.evaluate("""() => [...document.querySelectorAll('.table-wrap')].every(
        e => e.scrollWidth <= e.clientWidth + 1)"""), page.url


def check(browser, url, width):
    mobile = width <= 800
    page = browser.new_page(viewport={"width": width, "height": 844 if mobile else 900},
                            locale="zh-CN", reduced_motion="reduce")
    page.set_default_timeout(7000)
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.on("request", lambda req: errors.append("External request: " + req.url)
            if not req.url.startswith((url + "/", "blob:")) else None)
    loc = page.locator

    def go(route):
        if mobile:
            loc("#menu").click()
        loc(f'#navigation [href="#/{route}"]').click()
        expect(loc(f'#navigation [href="#/{route}"]')).to_have_attribute("aria-current", "page")
        check_layout(page)

    page.goto(url)
    expect(loc(".main-value")).to_contain_text("0.90")
    expect(loc("#mode")).to_have_text("合成演示")
    expect(loc("#composer")).to_have_count(0)
    check_layout(page)
    if mobile:
        loc("#menu").click()
        page.keyboard.press("Escape")
        expect(loc("#menu")).to_have_attribute("aria-expanded", "false")
        loc("#menu").click()
    loc("#help").click()
    expect(loc("dialog")).to_be_visible()
    page.keyboard.press("Escape")
    if mobile:
        loc(".scrim").click(position={"x": width - 10, "y": 100})
    loc("#station").press("Home")
    expect(loc(".main-value")).to_contain_text("2.50")
    expect(loc("#prev")).to_be_disabled()
    loc("#next").click()
    expect(loc("#position")).to_have_text("0.10 m")
    loc('[data-view="plan"]').click()
    # Click inside the lane, independent of the CSS viewport or SVG scaling.
    point = loc(".road-plane").evaluate("""el => {
      const {x,y} = new DOMPoint(300,125).matrixTransform(el.getScreenCTM()); return [x,y];
    }""")
    page.mouse.click(*point)
    expect(loc("#position")).to_have_text("3.00 m")
    loc("#dataset").select_option("curb")
    expect(loc(".main-value")).to_contain_text("1.80")
    expect(loc("#readout")).to_contain_text("28%")
    loc(".map-count").click()
    expect(loc(".record")).to_contain_text("synthetic-curb-1")
    loc("#query").fill("none")
    expect(loc("#no-matches")).to_be_visible()
    loc("#query").fill("curb")
    loc("[data-locate]").click()
    expect(loc("#position")).to_have_text("3.00 m")
    check_layout(page)
    loc("[data-station]").last.click()
    expect(loc("#position")).to_have_text("6.00 m")
    loc("[data-station]").nth(1).click()
    loc('[data-view="iso"]').click()
    go("cycling")
    expect(loc(".metric-row")).to_have_count(3)
    expect(loc(".behavior")).to_contain_text("75%")
    go("priority")
    expect(loc(".rank-graph")).to_contain_text("0.44")
    for key in ("crossing", "offset", "slowdown"):
        loc(f'[name="{key}"]').press("Home")
    loc("#weights button").click()
    expect(loc("#weight-message")).to_contain_text("正权重")
    loc('[name="crossing"]').press("End")
    loc("#weights button").click()
    expect(loc(".rank-graph")).to_contain_text("0.20")
    loc("#restore-weights").click()
    expect(loc(".rank-graph")).to_contain_text("0.44")
    go("inspection")
    loc("#run-demo").click()
    expect(loc(".workflow .state.pending")).to_have_count(0, timeout=20000)
    report = {"mode": "synthetic", "status": "passed", "steps": {
        key: {"status": "passed", "private": "<script>do_not_export</script>"}
        for key in ("probe", "frames", "labels", "srt", "log", "geometry_demo")}}
    report["steps"]["frames"]["frame_count"] = 4
    loc("#report-file").set_input_files({"name": "report.json", "mimeType": "application/json",
                                           "buffer": json.dumps(report).encode()})
    expect(loc(".workflow")).to_contain_text("抽取 4 帧")
    loc("#report-file").set_input_files({"name": "bad.json", "mimeType": "application/json",
                                           "buffer": b"{}"})
    expect(loc("#workflow-error")).to_contain_text("无法读取")
    expect(loc(".workflow")).to_contain_text("抽取 4 帧")
    loc("#export").click()
    with page.expect_download() as event:
        loc("#json").click()
    result = event.value.path().read_text()
    assert "do_not_export" not in result and "observations" not in result
    assert json.loads(result)["geometry"]["selected"]["max_clear_m"] == 1.8
    page.evaluate("window.print = () => window.printed = document.querySelector('#printout').textContent")
    loc("#export").click()
    loc("#print").click()
    assert "合成演示" in page.evaluate("window.printed")
    loc("#clear-report").click()
    expect(loc(".workflow .pending")).to_have_count(6)
    go("sections")
    loc(".compact-agent" if mobile else ".agent-link").click()
    expect(loc("#session-state")).to_have_text("新会话")
    expect(loc("#dataset")).to_have_value("curb")
    loc("#question").fill("查询病害记录和来源")
    with page.expect_response(url + "/ask") as response:
        loc("#send").click()
    data = response.value.json()
    assert data["status"] == "ok" and data["events"][0]["data"]["scenario"] == "synthetic-curb"
    expect(loc("#thread article")).to_have_count(1)
    page.reload()
    expect(loc("#session-state")).to_have_text("会话已恢复")
    expect(loc("#thread article")).to_have_count(1)
    check_layout(page)
    loc("#back-to-workbench").click()
    expect(page).to_have_url(url + "/#/sections")
    expect(loc("#dataset")).to_have_value("curb")
    expect(loc(".main-value")).to_contain_text("1.80")
    go("overview")
    assert not errors, errors
    page.close()
    print(f"{width}px: navigation, geometry, ranking, report, Agent and restoration passed", flush=True)


def check_local(browser, url):
    page = browser.new_page()
    page.goto(url)
    loc = page.locator
    expect(loc("#mode")).to_have_text("本地资料")
    expect(loc("#content")).to_contain_text("选择一个已授权的数据集")
    loc("#dataset").select_option("unavailable")
    expect(loc("#content")).to_contain_text("缺少对应文件")
    expect(loc(".main-value")).to_have_count(0)
    loc('[href="#/priority"]').click()
    expect(loc("#content")).to_contain_text("仅供合成实验")
    expect(loc("#weights")).to_have_count(0)
    loc('[href="#/inspection"]').click()
    expect(loc("#import")).to_be_visible()
    expect(loc("#run-demo")).to_have_count(0)
    page.close()
    print("Local mode: missing data and demo isolation passed", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", choices=["chromium", "chrome", "webkit"], default="chromium")
    parser.add_argument("--widths", nargs="+", type=int, default=[1440, 390])
    args = parser.parse_args()
    with sync_playwright() as pw, session(True) as ctx:
        if args.browser == "webkit":
            browser = pw.webkit.launch()
        else:
            browser = pw.chromium.launch(channel="chrome" if args.browser == "chrome" else None)
        try:
            with serving(ctx) as url:
                for width in args.widths:
                    check(browser, url, width)
            with serving(replace(ctx, allowed=("unavailable",)), demo=False) as url:
                check_local(browser, url)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
