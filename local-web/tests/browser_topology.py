"""Run the real local server and offline Three.js UI with synthetic per-device results."""

import os
import secrets
import sys
import tempfile
from copy import deepcopy
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

from browser_qa import enter_ssh_credentials
from browser_topology_assets import check_assets
from browser_topology_export import check_expired_exports, check_exports
from browser_topology_insights import check_changes, check_insights
from playwright.sync_api import expect, sync_playwright

from aruba2930f_backup.models import CollectionFailure, ErrorCode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from browser_topology_diagnostics import check_diagnostics  # noqa: E402
from localweb.topology_changes import compare  # noqa: E402
from test_topology_changes import snapshot as topology_snapshot  # noqa: E402
from test_topology_graph import iface, neighbor, switch  # noqa: E402

if os.name == "nt":
    import server
else:
    # The Windows app's process lock isn't used by this in-process HTTP fixture.
    with patch.dict(sys.modules, {"msvcrt": SimpleNamespace()}):
        import server


def optical(port, peer, remote_port, *, long=False):
    optic = {
        "type": "10G-LR" if long else "10G-SR",
        "model": "J9151E" if long else "J9150D",
        "connector": "LC",
        "wavelength": "1310 nm" if long else "850 nm",
        "media": "싱글모드 (SMF)" if long else "멀티모드 (MMF)",
        "rx": "-2.18 dBm",
        "tx": "-1.17 dBm",
    }
    return iface(
        port,
        neighbor(peer, remote_port, management_addresses=[f"192.0.2.{peer}"]),
        medium="fiber",
        speed="10G",
        optic=optic,
    )


def mock_device(n, later):
    if n == 1:
        device = switch(
            1,
            optical("49", 2, "25"),
            optical("50", 3, "25", long=True),
            iface("24", neighbor(4, "24"), medium="copper", speed="1000FDx"),
            iface("23", link="Down", medium="copper"),
        )
    elif n == 2:
        device = switch(
            2,
            optical("25", 1, "49"),
            iface(
                "4",
                neighbor(
                    5,
                    "eth0",
                    system_name="AP-201",
                    model="AP-535",
                    system_capabilities_enabled=["wlanAccessPoint"],
                ),
                medium="copper",
                speed="1000FDx",
            ),
        )
    elif n == 3:
        if later:
            raise CollectionFailure(ErrorCode.TCP_TIMEOUT, "SSH 접속 시간 초과")
        device = switch(3, optical("25", 1, "50", long=True))
    else:
        device = switch(
            4,
            iface("24", neighbor(1, "23" if later else "24"), medium="copper", speed="1000FDx"),
            iface(
                "1",
                neighbor(6, "1", system_name="PHONE-01", system_capabilities_enabled=["telephone"]),
                medium="copper",
                speed="1000FDx",
            ),
        )
    device["hostname"] = ["CORE-01", "SW-2F", "SW-B1", "SW-IDC"][n - 1]
    device["detail_retries"] = {"optic": 0, "lldp": 1 if later and n == 2 else 0}
    return device


