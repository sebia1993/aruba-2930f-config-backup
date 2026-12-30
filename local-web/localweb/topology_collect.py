"""Single-switch topology evidence. The caller owns the shared device job slot."""

import re
from contextlib import ExitStack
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

from .topology_lldp import _physical, parse_lldp_batch, parse_lldp_counts
from .topology_optics import diagnostics, power_reading


def _cancelled(cancel):
    if cancel.is_set():
        raise CollectionFailure(ErrorCode.CANCELLED, "구성도 조회를 중지했습니다.")


def _invalid(message):
    return CollectionFailure(ErrorCode.COMMAND_REJECTED, message)


def _port_list(ports):
    """Compress only consecutive physical interfaces within the same member and slot."""
    if isinstance(ports, str) or not 1 <= len(ports) <= MAX_INTERFACES_PER_TARGET:
        raise ValueError("조회할 물리 포트 목록을 확인하세요.")
    groups = {}
    for name in ports:
        name = validate_query_interface(name)
        prefix = name.rstrip("0123456789")
        groups.setdefault(prefix, set()).add(int(name[len(prefix) :]))
    parts = []
    for prefix, numbers in groups.items():
        start = end = None
        for n in sorted(numbers):
            if end is None or n != end + 1:
                start = n
                parts.append(f"{prefix}{n}")
            else:
                parts[-1] = f"{prefix}{start}-{prefix}{n}"
            end = n
    return ",".join(parts)


