"""Run the real local server and offline Three.js UI with synthetic per-device results."""

import os
import secrets
import sys
import tempfile
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

from browser_qa import enter_ssh_credentials
from playwright.sync_api import expect, sync_playwright

from aruba2930f_backup.models import CollectionFailure, ErrorCode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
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


def exercise(browser, url, calls, *, fallback=False):
    context = browser.new_context(viewport={"width": 1440, "height": 980}, locale="ko-KR")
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
        # A second tab starts a new SSH session with the same username.
        other = page.context.new_page()
        other.goto(page.url)
        other.wait_for_function("() => ui.appReady")
        other.evaluate(
            "password => run('session.open', {username:'fixture', password})", secrets.token_hex(16)
        )
        page.evaluate("() => window.powerMonitoring.wake()")
        expect(page.locator("#topologyResults")).to_be_hidden(timeout=15000)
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
        core_link = page.locator("[data-edge-id]").filter(has_text="10G-LR")
        core_link.click()
        expect(page.locator("#topologyDetail")).to_contain_text("1310 nm")
        expect(page.locator("#topologyDetail")).to_contain_text("-2.18 dBm")
        page.locator("#dismissStatus").click()
        if shots:
            page.screenshot(path=str(Path(shots) / "topology-fiber.png"), full_page=True)
        page.locator('button[data-node-id="192.0.2.2"]').click()
        expect(page.locator("#topologyScene button").filter(has_text="AP-201")).to_be_visible()
        expect(page.locator("#topologyDetail")).to_contain_text("일괄 조회 완료 · 개별 재조회 없음")
        if shots:
            page.screenshot(path=str(Path(shots) / "topology-expanded.png"), full_page=True)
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
        expect(page.locator("#topologyDetail")).to_contain_text("SSH 접속 시간 초과")
        expect(page.locator("#topologyDetail")).to_contain_text("J9151E", use_inner_text=True)
        assert page.locator("#topologyDetail").inner_text().count("J9151E") == 1
        page.locator("#dismissStatus").click()
        if shots:
            page.screenshot(path=str(Path(shots) / "topology.png"), full_page=True)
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
