"""Bounded RX observations for consecutive manual reads within one SSH session."""

from collections import Counter

from .topology_graph import _key
from .topology_optics import power_reading, speed_key

_MAX_SAMPLES = 8


def _identity(end, hosts):
    host = hosts.get(end["node"])
    if not host:
        return None
    chassis, observed = host
    optic = end.get("optic")
    if (
        end["port"] not in observed
        or end.get("medium") != "fiber"
        or end.get("link") != "Up"
        or not optic
        or end.get("optic_error")
    ):
        return None
    model = optic.get("model") or ""
    serial = optic.get("serial") or ""
    for value in (model, serial):
        if not _key(value) or value.lower() == "unsupported" or not value.strip("-0 "):
            return None
    speed = end.get("speed") or ""
    return (
        end["node"],
        chassis,
        end["port"],
        model,
        serial,
        optic.get("type"),
        speed_key(speed) or speed,
    )


def _receivers(graph):
    nodes = [node for node in graph["nodes"] if not node["external"]]
    counts = Counter(_key(node["chassis_id"]) for node in nodes)
    hosts = {}
    for node in nodes:
        chassis = _key(node["chassis_id"])
        if chassis and counts[chassis] == 1 and not node["error"]:
            hosts[node["id"]] = chassis, set(node.get("lldp_observed", ()))

    for edge in graph["edges"]:
        if edge["state"] != "both":
            continue
        a, b = edge["a"], edge["b"]
        left, right = _identity(a, hosts), _identity(b, hosts)
        if not left or not right:
            continue
        # Put the receiver first so reordering the switches cannot swap directions.
        for key, end in (((left, right), a), ((right, left), b)):
            reading = power_reading(end["optic"].get("rx") or "")
            if reading.endswith(" dBm"):
                yield key, end, float(reading.removesuffix(" dBm"))


def attach_rx_history(previous, current):
    """Extend only a continuous, observable direction, without retaining a prior graph."""
    old = {}
    if previous and set(previous["targets"].splitlines()) == set(current["targets"].splitlines()):
        for key, end, value in _receivers(previous):
            old[key] = end.get("rx_history") or [[previous["observedAt"], value]]
    for key, end, value in _receivers(current):
        samples = [*old.get(key, ()), [current["observedAt"], value]]
        end["rx_history"] = samples[-_MAX_SAMPLES:]
