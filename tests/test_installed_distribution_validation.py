"""Privacy and classification contracts for the disposable Windows fixture."""

from __future__ import annotations

import copy
import importlib.util
import json
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.request import ProxyHandler, build_opener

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


@pytest.mark.parametrize("send_script", [True, False])
def test_edge_render_probe_separates_document_and_script(monkeypatch, tmp_path, send_script):
    requests = []
    with ThreadPoolExecutor(max_workers=1) as executor:

        def spawn(arguments, **kwargs):
            assert arguments[2] == "--user-data-dir=" + str(tmp_path / "profile")
            assert arguments[3:] == [
                "--no-first-run",
                "--no-default-browser-check",
                "--enable-logging",
                "--log-file=" + str(tmp_path / "profile" / "chrome_debug.log"),
            ]
            url = arguments[1].removeprefix("--app=")
            profile = tmp_path / "profile"
            profile.mkdir()
            (profile / "chrome_debug.log").write_text(
                "[10:20:1130/120000.000:ERROR:sandbox_win.cc(123)] "
                "Failed to launch process. Error: 5\n",
                encoding="utf-8",
            )

            def browser():
                opener = build_opener(ProxyHandler({}))
                with opener.open(url, timeout=3) as response:
                    assert b"Synthetic fixture" in response.read()
                if send_script:
                    with opener.open(url + "/rendered", timeout=3) as response:
                        assert response.status == 204

            requests.append(executor.submit(browser))
            return SimpleNamespace(poll=lambda: None)

        monkeypatch.setattr(fixture.subprocess, "Popen", spawn)
        result = fixture.edge_render_probe(
            "edge", tmp_path / "profile", lambda *_: {"owned_windows": 0}, timeout=2
        )
        for request in requests:
            request.result(timeout=4)
    assert result["document_written"] is True
    assert result["script_callback_received"] is send_script
    assert result["browser_log_summary"]["codes"] == [
        {"source": "sandbox_win", "kind": "launch_result", "value": 5}
    ]
    assert "127.0.0.1" not in json.dumps(result)


def test_edge_render_probe_observation_error_does_not_hide_result(monkeypatch, tmp_path):
    monkeypatch.setattr(
        fixture.subprocess, "Popen", lambda *a, **k: SimpleNamespace(poll=lambda: 1)
    )
    observe = Mock(side_effect=RuntimeError("synthetic-private-observation"))
    result = fixture.edge_render_probe("edge", tmp_path / "profile", observe, timeout=0)
    assert result == {
        "document_written": False,
        "script_callback_received": False,
        "launcher_exit_code": 1,
        "observation_error": "RuntimeError",
        "browser_log_summary": {
            "available": False,
            "truncated": False,
            "counts": {},
            "codes": [],
            "read_error": "FileNotFoundError",
        },
    }


def test_edge_log_summary_excludes_raw_data_and_incomplete_lines(tmp_path):
    path = tmp_path / "chrome_debug.log"
    path.write_text(
        "[10:20:1130/120000.000:ERROR:sandbox_win.cc(123)] "
        "Failed to launch process. Error: 5\n"
        "[10:20:1130/120000.000:ERROR:render_process_host_impl.cc:456] "
        "Access is denied: synthetic-private-url\n"
        "[10:20:1130/120000.000:ERROR:unknown.cc(123)] "
        "Failed to launch process. Error: 99\n"
        "[10:20:1130/120000.000:ERROR:sandbox_win.cc(123)] "
        "Failed to launch process. Error: 4294967296\n"
        "[10:20:1130/120000.000:ERROR:sandbox_win.cc(123)] "
        "Failed to launch process. Error: 42",
        encoding="utf-8",
    )
    summary = fixture.edge_log_summary(path)
    assert summary["available"] and not summary["truncated"]
    assert summary["counts"] == {"sandbox_win": 2, "render_process_host_impl": 1}
    assert summary["codes"] == [
        {"source": "sandbox_win", "kind": "launch_result", "value": 5},
        {"source": "render_process_host_impl", "kind": "access_denied"},
    ]
    assert "synthetic-private-url" not in json.dumps(summary)


