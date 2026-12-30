"""Inspect the four synthetic uplinks locally, with the production parser and graph."""

from copy import deepcopy

from browser_topology_insights import shot, tool
from localweb.topology_collect import _optic
from localweb.topology_rx import attach_rx_history
from playwright.sync_api import expect
from test_topology_changes import snapshot
from test_topology_graph import iface, neighbor, switch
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
        for node in current["nodes"]:
            node["observed_at"] = current["observedAt"]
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
    check_stability(page, display, shots)
    display(original)


def check_stability(page, display, shots):
    """Build real findings on top of synthetic readings, including a conflicting LLDP identity."""
    detail = page.locator("#topologyDetail")
    panel = page.locator("#topologyFindings")
    checks = panel.locator("[data-check]")
    action = detail.locator(".topo-optic-action")

    def port(n, *peers, tx=-3, rx=-7, **extra):
        optic = _optic(
            {
                "type": "10GbE-SR",
                "model": "J9150D",
                "serial": f"LAB-{n}",
                "tx": f"{tx} dBm",
                "rx": f"{rx} dBm",
                "diagnostics": {
                    "limits": {"tx": {"low_alarm": -6}, "rx": {"low_warning": -9, "low_alarm": -12}}
                },
            }
        )
        return iface("49", *peers, optic=optic, medium="fiber", **extra)

    left = switch(1, port(1, neighbor(2, "49"), tx=-8, rx=-10), hostname="ACCESS")
    right = switch(2, port(2, neighbor(1, "49"), rx=-8.6), hostname="ACCESS")
    display(snapshot(left, right))
    tool(page, "Findings").click()
    expect(action).to_contain_text("192.0.2.1) · 49 송신 → ACCESS (192.0.2.2) · 49 수신")
    flow = detail.locator(".topo-optic-flow")
    assert flow.first.get_attribute("aria-label") != flow.last.get_attribute("aria-label")
    expect(checks.first).to_contain_text("TX -8 dBm")
    checks.first.press("Enter")
    expect(flow.last).to_have_attribute("data-selected", "true")
    assert (
        page.locator('#topologyStart option[value="192.0.2.1"]').inner_text().count("192.0.2.1")
        == 1
    )
    expect(flow.last).to_have_attribute("data-tx-level", "alarm")
    expect(action).to_contain_text("192.0.2.1) · 49 송신")
    shot(page, shots, "tx-priority")
    checks.last.click()
    expect(flow.first).to_have_attribute("data-selected", "true")
    expect(action).to_contain_text("192.0.2.2) · 49 송신")

    previous = None
    for hour in range(3):
        a = switch(1, port(1, neighbor(2, "49"), rx=-4 - hour), hostname="ACCESS")
        a["observed_at"] = f"2026-12-30T0{hour}:00:00Z"
        current = snapshot(a, right)
        current["observedAt"] = f"2026-12-30T0{hour}:12:00Z"
        attach_rx_history(previous, current)
        previous = current
    # Even if the other direction has a TX alarm, selecting a falling RX stays on its receiver.
    mixed = deepcopy(current)
    mixed["edges"][0]["a"]["optic"]["tx"] = "-8 dBm"
    mixed["edges"][0]["findings"] = [dict(side="a", code="tx", level="alarm", message="TX -8 dBm")]
    display(mixed)
    expect(action).to_contain_text("192.0.2.1) · 49 송신")
    checks.filter(has_text="수신 저하").click()
    expect(action).to_contain_text("192.0.2.2) · 49 송신")
    display(current)
    expect(checks).to_have_count(1)
    expect(checks.first).to_contain_text("수신 저하")
    expect(page.locator("#topologyScene .link-tag .topo-falling")).to_have_count(1)
    expect(page.locator("#topologyScene .topo-flagged")).to_have_count(0)
    page.locator("#topologyList").click()
    expect(page.locator("#topologyTable .topo-falling")).to_contain_text("수신 저하")
    trends = detail.locator(".topo-optic-trend")
    expect(trends.first).to_contain_text("192.0.2.1")
    trends.first.locator("summary").click()
    expect(trends.first.locator("time").last).to_have_attribute("datetime", a["observed_at"])
    trends.last.locator("summary").click()
    expect(trends.last.locator("time").last).to_contain_text("전체 조회 완료")
    shot(page, shots, "rx-time")
    page.locator("#topologyMap").click()

    disputed = neighbor(3, "25", management_addresses=["192.0.2.2"])
    display(snapshot(switch(1, port(1, disputed)), switch(2)))
    kind = panel.locator("#topologyCheckType")
    kind.select_option("conflict")
    expect(checks).to_have_count(1)
    checks.first.click()
    expect(detail).to_contain_text("LLDP 섀시 ID와 관리 주소 불일치")
    expect(page.locator("#topologyScene .topo-falling")).to_have_count(0)
    shot(page, shots, "identity")
    kind.select_option("")
    error = iface("49", medium="unknown", optic_error="지빅 상세 조회 실패")
    display(snapshot(switch(1, error)))
    expect(checks).to_have_count(1)
    expect(checks.first).to_contain_text("지빅 상세 조회 실패")
    expect(panel.locator("#topologyFindingHint")).to_contain_text("일부 조회 실패")
    display(snapshot(switch(1, port(1, link="Down", rx=-20))))
    expect(checks.first).to_contain_text("현재 경보")
    expect(checks.last).to_contain_text("방향별 송수신 비교 보류")
    tool(page, "Findings").click()
