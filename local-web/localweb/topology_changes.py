"""Summarise consecutive manual observations without keeping a second inventory."""

from __future__ import annotations

from collections import defaultdict

from .topology_graph import _key
from .topology_optics import speed_key

_STATES = {"both": "양쪽 확인", "one": "한쪽 확인", "conflict": "정보 불일치"}
_UNKNOWN = "장비 또는 포트의 조회 근거가 부족해 변경을 판단할 수 없습니다."


class _View:
    def __init__(self, graph, managed):
        self.managed = managed
        self.nodes = {n["id"]: n for n in graph["nodes"]}
        self.observed = {n["id"]: set(n.get("lldp_observed", ())) for n in graph["nodes"]}
        self.edges = {
            tuple(sorted(self.key(e[side]) for side in ("a", "b"))): e for e in graph["edges"]
        }
        self.uncertain = {
            self.key(end)
            for e in graph["edges"]
            if e["state"] == "conflict"
            for end in (e["a"], e["b"])
        }

    def key(self, end):
        n = self.nodes[end["node"]]
        # Discovery order (neighbor-1, link-2, ...) is not a stable identity.
        node = n["id"]
        if n["external"]:
            chassis = _key(n["chassis_id"])
            if chassis not in self.managed:
                return "external:" + chassis, end.get("port_key", end["port"])
            node = self.managed[chassis]
        return node, end["port"]

    def name(self, edge):
        return " ↔ ".join(
            f"{self.nodes[end['node']]['name']} · {end['port']}" for end in (edge["a"], edge["b"])
        )

    def can_compare(self, key, other, *, missing):
        for node, port in key:
            if node.startswith("external:"):
                continue
            a, b = self.nodes.get(node), other.nodes.get(node)
            if (
                not a
                or not b
                or a["error"]
                or b["error"]
                or not _key(a["chassis_id"])
                or _key(a["chassis_id"]) != _key(b["chassis_id"])
            ):
                return False
            if port not in self.observed[node] or port not in other.observed[node]:
                return False
            # A failed optic inventory does not invalidate observed LLDP on
            # unrelated ports. Ambiguity is scoped to the affected endpoints.
            if missing and ((node, port) in self.uncertain or (node, port) in other.uncertain):
                return False
        return True


def _value(p, key):
    if key in ("link", "speed", "medium"):
        return p.get(key)
    return (p.get("optic") or {}).get(key)


def _differences(before, after, old, new):
    lines = []
    missing = False
    if old["state"] != new["state"]:
        lines.append(f"LLDP {_STATES[old['state']]} → {_STATES[new['state']]}")
    elif old["state"] == "one" and before.key(old["a"]) != after.key(new["a"]):
        # For one-sided edges the graph always puts the reporter at A.
        source, dest = old["a"], new["a"]
        lines.append(
            f"LLDP 확인 장비 {before.nodes[source['node']]['name']} · {source['port']} → "
            f"{after.nodes[dest['node']]['name']} · {dest['port']}"
        )
    previous = {before.key(end): end for end in (old["a"], old["b"])}
    for end in (new["a"], new["b"]):
        prior = previous[after.key(end)]
        name = after.nodes[end["node"]]["name"] + " " + end["port"]
        for key, label in (
            ("link", "링크"),
            ("speed", "속도"),
            ("medium", "매체"),
            ("type", "지빅 종류"),
            ("model", "지빅 모델"),
            ("serial", "일련번호"),
        ):
            a, b = _value(prior, key), _value(end, key)
            if a == b:
                continue
            if key == "speed" and a and b and (rate := speed_key(a)) and rate == speed_key(b):
                continue
            if not a or not b or "unknown" in (a, b):
                missing = True
            else:
                lines.append(f"{name} {label} {a} → {b}")
    if lines:
        return "changed", " · ".join(lines)
    if missing:
        return "unknown", _UNKNOWN
    return None


def compare(previous, current):
    """Return a flat summary only. Never follow previous['changes'] recursively."""
    if not previous:
        return {"state": "first", "items": []}
    if set(previous["targets"].splitlines()) != set(current["targets"].splitlines()):
        return {"state": "scope", "items": []}
    # A target whose read failed may reappear as an LLDP-only neighbour.
    # Join by a unique chassis only for comparison, never change the live graph.
    owners = defaultdict(set)
    for graph in (previous, current):
        for node in graph["nodes"]:
            if not node["external"] and (chassis := _key(node["chassis_id"])):
                owners[chassis].add(node["id"])
    managed = {k: next(iter(v)) for k, v in owners.items() if len(v) == 1}
    before, after = _View(previous, managed), _View(current, managed)
    items = []
    for key in dict.fromkeys([*after.edges, *before.edges]):
        old, new = before.edges.get(key), after.edges.get(key)
        if not before.can_compare(key, after, missing=not (old and new)):
            kind, message = "unknown", _UNKNOWN
        elif not old:
            kind, message = "added", "이번 조회에서 처음 확인한 연결입니다."
        elif not new:
            kind, message = (
                "removed",
                "이번 조회의 LLDP 목록에서 사라졌습니다. 실제 단선 여부는 미확인입니다.",
            )
        else:
            diff = _differences(before, after, old, new)
            if not diff:
                continue
            kind, message = diff
        items.append(
            {
                "kind": kind,
                "edge": new["id"] if new else None,
                "name": after.name(new) if new else before.name(old),
                "message": message,
            }
        )
    partial = any(
        n["error"]
        or n.get("warnings")
        or not n.get("lldp_total")
        or n["lldp_read"] < n["lldp_total"]
        for n in [*before.nodes.values(), *after.nodes.values()]
        if not n["external"]
    )
    return {"state": "partial" if partial else "ok", "at": previous["observedAt"], "items": items}
