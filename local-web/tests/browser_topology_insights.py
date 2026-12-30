"""Use the same authenticated session and the same four-switch snapshot as browser_topology."""

from copy import deepcopy
from pathlib import Path

from playwright.sync_api import expect


def shot(page, folder, name):
    if folder:
        page.evaluate("window.scrollTo(0,0)")
        page.evaluate(
            "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
        )
        page.screenshot(path=str(Path(folder) / ("topology-" + name + ".png")), full_page=True)


def tool(page, name):
    return page.locator(".topo-tools [aria-controls=topology" + name + "]")


def transient_failure(page, snapshot):
    """Keep edits pending across a failed read and a reload without guessing by IP."""

    def display(result):
        page.evaluate("result => topologyTools.finish(result, false)", result)

    failed = deepcopy(snapshot)
    index = next(i for i, node in enumerate(failed["nodes"]) if node["id"] == "192.0.2.2")
    device = failed["nodes"][index]
    device.update(
        error="SSH 접속 시간 초과", chassis_id="", pending_layout_key=device.pop("layout_key")
    )
    stored = "JSON.parse(sessionStorage.getItem('2930f.topology.view')).data"
    original = page.evaluate(stored)[index]
    assert original[0] and original[1] == ["교육센터", "동관", "2층"]
    filters = page.locator("#topologyGroupFilter")
    note = page.locator("#topologyLayoutNote")
    display(failed)
    expect(filters).to_be_disabled()
    expect(note).to_contain_text("자동 배치")
    raw = page.evaluate("sessionStorage.getItem('2930f.topology.view')")
    for private in (device["id"], snapshot["nodes"][index]["chassis_id"], device["name"]):
        assert private not in raw

    # Reload the failed snapshot; the server fixture's real job ID stays the same.
    page.route("**/api/topology", lambda route: route.fulfill(json={"snapshot": failed}))
    try:
        page.reload()
        expect(page.locator("#topologySummary")).to_contain_text("실패 1대")
        expect(filters).to_be_disabled()
        expect(note).to_contain_text("자동 배치")
    finally:
        page.unroute("**/api/topology")
    display(snapshot)
    expect(filters.locator("option")).to_have_count(4)
    expect(note).to_contain_text("사용자 배치")
    assert page.evaluate(stored)[index] == original
    display(failed)
    replacement = deepcopy(snapshot)
    replacement["nodes"][index].update(chassis_id="020000-0000fe", layout_key="a" * 64)
    display(replacement)
    expect(filters).to_be_disabled()
    expect(note).to_contain_text("자동 배치")
    assert page.evaluate(stored)[index] == [None, None]
    display(snapshot)
    page.locator("#dismissStatus").click()


