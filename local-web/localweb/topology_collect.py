"""Single-switch topology evidence. The caller owns the shared device job slot."""

import re
from datetime import UTC, datetime
from itertools import pairwise

from aruba2930f_backup.models import CollectionFailure, CollectionOptions, ErrorCode
from aruba2930f_backup.poe_power import parse_lldp_neighbors
from aruba2930f_backup.poe_query_models import MAX_INTERFACES_PER_TARGET
from aruba2930f_backup.port_control import parse_interface_media, validate_query_interface
from aruba2930f_backup.ssh import NetmikoSSHSession, _mapped_failure, _strip_command_and_prompt
from aruba2930f_backup.validation import (
    hostname_from_prompt,
    hostname_from_system_information,
    identify_connected_device,
    validate_cli_response,
)


def _cancelled(cancel):
    if cancel.is_set():
        raise CollectionFailure(ErrorCode.CANCELLED, "구성도 조회를 중지했습니다.")


def _invalid(message):
    return CollectionFailure(ErrorCode.COMMAND_REJECTED, message)


class TopologySession(NetmikoSSHSession):
    """Keep diagnostic command generation separate from the backup allowlist."""

    def read_topology(self, subject, cancel, *, port=None):
        if port is None:
            command = {
                "status": "show interfaces status",
                "local": "show lldp info local-device",
                "inventory": "show interfaces transceiver",
            }[subject]
        else:
            interface = validate_query_interface(port)
            command = {
                "neighbors": f"show lldp info remote-device {interface}",
                "detail": f"show interfaces transceiver {interface} detail",
            }[subject]
        _cancelled(cancel)
        if not self._paging_prepared or not self._terminal_width_prepared:
            raise CollectionFailure(ErrorCode.PAGING_SETUP_FAILED, "SSH 출력 준비가 필요합니다.")
        connection = self._require_connection()
        prompt = self._require_cached_prompt()
        try:
            connection.clear_buffer()
            _cancelled(cancel)
            connection.write_channel(connection.normalize_cmd(command))
            raw = self._read_until_prompt(prompt, cancel_event=cancel, command=command)
            _cancelled(cancel)
            output = _strip_command_and_prompt(raw, command, prompt)
            validate_cli_response(command, output)
            return output
        except Exception as exc:
            raise _mapped_failure(exc, during="command") from exc


def _text(value, limit=255):
    value = " ".join(value.split())
    return value if len(value) <= limit and value.isprintable() else ""


def _local_device(output, ports):
    """Join advertised port IDs to physical names, never to interface indexes."""
    if not re.search(r"(?im)^[ \t]*LLDP Local Device Information[ \t]*:?[ \t]*$", output):
        raise _invalid("로컬 LLDP 정보를 확인하지 못했습니다.")
    values, by_port = {}, {}
    in_ports = False
    for line in output.splitlines():
        if not in_ports:
            if re.match(r"^\s*Port\s+Port\s*Type\s+Port\s*Id\b", line.replace("|", " "), re.I):
                in_ports = True
                continue
            match = re.fullmatch(r"\s*Chassis\s*(Type|Id)\s*:\s*(.+)", line, re.I)
            if match:
                field = match[1].lower()
                if field in values:
                    raise _invalid("로컬 LLDP 장비 식별자가 중복되었습니다.")
                values[field] = _text(match[2])
            continue
        columns = line.replace("|", " ").split()
        if len(columns) < 3 or columns[0] not in ports:
            continue
        port, kind, identifier = columns[:3]
        if kind.casefold() == "mac-address" and len(identifier) == 2:
            octets = columns[2:8]
            if len(octets) != 6 or not all(re.fullmatch("[0-9a-fA-F]{2}", v) for v in octets):
                continue
            identifier = " ".join(octets)
        by_port[port] = ("", "") if port in by_port else (_text(kind), _text(identifier))
    return values.get("type", ""), values.get("id", ""), by_port


def _inventory(output, ports):
    """Only the intersection with the validated physical status table may trigger detail reads."""
    result = {}
    if re.fullmatch(r"\s*No transceivers? (?:were )?found.*", output, re.I):
        return result
    table = False
    columns = []
    for line in output.splitlines():
        cells = line.replace("|", " ").split()
        if not table:
            table = [s.lower() for s in cells[:2]] == ["port", "type"]
            continue
        if len(cells) in {4, 5} and all(set(cell) == {"-"} for cell in cells):
            columns = list(re.finditer("-+", line))
            continue
        if len(cells) < 2 or cells[0] not in ports:
            continue
        port = cells[0]
        if port in result:
            result[port] = None
            continue
        # Preserve blank product or serial columns on switches with a fixed-width table.
        if columns and all(
            not line[left.end() : right.start()].strip(" |") for left, right in pairwise(columns)
        ):
            aligned = [line[col.start() : col.end()].strip() for col in columns]
            if aligned[0] == port:
                cells = aligned
        result[port] = {
            key: _text(value)
            for key, value in zip(("type", "model", "serial"), cells[1:4], strict=False)
            if value.lower() not in {"", "-", "--", "n/a", "unknown", "unsupported"}
        }
    if not table:
        raise _invalid("지빅 목록을 확인하지 못했습니다.")
    return result


