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
    device_times = {}
    for node in nodes:
        chassis = _key(node["chassis_id"])
        if chassis and counts[chassis] == 1 and not node["error"]:
            hosts[node["id"]] = chassis, set(node.get("lldp_observed", ()))
            device_times[node["id"]] = node.get("observed_at")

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
                # Switches are read in sequence. The graph completes later than most
                # receivers, so identify explicitly when its time is used as a fallback.
                completed = device_times[end["node"]]
                sample = [completed or graph["observedAt"], float(reading.removesuffix(" dBm"))]
                yield key, end, sample, not completed


def attach_rx_history(previous, current):
    """Extend only a continuous, observable direction, without retaining a prior graph."""
    old = {}
    if previous and set(previous["targets"].splitlines()) == set(current["targets"].splitlines()):
        for key, end, sample, fallback in _receivers(previous):
            history = end.get("rx_history") or [sample]
            old[key] = history, end.get("rx_history_fallback") or [fallback] * len(history)
    for key, end, sample, fallback in _receivers(current):
        samples, flags = old.get(key, ((), ()))
        end["rx_history"] = [*samples, sample][-_MAX_SAMPLES:]
        flags = [*flags, fallback][-_MAX_SAMPLES:]
        if any(flags):
            end["rx_history_fallback"] = flags
