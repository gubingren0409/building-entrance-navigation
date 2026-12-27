"""Exercise the local guide against restored geometry. Run start-guide.cmd first."""
import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright


def check(page, port, output):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def submit(action):
        action()
        page.locator("#journey").wait_for()
        print(page.locator("#summary").inner_text(), flush=True)
        return page.locator("#summary").inner_text()

    def snap(name):
        if output:
            page.wait_for_timeout(300)
            page.screenshot(path=output / (name + ".png"))

    def frame(index):
        return submit(lambda: page.locator("#frames button").nth(index).click())

    def choose(node):
        return submit(lambda: page.click(f'[data-node="{node}"]'))

    def destination(name, node, origin="quincy"):
        page.click("#reset")
        page.click(f'[data-start="{origin}"]')
        page.select_option("#dest", name)
        page.locator("#door-list button").first.wait_for()
        snap("select-" + name)
        return choose(node)

    page.goto(f"http://127.0.0.1:{port}/guide")
    page.locator("[data-start=gate]").wait_for()
    assert page.locator("#dest option[value=yard_entry]").count() == 0
    assert page.locator("#step").count() == 0
    assert page.locator("#dest").is_disabled()
    assert "341 米" in destination("widener", 1727, "gate")
    page.click("#pick")
    page.locator("#door-list [data-node]").first.wait_for()
    assert page.locator("#door-list [data-node]").count() == 2
    assert "最近" in page.locator('[data-node="8723387673"]').inner_text()
    assert "最近" not in page.locator('[data-node="1727"]').inner_text()
    assert "本机" not in page.locator("#picker").inner_text()
    north = 8723387673
    first = choose(north)
    assert "怀德纳北门" in first
    snap("home")
    page.click("#follow")
    moved = submit(lambda: page.locator("#canvas").click(position={"x": 390, "y": 251}))
    assert "184 米" in moved
    page.click("#follow")
    destination("widener", north, "gate")
    bypass = submit(lambda: page.click("#play"))
    page.click("#play")
    assert "怀德纳北门" in bypass and "511 米" in bypass
    snap("detour")
    assert "247 米" in frame(2)
    page.click("#vision")
    assert page.locator("#method").is_hidden() and page.locator("#detect").is_hidden()
    assert page.locator(".aerial-door").count() == 2
    snap("aerial")
    page.locator(".aerial-door").first.click()
    assert "怀德纳北门" in choose(north)
    assert "马萨诸塞大道自动门" in frame(3)
    snap("door")
    assert "247 米" in frame(4)
    assert "247 米" in frame(5)
    assert page.locator("#closed-note").is_visible()
    snap("closed")

    before = destination("widener", 1727, "brattle")
    works = frame(1)
    assert "361 米" in works and "296 米" in before
    snap("brattle")
    page.click("#alerts")
    assert "剑桥市公共工程局" in page.locator("#content").inner_text()
    assert "E06" not in page.locator("#content").inner_text()
    snap("sources")
    page.click("#close")
    assert "296 米" in frame(2)
    assert page.locator("#dest option[value=sever], #dest option[value=university]").count() == 2
    assert page.locator("#dest option[value=lamont]").count() == 0
    assert "59 米" in destination("harvard", 12303553749, "gate")
    assert "最后一段" not in page.locator("#arrival").inner_text()
    assert "Morgan Gate" in frame(1)
    assert "59 米" in frame(2)
    assert "莱曼楼庭院侧入口" in destination("lehman", 688404503, "gate")
    assert "寒假" in page.locator("#closed-note").inner_text()
    page.click("#vision")
    assert page.locator(".aerial-door").count() == 1
    snap("lehman")
    page.click("#aerial-back")
    assert "Morgan Gate" in frame(1)
    snap("alternate")
    assert "霍顿东侧主入口" in destination("houghton", 1736)
    page.click("#photo")
    page.wait_for_function("document.querySelector('#content img')?.naturalWidth > 0")
    snap("photo")
    page.click("#close")
    destination("widener", north, "gate")
    page.set_viewport_size({"width": 390, "height": 844})
    snap("mobile")
    with page.expect_response("**/walk/plan") as live:
        page.click("#live")
    assert live.value.ok and "replay" not in live.value.json()
    page.wait_for_function("!document.querySelector('#summary').innerText.includes('正在计算')")
    page.click("#alerts")
    page.locator("#modal").wait_for()
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"http://127.0.0.1:{port}/guide?research=1")
    page.locator("[data-start=gate]").wait_for()
    destination("widener", north, "gate")
    page.click("#vision")
    page.get_by_text("门前通道边缘与登记位置吻合。", exact=False).wait_for()
    page.get_by_text("前往怀德纳北门",exact=True).wait_for()
    snap("approach")
    assert "怀德纳北门" in submit(lambda: page.click("#apply"))
    destination("harvard", 12303553749, "gate")
    page.click("#vision")
    page.get_by_text("YOLO 入口框", exact=False).wait_for()
    snap("detector")
    assert "哈佛大厅南门" in submit(lambda: page.click("#apply"))
    assert not errors, errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=8926, type=int)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--channel", default="msedge")
    args = parser.parse_args()
    if args.output:
        args.output.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as tools:
        browser = tools.chromium.launch(channel=args.channel)
        try:
            check(browser.new_page(viewport={"width": 1440, "height": 900}, locale="zh-CN"),
                  args.port, args.output)
        finally:
            browser.close()
