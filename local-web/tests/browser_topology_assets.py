"""Check the asset view using a real snapshot and local, synthetic variations."""

from copy import deepcopy
from pathlib import Path

from playwright.sync_api import expect


def check_assets(page, shots):
    toggle = page.locator(".topo-tools [aria-controls=topologyAssets]")
    panel = page.locator("#topologyAssets")
    model = panel.locator("#topologyAssetModel")
    search = panel.locator("#topologyAssetSearch")
    rows = panel.locator("#topologyAssetList button")
    badge = page.locator("#topologyAssetCount")
    detail = page.locator("#topologyDetail")
    original = page.evaluate("async () => (await api('/api/topology')).snapshot")

    def show(graph):
        page.evaluate("graph => topologyTools.finish(graph, false)", graph)
        page.locator("#dismissStatus").click()
        if not panel.is_visible():
            toggle.click()

    toggle.click()
    expect(badge).to_have_text("4")
    expect(rows).to_have_count(4)
    expect(model.locator("option")).to_contain_text(["J9150D · 2", "J9151E · 2"])
    expect(panel.locator("#topologyAssetSummary")).to_contain_text("J9150D 2개 · J9151E 2개")
    if shots:
        page.screenshot(path=str(Path(shots) / "topology-assets.png"), full_page=True)
    model.select_option("model:J9151E")
    expect(rows).to_have_count(2)
    search.fill("sw-b1")
    expect(rows).to_have_count(1)
    rows.first.press("Enter")
    expect(detail).to_contain_text("J9151E")
    expect(page.locator("#topologyInspector")).to_be_focused()
    expect(page.locator("#topologySearch")).to_have_value("")

    graph = deepcopy(original)
    end = graph["edges"][0]["a"]
    end["optic"]["serial"] = "LAB-49"
    # One physical module can appear in both the LLDP and issue lists.
    graph["issues"].append(
        dict(node=end["node"], interface=end["port"], endpoint=end, reason="한쪽 확인")
    )
    # Even with a malformed peer record, externally discovered nodes add no assets.
    external = next(n for n in graph["nodes"] if n["external"])
    graph["issues"].append(
        dict(
            node=external["id"],
            interface="1",
            endpoint=dict(end, node=external["id"]),
            reason="LLDP 이웃",
        )
    )
    for port in range(1, 25):
        optic = {
            "model": "<LAB>" if port > 2 else ("N/A" if port == 2 else ""),
            "serial": f"UNPAIRED-{port}",
        }
        endpoint = dict(end, port=str(port), optic=optic, hpe_spec="", link="Down")
        graph["issues"].append(
            dict(node=end["node"], interface=str(port), endpoint=endpoint, reason="LLDP 미확인")
        )
    graph["nodes"][0]["warnings"] = ["지빅 목록 조회 실패"]
    show(graph)
    expect(badge).to_have_text("28")
    expect(panel).to_contain_text("일부 미확인")
    expect(rows).to_have_count(25)
    panel.get_by_role("button", name="다음 페이지").click()
    expect(rows).to_have_count(3)
    model.select_option("unlisted")
    expect(rows).to_have_count(22)
    expect(rows.first).to_contain_text("<LAB>")
    expect(panel.locator("lab")).to_have_count(0)
    search.fill("unpaired-21")
    expect(rows).to_have_count(1)
    rows.first.click()
    expect(detail).to_contain_text("UNPAIRED-21")
    expect(detail).to_contain_text("LLDP 미확인")
    search.fill("")
    model.select_option("unknown")
    expect(rows).to_have_count(2)
    expect(rows.first).to_contain_text("모델 미확인")
    rows.filter(has_text="UNPAIRED-2").click()
    expect(detail.locator(".topo-optic-origin")).to_contain_text("제품번호 미확인")
    model.select_option("")
    search.fill("lab-49")
    expect(rows).to_have_count(1)
    search.fill("not-found")
    expect(rows).to_have_count(0)
    expect(panel).to_contain_text("검색 결과가 없습니다")
    search.fill("")
    previous = page.viewport_size
    page.set_viewport_size({"width": 320, "height": 812})
    assert panel.evaluate("p => p.scrollWidth <= p.clientWidth")
    page.set_viewport_size(previous)
    absent = dict(original, edges=[], issues=[])
    show(absent)
    expect(badge).to_have_text("0")
    unread = dict(
        absent,
        issues=[
            dict(
                node=end["node"],
                interface="49",
                reason="LLDP 미확인",
                endpoint=dict(end, optic=None, optic_error="지빅 상세 조회 실패"),
            )
        ],
    )
    show(unread)
    expect(badge).to_have_text("미확인")
    expect(panel).to_contain_text("상세 오류 1포트")
    failed = dict(absent, nodes=[dict(n, error="실패") for n in original["nodes"]])
    show(failed)
    expect(badge).to_have_text("미확인")
    expect(panel).to_contain_text("지빅 수 미확인")
    check_address_aliases(page, show, original, shots)
    show(original)
    expect(search).to_have_value("")
    expect(rows).to_have_count(4)
    rows.filter(has_text="SW-B1").first.click()
    expect(detail).to_contain_text("J9151E")
    toggle.click()


