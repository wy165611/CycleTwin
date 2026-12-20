"""Exercise the video UI with generated MP4 only and disposable loopback services."""
import argparse
from io import BytesIO
import json
import os
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from agent.server import session
from .check_browser import check_layout, serving
from .video.detectors import MarkerDetector, Settings
from .video.gateway import make_gateway
from .video.media import example


def capture(page, folder, name):
    if folder:
        page.evaluate("window.scrollTo(0, 0)")
        page.locator("#toast").wait_for(state="hidden")
        page.evaluate("document.activeElement.blur()")
        page.screenshot(path=folder / f"{name}.png", full_page=True, animations="disabled")


def check(browser, url, width, data, folder):
    page = browser.new_page(viewport={"width": width, "height": 844 if width < 800 else 900},
                            locale="zh-CN", reduced_motion="reduce")
    page.set_default_timeout(10000)
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.on("request", lambda req: errors.append("External: " + req.url)
            if not req.url.startswith((url + "/", "blob:")) else None)
    loc = page.locator

    def go(route):
        if width <= 800:
            loc("#menu").click()
        loc(f'#navigation [href="#/{route}"]').click()
        expect(loc(f'#navigation [href="#/{route}"]')).to_have_attribute("aria-current", "page")
        check_layout(page)

    def screenshot(name):
        capture(page, folder, f"{name}-{width}")

    page.goto(url + "/#/inspection")
    expect(loc("#start-video")).to_be_disabled()
    with page.expect_file_chooser() as event:
        loc("#pick-video").click()
    fname = "无人机_临时" + "1234567890" * 8 + "_<>.MP4"
    event.value.set_files(dict(name=fname, mimeType="video/mp4", buffer=data))
    expect(loc("#start-video")).to_be_enabled()
    check_layout(page)
    loc("#sample-rate").select_option("1")
    loc("#start-video").click()
    expect(loc("#mode")).to_have_text("仅抽帧")
    expect(loc(".frame-inspector")).to_contain_text("未运行模型")
    expect(loc('.frame-inspector [href="#/distress"]')).to_have_count(0)
    expect(loc("#frame-index")).to_have_attribute("max", "4")
    preview = loc("#dataset").input_value()
    screenshot("preview")
    go("overview")
    expect(loc("#content")).to_contain_text("仅完成视频解码")
    expect(loc(".main-value")).to_have_count(0)
    go("inspection")
    loc("#new-video").click()
    loc("#try-example").click()
    expect(loc("#mode")).to_have_text("合成联调")
    expect(loc(".frame-inspector")).to_contain_text("模拟坑槽")
    expect(loc('.frame-inspector [href="#/distress"]')).to_be_visible()
    expect(loc("#frame-index")).to_have_value("3")
    job = loc("#dataset").input_value()
    assert job != preview
    loc("#frame-index").press("ArrowRight")
    expect(loc("#video-viewer")).to_contain_text("00:02.00")
    loc("[data-move='-1']").click()
    expect(loc("#frame-index")).to_have_value("3")
    expect(loc("#frame-overlay image")).to_be_visible()
    check_layout(page)
    screenshot("review")
    go("overview")
    expect(loc(".map-count")).to_contain_text("投影 2 个")
    expect(loc(".main-value")).to_be_visible()
    screenshot("overview")
    loc(".map-count").click()
    loc("#filter-candidates").fill("D0001")
    expect(loc(".video-record")).to_have_count(1)
    loc("#filter-candidates").fill("")
    loc('[data-review="confirmed"]').first.click()
    expect(loc('[data-review="confirmed"]').first).to_have_attribute("aria-pressed","true")
    loc('[data-review="dismissed"]').last.click()
    expect(loc('[data-review="dismissed"]').last).to_have_attribute("aria-pressed","true")
    screenshot("archive")
    loc("[data-frame]").first.click()
    expect(loc("#frame-index")).to_have_value("0")
    go("sections")
    expect(loc(".map-count")).to_contain_text("投影 1 个")
    loc("#start-map").click()
    check_layout(page)
    # Leave room for WebKit's transient overlay scrollbar on narrow windows.
    for x,y in [(40,65),(760,65),(760,385),(40,385)]:
        point = loc("#frame-overlay").evaluate("""(el,p) => {
            const pt = new DOMPoint(...p).matrixTransform(el.getScreenCTM());
            return [pt.x, pt.y];
        }""", [x,y])
        page.mouse.click(*point)
    expect(loc("#frame-overlay circle")).to_have_count(4)
    for name,value in dict(width_m="3.2",length_m="7.2",error_m="0.1",reference="test-plane").items():
        loc(f'[name="{name}"]').fill(value)
    screenshot("calibrate")
    loc('#calibration-form button[type="submit"]').click()
    expect(loc(".main-value")).to_be_visible()
    expect(loc("#content")).to_contain_text("test-plane")
    go("cycling")
    expect(loc("#content")).to_contain_text("不关联骑行样本")
    expect(loc(".metric-row")).to_have_count(0)
    # A video job's priority route shows the V0 panel (app.js render), not the review summary.
    go("priority")
    expect(loc("#priority-v0")).to_have_attribute("data-job", job)
    expect(loc("#weights")).to_have_count(0)
    loc('#priority-v0 select[name="separation"]').select_option("non_physical_or_crossable")
    loc('#priority-v0 button[type="submit"]').click()
    expect(loc("#priority-v0-message")).to_have_text("计算完成。")
    expect(loc("#priority-v0-output .v0-result")).to_be_visible()
    loc("#export").click()
    with page.expect_download() as event:
        loc("#json").click()
    raw = event.value.path().read_text()
    result = json.loads(raw)
    assert "无人机_临时" not in raw and "data:image" not in raw
    assert result["video"]["calibration"]["frame"] == 0
    assert result["repair_experiment"] is None and result["geometry"]["count"] == 1
    page.evaluate("window.print = () => window.printed = document.querySelector('#printout').textContent")
    loc("#export").click()
    loc("#print").click()
    assert "test-plane" in page.evaluate("window.printed")
    loc(".compact-agent" if width <= 800 else ".agent-link").click()
    expect(loc("#dataset")).to_have_value(job)
    loc("#question").fill("查询病害记录")
    with page.expect_response(url + "/ask") as response:
        loc("#send").click()
    event = response.value.json()["events"][0]
    assert event["data"]["confirmed"] == event["data"]["count"] == 1
    loc("#back-to-workbench").click()
    expect(loc("#dataset")).to_have_value(job)
    go("inspection")
    expect(loc("#frame-index")).to_have_value("0")
    loc("#dataset").select_option(preview)
    expect(loc(".frame-inspector")).to_contain_text("未运行模型")
    for key in [preview, job]:
        loc(f'[data-remove-job="{key}"]').click()
        loc("#delete-job").click()
        expect(loc(f'[data-remove-job="{key}"]')).to_have_count(0)
    expect(loc("#try-example")).to_be_visible()
    expect(loc("#dataset option")).to_have_count(2)
    go("overview")
    expect(loc(".main-value")).to_be_visible()
    assert not errors, errors
    page.close()
    print(f"{width}px: upload, evidence, review, projection, export, Agent and removal passed",flush=True)


