"""Read anonymized AOS-S text captures. Never open a device or echo the transcript."""

import re
import sys
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from threading import Event

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root), str(root / "core")]

from localweb.topology_collect import _port_list, collect_switch
from localweb.topology_graph import build_graph

from aruba2930f_backup.models import CollectionFailure, DeviceTarget, ErrorCode
from aruba2930f_backup.ssh import _enforce_output_bounds
from aruba2930f_backup.validation import validate_cli_response

LLDP = "show lldp info remote-device"
OPTIC = "show interfaces transceiver"
COMMANDS = {
    "local": "show lldp info local-device",
    "status": "show interfaces status",
    "inventory": OPTIC,
    "detail": OPTIC + " detail",
    "neighbor-counts": LLDP,
}
FIXED = {
    *COMMANDS.values(),
    "show version",
    "show modules",
    "show system information",
    "show stacking",
}
VARIABLE = re.compile(rf"(?:{LLDP} [a-z0-9/,\-]+|{OPTIC} [a-z0-9/]+ detail)")
STANDARD = re.compile(r"(?:1|10)G-(?:SR|LR|LRM|ER|SX|LX|LH|BX[- ]?[UD]|T|DAC)")
MAX_BYTES = 8 * 1024 * 1024


def transcript(path):
    if not path.is_file():
        raise ValueError
    with path.open("rb") as file:
        raw = file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError
    blocks = {}
    prompt = command = None
    for raw_line in raw.decode("utf-8-sig").splitlines(keepends=True):
        line = raw_line.rstrip("\r\n")
        if match := re.fullmatch(r"\s*([^#>\s]+[#>])\s*(.*)", line):
            if prompt and prompt != match[1]:
                raise ValueError
            prompt = match[1]
            command = " ".join(match[2].casefold().split())
            if not command:
                continue
            if command in blocks or (command not in FIXED and not VARIABLE.fullmatch(command)):
                raise ValueError
            blocks[command] = [command + (raw_line[len(line) :] or "\n")]
        elif command:
            blocks[command].append(raw_line)
        elif line.strip():
            raise ValueError
    return prompt or "", {key: "".join(lines) for key, lines in blocks.items()}


class Replay:
    """Supply recorded output only to commands requested by the real collector."""

    def __init__(self, path):
        self.prompt, self.answers = transcript(path)
        self.credentials = object()
        self.missing = []

    def _prepared_diagnostic_session(self, session_type, target, credentials, options, cancel):
        self.options = options
        return nullcontext(self)

    def get_prompt(self):
        return self.prompt

    def send_show(self, command, **_):
        raw = self.answers.get(command.casefold(), "")
        # The SSH reader checks the echoed command and trailing prompt before
        # removing them. A large batch must exercise the same fallback path.
        _enforce_output_bounds(
            raw + self.prompt,
            max_bytes=self.options.max_output_bytes,
            max_lines=self.options.max_output_lines,
        )
        text = "\n".join(raw.splitlines()[1:])
        if not text.strip():
            self.missing.append(command)
            raise CollectionFailure(ErrorCode.COMMAND_REJECTED, "누락")
        validate_cli_response(command, text)
        return text

    def read_topology(self, subject, cancel, *, port=None, ports=None):
        if subject == "neighbors":
            return self.send_show(f"{LLDP} {port or _port_list(ports)}")
        if port is not None:
            return self.send_show(f"{OPTIC} {port} detail")
        return self.send_show(COMMANDS[subject])


def describe(alias, device, missing):
    rows = device["ports"]
    statuses = Counter(row["lldp_status"] for row in rows)
    optics = [row["optic"] for row in rows if row["optic"]]
    invalid = sum(bool(row["optic_error"]) for row in rows)
    retries = device["detail_retries"]
    power = [sum(o.get(k, "").endswith(" dBm") for o in optics) for k in ("tx", "rx")]
    limits = [sum(k in o.get("limits", {}) for o in optics) for k in ("tx", "rx")]
    print(
        f"{alias} · 물리 포트 {len(rows)} · LLDP 단일 {statuses['ok']} · 복수 {statuses['multiple']} · 없음 {statuses['empty']} · 실패 {statuses['error']}"
    )
    print(
        f"  지빅 {len(optics)} · 상세 오류 {invalid} · TX/RX(dBm) {power[0]}/{power[1]} · 기준 TX/RX {limits[0]}/{limits[1]}"
    )
    print(
        f"  개별 지빅 {retries['optic']} · LLDP {retries['lldp']} · 장비 경고 {len(device['warnings'])}"
    )
    for command in missing[:5]:
        print("  응답 누락 ·", command[:100])
    if len(missing) > 5:
        print("  나머지 누락", len(missing) - 5)
    return bool(missing or invalid or statuses["error"] or device["warnings"])


def main(paths):
    if not 1 <= len(paths) <= 254:
        print("사용법 · python -B tests/replay_topology.py sw1.txt [sw2.txt ...] (1~254대)")
        return 2
    aliases, devices = {}, []
    partial = False
    for i, path in enumerate(paths, 1):
        alias, ip = f"SW{i}", f"192.0.2.{i}"
        try:
            session = Replay(Path(path))
            device = collect_switch(session, DeviceTarget(ip), session.credentials, Event())
        except ValueError, OSError, CollectionFailure:
            print(alias, "· 판독 실패 · 파일과 명령 구분, 모델, 포트 표를 확인하세요.")
            return 2
        aliases[ip] = alias
        devices.append(device)
        partial |= describe(alias, device, session.missing)

    def endpoint(end):
        # Only print locally mapped physical interfaces, never a remote advertised ID.
        port = end["port"] if end["link"] or end["port_id"] or end["interface_type"] else "?"
        return aliases.get(end["node"], "외부") + "/" + port

    def standard(end):
        value = (end["optic"] or {}).get("type", "")
        return value if STANDARD.fullmatch(value) else "?"

    graph = build_graph(devices)
    print(f"표시 연결 {len(graph['edges'])} · 포트 확인 필요 {len(graph['issues'])}")
    states = {"both": "양쪽 확인", "one": "한쪽 확인", "conflict": "불일치"}
    for edge in graph["edges"][:100]:
        state = edge["state"]
        arrow = "↔" if state == "both" else "→"
        a, b = edge["a"], edge["b"]
        findings = edge.get("findings", [])
        recent = sum(bool(f.get("recent")) for f in findings)
        print(
            f"{states[state]} · {endpoint(a)} {arrow} {endpoint(b)}"
            f" · 규격 {standard(a)} / {standard(b)} · 확인 필요 {len(findings) - recent} · 최근 이력 {recent}"
        )
    if len(graph["edges"]) > 100:
        print("연결 100개까지 표시합니다.")
    return int(partial)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