_DETAIL = {
    "type": "type",
    "transceiver type": "type",
    "model": "model",
    "transceiver model": "model",
    "connector type": "connector",
    "wavelength": "wavelength",
    "transfer distance": "distance",
    "diagnostic support": "diagnostic",
    "serial number": "serial",
    "tx power": "tx",
    "rx power": "rx",
}


def _detail(output, port):
    # AOS-S can report a numeric Interface Index different from the physical port name.
    headers = re.findall(
        r"(?im)^[ \t]*Transceiver in[ \t]+(?:port[ \t]+)?(\S+?)[ \t]*:?[ \t]*$", output
    )
    if headers != [port]:
        raise _invalid("지빅 상세 정보의 물리 포트가 일치하지 않습니다.")
    fields = {}
    for line in output.splitlines():
        label, separator, value = line.partition(":")
        key = _DETAIL.get(" ".join(label.lower().replace("-", " ").split()))
        if key and separator:
            if key in fields:
                raise _invalid("지빅 상세 항목이 중복되었습니다.")
            fields[key] = _text(value)
    if not fields.get("type") and not fields.get("model"):
        raise _invalid("지빅 상세 정보를 확인하지 못했습니다.")
    return fields


def _kind(value):
    match = re.fullmatch(
        r"(1000|1G|10G|10000)(?:BE|B|BASE)?[- ]?(SR|LR|LRM|ER|SX|LX|BX[- ]?[UD]|T|DAC)",
        value.upper(),
    )
    if not match:
        return value
    rate = "1G" if match[1] in {"1000", "1G"} else "10G"
    return f"{rate}-{match[2]}"


def _media(distance, kind):
    # Report supported media only. Do not infer measured length, grade or installed fiber.
    multi = re.search(r"\b(?:MMF?|multi[- ]?mode|(?:50|62\.5)\s*[uµμ]m|OM[1-5])\b", distance, re.I)
    single = re.search(r"\b(?:SMF?|single[- ]?mode|9\s*[uµμ]m|OS[12])\b", distance, re.I)
    if not multi and not single:
        multi = kind in {"10G-SR", "1G-SX"}
        single = kind in {"10G-LR", "10G-ER"}
    return " / ".join(
        label
        for supported, label in ((multi, "멀티모드 (MMF)"), (single, "싱글모드 (SMF)"))
        if supported
    )


def _power(value):
    measurement = re.search(r"([+-]?\d+(?:\.\d+)?)\s*dBm\b", value, re.I)
    if measurement:
        return measurement[1] + " dBm"
    return value if re.fullmatch(r"[\d.]+\s*mW", value, re.I) else ""


def _optic(data):
    kind = _kind(data.get("type", ""))
    distance = data.get("distance", "").rstrip(",")
    wavelength = re.findall(
        r"\b([1-9][0-9]*(?:\.[0-9]+)?)\s*nm\b", data.get("wavelength", ""), re.I
    )
    return {
        "type": kind,
        "model": data.get("model", ""),
        "serial": data.get("serial", ""),
        "connector": data.get("connector", ""),
        "wavelength": ", ".join(v + " nm" for v in wavelength),
        "distance": distance,
        "media": _media(distance, kind),
        "diagnostic": data.get("diagnostic", ""),
        "tx": _power(data.get("tx", "")),
        "rx": _power(data.get("rx", "")),
    }


def _read_optic(session, port, summary, cancel):
    if summary is None:
        return None, "지빅 목록에서 같은 포트가 중복되었습니다."
    try:
        output = session.read_topology("detail", cancel, port=port)
        if re.search(r"(?im)^[ \t]*No transceiver found\b", output):
            return None, "지빅 상세 조회 시 모듈이 감지되지 않았습니다."
        details = _detail(output, port)
    except CollectionFailure as exc:
        if exc.code is not ErrorCode.COMMAND_REJECTED:
            raise
        return _optic(summary) if summary else None, "지빅 상세 조회 실패"
    if any(
        details.get(key) and summary.get(key) and details[key] != summary[key]
        for key in ("model", "serial")
    ) or (
        details.get("type")
        and summary.get("type")
        and _kind(details["type"]).casefold() != _kind(summary["type"]).casefold()
    ):
        return None, "지빅 목록과 상세 정보가 서로 다릅니다."
    return _optic({**summary, **details}), ""


def _medium(interface_type, optic):
    kind = optic["type"] if optic else ""
    connector = optic["connector"] if optic else ""
    for value in (kind, connector, interface_type):
        if re.search(r"DAC|direct[- ]?attach|twinax|[0-9]G(?:BE)?-?CX4?", value, re.I):
            return "dac"
        if re.search(r"RJ-?45|\bcopper\b|[0-9](?:G(?:BE)?)?(?:BASE)?-?TX?\b", value, re.I):
            return "copper"
        if re.search(
            r"(?:\b|\d|[0-9]G(?:BE)?|BASE)(?:SX|LX|LRM?|SR|ER|BX(?:-[UD])?)\b|^(?:LC|SC|MPO)$",
            value,
            re.I,
        ):
            return "fiber"
    if optic and (optic["wavelength"] or optic["media"]):
        return "fiber"
    return "unknown"