class TopologySession(NetmikoSSHSession):
    """Keep diagnostic command generation separate from the backup allowlist."""

    def read_topology(self, subject, cancel, *, port=None, ports=None):
        if ports is not None:
            if subject != "neighbors" or port is not None:
                raise ValueError("LLDP 상세 조회에만 물리 포트 목록을 사용할 수 있습니다.")
            command = f"show lldp info remote-device {_port_list(ports)}"
        elif port is None:
            command = {
                "status": "show interfaces status",
                "local": "show lldp info local-device",
                "inventory": "show interfaces transceiver",
                "detail": "show interfaces transceiver detail",
                "neighbor-counts": "show lldp info remote-device",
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
        if ports is not None and len(prompt) + len(command) + 1 >= 511:
            # A wrapped command echo cannot be matched by the SSH prompt reader.
            raise _invalid("LLDP 포트 목록이 터미널 한 줄을 초과합니다.")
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
        if len(columns) < 3:
            continue
        port = _physical(columns[0])
        if port not in ports:
            continue
        kind, identifier = columns[1], columns[2]
        if kind.casefold() == "mac-address" and len(identifier) == 2:
            octets = columns[2:8]
            if len(octets) != 6 or not all(re.fullmatch("[0-9a-fA-F]{2}", v) for v in octets):
                continue
            identifier = " ".join(octets)
        by_port[port] = ("", "") if port in by_port else (_text(kind), _text(identifier))
    return values.get("type", ""), values.get("id", ""), by_port


def _module_id(key, value):
    """Use the same absence markers in both responses. Serial numbers are opaque."""
    value = _text(value)
    if not value.strip("-0 ") or value.casefold() in {"?", "n/a", "unknown", "none", "unsupported"}:
        return ""
    return value.upper() if key == "model" else value


def _inventory(output, ports):
    """Only the intersection with the validated physical status table may trigger detail reads."""
    result = {}
    if re.fullmatch(r"\s*No transceivers? (?:were )?found\b.*", output, re.I):
        return result, False
    table = False
    incomplete = False
    columns = []
    for line in output.splitlines():
        cells = line.replace("|", " ").split()
        if not table:
            table = [s.lower() for s in cells[:2]] == ["port", "type"]
            continue
        if len(cells) in {4, 5} and all(set(cell) == {"-"} for cell in cells):
            columns = list(re.finditer("-+", line))
            continue
        if not cells:
            continue
        port = _physical(cells[0])
        if port not in ports:
            continue
        if port in result:
            result[port] = None
            continue
        # Preserve blank product or serial columns on switches with a fixed-width table.
        if columns and all(
            not line[left.end() : right.start()].strip(" |") for left, right in pairwise(columns)
        ):
            aligned = [
                (
                    line[col.start() :]
                    if idx == len(columns) - 1
                    else line[col.start() : col.end()]
                ).strip()
                for idx, col in enumerate(columns)
            ]
            if _physical(aligned[0]) == port:
                cells = aligned
        result[port] = {
            key: ident
            for key, value in zip(("type", "model", "serial"), cells[1:4], strict=False)
            if (ident := _module_id(key, value))
        }
        # A truncated row still identifies a validated physical port. Keep it
        # for the batch and targeted retry, without inventing module fields.
        if not result[port]:
            incomplete = True
    if not result:
        # Even a complete ruler can be the final line of a truncated response.
        raise _invalid("지빅 목록을 확인하지 못했습니다.")
    # An active module interface missing from an otherwise valid inventory
    # may be past a cut-off. Require port confirmation, as for duplicate rows.
    for port in _optic_targets(ports):
        if ports[port][0] == "Up" and port not in result:
            result[port] = None
            incomplete = True
    return result, incomplete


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


_TRANSCEIVER = re.compile(
    r"^[ \t]*Transceiver in[ \t]+(?:port[ \t]+)?(\S+?)[ \t]*:?[ \t]*$", re.I | re.M
)


_DISTANCE_ENTRY = re.compile(r"\d+(?:\.\d+)?\s*k?m(?:\s*\([\w. /-]+\))?", re.I)


def _detail(output, port):
    # AOS-S can report a numeric Interface Index different from the physical port name.
    headers = _TRANSCEIVER.findall(output)
    if headers != [port]:
        raise _invalid("지빅 상세 정보의 물리 포트가 일치하지 않습니다.")
    fields = {}
    lines = output.splitlines()
    wrapped = False
    for line in lines:
        label, separator, value = line.partition(":")
        name = " ".join(label.lower().replace("-", " ").split())
        if name in {"recent errors", "recent alarms", "time stamp", "timestamp"}:
            # diagnostics() still consumes the original lines for historical alarms.
            break
        if wrapped and not separator:
            # Only accept more distance entries from the next line. Never include arbitrary CLI text.
            continuation = _text(line)
            entries = continuation.removesuffix(",").split(",")
            if all(_DISTANCE_ENTRY.fullmatch(entry.strip()) for entry in entries):
                fields["distance"] = _text(fields["distance"] + " " + continuation)
                wrapped = fields["distance"].endswith(",")
                continue
        wrapped = False
        key = _DETAIL.get(name)
        if key and separator:
            if key in fields:
                raise _invalid("지빅 상세 항목이 중복되었습니다.")
            fields[key] = _text(value)
            wrapped = key == "distance" and fields[key].endswith(",")
    # A missing identifier cannot replace an observed inventory value or prove a module exists.
    for key in ("type", "model", "serial"):
        if ident := _module_id(key, fields.pop(key, "")):
            fields[key] = ident
    if not fields.get("type") and not fields.get("model"):
        raise _invalid("지빅 상세 정보를 확인하지 못했습니다.")
    fields["diagnostics"] = diagnostics(lines, fields)
    return fields


def _kind(value):
    if value.upper() == "1000T-SFP":
        return "1G-T"
    match = re.fullmatch(
        r"(1000|1G|10G|10000)(?:BE|B|BASE)?[- ]?(SR|LR|LRM|ER|SX|LX|LH|BX[- ]?[UD]|T|DAC)",
        value.upper(),
    )
    if not match:
        return value
    rate = "1G" if match[1] in {"1000", "1G"} else "10G"
    return f"{rate}-{match[2]}"


def _media(distance, kind):
    # Report supported media only. Do not infer measured length, grade or installed fiber.
    multi = re.search(
        r"\b(?:MMF?|multi[- ]?mode|(?:50|62\.5)(?:\s*/\s*125)?\s*[uµμ]m|OM[1-5])\b", distance, re.I
    )
    single = re.search(
        r"\b(?:SMF?|single[- ]?mode|9(?:\s*/\s*125)?\s*[uµμ]m|OS[12])\b", distance, re.I
    )
    source = "device" if multi or single else "type"
    if source == "type":
        multi = kind in {"10G-SR", "1G-SX"}
        single = kind in {"1G-LH", "10G-LR", "10G-ER"}
    media = " / ".join(
        label
        for supported, label in ((multi, "멀티모드 (MMF)"), (single, "싱글모드 (SMF)"))
        if supported
    )
    return media, source if media else ""


def _optic(data):
    kind = _kind(data.get("type", ""))
    distance = data.get("distance", "").rstrip(",")
    media, source = _media(distance, kind)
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
        "media": media,
        "media_source": source,
        "diagnostic": data.get("diagnostic", ""),
        "tx": power_reading(data.get("tx", "")),
        "rx": power_reading(data.get("rx", "")),
        **data.get("diagnostics", {}),
    }