class TestGateway(MarkerDetector):
    task = "detect"
    sha256 = "a" * 64
    settings = Settings()


def check_remote(browser, ctx, data):
    token = "local-browser-test-only"
    with make_gateway(TestGateway(), token, 0) as gateway:
        thread = Thread(target=gateway.serve_forever, args=(.01,), daemon=True)
        thread.start()
        try:
            endpoint = f"http://127.0.0.1:{gateway.server_port}/v1/detect"
            with patch.dict(os.environ, CT_VIDEO_ENDPOINT=endpoint, CT_VIDEO_TOKEN=token,
                            CT_VIDEO_WEIGHTS=""), serving(ctx, demo=False) as url:
                page = browser.new_page(viewport={"width":390, "height":844})
                page.set_default_timeout(10000)
                loc = page.locator
                page.goto(url + "/#/inspection")
                expect(loc("#try-example")).to_have_count(0)
                expect(loc("#consent")).to_be_visible()
                loc("#video-file").set_input_files(dict(name="test.mp4",mimeType="video/mp4",buffer=data))
                expect(loc("#start-video")).to_be_disabled()
                loc("#consent").check()
                expect(loc("#start-video")).to_be_enabled()
                loc("#start-video").click()
                expect(loc("#mode")).to_have_text("远程 YOLO")
                expect(loc("#video-viewer")).to_contain_text("模拟裂缝")
                expect(loc("#content")).not_to_contain_text(token)
                page.goto(url + "/#/sections")
                expect(loc("#content")).to_contain_text("待标定")
                expect(loc(".main-value")).to_have_count(0)
                page.goto(url + "/#/cycling")
                loc("#link-observations").select_option("demo")
                expect(loc(".metric-row")).to_have_count(3)
                loc("#link-observations").select_option("")
                expect(loc(".metric-row")).to_have_count(0)
                page.close()
        finally:
            gateway.shutdown()
            thread.join()
    print("Separate model endpoint: consent, identification, calibration gate and observation link passed",flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", choices=["chromium","chrome","webkit"], default="chromium")
    parser.add_argument("--widths", nargs="+", type=int, default=[1440,390])
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    if args.capture:
        args.capture.mkdir(parents=True,exist_ok=True)
    output = BytesIO()
    example(output)
    with sync_playwright() as pw, session(True) as ctx:
        browser = pw.webkit.launch() if args.browser == "webkit" else pw.chromium.launch(
            channel="chrome" if args.browser == "chrome" else None)
        try:
            with serving(ctx) as url:
                for width in args.widths:
                    check(browser, url, width, output.getvalue(), args.capture)
            check_remote(browser, ctx, output.getvalue())
        finally:
            browser.close()


if __name__ == "__main__":
    main()
