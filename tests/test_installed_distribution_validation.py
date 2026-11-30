"""Privacy and classification contracts for the disposable Windows fixture."""

from __future__ import annotations

import copy
import importlib.util
import json
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

SPEC = importlib.util.spec_from_file_location(
    "installed_distribution_validation",
    Path(__file__).resolve().parents[1] / "tools/installed_distribution_validation.py",
)
assert SPEC and SPEC.loader
fixture = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fixture)

TITLE = "Aruba 2930F 로컬 웹"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PROFILE = r"C:\Users\Fixture\AppData\Local\Aruba2930FLocalWeb\browser-profile"
APP = "http://127.0.0.1:18765/start/synthetic-private-launch"


@pytest.mark.parametrize(
    "title,expected",
    [
        (TITLE, "exact"),
        (TITLE + " - Microsoft Edge", "branded"),
        (TITLE + " [synthetic-private-title]", "product_prefix"),
        ("Aruba 2930F 로컬 접속 - Microsoft Edge", "unauthenticated_page"),
        ("Untitled - Microsoft Edge", "untitled"),
        ("127.0.0.1:18765/start/secret", "localhost_url"),
        ("Aw, Snap! - Microsoft Edge", "edge_error"),
        ("Microsoft Edge", "edge_welcome"),
        ("", "empty"),
        ("synthetic-private-title", "other"),
    ],
)
def test_title_category_never_returns_browser_text(title, expected):
    assert fixture.browser_title_class(title, TITLE) == expected


@pytest.mark.parametrize("kind", ["renderer", "gpu-process", "utility", "crashpad-handler"])
def test_edge_kind_is_allowlisted_and_command_comparisons_are_boolean(kind):
    evidence = fixture.edge_argument_evidence(
        [EDGE, "--type=" + kind, "--user-data-dir=" + PROFILE.lower(), "--app", APP],
        EDGE.lower(),
        EDGE,
        PROFILE,
        APP,
    )
    assert evidence["kind"] == kind
    assert all(value is True for key, value in evidence.items() if key != "kind")
    encoded = json.dumps(evidence)
    assert APP not in encoded and PROFILE not in encoded and "synthetic-private" not in encoded


def test_duplicate_arguments_and_unknown_types_cannot_masquerade_as_matches():
    evidence = fixture.edge_argument_evidence(
        [
            EDGE,
            "--type=synthetic-private-role",
            "--app=" + APP,
            "--app=" + APP,
            "--user-data-dir=" + PROFILE,
            "--user-data-dir=" + PROFILE,
        ],
        EDGE,
        EDGE,
        PROFILE,
        APP,
    )
    assert evidence["kind"] == "other"
    assert evidence["app_argument_present"] and not evidence["app_argument_matches"]
    assert evidence["profile_argument_present"] and not evidence["profile_argument_matches"]
    assert "synthetic-private" not in json.dumps(evidence)
    assert fixture.edge_argument_evidence(None, EDGE, EDGE, PROFILE, APP)["kind"] == "unavailable"
    unavailable = fixture.edge_argument_evidence([EDGE, "--app=" + APP], EDGE, EDGE, PROFILE, None)
    assert unavailable["app_argument_present"]
    assert not unavailable["app_comparison_available"]


def test_process_snapshot_discards_raw_cim_command_before_return(monkeypatch):
    win = object.__new__(fixture.Windows)
    win.command_arguments = lambda _: [EDGE, "--app=" + APP, "--user-data-dir=" + PROFILE]
    monkeypatch.setattr(
        fixture,
        "powershell",
        lambda _: {
            "processes": [
                {
                    "pid": 42,
                    "name": "msedge.exe",
                    "executable": EDGE,
                    "created_utc": "2026-11-30T00:00:00Z",
                    "_command_line": APP,
                }
            ],
        },
    )
    result = win.owned_processes("S-1-5-21-123-1003", PROFILE, APP)
    assert result["processes"][0]["edge"]["app_argument_matches"]
    assert result["processes"][0]["created_utc"] == "2026-11-30T00:00:00Z"
    assert "_command_line" not in json.dumps(result)
    assert "synthetic-private" not in json.dumps(result)