def _matches_optic(details, summary):
    for key in ("model", "serial"):
        if details.get(key) and summary.get(key) and details[key] != summary[key]:
            return False
    return not (
        details.get("type")
        and summary.get("type")
        and _kind(details["type"]).casefold() != _kind(summary["type"]).casefold()
    )


def _bulk_optics(output, ports, inventory):
    """Return verified details and the remaining physical ports to recheck."""
    headers = list(_TRANSCEIVER.finditer(output))
    candidates = _optic_targets(ports) if inventory is None else inventory.copy()
    seen = set()
    result = {}
    for index, match in enumerate(headers):
        port = match[1]
        if port not in ports:
            continue
        # A module may have been inserted between commands. Confirm it on
        # its own port if it wasn't present in a successful inventory.
        candidates.setdefault(port, {})
        if inventory is not None and port not in inventory:
            continue
        if port in seen:
            result.pop(port, None)
            continue
        seen.add(port)
        end = headers[index + 1].start() if index + 1 < len(headers) else len(output)
        summary = inventory[port] if inventory is not None else {}
        if summary is None:
            continue
        try:
            details = _detail(output[match.start() : end], port)
        except CollectionFailure as exc:
            if exc.code != ErrorCode.COMMAND_REJECTED:
                raise
            continue
        if _matches_optic(details, summary):
            result[port] = _optic({**summary, **details})
    return result, {p: value for p, value in candidates.items() if p not in result}


def _optic_targets(ports):
    # If the inventory CLI fails, only try a single read on likely module
    # interfaces. The presence of a cage is not evidence of a fiber type.
    return {
        name: {}
        for name, (_, _, kind) in ports.items()
        if re.search(r"SFP|GBIC", kind, re.I) or _medium(kind, None) in {"fiber", "dac"}
    }


def _read_optic(session, port, summary, cancel, *, expected=True):
    try:
        output = session.read_topology("detail", cancel, port=port)
        if re.search(r"(?im)^[ \t]*No transceivers? (?:were )?found\b", output):
            if not expected:
                return None, ""
            return None, "지빅 상세 조회 시 모듈이 감지되지 않았습니다."
        details = _detail(output, port)
    except CollectionFailure as exc:
        if exc.code is not ErrorCode.COMMAND_REJECTED:
            raise
        return _optic(summary) if summary else None, "지빅 상세 조회 실패"
    if not _matches_optic(details, summary):
        return None, "지빅 목록과 상세 정보가 서로 다릅니다."
    return _optic({**summary, **details}), ""


def _medium(interface_type, optic):
    kind = optic["type"] if optic else ""
    connector = optic["connector"] if optic else ""
    for value in (kind, connector, interface_type):
        if re.search(
            r"DAC|direct[- ]?attach|twinax|copper\s+pigtail|sfp\+?da\d*|[0-9]G(?:BE)?-?CX4?",
            value,
            re.I,
        ):
            return "dac"
        if re.search(r"RJ-?45|\bcopper\b|[0-9](?:G(?:BE)?)?(?:BASE)?-?TX?\b", value, re.I):
            return "copper"
        if re.search(
            r"(?:\b|\d|[0-9]G(?:BE)?|BASE)(?:SX|LX|LH|LRM?|SR|ER|BX(?:-[UD])?)\b|^(?:LC|SC|MPO)$",
            value,
            re.I,
        ):
            return "fiber"
    if optic and (optic["wavelength"] or optic["media"]):
        return "fiber"
    return "unknown"


