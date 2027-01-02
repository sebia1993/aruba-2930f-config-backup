"""Split AOS-S LLDP output by physical port before interpreting neighbor identities."""

import re
from collections.abc import Iterable

from aruba2930f_backup.models import CollectionFailure, ErrorCode
from aruba2930f_backup.poe_power import LLDPNeighbor, parse_lldp_neighbors

_DETAIL = "LLDP Remote Device Information Detail"
_SUMMARY = "LLDP Remote Devices Information"
_PORT = re.compile(r"Local Port\s*:\s*(\S+)", re.I)
_EMPTY = re.compile(r"No (?:LLDP )?(?:neighbors?|remote devices?)(?: found)?[.!]?", re.I)
_COLUMNS = re.compile(
    r"Local\s*Port\s*\|\s*Chassis\s*Id\s+Port\s*Id\s+Port\s*Descr\s+Sys\s*Name", re.I
)


def _physical(label: str) -> str:
    # The suffix is the assigned trunk, not part of the physical interface.
    return re.sub(r"-Trk[1-9][0-9]*$", "", label, flags=re.I)


def parse_lldp_batch(
    output: str, ports: Iterable[str]
) -> dict[str, tuple[LLDPNeighbor, ...] | None] | None:
    """Return None for an invalid envelope, or a map where None marks a damaged port.

    A port missing from the map was not listed. A summary can distinguish a silent
    port from a missing detail block. Never use the summary to populate identities.
    """
    raw_lines = [line.strip() for line in output.splitlines()]
    first = next((i for i, line in enumerate(raw_lines) if line), None)
    if first is None or raw_lines[first].casefold() != _DETAIL.casefold():
        return None
    non_empty = [line for line in raw_lines[first:] if line]
    if len(non_empty) == 2 and _EMPTY.fullmatch(non_empty[1]):
        return dict.fromkeys(ports, ())

    known = set(ports)
    grouped: dict[str, list[str]] = {}
    current = None
    skip_block = False
    for line in raw_lines[first + 1 :]:
        if not line:
            if current is not None:
                current.append("")
            continue
        if line.casefold() == _DETAIL.casefold():
            current = None
            skip_block = False
        elif match := _PORT.fullmatch(line):
            port = _physical(match[1])
            if port not in known:
                if port.casefold() == "oobm":
                    current = None
                    skip_block = True
                    continue
                return None
            skip_block = False
            current = grouped.setdefault(port, [_DETAIL])
            current.append(f"Local Port : {port}")
        elif re.fullmatch(r"[-=\s]+", line) or skip_block:
            continue
        elif current is None or re.match(r"Local Port\b", line, re.I):
            return None
        else:
            current.append(line)

    result = {}
    for port, block in grouped.items():
        # Parse all neighbors on this port together. One damaged neighbor must
        # never make the remaining neighbor appear to be a unique direct peer.
        try:
            result[port] = parse_lldp_neighbors("\n".join(block), port)
        except CollectionFailure as exc:
            if exc.code is not ErrorCode.COMMAND_REJECTED:
                raise
            result[port] = None
    return result


def parse_lldp_counts(summary: str, ports: Iterable[str]) -> dict[str, int] | None:
    """Count one global LLDP summary row per neighbor, preserving known zeros."""
    lines = [line.strip() for line in summary.splitlines() if line.strip()]
    if not lines or lines[0].casefold() != _SUMMARY.casefold():
        return None
    counts = dict.fromkeys(ports, 0)
    if len(lines) == 2 and _EMPTY.fullmatch(lines[1]):
        return counts
    if (
        len(lines) < 3
        or not _COLUMNS.fullmatch(lines[1])
        or not re.fullmatch(r"-+\s*\+\s*-[-\s]*", lines[2])
    ):
        return None
    if len(lines) == 4 and _EMPTY.fullmatch(lines[3]):
        return counts
    for line in lines[3:]:
        local, separator, data = line.partition("|")
        port = _physical(local.strip())
        if not separator or not data.strip():
            return None
        if port not in counts:
            if port.casefold() == "oobm":
                continue
            return None
        counts[port] += 1
    return counts