def check_address_aliases(page, show, original, shots):
    """One switch may be reachable at multiple management addresses."""
    panel = page.locator("#topologyAssets")
    summary = panel.locator("#topologyAssetSummary")
    rows = panel.locator("#topologyAssetList button")
    search = panel.locator("#topologyAssetSearch")
    badge = page.locator("#topologyAssetCount")
    first = original["edges"][0]["a"]
    base = next(n for n in original["nodes"] if n["id"] == first["node"])
    alias_ip = "192.0.2.77"
    node = dict(base, chassis_id="020000-0000ab")
    alias = dict(base, ip=alias_ip, id=alias_ip, chassis_id="02:00:00:00:00:AB")
    optic = dict(first["optic"], serial="LAB-49")
    port = dict(first, optic=optic)

    def display(peer=alias, *, number=port["port"], error="", **fields):
        other = dict(
            port, node=peer["id"], port=number, optic=dict(optic, **fields), optic_error=error
        )
        issues = [
            dict(node=e["node"], interface=e["port"], endpoint=e, reason="LLDP 미확인")
            for e in (port, other)
        ]
        show(dict(original, nodes=[node, peer], edges=[], issues=issues))

    display(model="j9150d")
    expect(badge).to_have_text("1")
    expect(summary).to_contain_text("J9150D 1개")
    expect(summary).to_contain_text("관리 주소")
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text(node["ip"])
    expect(rows.first).to_contain_text(alias_ip)
    if shots:
        page.screenshot(path=str(Path(shots) / "topology-aliases.png"), full_page=True)
    previous = page.viewport_size
    page.set_viewport_size({"width": 320, "height": 812})
    assert panel.evaluate("p => p.scrollWidth <= p.clientWidth")
    page.set_viewport_size(previous)
    for ip in (alias_ip, node["ip"]):
        search.fill(ip + " lab-49")
        expect(rows).to_have_count(1)
        rows.first.press("Enter")
        expect(page.locator("#topologyDetail .topo-compare")).to_contain_text(ip)

    # A repeated chassis and port alone cannot resolve a swap or missing identity.
    for fields in (
        {"serial": "OTHER"},
        {"serial": "N/A"},
        {"model": "J9151E"},
        {"error": "지빅 상세 조회 실패"},
    ):
        display(**fields)
        expect(rows).to_have_count(2)
        expect(summary).to_contain_text("중복 확인 필요")
        expect(badge).to_have_text("미확인")

    # Even the same serial does not collapse different switches or parallel links.
    display(dict(alias, chassis_id="02:00:00:00:00:AC"))
    expect(badge).to_have_text("2")
    display(number="50")
    expect(badge).to_have_text("2")
    expect(rows).to_have_count(2)

    # A local ID may look exactly like a hardware address.
    node.update(chassis_type="local", chassis_id="020000000001")
    display(dict(alias, chassis_type="local", chassis_id=node["chassis_id"]))
    expect(rows).to_have_count(2)
    expect(summary).to_contain_text("중복 확인 필요")
    expect(badge).to_have_text("미확인")

    # A shared local name is not a MAC, even when the reported serial agrees.
    node["chassis_id"] = "shared-local-id"
    display(dict(alias, chassis_id=node["chassis_id"]))
    expect(rows).to_have_count(2)
    expect(summary).to_contain_text("중복 확인 필요")
    expect(badge).to_have_text("미확인")
