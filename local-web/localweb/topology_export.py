"""In-memory XLSX export of a filtered, session-bound topology snapshot."""

import re
from io import BytesIO

from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from aruba2930f_backup.reporting import neutralize_excel_text

from .excel import export_book

_STATES = {"one": "한쪽 확인", "both": "양쪽 확인", "conflict": "정보 불일치"}
_MEDIA = {"fiber": "광", "copper": "구리선", "dac": "DAC"}


def _sheet(book, title, columns):
    sheet = book.create_sheet(title)
    sheet.freeze_panes = "B2"
    header = []
    for i, (name, width) in enumerate(columns, start=1):
        sheet.column_dimensions[get_column_letter(i)].width = width
        cell = WriteOnlyCell(sheet, value=name)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="14535E")
        header.append(cell)
    sheet.append(header)
    return sheet


def _row(sheet, *values):
    # The shared helper neutralizes formula text while preserving numeric zero.
    sheet.append(
        neutralize_excel_text(value) if value is not None and value != "" else "미확인"
        for value in values
    )


def _power(sheet, value):
    # Keep units readable without turning negative readings into quoted text.
    if isinstance(value, str) and (
        match := re.fullmatch(r"([+-]?\d{1,3}(?:\.\d{1,9})?)\s*(dBm|mW)", value)
    ):
        cell = WriteOnlyCell(sheet, value=float(match[1]))
        decimals = len(match[1].partition(".")[2])
        cell.number_format = "0" + ("." + "0" * decimals if decimals else "") + f'" {match[2]}"'
        return cell
    return value


def _write_sheets(book, graph, chosen):
    nodes = {node["id"]: node for node in graph["nodes"]}
    summary = _sheet(book, "요약", [("네트워크 구성도", 24), ("수동 조회 결과", 90)])
    _row(summary, "조회 시각 (UTC)", graph["observedAt"])
    _row(summary, "내보낸 연결", len(chosen))
    _row(summary, "조회된 전체 연결", len(graph["edges"]))
    _row(summary, "범위", "필터에 포함된 논리 연결입니다. 실제 케이블 등급과 길이는 미확인입니다.")
    _row(
        summary,
        "판정",
        "LLDP 확인 여부는 링크 상태와 다릅니다. 진단 근거가 없어도 정상 여부는 알 수 없습니다.",
    )
    links = _sheet(
        book,
        "연결",
        [
            ("연결 번호", 14),
            ("장비 A", 25),
            ("포트 A", 14),
            ("장비 B", 25),
            ("포트 B", 14),
            ("종류", 24),
            ("LLDP", 20),
            ("확인 근거", 58),
            ("진단 근거", 80),
        ],
    )
    ports = _sheet(
        book,
        "포트",
        [
            ("연결 번호", 14),
            ("측", 7),
            ("장비", 25),
            ("관리 IP", 20),
            ("포트", 14),
            ("LLDP 포트 ID", 22),
            ("링크", 12),
            ("속도", 14),
            ("매체", 14),
            ("인터페이스", 22),
            ("지빅 종류", 20),
            ("모델", 18),
            ("파장", 15),
            ("커넥터", 15),
            ("지원 매체", 25),
            ("지원 거리", 18),
            ("송신 TX", 20),
            ("수신 RX", 20),
            ("조회 안내", 44),
            ("HPE 모델 사양", 52),
        ],
    )
    links.auto_filter.ref = f"A1:I{len(chosen) + 1}"
    ports.auto_filter.ref = f"A1:T{2 * len(chosen) + 1}"
    for number, edge in enumerate(chosen, start=1):
        a, b = edge["a"], edge["b"]
        findings = []
        for finding in edge.get("findings", ()):
            side = finding.get("side", "").upper()
            level = (
                "최근 이력"
                if finding.get("recent")
                else "경보"
                if finding["level"] == "alarm"
                else "주의"
            )
            findings.append(" ".join(filter(None, (side, level, finding["message"]))))
        _row(
            links,
            number,
            nodes[a["node"]]["name"],
            a["port"],
            nodes[b["node"]]["name"],
            b["port"],
            edge["label"],
            _STATES.get(edge["state"]),
            edge["reason"],
            " / ".join(findings) or "—",
        )
        for side, end in (("A", a), ("B", b)):
            node = nodes[end["node"]]
            optic = end.get("optic") or {}
            note = end.get("optic_error") or node.get("error")
            _row(
                ports,
                number,
                side,
                node["name"],
                node["ip"],
                end["port"],
                end.get("port_id"),
                end.get("link"),
                end.get("speed"),
                _MEDIA.get(end.get("medium")),
                end.get("interface_type"),
                optic.get("type"),
                optic.get("model"),
                optic.get("wavelength"),
                optic.get("connector"),
                optic.get("media"),
                optic.get("distance"),
                _power(ports, optic.get("tx")),
                _power(ports, optic.get("rx")),
                note or ("LLDP 이웃 · 직접 조회 안 함" if node.get("external") else "—"),
                end.get("hpe_spec") or "—",
            )


def _export(graph, chosen):
    with export_book() as book:
        _write_sheets(book, graph, chosen)
        output = BytesIO()
        book.save(output)
        return output.getvalue()


def topology_excel(jobs, data):
    """Never accept arbitrary device text, output paths or earlier sessions."""
    graph = jobs.topology_snapshot()
    if not graph or set(data) != {"jobId", "edgeIds"} or data["jobId"] != graph["jobId"]:
        raise ValueError("현재 조회 결과에서 연결을 선택하세요.")
    selected = data["edgeIds"]
    if (
        not isinstance(selected, list)
        or not 1 <= len(selected) <= len(graph["edges"])
        or not all(isinstance(edge, str) for edge in selected)
    ):
        raise ValueError("내보낼 연결을 확인하세요.")
    by_id = {edge["id"]: edge for edge in graph["edges"]}
    if len(set(selected)) != len(selected) or not all(key in by_id for key in selected):
        raise ValueError("중복되거나 존재하지 않는 연결입니다.")
    report = _export(graph, [by_id[key] for key in selected])
    if jobs.topology_snapshot() is not graph:
        raise ValueError("조회 결과가 변경되었습니다.")
    return report