def explore(page, shots):
    """Choosing a hidden AP must reveal its actual line, without another query."""
    detail = page.locator("#topologyDetail")
    scene = page.locator("#topologyScene")
    switch_tag = scene.locator('[data-node-id="192.0.2.2"]')
    switch_tag.focus()
    switch_tag.press("Enter")
    expect(switch_tag).to_have_attribute("aria-expanded", "false")
    ap = detail.get_by_role("button", name="AP-201")
    expect(ap).to_contain_text("한쪽 확인")
    ap.click()
    expect(scene.locator("button.chosen[data-edge-id]")).to_be_visible()
    expect(scene.get_by_role("button", name="AP-201", exact=True)).to_be_visible()
    switch_tag.press("Enter")
    expect(switch_tag).to_be_focused()
    expect(page.locator("#topologySummary")).to_contain_text("스위치 간 LLDP")
    count = page.locator("#topologyMatches")
    expect(count).to_contain_text("5 / 5")
    search = page.locator("#topologySearch")
    search.fill("ap-201")
    expect(count).to_contain_text("1 / 5")
    expect(detail).to_contain_text("AP-201")
    expect(scene.locator("[data-edge-id]")).to_have_count(1)
    expect(scene.locator("[data-node-id]")).to_have_count(2)
    page.locator('nav a[href="#cable"]').click()
    page.locator('nav a[href="#topology"]').click()
    expect(search).to_have_value("ap-201")
    expect(scene.locator("canvas")).to_have_count(1)
    page.locator("#topologyList").click()
    expect(page.locator("#topologyTable tr[data-edge]")).to_have_count(1)
    page.locator("#topologyMedium").select_option("fiber")
    expect(page.locator("#topologyEmpty")).to_be_visible()
    expect(count).to_contain_text("0 / 5")
    expect(detail).to_be_hidden()
    if shots:
        page.screenshot(path=str(Path(shots) / "topology-empty.png"), full_page=True)
    page.locator("#topologyClear").click()
    expect(page.locator("#topologyTable tr[data-edge]")).to_have_count(5)
    page.locator("#topologyKind").select_option("switch")
    page.locator("#topologyMedium").select_option("fiber")
    expect(count).to_contain_text("2 / 5")
    expect(detail.locator("table")).to_contain_text("J9150D")
    page.locator("#topologyNext").click()
    expect(detail.locator("table")).to_contain_text("J9151E")
    page.locator("#topologyMap").click()
    expect(scene.locator("button.chosen[data-edge-id]")).to_contain_text("10G-LR")
    page.locator("#topologyPrev").click()
    expect(detail).to_contain_text("J9150D")
    search.fill("J9151e 50")
    expect(count).to_contain_text("1 / 5")
    expect(detail).to_contain_text("1310 nm")
    page.evaluate("() => topologyTools.finish(null, true)")
    expect(search).to_have_value("J9151e 50")
    expect(detail).to_contain_text("1310 nm")
    page.locator("#dismissStatus").click()
    if shots:
        page.screenshot(path=str(Path(shots) / "topology-search.png"), full_page=True)
    page.locator("#topologyClear").click()


def check_coverage(page, snapshot, shots):
    summary = page.locator("#topologySummary")
    count = page.locator("#topologyMatches")
    hint = page.locator("#topologyChangeHint")
    empty = topology_snapshot(switch(1, *(iface(str(i)) for i in range(1, 4))))
    for errors in (0, 1, 3):
        graph = topology_snapshot(
            switch(
                1,
                *(
                    iface(str(i), lldp_status="error" if i <= errors else "empty")
                    for i in range(1, 4)
                ),
            )
        )
        graph.update(jobId=snapshot["jobId"], changes=compare(empty, graph))
        page.evaluate("result => topologyTools.finish(result, false)", graph)
        expect(count).to_contain_text("미확인" if errors == 3 else "0 / 0")
        if not errors:
            expect(hint).to_contain_text("확인된 변경 없음")
            continue
        expect(summary).to_contain_text(f"LLDP 조회 성공 {3 - errors} / 3포트")
        expect(hint).to_contain_text("판단 보류")
        expect(hint).not_to_contain_text("변경 없음")
    expect(summary).not_to_contain_text("양쪽 확인 0")
    expect(page.locator("#topologyTable")).to_contain_text("LLDP 조회 실패")
    if shots:
        page.locator("[aria-controls=topologyChanges]").click()
        page.screenshot(path=str(Path(shots) / "topology-lldp-failed.png"), full_page=True)
        page.locator("[aria-controls=topologyChanges]").click()