def check_insights(page, shots):
    """Using topology tools must not require a new device query."""
    count = page.locator("#topologyMatches")
    detail = page.locator("#topologyDetail")
    scope = page.locator("#topologyScope")
    # A broken toolbar reference must not hide an unrelated part of the page.
    findings_tool = tool(page, "Findings")
    findings_tool.evaluate("button => button.setAttribute('aria-controls', 'topologySummary')")
    try:
        tool(page, "Changes").click()
        expect(page.locator("#topologySummary")).to_be_visible()
        expect(page.locator("#topologyChangeHint")).to_contain_text("같은 세션")
    finally:
        tool(page, "Summary").evaluate(
            "button => button.setAttribute('aria-controls', 'topologyFindings')"
        )
    tool(page, "Paths").click()
    trace = page.locator("#topologyTrace")
    expect(trace).to_be_disabled()
    page.locator("#topologyStart").select_option("192.0.2.1")
    page.locator("#topologyEnd").select_option(label="AP-201")
    trace.click()
    expect(scope).to_contain_text("CORE-01 → SW-2F → AP-201")
    expect(scope).to_contain_text("한쪽 확인 1개 포함")
    expect(count).to_contain_text("2 / 5")
    page.locator("#topologySearch").fill("missing")
    expect(page.locator("#topologyEmpty")).to_be_visible()
    page.locator("#topologySearch").fill("")
    expect(count).to_contain_text("2 / 5")
    page.locator("#topologyMode").select_option("impact")
    page.locator("#topologyEnd").select_option("192.0.2.2")
    trace.click()
    expect(scope).to_contain_text("1대 · AP-201")
    expect(page.locator("#topologyScene [data-edge-id]")).to_have_count(2)
    page.locator("#topologyImpact summary").click()
    expect(page.locator("#topologyImpact div")).to_contain_text("AP-201")
    shot(page, shots, "impact")
    page.locator("#topologyMode").select_option("near")
    trace.click()
    expect(count).to_contain_text("3 / 5")
    page.locator("#topologyUnscope").click()
    expect(count).to_contain_text("5 / 5")
    tool(page, "Groups").click()
    page.locator("#topologyGroupNode").select_option("192.0.2.2")
    page.locator("#topologySite").fill("교육센터")
    page.locator("#topologyBuilding").fill("동관")
    page.locator("#topologyFloor").fill("2층")
    page.locator("#topologySaveGroup").click()
    filters = page.locator("#topologyGroupFilter")
    expect(filters.locator("option")).to_have_count(4)
    tool(page, "Paths").click()
    page.locator("#topologyMode").select_option("impact")
    page.locator("#topologyEnd").select_option("192.0.2.2")
    trace.click()
    expect(page.locator("#topologyImpact")).to_be_visible()
    tool(page, "Groups").click()
    filters.select_option(index=3)
    expect(page.locator("#topologyImpact")).to_be_hidden()
    expect(count).to_contain_text("2 / 5")
    expect(detail).to_contain_text("교육센터 / 동관 / 2층")
    page.set_viewport_size({"width": 375, "height": 812})
    shot(page, shots, "groups")
    for width in (320, 375, 680, 1024, 1181, 1440):
        page.set_viewport_size({"width": width, "height": 980})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
        for selector in (".topo-tools", "#topologyGroups", "#topologyScope"):
            assert page.locator(selector).evaluate("el => el.scrollWidth <= el.clientWidth"), (
                width,
                selector,
            )
    page.locator("#topologyClear").click()
    expect(scope).to_be_hidden()
    tool(page, "Groups").click()
    arrange = page.locator("#topologyArrange")
    tag = page.locator('#topologyScene [data-node-id="192.0.2.2"]')
    arrange.click()
    tag.press("ArrowRight")
    tag.press("Shift+ArrowRight")
    page.locator("#topologySaveLayout").click()
    expect(page.locator("#topologyLayoutNote")).to_contain_text("사용자 배치")
    page.reload()
    expect(page.locator("#topologyScene canvas")).to_be_visible()
    expect(page.locator("#topologyLayoutNote")).to_contain_text("사용자 배치")
    snapshot = page.evaluate("async () => (await api('/api/topology')).snapshot")
    transient_failure(page, snapshot)
    tool(page, "Groups").click()
    page.locator("#topologyGroupNode").select_option("192.0.2.2")
    page.locator("#topologySite").fill("교육센터")
    page.locator("#topologySaveGroup").click()
    expect(filters.locator("option")).to_have_count(2)
    page.locator("#topologySite").fill("")
    page.locator("#topologySaveGroup").click()
    expect(filters).to_be_disabled()
    tool(page, "Groups").click()
    arrange.click()
    tag.press("ArrowRight")
    page.locator("#topologyAuto").click()
    page.locator("#topologySaveLayout").click()
    expect(page.locator("#topologyLayoutNote")).to_contain_text("자동 배치")
    wide = page.locator("#topologyWide")
    wide.click()
    arrange.click()
    page.locator("#topologyList").click()
    page.keyboard.press("Escape")
    expect(wide).to_have_attribute("aria-pressed", "false")
    expect(wide).to_be_focused()
    page.locator("#topologyMap").click()
    expect(arrange).to_have_text("편집 취소")
    wide.click()
    page.keyboard.press("Escape")
    expect(arrange).to_have_text("배치 편집")
    expect(wide).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Escape")
    expect(wide).to_have_attribute("aria-pressed", "false")
    demo = deepcopy(snapshot)
    edge = demo["edges"][0]
    edge["a"]["optic"]["limits"] = {"rx": {"low_warning": -2.0, "high_warning": 0}}
    edge["findings"] = [
        {
            "side": "a",
            "code": "rx",
            "level": "warning",
            "message": "RX -2.18 dBm · 장비 주의 기준 -2.0 dBm 미만",
        },
        {
            "side": "b",
            "code": "tx",
            "level": "alarm",
            "message": "TX 광세기 높음 · 장비의 최근 경보 이력",
            "recent": True,
        },
    ]
    page.evaluate("result => topologyTools.finish(result, false)", demo)
    page.locator("#dismissStatus").click()
    page.locator("#topologySearch").fill("AP-201")
    tool(page, "Findings").click()
    findings = page.locator("#topologyFindings button[data-check]:not([data-check=hold])")
    expect(page.locator("#topologyFindings button[data-check=hold]")).to_have_count(3)
    expect(findings).to_have_count(2)
    findings.first.click()
    expect(count).to_contain_text("5 / 5")
    expect(detail).to_contain_text("최근 이력")
    expect(detail).to_contain_text("상한 주의 0 dBm")
    expect(page.locator("#topologyScene .topo-flagged.link-tag")).to_have_count(1)
    shot(page, shots, "evidence")
    edge["findings"] = edge["findings"][1:]
    page.evaluate("result => topologyTools.finish(result, false)", demo)
    expect(page.locator("#topologyScene .topo-flagged.link-tag")).to_have_count(0)
    expect(findings).to_have_count(1)
    expect(findings.first).to_contain_text("최근 이력")
    for link in demo["edges"][:2]:
        link["findings"] = [
            {"side": "", "level": "warning", "code": "speed", "message": "양쪽 속도 차이"}
        ]
    page.evaluate("result => topologyTools.finish(result, false)", demo)
    expect(findings).to_have_count(2)
    findings.last.click()
    expect(detail).to_contain_text("10G-LR")
    tool(page, "Findings").click()
    page.evaluate("result => topologyTools.finish(result, false)", snapshot)
    page.locator("#dismissStatus").click()


def check_changes(page, shots):
    tool(page, "Changes").click()
    changes = page.locator("#topologyChanges")
    expect(changes).to_contain_text("판단 보류 1건")
    expect(changes).to_contain_text("양쪽 확인 → 정보 불일치")
    expect(changes).not_to_contain_text("사라짐")
    changes.get_by_role("button", name="변경 CORE-01").click()
    expect(page.locator("#topologyDetail")).to_contain_text("LLDP 불일치")
    shot(page, shots, "changes")
    tool(page, "Changes").click()
