"""Evidence from one port's optical diagnostics and one LLDP observation pair."""

import re
from decimal import Decimal
from typing import NamedTuple


class _Spec(NamedTuple):
    kind: str
    wavelength: str
    media: str

    @property
    def connector(self):
        return "RJ45" if self.kind == "1G-T" else "LC"

    def label(self):
        form = "SFP+" if self.kind.startswith("10G-") else "SFP"
        return " · ".join(
            filter(None, (form, self.kind, self.connector, self.wavelength, self.media))
        )


# HPE AOS-S and AOS-CX Transceiver Guide, ed. 26. Exact product numbers only.
# These are nominal specs, not a compatibility matrix, an installed cable, or DOM limits.
_HPE = {
    sku: spec
    for models, spec in (
        (("J4858C", "J4858D"), _Spec("1G-SX", "850 nm", "MMF")),
        (("J4859C", "J4859D"), _Spec("1G-LX", "1310 nm", "SMF / 조건부 MMF")),
        (("J4860C", "J4860D"), _Spec("1G-LH", "1550 nm", "SMF")),
        (("J9150A", "J9150D"), _Spec("10G-SR", "850 nm", "MMF")),
        (("J9151A", "J9151D", "J9151E"), _Spec("10G-LR", "1310 nm", "SMF")),
        (("J9153A", "J9153D"), _Spec("10G-ER", "1550 nm", "SMF")),
        (("J8177C", "J8177D", "J8177E"), _Spec("1G-T", "", "구리선")),
    )
    for sku in models
}


def _spec(optic):
    return _HPE.get((optic.get("model") or "").strip().upper())


def hpe_spec(optic):
    spec = _spec(optic) if optic else None
    return spec.label() if spec else ""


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
    if re.fullmatch(r"(?:1G|10G)-(?:SR|LR|LRM|ER|SX|LX|LH|T|DAC)", kind):
        return kind
    return ""


def _port_findings(side, optic):
    yield from _power_findings(side, optic)
    spec = _spec(optic)
    if not spec:
        return
    # Compare only unambiguous fields. A module can report just one supported
    # medium. Channel lists and unknown connector labels need separate review.
    differences = []
    kind = _known_type(optic)
    if kind and kind != spec.kind:
        differences.append(f"종류 {kind} / {spec.kind}")
    connector = (optic.get("connector") or "").upper().replace("-", "")
    if connector in {"LC", "SC", "RJ45", "MPO"} and connector != spec.connector:
        differences.append(f"커넥터 {connector} / {spec.connector}")
    wavelength = optic.get("wavelength") or ""
    nominal = re.fullmatch(r"(850|1310|1550)(?:\.0+)? nm", wavelength)
    if nominal and nominal[1] + " nm" != spec.wavelength:
        differences.append(f"파장 {wavelength} / {spec.wavelength or '해당 없음'}")
    # A conflicting type could itself have supplied the medium. Avoid reporting it twice.
    modes = set(re.findall(r"\b(?:MMF|SMF)\b", optic.get("media") or ""))
    if (not kind or kind == spec.kind) and len(modes) == 1:
        mode = next(iter(modes))
        if mode not in spec.media:
            differences.append(f"지원 매체 {mode} / {spec.media}")
    if differences:
        message = f"{optic['model']} · 장비 표시 / HPE 사양 불일치 · " + " · ".join(differences)
        yield _finding("hpe", message, side=side)


def findings(a, b=None, state="", reason=""):
    """Keep historical and per-port evidence independent of LLDP confidence."""
    first = a["optic"] or {}
    result = list(_port_findings("a", first))
    if b is not None:
        result.extend(_port_findings("b", b["optic"] or {}))
    if state == "conflict":
        result.append(_finding("lldp", reason))
    if b is not None and state == "both":
        second = b["optic"] or {}
        left, right = _mbps(a), _mbps(b)
        if left and right and left != right:
            result.append(_finding("speed", f"양쪽 속도 차이 · {a['speed']} / {b['speed']}"))
        x, y = _known_type(first), _known_type(second)
        if x and y and x != y:
            result.append(_finding("optic", f"지빅 규격 차이 · {x} / {y}"))
    return result