def check_recovery(page, shots):
    """Local filters and rendering failures never require fresh SSH results."""
    detail = page.locator("#topologyDetail")
    search = page.locator("#topologySearch")
    count = page.locator("#topologyMatches")
    expect(page.locator("#topologyKind")).to_be_hidden()
    first_row = page.locator("#topologyTable tr[data-edge]").first
    expect(first_row).to_be_in_viewport(ratio=1)
    more = page.locator("#topologyMore")
    more.tap()
    page.locator("#topologyKind").select_option("ap")
    more.tap()
    expect(more).to_contain_text("1")
    expect(count).to_contain_text("1 / 5")
    page.locator("#topologyClear").tap()
    expect(count).to_contain_text("5 / 5")
    page.locator("#topologyJumpDetail").tap()
    expect(page.locator("#topologyInspector")).to_be_focused()
    page.locator("#topologyBack").tap()
    expect(search).to_be_focused()
    search.fill("192.0.2.2")
    expect(count).to_contain_text("2 / 5")
    page.locator("#topologyIssueJump").click()
    page.locator("#topologyIssues button").first.click()
    expect(detail).to_contain_text("SSH 접속 시간 초과")
    expect(search).to_have_value("192.0.2.2")
    page.locator("#topologyClear").click()
    for width in (320, 375, 650, 680, 830, 1001, 1180, 1181, 1280, 1440):
        page.set_viewport_size({"width": width, "height": 960})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
        for selector in (".topo-filters", "#topologyDetail", "#topologyTable"):
            assert page.locator(selector).evaluate("el => el.scrollWidth <= el.clientWidth"), (
                width,
                selector,
            )
    snapshot = page.evaluate("async () => (await api('/api/topology')).snapshot")
    check_coverage(page, snapshot, shots)
    fixture = deepcopy(snapshot)
    fixture["edges"][0]["a"]["optic"]["tx"] = "0 dBm"
    fixture["edges"][0]["b"]["optic"]["tx"] = ""
    page.evaluate("result => topologyTools.finish(result, false)", fixture)
    tx = detail.get_by_role("row").filter(has_text="송신 TX")
    expect(tx.get_by_role("cell")).to_have_text(["0 dBm", "미확인"])
    edge = fixture["edges"][0]
    edge["a"]["optic"]["media"] = edge["b"]["optic"]["media"] = ""
    page.evaluate("result => topologyTools.finish(result, false)", fixture)
    media = detail.get_by_role("row").filter(has_text="지원 매체")
    expect(media.get_by_role("cell")).to_have_text(["미확인", "미확인"])
    edge["a"]["optic"] = edge["b"]["optic"] = None
    edge["label"] = "10G 광"
    page.evaluate("result => topologyTools.finish(result, false)", fixture)
    module = detail.get_by_role("row").filter(has_text="지빅")
    expect(module.get_by_role("cell")).to_have_text(["미확인", "미확인"])
    fixture["nodes"] = [n for n in fixture["nodes"] if not n["external"] and not n["error"]]
    fixture["edges"] = []
    fixture["issues"] = []
    page.evaluate("result => topologyTools.finish(result, false)", fixture)
    expect(count).to_contain_text("0 / 0")
    expect(detail.locator("table")).to_have_count(0)
    for node in fixture["nodes"]:
        node["error"] = "SSH 접속 시간 초과"
        node["detail_retries"] = None
    page.evaluate("result => topologyTools.finish(result, false)", fixture)
    expect(count).to_contain_text("미확인")
    expect(page.locator("#topologySummary")).not_to_contain_text("양쪽 확인 0")
    if shots:
        page.screenshot(path=str(Path(shots) / "topology-unavailable.png"), full_page=True)
    page.evaluate("result => topologyTools.finish(result, false)", snapshot)
    page.locator("#dismissStatus").click()
    page.locator("#topologyMap").click()
    search.fill("J9151E")
    expect(count).to_contain_text("1 / 5")
    page.locator("#topologyScene canvas").dispatch_event("webglcontextlost")
    expect(page.locator("#topologyScene canvas")).to_have_count(0)
    expect(page.locator("#topologyFallback")).to_be_visible()
    expect(page.locator("#topologyTable tr[data-edge]")).to_have_count(1)
    expect(detail).to_contain_text("J9151E")