def test_edge_log_summary_reports_missing_file(tmp_path):
    summary = fixture.edge_log_summary(tmp_path / "missing.log")
    assert not summary["available"]
    assert summary["read_error"] == "FileNotFoundError"


def test_edge_log_summary_reads_bounded_tail(tmp_path):
    path = tmp_path / "chrome_debug.log"
    path.write_bytes(
        b"x" * 70000 + b"\n[10:20:1130/120000.000:ERROR:sandbox_win.cc(123)] "
        b"Failed to launch process. Error: 9\n"
    )
    summary = fixture.edge_log_summary(path)
    assert summary["truncated"]
    assert summary["codes"] == [{"source": "sandbox_win", "kind": "launch_result", "value": 9}]


def test_host_edge_trace_filters_exact_identity_and_uint32_exit_status():
    pwsh = shutil.which("pwsh")
    if not pwsh or fixture.os.name != "nt":
        pytest.skip("Native PowerShell SecurityIdentifier and parser require Windows")
    host = Path(__file__).resolve().parents[1] / "tools/hosted_standard_user_validation.ps1"
    script = r"""
$ErrorActionPreference = 'Stop'
$tokens = $null
$errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile('__HOST__', [ref]$tokens, [ref]$errors)
if ($errors.Count -ne 0) { throw 'Host script has parse errors' }
$fn = $ast.Find({
    param($node)
    $node -is [Management.Automation.Language.FunctionDefinitionAst] -and
    $node.Name -ceq 'Convert-FixtureEdgeTraceEvent'
}, $true)
if (!$fn) { throw 'Missing trace event converter' }
. ([scriptblock]::Create($fn.Extent.Text))
$expected = 'S-1-5-21-1-2-3-1003'
$identity = [Security.Principal.SecurityIdentifier]::new($expected)
$bytes = [byte[]]::new($identity.BinaryLength)
$identity.GetBinaryForm($bytes, 0)
$item = @{ ProcessName='msedge.exe'; SessionID=2; Sid=$bytes; ProcessID=12;
           ParentProcessID=9; TIME_CREATED=[datetime]::UtcNow.ToFileTimeUtc();
           ExitStatus=[uint32]3221225506; CommandLine='synthetic-private' }
$startCounts = @{}
$stopCounts = @{}
$start = Convert-FixtureEdgeTraceEvent $item $expected 2 'start' $startCounts
$stop = Convert-FixtureEdgeTraceEvent $item $expected 2 'stop' $stopCounts
$wrong = Convert-FixtureEdgeTraceEvent $item 'S-1-5-21-1-2-3-1004' 2 'stop' $stopCounts
$wrongSession = Convert-FixtureEdgeTraceEvent $item $expected 3 'stop' $stopCounts
$item.Remove('ExitStatus')
$missing = Convert-FixtureEdgeTraceEvent $item $expected 2 'stop' $stopCounts
$item.Remove('Sid')
$missingSid = Convert-FixtureEdgeTraceEvent $item $expected 2 'start' $startCounts
$item.Sid = [byte[]]@(1)
$invalidSid = Convert-FixtureEdgeTraceEvent $item $expected 2 'start' $startCounts
@{start=$start; stop=$stop; wrong=$wrong; wrongSession=$wrongSession;
  missing=$missing; missingSid=$missingSid; invalidSid=$invalidSid;
  startCounts=$startCounts; stopCounts=$stopCounts} | ConvertTo-Json -Depth 5 -Compress
""".replace("__HOST__", str(host).replace("'", "''"))
    completed = fixture.subprocess.run(
        [pwsh, "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    report = json.loads(completed.stdout)
    assert report["start"]["pid"] == 12
    assert "exit_status" not in report["start"]
    assert report["stop"]["exit_status"] == 3221225506
    assert report["stop"]["exit_status_hex"] == "0xC0000022"
    assert all(report[key] is None for key in ("wrong", "wrongSession", "missing", "missingSid"))
    assert report["invalidSid"] is None
    assert report["startCounts"] == {"accepted": 1, "missing_sid": 1, "invalid_sid": 1}
    assert report["stopCounts"] == {
        "accepted": 1,
        "different_sid": 1,
        "outside_scope": 1,
        "missing_exit_status": 1,
    }
    assert "synthetic-private" not in completed.stdout


@pytest.mark.parametrize(
    "build,product_type,bits,machine,comparison,allowed",
    [
        (20348, 3, 64, "AMD64", False, False),
        (20348, 3, 64, "AMD64", True, True),
        (20348, 1, 64, "AMD64", True, False),
        (20348, 2, 64, "AMD64", True, False),
        (20348, 3, 32, "AMD64", True, False),
        (20348, 3, 64, "ARM64", True, False),
        (26100, 3, 64, "AMD64", True, False),
        (26100, 3, 64, "AMD64", False, True),
        (22000, 1, 64, "AMD64", False, True),
        (26100, 3, 32, "AMD64", False, False),
    ],
)
def test_fixture_windows_comparison_is_exact(
    build, product_type, bits, machine, comparison, allowed
):
    if allowed:
        fixture.validate_fixture_windows(build, product_type, bits, machine, comparison=comparison)
    else:
        with pytest.raises(RuntimeError):
            fixture.validate_fixture_windows(
                build, product_type, bits, machine, comparison=comparison
            )


@pytest.mark.parametrize("comparison", [False, True])
def test_comparison_receipt_is_not_release_qualification(comparison, tmp_path, monkeypatch):
    trial = fixture.Trial(
        SimpleNamespace(
            output=tmp_path / "receipt.json",
            diagnostics_only=False,
            server_2022_comparison=comparison,
        )
    )
    monkeypatch.setattr(trial, "run", trial.complete)
    assert trial.execute() == 0
    assert trial.record["passed"] is (not comparison)
    assert trial.record["ok"] is (not comparison)
    assert trial.record.get("comparison_passed", False) is comparison


def test_failed_comparison_remains_failed(tmp_path, monkeypatch):
    trial = fixture.Trial(
        SimpleNamespace(
            output=tmp_path / "receipt.json", diagnostics_only=False, server_2022_comparison=True
        )
    )

    def fail():
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(trial, "run", fail)
    assert trial.execute() == 1
    assert not trial.record["comparison_passed"]
    assert not trial.record["passed"]


@pytest.mark.parametrize(
    "comparison,executed,window_wait,clean,first,expected",
    [
        (True, True, False, True, True, True),
        (False, True, False, True, True, False),
        (False, True, True, True, True, True),
        (True, False, False, True, True, False),
        (True, True, False, False, True, False),
        (True, True, False, True, False, False),
    ],
)
def test_failed_launch_probe_scope(
    comparison, executed, window_wait, clean, first, expected, tmp_path, monkeypatch
):
    output = tmp_path / "receipt.json"
    trial = fixture.Trial(
        SimpleNamespace(output=output, diagnostics_only=False, server_2022_comparison=comparison)
    )
    phase = "first_plain_install_and_automatic_launch" if first else "later_phase"

    def fail():
        trial.phase = phase
        trial.ready_for_cleanup = True
        if executed:
            trial.record["executions"].append({"phase": phase})
        if window_wait:
            trial.record["window_waits"] = [{}]
        raise RuntimeError("synthetic launch failure")

    def stop():
        trial.record["shutdown_stage"] = "complete" if clean else "incomplete"

    probe = Mock(return_value={"script_callback_received": True})
    monkeypatch.setattr(trial, "run", fail)
    monkeypatch.setattr(trial, "stop", stop)
    monkeypatch.setattr(trial, "capture_diagnostics", Mock())
    monkeypatch.setattr(trial, "diagnose_edge_rendering", probe)
    assert trial.execute() == 1
    receipt = json.loads(output.read_text(encoding="utf-8"))
    assert not receipt["ok"] and not receipt["passed"]
    assert not receipt.get("comparison_passed", False)
    assert receipt["failure"]["type"] == "RuntimeError"
    assert bool(probe.call_count) is expected
    assert ("independent_edge_render_probe" in receipt) is expected
