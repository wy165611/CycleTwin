"""Optional local UI acceptance check. Supply a private MP4 with a visible bike lane."""
import argparse
import os
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright

from agent.server import make_server, session
from . import api


def check(weights, video, channel):
    os.environ["CT_LANE_WEIGHTS"] = str(weights.resolve(strict=True))
    with session(False, allow_empty_index=True) as ctx, make_server(ctx, 0, False, workbench=api) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel=channel)
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.set_default_timeout(60000)
                problems = []
                page.on("pageerror", lambda err: problems.append(str(err)))
                loc = page.locator
                page.goto(f"http://127.0.0.1:{server.server_port}/#/inspection")
                loc("#video-file").set_input_files(str(video.resolve(strict=True)))
                loc("#start-video").click()
                loc("#auto-outline").click()
                loc("#outline-choice").wait_for()
                job, = server.videos.jobs.values()
                assert job.result["candidates"] == []
                assert all("reviewed_outline" not in f for f in job.result["frames"])
                loc("#discard-outline").click()
                assert all("reviewed_outline" not in f for f in job.result["frames"])
                loc("#auto-outline").click()
                loc("#outline-choice").wait_for()
                loc("#add-vertex").click()
                loc("#confirm-outline").click()
                loc("[data-outline=confirmed]").wait_for()
                reviewed = job.result["frames"][0]["reviewed_outline"]
                assert reviewed["edited"] and 0 < reviewed["fraction"] <= 1
                assert job.v0["geometry_v0"]["status"] == "hold"  # no scale supplied
                page.reload()
                loc("[data-outline=confirmed]").wait_for()
                loc("#clear-outline").click()
                loc("[data-outline=confirmed]").wait_for(state="detached")
                assert "reviewed_outline" not in job.result["frames"][0]
                loc("#outline-manual").click()
                loc("#lane-form").wait_for()
                assert not problems, problems
                print(f"PASS: real model, editable frame outline, covered {reviewed['fraction']:.1%}; "
                      "discard, confirm, reload, undo, manual fallback; no distress or metric grade.")
                browser.close()
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--weights", required=True, type=Path)
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--channel", help="Use chrome for an already-installed Chrome browser")
    args = parser.parse_args()
    # Exercise the independent lane path only, with no private index, LLM, or remote detector.
    for key in tuple(os.environ):
        if key.startswith("CT_"):
            os.environ.pop(key)
    check(args.weights, args.video, args.channel)
