"""Evidence from one port's optical diagnostics and one LLDP observation pair."""

import re
from decimal import Decimal

# Never interpret an old alarm, a bias current or a model specification as a
# numeric limit. Missing/invalid limits leave that direction unassessed.
_EVENT = re.compile(r"(tx|rx) power (low|high) (warning|alarm)")
_LIMIT = re.compile(_EVENT.pattern + r"(?: threshold)?")
_DBM = re.compile(r"(?:\d+(?:\.\d+)?\s*mW\s*,\s*)?([+-]?\d{1,3}(?:\.\d{1,9})?)\s*dBm", re.I)
_LIMIT_ORDER = ("low_alarm", "low_warning", "high_warning", "high_alarm")


def power_reading(value):
    """Expose only a single reading, using dBm when the same sample includes mW."""
    if match := _DBM.fullmatch(value):
        return match[1] + " dBm"
    if match := re.fullmatch(r"(\d{1,3}(?:\.\d{1,9})?)\s*mW", value, re.I):
        return match[1] + " mW"
    return "미확인" if value else ""


def diagnostics(lines, fields):
    """Keep only recognized fields from a validated physical-port block."""
    limits, recent = {}, {}
    invalid = set()
    history = False
    for raw in lines:
        line = " ".join(raw.lower().split())
        label, sep, value = line.partition(":")
        if label.strip() in {"recent errors", "time stamp", "timestamp"}:
            break
        if label.strip() == "recent alarms":
            history = True
            line = value.strip()
        if history:
            # A subsequent section, such as Recent errors, ends this history.
            if ":" in line:
                break
            if event := _EVENT.fullmatch(line):
                code, direction, level = event.groups()
                if level == "alarm" or (code, direction) not in recent:
                    recent[code, direction] = level
            continue
        if not sep or not (match := _LIMIT.fullmatch(label.strip())):
            continue
        code, direction, level = match.groups()
        name = f"{direction}_{level}"
        entries = limits.setdefault(code, {})
        number = _DBM.fullmatch(value.strip())
        if name in entries or not number:
            invalid.add(code)
        else:
            entries[name] = float(number[1])

    for code, entries in list(limits.items()):
        ordered = [entries[k] for k in _LIMIT_ORDER if k in entries]
        # Inequalities and multi-channel readings cannot be compared as one sample.
        sample = fields.get(code, "")
        if code in invalid or ordered != sorted(ordered) or (sample and not _DBM.fullmatch(sample)):
            del limits[code]
    data = {}
    if limits:
        data["limits"] = limits
    if recent:
        data["recent_power"] = [
            {"code": code, "direction": direction, "level": level}
            for (code, direction), level in recent.items()
        ]
    return data


def _finding(code, message, *, level="warning", side="", recent=False):
    result = {"code": code, "side": side, "message": message, "level": level}
    if recent:
        result["recent"] = True
    return result


def _power_findings(side, optic):
    levels = {"alarm": "경보", "warning": "주의"}
    for code, limits in optic.get("limits", {}).items():
        raw = optic.get(code, "")
        match = _DBM.fullmatch(raw)
        if not match:
            continue
        value = float(match[1])
        for name in ("low_alarm", "high_alarm", "low_warning", "high_warning"):
            limit = limits.get(name)
            if limit is None:
                continue
            direction, level = name.split("_")
            low = direction == "low"
            if (low and value < limit) or (not low and value > limit):
                relation = "미만" if low else "초과"
                message = f"{code.upper()} {raw} · 장비 {levels[level]} 기준 {limit} dBm {relation}"
                yield _finding(code, message, level=level, side=side)
                break
    for event in optic.get("recent_power", ()):
        code, level = event["code"], event["level"]
        direction = "낮음" if event["direction"] == "low" else "높음"
        message = f"{code.upper()} 광세기 {direction} · 장비의 최근 {levels[level]} 이력"
        yield _finding(code, message, level=level, side=side, recent=True)


def speed_key(speed):
    """Compare equivalent rates without discarding explicitly reported duplex."""
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([MG]?)([FH]Dx)?", speed, re.I)
    if not match:
        return None
    mbps = Decimal(match[1]) * (1000 if match[2].upper() == "G" else 1)
    return mbps, (match[3] or "").upper()


def _mbps(endpoint):
    if endpoint["link"] == "Up" and (key := speed_key(endpoint["speed"])):
        return key[0]
    return None


def _known_type(optic):
    kind = optic.get("type", "").upper()
    # Compare standard names only. BX-U/BX-D can be complementary, and
    # different vendor part numbers can implement the same optical standard.
    if re.fullmatch(r"(?:1G|10G)-(?:SR|LR|LRM|ER|SX|LX|T|DAC)", kind):
        return kind
    return ""


def findings(a, b=None, state="", reason=""):
    """Keep historical and per-port evidence independent of LLDP confidence."""
    first = a["optic"] or {}
    result = list(_power_findings("a", first))
    if b is None:
        return result
    second = b["optic"] or {}
    result.extend(_power_findings("b", second))
    if state == "conflict":
        result.append(_finding("lldp", reason))
    if state == "both":
        left, right = _mbps(a), _mbps(b)
        if left and right and left != right:
            result.append(_finding("speed", f"양쪽 속도 차이 · {a['speed']} / {b['speed']}"))
        x, y = _known_type(first), _known_type(second)
        if x and y and x != y:
            result.append(_finding("optic", f"지빅 규격 차이 · {x} / {y}"))
    return result
