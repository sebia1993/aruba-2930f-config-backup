"""Read the actual filtered downloads and the print-only DOM without a native dialog."""

import secrets
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook
from playwright.sync_api import expect


def check_exports(page, shots):
    toggle = page.locator(".topo-tools [aria-controls=topologyExports]")
    toggle.click()
    search = page.locator("#topologySearch")
    search.fill("does-not-match")
    for kind in ("Excel", "Png", "Pdf"):
        expect(page.locator("#topology" + kind)).to_be_disabled()
    search.fill("")
    page.locator("#topologyMedium").select_option("fiber")
    expect(page.locator("#topologyMatches")).to_contain_text("2 / 5")

    for kind, suffix in (("Excel", ".xlsx"), ("Png", ".png")):
        button = page.locator("#topology" + kind)
        with page.expect_download() as event:
            button.press("Enter")
        download = event.value
        assert download.suggested_filename.endswith(suffix)
        content = download.path().read_bytes()
        if shots:
            (Path(shots) / ("topology-export" + suffix)).write_bytes(content)
        if kind == "Excel":
            book = load_workbook(BytesIO(content))
            try:
                assert book["연결"].max_row == 3 and book["포트"].max_row == 5
                names = str(list(book["연결"].values))
                assert "10G-SR" in names and "10G-LR" in names and "SW-IDC" not in names
            finally:
                book.close()
        else:
            assert content.startswith(b"\x89PNG\r\n")
        expect(button).to_be_focused()

    wide = page.locator("#topologyWide")
    wide.click()
    expect(wide).to_have_attribute("aria-pressed", "true")
    page.evaluate("""() => {
        window.originalPrint = window.print;
        window.print = () => {window.printCopy = $('topologyPrint').cloneNode(true);};
    }""")
    try:
        page.locator("#topologyPdf").press("Enter")
        page.wait_for_function("() => !!window.printCopy")
        report = page.locator("#topologyPrint")
        expect(report).to_have_count(0)
        page.evaluate("() => document.body.append(printCopy)")
        page.emulate_media(media="print")
        expect(page.locator(".shell")).to_be_hidden()
        expect(report).to_be_visible()
        expect(report.locator("tbody tr")).to_have_count(2)
        expect(report).to_contain_text("J9151E")
        expect(report).to_contain_text("HPE 모델 사양 · SFP+ · 10G-LR · LC · 1310 nm · SMF")
        expect(report).not_to_contain_text("SW-IDC")
        if shots:
            page.pdf(path=str(Path(shots) / "topology-export.pdf"), format="A4")
    finally:
        page.evaluate("""() => {
            window.print = originalPrint;
            window.printCopy?.remove();
            delete window.printCopy;
            delete window.originalPrint;
        }""")
        page.emulate_media(media="screen")
    expect(wide).to_have_attribute("aria-pressed", "true")
    wide.click()
    toggle.click()
    page.locator("#topologyClear").click()


def check_expired_exports(other):
    """Export actions must not rely on the next background monitor poll."""
    pdf = other.context.new_page()
    png = other.context.new_page()
    try:
        for tab in (pdf, png):
            tab.goto(other.url)
            tab.wait_for_function("() => ui.appReady")
            tab.locator(".topo-tools [aria-controls=topologyExports]").click()
            expect(tab.locator("#topologyPng")).to_be_enabled()
            tab.evaluate("() => powerMonitoring.wake(60000)")
        # Hold PNG encoding until the snapshot is replaced in another tab.
        png.evaluate("""() => {
            const encode = HTMLCanvasElement.prototype.toBlob;
            HTMLCanvasElement.prototype.toBlob = function(done, type) {
                encode.call(this, blob => {window.resumePng = () => done(blob);}, type);
            };
            HTMLAnchorElement.prototype.click = () => {window.saved = true;};
        }""")
        png.locator("#topologyPng").click()
        png.wait_for_function("() => !!window.resumePng")
        pdf.evaluate("() => {window.print = () => {window.printed = true;};}")
        other.evaluate("() => run('session.close', {})")
        assert not other.evaluate("async () => (await api('/api/monitor')).session.active")
        assert pdf.evaluate("() => ui.session.active")
        pdf.locator("#topologyPdf").click()
        expect(pdf.locator("#statusText")).to_contain_text("내보내기를 취소")
        assert not pdf.evaluate("!!window.printed")
        expect(pdf.locator("#topologyPrint")).to_have_count(0)

        other.evaluate(
            "password => run('session.open', {username:'fixture', password})", secrets.token_hex(16)
        )
        server = other.evaluate("() => api('/api/monitor')")
        assert server["session"]["active"] and not server["topologyJobId"]
        assert png.evaluate("() => ui.session.active")
        png.evaluate("() => resumePng()")
        expect(png.locator("#statusText")).to_contain_text("내보내기를 취소")
        expect(png.locator("#topologyResults")).to_be_hidden()
        assert not png.evaluate("!!window.saved")
    finally:
        png.close()
        pdf.close()
