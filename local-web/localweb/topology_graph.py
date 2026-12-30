"""Join port-bound observations from one manual collection, without network access."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from enum import Enum
from ipaddress import ip_address

from .topology_optics import findings, hpe_spec

# AOS-S displays MAC addresses in several layouts. Never strip arbitrary
# punctuation from opaque LLDP IDs or turn a port description into an ID.
_MAC = re.compile(
    r"(?:[a-f0-9]{12}|[a-f0-9]{6}-[a-f0-9]{6}|(?:[a-f0-9]{4}\.){2}[a-f0-9]{4}"
    r"|(?:[a-f0-9]{2}[-: ]){5}[a-f0-9]{2})",
    re.I,
)
_INTERFACE = re.compile(r"(?:[1-9][0-9]*/)?[a-zA-Z]?[1-9][0-9]*")
_MEDIA = {"fiber": "광", "copper": "UTP", "dac": "DAC"}
Port = tuple[str, str]  # (switch ID, physical interface or unmatched advertised ID)


def _key(value: str, subtype: str = "", *, port: bool = False) -> str:
    value = value.strip()
    if value.casefold() in {"", "-", "?", "unknown", "n/a", "none"}:
        return ""
    kind = re.sub("[- _]", "", subtype.casefold())
    mac_type = kind in {"mac", "macaddress"}
    if (not subtype or mac_type) and _MAC.fullmatch(value):
        mac = re.sub(r"[-:. ]", "", value).lower()
        return "" if mac in {"0" * 12, "f" * 12} else "mac:" + mac
    if mac_type:
        return ""
    if port and kind not in {"", "local", "locallyassigned", "interfacename", "ifname"}:
        return f"{kind}:{value}"
    if port and _INTERFACE.fullmatch(value):
        return "port:" + value.upper()
    return "id:" + value


def _addresses(neighbor):
    for address in neighbor.get("management_addresses", ()):
        try:
            yield str(ip_address(address.strip()))
        except ValueError:
            continue


def _kind(neighbor):
    """Use enabled roles and reported identity, never a name like 'AP-01'."""
    roles = {
        re.sub("[- _]", "", role.lower())
        for role in neighbor.get("system_capabilities_enabled", ())
    }
    if roles.intersection({"telephone", "stationonly", "docsiscabledevice"}):
        return "endpoint"
    description = neighbor.get("system_description", "")
    if re.search(r"\b(?:switch|router|AOS-CX)\b", description, re.I):
        return "switch"
    if re.search(
        r"\b(?:controller|telephone|phone|printer|laptop|workstation|server)\b", description, re.I
    ):
        return "endpoint"
    if (
        roles.intersection({"wlanaccesspoint", "wlanap"})
        or re.fullmatch(r"I?AP[- ]\d{3}[A-Z]?", neighbor.get("model", ""), re.I)
        or re.fullmatch(
            r"(?:(?:HPE )?Aruba(?: Networking| Networks)? )?(?:Wireless )?Access[ -]Point",
            description,
            re.I,
        )
    ):
        return "ap"
    return "switch" if roles.intersection({"bridge", "router"}) else "endpoint"


def _endpoint(key: Port, port: dict) -> dict:
    return {
        "node": key[0],
        "port": key[1],
        "link": port.get("link", ""),
        "speed": port.get("speed", ""),
        "medium": port.get("medium") or "unknown",
        "port_id": port.get("port_id", ""),
        "interface_type": port.get("interface_type", ""),
        "optic": port.get("optic"),
        "hpe_spec": hpe_spec(port.get("optic")),
        "optic_error": port.get("optic_error", ""),
    }


def _rate(value):
    """Short display rate; the endpoint retains the unmodified status field."""
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([MG]?)(?:[FH]Dx)?", value, re.I)
    if not match:
        return ""
    if not match[2] or match[2].upper() == "M":
        return {"1000": "1G", "10000": "10G"}.get(match[1], match[1] + "M")
    return match[1] + "G"


def _label(a, b):
    optic_labels = [
        (p["optic"] or {}).get("type") or (p["optic"] or {}).get("model") for p in (a, b)
    ]
    if any(optic_labels):
        return " / ".join(dict.fromkeys(name for name in optic_labels if name))
    labels = {}
    for endpoint in (a, b):
        if not (kind := _MEDIA.get(endpoint["medium"])):
            continue
        rate = _rate(endpoint["speed"])
        if kind not in labels or not labels[kind]:
            labels[kind] = rate
    return " / ".join(f"{rate} {kind}".strip() for kind, rate in labels.items()) or "매체 미확인"


def _missing(port):
    status = port.get("lldp_status")
    if status == "error":
        return port.get("lldp_error") or "LLDP 조회 실패"
    if status == "empty" or (status == "ok" and not port.get("neighbors")):
        return "LLDP 이웃 없음"
    if status == "multiple" or len(port.get("neighbors", ())) > 1:
        return "LLDP 이웃이 여러 대여서 직결 장비를 특정할 수 없습니다."
    if status != "ok":
        return "LLDP 미조회"
    return ""


@dataclass(frozen=True)
class _Claim:
    target: Port
    matched: bool  # Remote port identified in this collection.
    note: str = ""
    external_port_key: str = ""


class _IdentityConflict(Enum):
    CHASSIS = "조회 장비 간 섀시 ID 중복"
    ADDRESSES = "LLDP 관리 주소가 여러 조회 장비와 일치합니다."
    MISMATCH = "LLDP 섀시 ID와 관리 주소 불일치"
    PORT_ID = "상대 장비의 LLDP 포트 ID 중복"
    SELF = "LLDP가 동일한 장비의 같은 포트를 가리킵니다."


class _Inventory:
    def __init__(self, devices):
        self.nodes = {}
        self.ports = {}
        self.chassis = defaultdict(set)
        self.port_ids = defaultdict(set)
        self.externals = {}
        for device in devices:
            ip = device["ip"]
            chassis_id = device.get("chassis_id", "")
            self.nodes[ip] = {
                "id": ip,
                "ip": ip,
                "name": device.get("hostname") or ip,
                "kind": "switch",
                "model": device.get("model", ""),
                "chassis_id": chassis_id,
                "chassis_type": device.get("chassis_type", ""),
                "error": device.get("error", ""),
                "warnings": device.get("warnings", []),
                "detail_retries": device.get("detail_retries"),
                "observed_at": device.get("observed_at", ""),
                "external": False,
                "lldp_observed": [],
                "lldp_total": len(device.get("ports", ())),
                "lldp_read": 0,
            }
            if device.get("error"):
                continue
            if key := _key(chassis_id, device.get("chassis_type", "")):
                self.chassis[key].add(ip)
            for port in device["ports"]:
                name = port["interface"]
                self.ports[ip, name] = port
                # Only fall back to a physical interface if the switch did
                # not advertise a different local Port ID for this port.
                advertised = port.get("port_id")
                key = _key(
                    advertised or name, port.get("port_type", "") if advertised else "", port=True
                )
                if key:
                    self.port_ids[ip, key].add(name)

    def identify(self, neighbor):
        chassis_id = neighbor.get("chassis_id", "")
        chassis = _key(chassis_id, neighbor.get("chassis_type", ""))
        if not chassis:
            return "", "LLDP 섀시 ID 미확인"
        candidates = self.chassis.get(chassis, set())
        if len(candidates) > 1:
            return "", _IdentityConflict.CHASSIS
        addresses = list(_addresses(neighbor))
        local = {ip for ip in addresses if ip in self.nodes}
        if len(local) > 1:
            return "", _IdentityConflict.ADDRESSES
        if local:
            ip = next(iter(local))
            if ip not in candidates and (candidates or self.nodes[ip]["chassis_id"]):
                return "", _IdentityConflict.MISMATCH
            if not candidates:
                return ip, "관리 주소만 일치하고 상대 섀시 ID는 미확인입니다."
        if candidates:
            return next(iter(candidates)), ""
        if chassis not in self.externals:
            key = f"neighbor-{len(self.externals) + 1}"
            self.externals[chassis] = key
            self.nodes[key] = {
                "id": key,
                "ip": addresses[0] if addresses else "",
                "name": neighbor.get("system_name") or chassis_id,
                "kind": _kind(neighbor),
                "model": neighbor.get("model", ""),
                "chassis_id": chassis_id,
                "error": "",
                "warnings": [],
                "external": True,
            }
        return self.externals[chassis], "LLDP에서만 확인한 이웃입니다."

    def resolve(self, source, neighbor):
        reported = neighbor.get("port_id", "").strip()
        key = _key(reported, neighbor.get("port_type", ""), port=True)
        if not key:
            return None, "상대 포트 ID 미확인"
        peer, note = self.identify(neighbor)
        if not peer:
            return None, note
        node = self.nodes[peer]
        names = self.port_ids.get((peer, key), set())
        if len(names) > 1:
            return None, _IdentityConflict.PORT_ID
        if not names:
            if peer == source[0] and _key(reported, port=True) in {
                _key(source[1], port=True),
                _key(self.ports[source].get("port_id", ""), port=True),
            }:
                return None, _IdentityConflict.SELF
            reason = node["error"] or note or "상대 포트 ID를 물리 포트와 대조할 수 없습니다."
            if node["error"] and neighbor.get("system_name"):
                reason = f"LLDP 이웃 {neighbor['system_name']} · {reason}"
            return _Claim((peer, reported), False, reason, key if node["external"] else ""), ""
        target = peer, next(iter(names))
        if source == target:
            return None, _IdentityConflict.SELF
        return _Claim(target, True, note), ""


def _issue(source, port, reason):
    endpoint = _endpoint(source, port)
    conflict = isinstance(reason, _IdentityConflict)
    if conflict:
        reason = reason.value
    return {
        "node": source[0],
        "interface": source[1],
        "endpoint": endpoint,
        "findings": findings(endpoint, state="conflict" if conflict else "", reason=reason),
        "reason": reason,
        "neighbors": [
            {
                "name": item.get("system_name", ""),
                "chassis_id": item.get("chassis_id", ""),
                "port_id": item.get("port_id", ""),
            }
            for item in port.get("neighbors", ())
            if port.get("lldp_status") in {"ok", "multiple"}
        ],
    }


def _reports(source, target, nodes):
    return f"{nodes[source[0]]['name']} {source[1]} → {nodes[target[0]]['name']} {target[1]}"


def _disagrees(index, source, reverse):
    if reverse.matched:
        return reverse.target != source
    if reverse.target[0] != source[0]:
        return bool(index.nodes[source[0]]["chassis_id"])
    # An unmapped remote identifier can still contradict this port's own
    # advertised ID. A missing local advertisement is not a contradiction.
    local_id = index.ports[source].get("port_id")
    return bool(local_id) and _key(local_id, port=True) != _key(reverse.target[1], port=True)


def _edges(index, claims):
    # Index only exact endpoints. Two switches can have several parallel
    # links, and opposing observations can describe different cables.
    inbound = defaultdict(list)
    for source, claim in claims.items():
        if claim.external_port_key:
            inbound[claim.target[0], claim.external_port_key].append(source)
        elif claim.matched:
            inbound[claim.target].append(source)
        elif index.nodes[claim.target[0]]["error"]:
            inbound[claim.target[0], "unmatched", _key(claim.target[1], port=True)].append(source)

    disputes = {}
    for target, sources in inbound.items():
        reverse = claims.get(target)
        if len(sources) > 1:
            for source in sources:
                disputes[source] = "여러 포트가 같은 상대 포트를 가리킵니다."
            if reverse:
                disputes[target] = "여러 이웃이 이 포트를 가리킵니다."
        elif reverse and _disagrees(index, sources[0], reverse):
            source = sources[0]
            reason = "LLDP 불일치 · " + " / ".join(
                (
                    _reports(source, target, index.nodes),
                    _reports(target, reverse.target, index.nodes),
                )
            )
            disputes[source] = disputes[target] = reason

    # Isolated A:49 → B:25 → A:50 mismatches describe one disputed span.
    # Keep other claims separate when a port participates in several spans.
    omitted = set()
    for source, claim in claims.items():
        target = claim.target
        reverse = claims.get(target)
        if (
            claim.matched
            and reverse
            and reverse.matched
            and reverse.target[0] == source[0]
            and reverse.target != source
            and reverse.target not in claims
            and not inbound.get(source)
            and len(inbound[target]) == len(inbound[reverse.target]) == 1
        ):
            omitted.add(target)

    result = []
    for source, claim in claims.items():
        if source in omitted:
            continue
        target = claim.target
        peer_port = index.ports[target] if claim.matched else {}
        reverse = claims.get(target) if claim.matched else None
        paired = reverse and reverse.matched and reverse.target == source
        if paired:
            omitted.add(target)
        a = _endpoint(source, index.ports[source])
        b = _endpoint(target, peer_port)
        if claim.external_port_key:
            # Preserve the original advertised text for display, and its subtype
            # for comparison. Locally assigned IDs can look like MAC addresses.
            b["port_key"] = claim.external_port_key
        if source in disputes or (paired and target in disputes):
            state, reason = "conflict", disputes.get(source) or disputes[target]
        elif paired and not (claim.note or reverse.note):
            state, reason = "both", "양쪽 LLDP의 장비와 포트가 서로 일치합니다."
        else:
            state = "one"
            reason = claim.note or (reverse.note if paired else "") or _missing(peer_port)
            reason = "한쪽 확인 · " + (reason or "상대 포트 정보를 대조할 수 없습니다.")
        result.append(
            {
                "id": f"link-{len(result) + 1}",
                "a": a,
                "b": b,
                "label": _label(a, b),
                "findings": findings(a, b, state, reason),
                "state": state,
                "reason": reason,
            }
        )
    return result


def build_graph(devices):
    """Build a JSON-compatible graph from this invocation's devices only."""
    index = _Inventory(devices)
    claims = {}
    issues = []
    for source, port in index.ports.items():
        # Reading an ambiguous list still counts as a successful query. It
        # does not necessarily identify a peer suitable for change detection.
        if not port.get("lldp_error") and port.get("lldp_status") in {"ok", "empty", "multiple"}:
            index.nodes[source[0]]["lldp_read"] += 1
        claim = None
        reason = _missing(port)
        if not reason:
            claim, reason = index.resolve(source, port["neighbors"][0])
            if claim:
                claims[source] = claim
        # Omitted/down ports are not necessarily observable. Record explicit
        # empty responses and single resolved peers for the next comparison.
        no_peer = port.get("lldp_status") == "empty" and port.get("neighbors") == []
        resolved = claim and (
            (claim.matched and not claim.note) or index.nodes[claim.target[0]]["external"]
        )
        if not port.get("lldp_error") and (no_peer or resolved):
            index.nodes[source[0]]["lldp_observed"].append(source[1])
        if reason and not (
            port.get("lldp_status") == "empty"
            and port.get("link") != "Up"
            and not port.get("optic")
            and not port.get("optic_error")
        ):
            issues.append(_issue(source, port, reason))
    return {
        "nodes": list(index.nodes.values()),
        "edges": _edges(index, claims),
        "issues": issues,
    }