def _neighbors(session, port, cancel):
    try:
        data = session.read_topology("neighbors", cancel, port=port)
        peers = parse_lldp_neighbors(data, port)
    except CollectionFailure as exc:
        if exc.code is not ErrorCode.COMMAND_REJECTED:
            raise
        return "error", [], "LLDP 이웃 조회 실패"
    # Only topology fields leave the SSH adapter. Power TLVs may contain Decimal values.
    neighbors = [
        {
            "chassis_type": _text(n.chassis_type),
            "chassis_id": _text(n.chassis_id),
            "port_type": _text(n.port_type),
            "port_id": _text(n.port_id),
            "port_description": _text(n.port_description),
            "system_name": _text(n.system_name),
            "system_description": _text(n.system_description, 512),
            "model": _text(n.model),
            "management_addresses": [_text(a) for a in n.management_addresses],
            "system_capabilities_enabled": [_text(c) for c in n.system_capabilities_enabled],
        }
        for n in peers
    ]
    return ("multiple" if len(peers) > 1 else "ok" if peers else "empty"), neighbors, ""


def collect_switch(operations, target, credentials, cancel, *, on_progress=None):
    """Read one operator-selected target in a single pinned session, without following LLDP."""
    _cancelled(cancel)
    if credentials is None or credentials is not operations.credentials:
        raise ValueError("SSH 세션이 변경되었습니다. 다시 조회하세요.")
    options = CollectionOptions(
        concurrency=1,
        max_attempts=1,
        command_timeout_seconds=20,
        max_output_bytes=1024 * 1024,
        max_output_lines=10_000,
        max_pager_advances=0,
        retry_delays_seconds=(),
    )
    warnings, rows = [], []
    with operations._prepared_diagnostic_session(
        TopologySession, target, credentials, options, cancel
    ) as session:

        def show(command, *, optional=False):
            _cancelled(cancel)
            try:
                return session.send_show(command, cancel_event=cancel)
            except CollectionFailure as exc:
                if not optional or exc.code is not ErrorCode.COMMAND_REJECTED:
                    raise
                return ""

        identity = identify_connected_device(
            show("show version"), show("show modules", optional=True), lambda: show("show stacking")
        )
        hostname = (
            hostname_from_system_information(show("show system information", optional=True))
            or hostname_from_prompt(session.get_prompt())
            or ""
        )
        ports = parse_interface_media(session.read_topology("status", cancel))
        if not ports or len(ports) > MAX_INTERFACES_PER_TARGET:
            raise _invalid("스위치에서 조회 가능한 물리 포트 목록을 확인하지 못했습니다.")
        try:
            chassis_type, chassis_id, local = _local_device(
                session.read_topology("local", cancel), ports
            )
        except CollectionFailure as exc:
            if exc.code is not ErrorCode.COMMAND_REJECTED:
                raise
            chassis_type, chassis_id, local = "", "", {}
        if not chassis_id or any(not local.get(p, ("", ""))[1] for p in ports):
            warnings.append("일부 로컬 LLDP 식별자를 확인하지 못했습니다.")
        try:
            inventory = _inventory(session.read_topology("inventory", cancel), ports)
        except CollectionFailure as exc:
            if exc.code is not ErrorCode.COMMAND_REJECTED:
                raise
            inventory = {}
            warnings.append("지빅 목록 조회 실패")
        for index, (port, (link, speed, interface_type)) in enumerate(ports.items(), 1):
            _cancelled(cancel)
            if on_progress:
                on_progress(f"포트 {port} · LLDP 및 지빅 조회 ({index}/{len(ports)})")
            _cancelled(cancel)
            kind, port_id = local.get(port, ("", ""))
            optic, optic_error = None, ""
            if port in inventory:
                optic, optic_error = _read_optic(session, port, inventory[port], cancel)
            status, neighbors, lldp_error = _neighbors(session, port, cancel)
            rows.append(
                {
                    "interface": port,
                    "port_type": kind,
                    "port_id": port_id,
                    "link": link if link in {"Up", "Down"} else "",
                    "speed": speed,
                    "interface_type": interface_type,
                    "medium": _medium(interface_type, optic),
                    "optic": optic,
                    "optic_error": optic_error,
                    "lldp_status": status,
                    "lldp_error": lldp_error,
                    "neighbors": neighbors,
                }
            )
        _cancelled(cancel)
    return {
        "ip": target.ip,
        "hostname": hostname,
        "model": identity.model,
        "chassis_type": chassis_type,
        "chassis_id": chassis_id,
        "ports": rows,
        "error": "",
        "warnings": warnings,
        "observed_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
