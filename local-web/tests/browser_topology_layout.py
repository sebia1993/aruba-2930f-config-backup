"""Offline input and projection checks for the Three.js switch layout editor."""

import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

STATIC = Path(__file__).resolve().parents[1] / "static"
URL = "http://127.0.0.1/"
SETUP = """
async () => {
    const { createScene } = await import('./topology-scene.js');
    const graph = {
        nodes: [{kind:'switch',id:'a',name:'A'}, {kind:'switch',id:'b',name:'B'}],
        edges: [{id:'link', a:{node:'a',port:'1'}, b:{node:'b',port:'2'}, state:'both',
            findings:[{level:'warning',message:'링크 점검'}]}]
    };
    const settings = {expanded:[], positions:{}, editing:false};
    window.moves = [];
    window.picks = [];
    window.scene = createScene(document.querySelector('main'), {
        onNode:id => picks.push(id),
        onError:() => scene.destroy(),
        onMove:(id, pos) => { moves.push([id,pos]); settings.positions[id] = pos; }
    });
    window.update = values => scene.update(graph,Object.assign(settings,values));
    update({});
}
"""


def start_point(page):
    """Cable endpoints follow model centers, independent of label placement."""
    page.evaluate(
        "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
    )
    return page.locator(".cable").evaluate(
        "line => {const {x, y} = line.getPointAtLength(0); return [x,y]}"
    )


def drag(page, x, y, dx, dy, *, cancel=False):
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=4)
    if cancel:
        page.keyboard.press("Escape")
    page.mouse.up()


def exercise(page):
    page.evaluate(SETUP)
    tag = page.locator('[data-node-id="a"]')
    x, y = start_point(page)
    tag.press("ArrowRight")
    assert page.evaluate("moves.length") == 0
    page.evaluate("update({editing:true})")
    tag.press("ArrowRight")
    x1, y1 = start_point(page)
    assert x1 > x and abs(y - y1) < 0.1, (x, y, x1, y1)
    tag.press("Shift+ArrowRight")
    x2, y2 = start_point(page)
    assert x2 - x1 > x1 - x
    expect(tag).to_be_focused()
    tag.press("Enter")
    tag.click()
    assert page.evaluate("picks") == ["a", "a"]

    drag(page, x2, y2, 50, 15)
    x3, y3 = start_point(page)
    assert abs(x3 - x2 - 50) < 1 and abs(y3 - y2 - 15) < 1
    drag(page, x3, y3, 81, 33, cancel=True)
    assert start_point(page) == [x3, y3]
    assert page.evaluate("moves.length") == 3
    bounds = tag.bounding_box()
    drag(page, bounds["x"] + 5, bounds["y"] + 5, 48, 12)
    x4, y4 = start_point(page)
    assert abs(x4 - x3 - 48) < 1 and abs(y4 - y3 - 12) < 1
    assert page.evaluate("picks") == ["a", "a"]
    saved = page.evaluate("moves.at(-1)[1]")
    assert len(saved) == 2 and all(0 <= v <= 1 for v in saved)

    # A drag in blank space still orbits. Keyboard steps follow the screen.
    drag(page, 40, 51, 63, 18)
    rx, ry = start_point(page)
    assert abs(rx - x4) > 2
    tag.press("ArrowUp")
    rx1, ry1 = start_point(page)
    assert abs(rx1 - rx) < 0.1 and ry1 < ry
    page.evaluate("scene.reset()")
    page.evaluate("update({editing:false,positions:{}})")
    assert start_point(page) == [x, y]
    page.evaluate("v => update({positions:{a:v}})", saved)
    assert start_point(page) == [x4, y4]
    page.set_viewport_size({"width": 660, "height": 560})
    assert 330 < start_point(page)[0] < 660
    page.set_viewport_size({"width": 820, "height": 520})
    assert start_point(page) == [x4, y4]
    page.evaluate("update({positions:{a:[0,0]}})")
    assert start_point(page)[0] < x
    page.evaluate("update({positions:{a:[NaN,-1]}})")
    assert start_point(page) == [x, y]
    link = page.locator("button.topo-flagged")
    expect(link).to_have_attribute("data-finding-level", "warning")
    assert "링크 점검" in link.get_attribute("aria-label")
    page.evaluate("update({editing:true,positions:{}})")
    tag.tap()
    assert page.evaluate("picks") == ["a", "a", "a"]
    touch = page.context.new_cdp_session(page)
    for end in ("touchCancel", "touchEnd"):
        touch.send(
            "Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]}
        )
        touch.send(
            "Input.dispatchTouchEvent",
            {"type": "touchMove", "touchPoints": [{"x": x + 47, "y": y + 32}]},
        )
        touch.send("Input.dispatchTouchEvent", {"type": end, "touchPoints": []})
        xn, yn = start_point(page)
        if end == "touchCancel":
            assert [xn, yn] == [x, y]
        else:
            assert abs(xn - x - 47) < 1 and abs(yn - y - 32) < 1
    touch.detach()
    assert page.evaluate("picks") == ["a", "a", "a"]
    moves = page.evaluate("moves.length")
    page.mouse.move(xn, yn)
    page.mouse.down()
    page.mouse.move(xn + 24, yn + 15)
    expect(page.locator(".topo-world.dragging")).to_have_count(1)
    page.locator("canvas").dispatch_event("webglcontextlost")
    expect(page.locator("canvas")).to_have_count(0)
    page.mouse.up()
    assert page.evaluate("moves.length") == moves
    page.evaluate("scene.destroy()")