def probe_record(denied=False):
    baseline = {
        "path": r"\Sessions\2\BaseNamedObjects",
        "access_mask": "0x0000000F",
        "ntstatus": 0,
        "ntstatus_hex": "0x00000000",
        "winerror": 0,
        "opened": True,
        "closed": True,
    }
    restricted = copy.deepcopy(baseline)
    if denied:
        restricted.update(
            ntstatus=0xC0000022, ntstatus_hex="0xC0000022", winerror=5, opened=False, closed=False
        )
    return {
        "scope": "synthetic_logon_sid_only_not_edge_policy",
        "expected_session": 2,
        "standard_token_and_session_verified": True,
        "started_without_thread_token": True,
        "logon_only_restriction_verified": True,
        "reverted_and_no_thread_token": True,
        "flags": 0,
        "baseline": baseline,
        "restricted": restricted,
    }


@pytest.mark.parametrize("denied", [False, True])
def test_access_denial_is_a_valid_observation_not_a_trial_failure(denied):
    value = probe_record(denied)
    assert fixture.validated_restricted_probe(value, 2) == value


@pytest.mark.parametrize("change", ["flags", "reversion", "session", "handle", "unknown"])
def test_probe_receipt_rejects_unproven_safety_or_unrecognized_content(change):
    value = probe_record()
    if change == "flags":
        value["flags"] = 2
    elif change == "reversion":
        value["reverted_and_no_thread_token"] = False
    elif change == "session":
        value["restricted"]["path"] = r"\Sessions\3\BaseNamedObjects"
    elif change == "handle":
        value["restricted"]["closed"] = False
    else:
        value["browser_url"] = APP
    with pytest.raises(ValueError):
        fixture.validated_restricted_probe(value, 2)


@pytest.mark.parametrize("mode", ["denied", "malformed", "restoration_failure", "timeout"])
def test_helper_boundary_never_persists_arbitrary_output(tmp_path, monkeypatch, mode):
    trial = fixture.Trial(SimpleNamespace(output=tmp_path / "receipt.json", expected_session=2))
    value = probe_record(denied=True)
    if mode == "malformed":
        value["browser_url"] = APP

    def helper(*args, **kwargs):
        if mode == "timeout":
            raise fixture.subprocess.TimeoutExpired([APP], 20)
        return SimpleNamespace(
            returncode=93 if mode == "restoration_failure" else 0,
            stdout=json.dumps(value),
            stderr="",
        )

    monkeypatch.setattr(fixture.subprocess, "run", helper)
    if mode == "denied":
        trial.restricted_namespace_diagnostics()
        assert trial.record["restricted_namespace_probe"]["diagnosis_complete"]
        assert not trial.record["restricted_namespace_probe"]["access_allowed"]
    else:
        trial.restricted_namespace_diagnostics()
        assert not trial.record["restricted_namespace_probe"]["diagnosis_complete"]
        assert trial.record["restricted_namespace_probe"]["failure"]
        if mode == "timeout":
            assert trial.record["restricted_namespace_probe"]["helper_stopped_on_timeout"]
    assert "synthetic-private" not in (tmp_path / "receipt.json").read_text()


def test_window_health_observation_does_not_serialize_instance_or_launch(tmp_path):
    trial = fixture.Trial(SimpleNamespace())
    trial.data = tmp_path
    info = {"instance": "synthetic-private-instance", "launch": "synthetic-private-launch"}
    trial.server = lambda: info
    sample = trial.window_wait_diagnostics(info, time.monotonic(), False)
    assert sample["healthy"] and sample["same_instance"]
    assert "synthetic-private" not in json.dumps(sample)


@pytest.mark.parametrize("change", [None, "vanished", "pid", "instance", "version"])
def test_visible_window_requires_original_backend_to_still_be_healthy(tmp_path, change):
    trial = fixture.Trial(SimpleNamespace(output=tmp_path / "receipt.json"))
    trial.browser_profile = tmp_path / "browser-profile"
    trial.win = SimpleNamespace(windows=lambda _: [42])
    original = {"pid": 100, "instance": "a" * 32, "version": "1.35.0"}
    live = dict(original)
    if change == "vanished":
        live = None
    elif change is not None:
        live[change] = {"pid": 101, "instance": "b" * 32, "version": "1.36.0"}[change]
    trial.server = Mock(side_effect=[original, live])
    if change is None:
        observed, hwnd = trial.running("1.35.0")
        assert observed is live and hwnd == 42
    else:
        with pytest.raises(RuntimeError, match="original healthy backend"):
            trial.running("1.35.0")
    assert trial.server.call_count == 2


