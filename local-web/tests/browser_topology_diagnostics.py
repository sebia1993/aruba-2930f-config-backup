"""Inspect the four synthetic uplinks locally, with the production parser and graph."""

from copy import deepcopy

from browser_topology_insights import shot, tool
from localweb.topology_collect import _optic
from localweb.topology_rx import attach_rx_history
from playwright.sync_api import expect
from test_topology_changes import snapshot
from test_topology_hpe import sample


def diagnostic_sample():
    left, right = sample(1), sample(2)

    def port(device, number):
        return next(x["optic"] for x in device["ports"] if x["interface"] == str(number))

    receiver, sender = port(left, 49), port(right, 25)
    receiver.update(limits={"rx": {"low_warning": -11.0}})
    sender.update(
        tx="-2.10 dBm",
        rx="-4.80 dBm",
        limits={"rx": {"low_warning": -11.0}},
        recent_power=[{"code": "tx", "direction": "high", "level": "warning"}],
    )
    for device, number, distance in [(left, 52, ""), (right, 28, "10000m (SM)")]:
        end = port(device, number)
        parsed = _optic({"type": end["type"], "distance": distance})
        end.update({key: parsed[key] for key in ("distance", "media", "media_source")})

    graph = None
    for at, rx in [("00:40", "-8"), ("00:50", "-9.35"), ("01:00", "-12.40")]:
        receiver["rx"] = rx + " dBm"
        current = snapshot(deepcopy(left), deepcopy(right))
        current["observedAt"] = f"2026-12-30T{at}:00Z"
        attach_rx_history(graph, current)
        graph = current
    return graph


def check_diagnostics(page, shots):
    original = page.evaluate("async () => (await api('/api/topology')).snapshot")
    graph = diagnostic_sample()

    def display(data):
        page.evaluate("g => topologyTools.finish(g, false)", dict(data, jobId=original["jobId"]))
        page.locator("#dismissStatus").click()

    display(graph)
    tool(page, "Findings").click()
    panel = page.locator("#topologyFindings")
    checks = panel.locator("[data-check]")
    kind = panel.locator("#topologyCheckType")
    scope = panel.locator("#topologyCheckMedium")
    detail = page.locator("#topologyDetail")
    expect(page.locator("#topologyFindingCount")).to_have_text("3")
    expect(checks.first).to_contain_text("현재 주의")
    expect(checks.last).to_contain_text("최근 이력")
    expect(checks.nth(1)).to_contain_text("사양 차이")
    scope.select_option("fiber")
    kind.select_option("falling")
    expect(checks).to_have_count(1)
    checks.first.press("Enter")
    expect(detail.locator(".topo-optic-flow")).to_have_count(2)
    direction = detail.locator('.topo-optic-flow[data-rx="a"]')
    expect(direction).to_contain_text("1.40 dB 미달")
    expect(direction).to_contain_text("-2.10 dBm")
    expect(direction).to_contain_text("-12.40 dBm")
    expect(detail.locator(".topo-optic-action")).to_contain_text("SW2 · 25")
    trend = detail.locator(".topo-optic-trend").first
    expect(trend).to_contain_text("3.05 dB 하락")
    trend.locator("summary").click()
    expect(trend.locator("li")).to_have_count(3)
    expect(trend.locator("li").first).to_contain_text("-8 dBm")
    kind.select_option("")
    shot(page, shots, "directions")
    kind.select_option("mismatch")
    checks.first.click()
    source = detail.locator(".topo-optic-origin")
    expect(source.first).to_be_visible()
    expect(source.first).to_contain_text("규격에서 추정")
    expect(source.last).to_contain_text("장비 표기")
    expect(source.last).to_contain_text("SMF")
    expect(source.last).to_contain_text("MMF")
    shot(page, shots, "origin")
    kind.select_option("hold")
    checks.filter(has_text="SW2 · 26").click()
    expect(direction).to_contain_text("0 dBm")
    expect(direction).to_contain_text("기준 없음")
    expect(detail.locator('.topo-optic-flow[data-rx="b"]')).to_contain_text("미수집")
    page.locator("#topologyNext").click()
    expect(detail.locator(".topo-optic-origins")).to_contain_text("조건부 MMF")
    previous = page.viewport_size
    for width in (320, 375, 680, 1181):
        page.set_viewport_size({"width": width, "height": 860})
        for selector in ("#topologyFindings", "#topologyDetail", ".topo-tools", ".topo-optics"):
            assert page.locator(selector).evaluate("el=>el.scrollWidth<=el.clientWidth"), selector
    page.set_viewport_size(previous)
    kind.select_option("")
    scope.select_option("")
    # More than one page of distinct, unpaired modules must remain keyboard accessible.
    many = deepcopy(graph)
    end = many["edges"][0]["a"]
    for port in range(1, 48):
        endpoint = dict(end, port=str(port), link="Down", rx_history=[])
        many["issues"].append(
            dict(node=end["node"], interface=str(port), endpoint=endpoint, reason="LLDP 미확인")
        )
    display(many)
    expect(checks).to_have_count(50)
    more = panel.locator("#topologyCheckMore")
    more.press("Enter")
    expect(more).to_be_hidden()
    expect(checks.nth(50)).to_be_focused()
    expect(checks.last).to_contain_text("최근 이력")
    display(graph)
    expect(more).to_be_hidden()
    tool(page, "Findings").click()
    tool(page, "Assets").click()
    expect(page.locator("#topologyAssetCount")).to_have_text("8")
    shot(page, shots, "inventory")
    tool(page, "Assets").click()
    for state in ("conflict", "one", "both"):
        graph["edges"][0]["state"] = state
        if state == "both":
            graph["edges"][0]["b"]["link"] = "Down"
        display(graph)
        expect(detail.locator(".topo-optic-flow")).to_have_count(0)
    display(original)