def dense_layout(page):
    """A selected link and a keyboard-focused switch need usable names at low zoom."""
    page.evaluate(SETUP)
    page.evaluate("""
        () => {
            const graph = {
                nodes:Array.from({length:500},(_,i)=>({id:''+i,kind:'switch',name:'N-'+i})),
                edges:Array.from({length:499},(_,i)=>({
                    id:'l'+i,a:{node:''+Math.floor(i/4)},b:{node:''+(i+1)},state:'both'
                }))
            };
            window.show = values => scene.update(graph,{expanded:[],...values});
        }
    """)
    for index in (0, 4, 10, 39, 67, 102, 139, 220, 334, 475, 498):
        page.evaluate("i => show({selectedEdge:'l'+i})", index)
        expect(page.locator(f"button.chosen[data-edge-id='l{index}']")).to_be_in_viewport()
    page.evaluate("show({editing:true})")
    hidden = page.locator("button[data-switch]").evaluate_all("""
        async tags => {
            await new Promise(resolve => requestAnimationFrame(resolve));
            return tags.find(t => t.getBoundingClientRect().right < 0)?.dataset.nodeId;
        }
    """)
    assert hidden is not None
    tag = page.locator(f"button[data-node-id='{hidden}']")
    tag.focus()
    expect(tag).to_be_in_viewport()
    tag.press("ArrowLeft")
    expect(tag).to_be_focused()
    assert page.evaluate("moves[0][0]") == hidden
    page.evaluate("scene.destroy()")
    expect(page.locator("canvas")).to_have_count(0)


def parallel_layout(page):
    """The outermost cables and selected labels still fit a narrow canvas."""
    page.evaluate(SETUP)
    page.evaluate("""
        () => {
            const graph = {
                nodes:[{kind:'switch',id:'a',name:'A'},{kind:'switch',id:'b',name:'B'}],
                edges:Array.from({length:8},(_,i)=>({
                    id:'l'+i,a:{node:'a',port:i+1},b:{node:'b',port:i+1},state:'both'
                }))
            };
            window.selectCable = i => scene.update(graph,{expanded:[],selectedEdge:'l'+i});
            selectCable(0);
        }
    """)
    for width, height in ((300, 410), (820, 520), (300, 410)):
        page.set_viewport_size({"width": width, "height": height})
        for i in (0, 7, 3):
            page.evaluate("i => selectCable(i)", i)
            tag = page.locator(f"button.chosen[data-edge-id='l{i}']")
            expect(tag).to_be_visible()
            expect(tag).to_be_in_viewport(ratio=1)
            page.wait_for_function(
                """() => {
                const path = document.querySelector('.cable.chosen');
                const mid = path.getPointAtLength(path.getTotalLength()/2);
                return mid.x >= 0 && mid.x <= innerWidth && mid.y >= 0 && mid.y <= innerHeight;
            }""",
                timeout=3000,
            )
    page.evaluate("scene.destroy()")


def main():
    chrome = os.environ.get(
        "ARUBA_WEB_CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=chrome,
            args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
        )
        page = browser.new_page(
            viewport={"width": 820, "height": 520}, has_touch=True, reduced_motion="reduce"
        )
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def fixture(route):
            url = route.request.url
            if url == URL:
                route.fulfill(content_type="text/html", body="<main></main>")
            elif url in (URL + "three.min.js", URL + "topology-scene.js"):
                route.fulfill(path=STATIC / url.removeprefix(URL), content_type="text/javascript")
            else:
                errors.append(url)
                route.abort()

        page.route("**/*", fixture)
        page.goto(URL)
        exercise(page)
        dense_layout(page)
        parallel_layout(page)
        assert not errors, errors
        browser.close()
    print("Switch editing, touch, context loss, 500-switch and narrow parallel links passed.")


if __name__ == "__main__":
    main()