def _bulk_neighbors(read, ports):
    output = read("neighbors", ports=ports)
    results = parse_lldp_batch(output, ports)
    if results is None:
        return {}
    # Even when every port appears, a second peer on one port may be missing.
    # Only use summary counts to check coverage, never to infer peer identities.
    counts = parse_lldp_counts(read("neighbor-counts"), ports)
    if counts is not None:
        for port, count in counts.items():
            peers = results.get(port, ())
            results[port] = peers if peers is not None and len(peers) == count else None
    return results


def _neighbors(session, port, cancel):
    try:
        data = session.read_topology("neighbors", cancel, port=port)
        peers = parse_lldp_neighbors(data, port)
    except CollectionFailure as exc:
        if exc.code is not ErrorCode.COMMAND_REJECTED:
            raise
        return "error", [], "LLDP 이웃 조회 실패"
    return _neighbor_row(peers)


def _neighbor_row(peers):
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
    retries = {"optic": 0, "lldp": 0}

    def progress(message):
        _cancelled(cancel)
        if on_progress:
            on_progress(message)
        _cancelled(cancel)

    with ExitStack() as sessions:

        def connect():
            _cancelled(cancel)
            if operations.credentials is not credentials:
                raise ValueError("SSH 세션이 변경되었습니다. 다시 조회하세요.")
            return sessions.enter_context(
                operations._prepared_diagnostic_session(
                    TopologySession, target, credentials, options, cancel
                )
            )

        session = connect()
        recovered = False

        def bulk(subject, **kwargs):
            nonlocal session, recovered
            _cancelled(cancel)
            try:
                return session.read_topology(subject, cancel, **kwargs)
            except CollectionFailure as exc:
                _cancelled(cancel)
                if exc.code == ErrorCode.COMMAND_REJECTED:
                    return ""
                # A timed-out or overlong command can leave unread data on its
                # channel. Never issue a fallback command on that channel.
                if recovered or exc.code not in {
                    ErrorCode.COMMAND_TIMEOUT,
                    ErrorCode.OUTPUT_LIMIT_EXCEEDED,
                    ErrorCode.SSH_NEGOTIATION_FAILED,
                }:
                    raise
                sessions.close()
                progress("일괄 조회 중단 · SSH 지문 재확인 중")
                session = connect()
                recovered = True
                return ""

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
            inventory, incomplete = _inventory(bulk("inventory"), ports)
        except CollectionFailure as exc:
            if exc.code is not ErrorCode.COMMAND_REJECTED:
                raise
            inventory, incomplete = None, True
        if incomplete:
            warnings.append("지빅 목록 조회 실패")
        optics, pending_optics = {}, {}
        if inventory is None or inventory:
            progress("지빅 상세 일괄 조회 중")
            optics, pending_optics = _bulk_optics(bulk("detail"), ports, inventory)
        else:
            # An explicit empty list is conclusive unless an active optical interface contradicts
            # it. A generic SFP cage alone does not warrant a probe.
            pending_optics = {
                port: {}
                for port, (link, _, kind) in ports.items()
                if link == "Up" and _medium(kind, None) == "fiber"
            }
            if pending_optics:
                warnings.append("지빅 목록과 활성 광포트가 일치하지 않습니다.")
        progress(f"LLDP 상세 일괄 조회 중 · {len(ports)}개 포트")
        peers = _bulk_neighbors(bulk, ports)
        for port, (link, speed, interface_type) in ports.items():
            _cancelled(cancel)
            kind, port_id = local.get(port, ("", ""))
            optic, optic_error = optics.get(port), ""
            if port in pending_optics:
                progress(f"포트 {port} · 지빅 상세 개별 조회 중")
                retries["optic"] += 1
                # A duplicate inventory row cannot supply missing fields.
                optic, optic_error = _read_optic(
                    session,
                    port,
                    pending_optics[port] or {},
                    cancel,
                    expected=bool(pending_optics[port]) or inventory is not None or link == "Up",
                )
            if peers.get(port) is None:
                progress(f"포트 {port} · LLDP 상세 개별 조회 중")
                retries["lldp"] += 1
                status, neighbors, lldp_error = _neighbors(session, port, cancel)
            else:
                status, neighbors, lldp_error = _neighbor_row(peers[port])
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
        "detail_retries": retries,
        "observed_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