def test_minidump_exception_codes_extracts_only_hex_codes(tmp_path):
    import struct

    assert fixture.minidump_exception_codes(tmp_path / "missing") == []
    reports = tmp_path / "reports"
    reports.mkdir()
    # 1. Valid MDMP with ExceptionStream (type 6) carrying 0x80000003 and embedded secret text
    header = struct.pack("<4sIIIIIQ", b"MDMP", 0xA793, 1, 32, 0, 0, 0)
    assert len(header) == 32
    directory = struct.pack("<III", 6, 16, 44)
    exc_stream = struct.pack("<IIII", 1234, 0, 0x80000003, 0)
    (reports / "a-valid.dmp").write_bytes(header + directory + exc_stream + b"synthetic-private")
    # 2. Valid MDMP without ExceptionStream (only stream type 3)
    directory_no_exc = struct.pack("<III", 3, 4, 44)
    (reports / "b-noexc.dmp").write_bytes(header + directory_no_exc + b"\x00" * 16)
    # 3. Invalid header
    (reports / "c-bad.dmp").write_bytes(b"NOPE" + b"\x00" * 40)
    # 4. Non-.dmp file ignored
    (reports / "d-ignore.txt").write_text("synthetic-private", encoding="utf-8")

    codes = fixture.minidump_exception_codes(reports)
    assert codes == ["0x80000003", "no_exception_stream", "invalid_header"]
    assert "synthetic-private" not in json.dumps(codes)


def test_minidump_crashpad_summary_allowlists_keys_and_drops_pii(tmp_path):
    import struct

    reports = tmp_path / "reports"
    reports.mkdir()
    buf = bytearray()

    def write_utf8(text: str) -> int:
        rva = len(buf)
        raw = text.encode("utf-8")
        buf.extend(struct.pack("<I", len(raw)) + raw)
        return rva

    # Reserve 32-byte header + 12-byte directory entry + 52-byte CrashpadInfo
    buf.extend(b"\x00" * (32 + 12 + 52))
    k_ptype, v_ptype = write_utf8("ptype"), write_utf8("browser")
    k_sbox, v_sbox = write_utf8("sbox-error"), write_utf8("17")
    k_url, v_url = write_utf8("url"), write_utf8("http://127.0.0.1/start/synthetic-private")
    k_path, v_path = write_utf8("sbox-path"), write_utf8(r"C:\Users\synthetic-private\file")
    simp_rva = len(buf)
    buf.extend(
        struct.pack("<I", 4)
        + struct.pack("<II", k_ptype, v_ptype)
        + struct.pack("<II", k_sbox, v_sbox)
        + struct.pack("<II", k_url, v_url)
        + struct.pack("<II", k_path, v_path)
    )
    simp_size = len(buf) - simp_rva

    # Module annotation_objects (12-byte MinidumpAnnotation entries: name RVA, type, reserved, value RVA)
    k_mod_err, v_mod_err = write_utf8("sandbox_last_error"), write_utf8("5")
    ao_rva = len(buf)
    buf.extend(struct.pack("<I", 1) + struct.pack("<IHHI", k_mod_err, 1, 0, v_mod_err))
    ao_size = len(buf) - ao_rva
    mod_info_rva = len(buf)
    buf.extend(struct.pack("<IIIIIII", 1, 0, 0, 0, 0, ao_size, ao_rva))
    mod_info_size = len(buf) - mod_info_rva
    mod_list_rva = len(buf)
    buf.extend(struct.pack("<I", 1) + struct.pack("<III", 0, mod_info_size, mod_info_rva))
    mod_list_size = len(buf) - mod_list_rva

    # Fill header, directory, and CrashpadInfo
    buf[0:32] = struct.pack("<4sIIIIIQ", b"MDMP", 0xA793, 1, 32, 0, 0, 0)
    buf[32:44] = struct.pack("<III", 0x43500001, 52, 44)
    buf[44:96] = struct.pack(
        "<I16s16sIIII",
        1,
        b"\x00" * 16,
        b"\x00" * 16,
        simp_size,
        simp_rva,
        mod_list_size,
        mod_list_rva,
    )
    (reports / "dump.dmp").write_bytes(bytes(buf))

    summary = fixture.minidump_crashpad_summary(reports)
    assert len(summary) == 1
    assert summary[0]["status"] == "ok"
    assert summary[0]["stream_types"] == ["0x43500001"]
    assert summary[0]["safe_annotations"] == {
        "ptype": "browser",
        "sbox-error": "17",
        "sandbox_last_error": "5",
    }
    assert "synthetic-private" not in json.dumps(summary)