def exercise(browser, url, calls, *, fallback=False):
    context = browser.new_context(
        viewport={"width": 1440, "height": 980},
        locale="ko-KR",
        has_touch=True,
        reduced_motion="reduce",
    )
    page = context.new_page()
    errors, remote = [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def restrict(route):
        if urlsplit(route.request.url).hostname == "127.0.0.1":
            route.continue_()
        else:
            remote.append(route.request.url)
            route.abort()

    page.route("**/*", restrict)
    page.goto(url)
    page.wait_for_function("() => ui.appReady")
    page.locator('nav a[href="#topology"]').click()
    expect(page.locator("#topology")).to_be_visible()
    table = page.locator("#topologyTable")
    shots = os.environ.get("ARUBA_WEB_SCREENSHOTS")
    took = len(calls)
    if fallback:
        expect(page.locator("#topologyFallback")).to_be_visible()
        expect(table).to_contain_text("정보 불일치")
        expect(table).to_contain_text("10G-LR")
        page.locator("#topologySearch").fill("J9151E")
        expect(table.locator("tr[data-edge]")).to_have_count(1)
        expect(page.locator("#topologyDetail")).to_contain_text("SSH 접속 시간 초과")
        # A second tab starts a new SSH session with the same username.
        other = page.context.new_page()
        other.goto(page.url)
        other.wait_for_function("() => ui.appReady")
        page.evaluate("() => window.powerMonitoring.wake(60000)")
        check_expired_exports(other)
        expect(table.locator("tr[data-edge]")).to_have_count(1)
        page.evaluate("() => window.powerMonitoring.wake()")
        expect(page.locator("#topologyResults")).to_be_hidden(timeout=15000)
        expect(page.locator("#topologySearch")).to_have_value("")
        expect(table).to_be_empty()
        expect(page.locator("#topologyChanges .topo-notes")).to_be_empty()
        expect(page.locator("#topologyFindings .topo-notes")).to_be_empty()
        expect(page.locator("#topologyAssets")).to_be_empty()
        expect(page.locator("#topologyAssetCount")).to_be_empty()
        expect(page.locator("#topologyCheckType option")).to_have_count(0)
        assert not page.evaluate("sessionStorage.getItem('2930f.topology.view')")
        expect(page.locator("#topologyDetail")).to_be_empty()
        other.close()
        assert len(calls) == took
    else:
        expect(page.locator("#topologyResults")).to_be_hidden()
        assert not calls
        page.locator("#topologyTargets").fill("\n".join(f"192.0.2.{i}" for i in range(1, 5)))
        page.locator("#topologyQuery").click()
        enter_ssh_credentials(page, SimpleNamespace(username="fixture", password="test-password"))
        canvas = page.locator("#topologyScene canvas")
        expect(canvas).to_be_visible(timeout=20000)
        expect(page.locator("#topologySummary")).to_contain_text("양쪽 확인 3")
        expect(page.locator("#topologyDetail")).to_contain_text("J9150D")
        specs = page.locator("#topologyDetail .topo-spec")
        expect(specs.get_by_role("cell")).to_have_text(["SFP+ · 10G-SR · LC · 850 nm · MMF"] * 2)
        core_link = page.locator("[data-edge-id]").filter(has_text="10G-LR")
        core_link.click()
        expect(specs.get_by_role("cell")).to_have_text(["SFP+ · 10G-LR · LC · 1310 nm · SMF"] * 2)
        expect(page.locator("#topologyDetail")).to_contain_text("1310 nm")
        expect(page.locator("#topologyDetail")).to_contain_text("-2.18 dBm")
        page.locator("#dismissStatus").click()
        if shots:
            page.screenshot(path=str(Path(shots) / "topology-fiber.png"), full_page=True)
        check_assets(page, shots)
        page.locator('button[data-node-id="192.0.2.2"]').click()
        expect(page.locator("#topologyScene button").filter(has_text="AP-201")).to_be_visible()
        expect(page.locator("#topologyDetail")).to_contain_text("일괄 조회 완료 · 개별 재조회 없음")
        if shots:
            page.screenshot(path=str(Path(shots) / "topology-expanded.png"), full_page=True)
        explore(page, shots)
        check_insights(page, shots)
        check_diagnostics(page, shots)
        check_exports(page, shots)
        page.locator("#topologyReset").click()
        page.locator("#topologyList").click()
        expect(table).to_contain_text("PHONE-01")
        expect(table.locator(".topo-values")).to_contain_text("CORE-01")
        expect(table.locator(".topo-values")).not_to_contain_text("장비 미확인")
        page.locator("#topologyMap").click()
        expect(canvas).to_be_visible()
        assert calls == [1, 2, 3, 4], calls
        page.locator("#topologyQuery").click()
        expect(page.locator("#topologySummary")).to_contain_text("정보 불일치 1")
        core_link.click()
        expect(page.locator("#topologyDetail")).to_contain_text("한쪽 확인")
        expect(specs.get_by_role("cell")).to_have_text(
            ["SFP+ · 10G-LR · LC · 1310 nm · SMF", "미확인"]
        )
        expect(page.locator("#topologyDetail")).to_contain_text("SSH 접속 시간 초과")
        expect(page.locator("#topologyDetail")).to_contain_text("J9151E", use_inner_text=True)
        assert page.locator("#topologyDetail").inner_text().count("J9151E") == 1
        page.locator("#dismissStatus").click()
        if shots:
            page.screenshot(path=str(Path(shots) / "topology.png"), full_page=True)
        check_changes(page, shots)
        page.locator("#topologyState").select_option("conflict")
        expect(page.locator("#topologyDetail")).to_contain_text("LLDP 불일치")
        expect(page.locator("#topologyMatches")).to_contain_text("1 / 5")
        page.locator("#topologyClear").click()
        page.locator('button[data-node-id="192.0.2.2"]').click()
        expect(page.locator("#topologyDetail")).to_contain_text("지빅 0개 포트 · LLDP 1개 포트")
        if shots:
            page.screenshot(path=str(Path(shots) / "topology-retry.png"), full_page=True)
        page.locator("#themeToggle").click()
        page.reload()
        expect(page.locator("#topologySummary")).to_contain_text("한쪽 확인 1")
        expect(canvas).to_be_visible()
        page.set_viewport_size({"width": 375, "height": 812})
        page.locator("#topologyList").click()
        expect(table).to_contain_text("정보 불일치")
        expect(table.locator(".topo-values")).to_contain_text("192.0.2.3 · 조회 실패")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if shots:
            page.screenshot(path=str(Path(shots) / "topology-list.png"), full_page=True)
        check_recovery(page, shots)
        assert calls == [1, 2, 3, 4] * 2, calls
    assert not remote, remote
    assert not errors, errors
    context.close()


def main():
    calls = []

    def collect(operations, target, credentials, cancel, *, on_progress):
        n = int(target.ip.split(".")[-1])
        calls.append(n)
        return mock_device(n, len(calls) > 4)

    with (
        tempfile.TemporaryDirectory() as temp,
        server.LocalServer(("127.0.0.1", 0), server.Handler) as host,
        patch("localweb.topology_collect.collect_switch", collect),
        sync_playwright() as pw,
    ):
        host.jobs = server.Jobs(Path(temp))
        host.cookie_name = "topology_fixture"
        host.cookie, host.token, host.launch, host.instance = (
            secrets.token_hex(16) for _ in range(4)
        )
        host.browser_close_grace = 60
        worker = Thread(target=host.serve_forever, daemon=True)
        worker.start()
        try:
            url = f"http://127.0.0.1:{host.server_port}/start/{host.launch}"
            chrome = os.environ.get(
                "ARUBA_WEB_CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe"
            )
            for fallback in (False, True):
                flags = (
                    ["--disable-webgl"]
                    if fallback
                    else ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
                )
                browser = pw.chromium.launch(executable_path=chrome, headless=True, args=flags)
                try:
                    exercise(browser, url, calls, fallback=fallback)
                finally:
                    browser.close()
        finally:
            host.shutdown()
            worker.join(5)
    print("Offline topology: manual queries, WebGL, list fallback and session restoration passed.")


if __name__ == "__main__":
    main()
