from __future__ import annotations

import shlex
import shutil
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
CHECK_SCRIPT = ROOT / "tools" / "check_release_ref.py"


@dataclass(frozen=True)
class ReleaseRepository:
    source: Path
    checkout: Path
    first_commit: str


def _git(repository: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=repository,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.fixture()
def release_repository(tmp_path: Path) -> ReleaseRepository:
    remote = tmp_path / "remote.git"
    source = tmp_path / "source"
    checkout = tmp_path / "checkout"

    remote.mkdir()
    source.mkdir()
    checkout.mkdir()
    _git(remote, "init", "--bare")
    _git(source, "init", "--initial-branch=main")
    _git(source, "config", "user.name", "Release Test")
    _git(source, "config", "user.email", "release-test@example.invalid")
    (source / "marker.txt").write_text("first\n", encoding="utf-8")
    _git(source, "add", "marker.txt")
    _git(source, "commit", "-m", "first")
    first_commit = _git(source, "rev-parse", "HEAD")
    _git(source, "remote", "add", "origin", str(remote))
    _git(source, "push", "origin", "main")
    _git(source, "tag", "-a", "v1.2.3", "-m", "v1.2.3", first_commit)
    _git(source, "push", "origin", "v1.2.3")

    _git(checkout, "init")
    _git(checkout, "remote", "add", "origin", str(remote))
    _git(checkout, "fetch", "--no-tags", "origin", "main")
    _git(checkout, "checkout", "--detach", first_commit)
    # Reproduce actions/checkout replacing the local annotated tag ref with a commit.
    _git(checkout, "tag", "v1.2.3", first_commit)

    return ReleaseRepository(source, checkout, first_commit)


def _run_gate(repository: Path, tag: str, event_sha: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECK_SCRIPT), "--tag", tag, "--event-sha", event_sha],
        cwd=repository,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def test_release_gate_uses_remote_annotated_tag_when_local_tag_was_clobbered(
    release_repository: ReleaseRepository,
) -> None:
    local_type = _git(release_repository.checkout, "cat-file", "-t", "refs/tags/v1.2.3")
    result = _run_gate(release_repository.checkout, "v1.2.3", release_repository.first_commit)

    assert local_type == "commit"
    assert result.returncode == 0, result.stderr
    assert release_repository.first_commit in result.stdout


def test_release_gate_rejects_remote_lightweight_tag(
    release_repository: ReleaseRepository,
) -> None:
    _git(
        release_repository.source,
        "tag",
        "v1.2.4",
        release_repository.first_commit,
    )
    _git(release_repository.source, "push", "origin", "v1.2.4")

    result = _run_gate(release_repository.checkout, "v1.2.4", release_repository.first_commit)

    assert result.returncode == 1
    assert "annotated Git tag" in result.stderr


def test_release_gate_rejects_event_sha_mismatch(
    release_repository: ReleaseRepository,
) -> None:
    checkout = release_repository.checkout
    _git(checkout, "config", "user.name", "Release Test")
    _git(checkout, "config", "user.email", "release-test@example.invalid")
    _git(checkout, "commit", "--allow-empty", "-m", "different event")
    different_event = _git(checkout, "rev-parse", "HEAD")
    _git(checkout, "checkout", "--detach", release_repository.first_commit)

    result = _run_gate(checkout, "v1.2.3", different_event)

    assert result.returncode == 1
    assert "do not resolve to one commit" in result.stderr


def test_release_gate_rejects_current_main_mismatch(
    release_repository: ReleaseRepository,
) -> None:
    source = release_repository.source
    (source / "marker.txt").write_text("second\n", encoding="utf-8")
    _git(source, "add", "marker.txt")
    _git(source, "commit", "-m", "second")
    _git(source, "push", "origin", "main")

    result = _run_gate(release_repository.checkout, "v1.2.3", release_repository.first_commit)

    assert result.returncode == 1
    assert "do not resolve to one commit" in result.stderr


def test_release_gate_rejects_missing_remote_tag(
    release_repository: ReleaseRepository,
) -> None:
    result = _run_gate(release_repository.checkout, "v9.9.9", release_repository.first_commit)

    assert result.returncode == 1
    assert "Git fetch operation failed" in result.stderr


def test_release_checkout_does_not_persist_publish_credentials() -> None:
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")

    checkout_block, _ = workflow.split("- name: Set up Python", maxsplit=1)
    assert "persist-credentials: false" in checkout_block


def test_workflows_pin_node24_actions_to_reviewed_commits() -> None:
    uses = Counter()
    for filename in ("ci.yml", "release.yml"):
        workflow = yaml.safe_load(
            (ROOT / ".github" / "workflows" / filename).read_text(encoding="utf-8")
        )
        for job in workflow["jobs"].values():
            uses.update(step["uses"] for step in job["steps"] if "uses" in step)

    assert uses == {
        "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1": 4,
        "actions/setup-python@5fda3b95a4ea91299a34e894583c3862153e4b97": 4,
        "actions/upload-artifact@043fb46d1a93c77aae656e7c1c64a875d1fc6a0a": 7,
        "actions/download-artifact@3e5f45b2cfb9172054b4087a40e8e0b5a5461e7c": 3,
    }


def test_release_workflow_cannot_mask_native_gate_failures() -> None:
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    ref_step = workflow.split(
        "- name: Require a version tag on the current main commit", maxsplit=1
    )[1].split("- name: Require synchronized release version", maxsplit=1)[0]
    version_step = workflow.split("- name: Require synchronized release version", maxsplit=1)[
        1
    ].split("- name: Install locked runtime", maxsplit=1)[0]

    assert "python tools/check_release_ref.py" in ref_step
    assert "check_version.py" not in ref_step
    assert "if ($LASTEXITCODE -ne 0)" in ref_step
    assert "python tools/check_version.py" in version_step
    assert "if ($LASTEXITCODE -ne 0)" in version_step


@pytest.mark.parametrize("workflow_name", ["ci.yml", "release.yml"])
def test_workflow_dependency_installation_fails_closed(workflow_name: str) -> None:
    workflow = (ROOT / ".github" / "workflows" / workflow_name).read_text(encoding="utf-8")
    install_step = workflow.split(
        "- name: Install locked runtime and development tools", maxsplit=1
    )[1].split("- name:", maxsplit=1)[0]

    assert install_step.count("python -m pip install") == 3
    assert install_step.count("if ($LASTEXITCODE -ne 0)") == 3


def test_dependency_audit_has_only_the_documented_sha1_rsa_exception() -> None:
    validation = (ROOT / "tools" / "validate.ps1").read_text(encoding="utf-8")
    security_policy = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    exception_policy = (ROOT / "docs" / "DEPENDENCY_AUDIT_EXCEPTIONS_KO.md").read_text(
        encoding="utf-8"
    )

    assert validation.count('"--ignore-vuln"') == 1
    assert validation.count('"CVE-2026-44405"') == 1
    assert "CVE-2026-44405" in security_policy
    assert "CVE-2026-44405" in exception_policy
    assert "2026-09-24" in exception_policy


def test_publish_job_rechecks_remote_refs_and_artifact_provenance() -> None:
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    build_job, publish_job = workflow.split("  publish-prerelease:", maxsplit=1)
    verify_position = publish_job.index("Reverify provenance and create GitHub prerelease")
    create_position = publish_job.index("gh release create")

    assert "verified_commit: ${{ steps.release_ref.outputs.commit }}" in build_job
    assert "EXPECTED_COMMIT: ${{ needs.windows_build.outputs.verified_commit }}" in publish_job
    assert "git/ref/tags/$env:RELEASE_TAG" in publish_job
    assert "git/tags/$($tagRef.object.sha)" in publish_job
    assert "git/ref/heads/main" in publish_job
    assert "BUILD_INFO\\.json" in publish_job
    assert "Get-FileHash -LiteralPath $zip -Algorithm SHA256" in publish_job
    assert verify_position < create_position
    assert "actions/checkout" not in publish_job
    assert "gh release view" not in publish_job


def test_publish_sidecar_pattern_executes_in_powershell() -> None:
    powershell = shutil.which("pwsh") or shutil.which("powershell")
    if powershell is None:
        pytest.skip("PowerShell is unavailable")

    workflow_lines = (
        (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8").splitlines()
    )
    start = next(
        index
        for index, line in enumerate(workflow_lines)
        if line.strip().startswith("$sidecarPattern =")
    )
    stop = next(
        index
        for index in range(start + 1, len(workflow_lines))
        if workflow_lines[index].strip().startswith("$sidecarMatch =")
    )
    pattern_expression = "\n".join(line.strip() for line in workflow_lines[start:stop])
    zip_name = "Aruba2930FConfigBackup_v1.2.3_windows_x64.zip"
    script = "\n".join(
        (
            f"$zipName = '{zip_name}'",
            pattern_expression,
            "$sidecarText = " + "'" + ("a" * 64) + f"  {zip_name}'",
            "$match = [regex]::Match($sidecarText, $sidecarPattern)",
            "if (-not $match.Success) { exit 1 }",
        )
    )

    result = subprocess.run(
        [powershell, "-NoProfile", "-NonInteractive", "-Command", script],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    assert result.returncode == 0, result.stderr


def test_local_web_release_uses_the_verified_main_build_only_on_explicit_request() -> None:
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    build = ci["jobs"]["windows-distribution"]["steps"]
    publish = ci["jobs"]["publish-local-web"]
    artifact = "verified-local-web-release"
    (upload,) = [step for step in build if step.get("with", {}).get("name") == artifact]
    (download,) = [
        step for step in publish["steps"] if step.get("with", {}).get("name") == artifact
    ]
    (smoke,) = [
        step for step in build if "Packaged local web smoke test failed" in step.get("run", "")
    ]
    (bundle,) = [step for step in build if "./tools/build-installer.ps1" in step.get("run", "")]
    (lifecycle,) = [
        step
        for step in build
        if "./tools/hosted_standard_user_validation.ps1" in step.get("run", "")
    ]
    assert build.index(smoke) < build.index(bundle) < build.index(lifecycle) < build.index(upload)
    assert upload["uses"].startswith("actions/upload-artifact@")
    assert upload["with"]["if-no-files-found"] == "error"
    assert upload["with"]["path"] == "${{ runner.temp }}/local-web-release/*"
    assert download["uses"].startswith("actions/download-artifact@")

    (comparison,) = [step for step in build if step.get("id") == "comparison_evidence"]
    (diagnostic_upload,) = [
        step
        for step in build
        if step.get("with", {}).get("name") == "Aruba2930F-independent-comparison-unverified"
    ]
    assert lifecycle["id"] == "distribution_lifecycle"
    assert comparison["if"] == "failure() && steps.distribution_lifecycle.outcome == 'failure'"
    assert diagnostic_upload["if"] == "failure() && steps.comparison_evidence.outcome == 'success'"
    assert build.index(lifecycle) < build.index(comparison) < build.index(diagnostic_upload)
    assert build.index(diagnostic_upload) < build.index(upload)
    assert diagnostic_upload["with"]["path"] == "${{ runner.temp }}/distribution-comparison/"
    assert diagnostic_upload["with"]["if-no-files-found"] == "error"
    assert "prepare_distribution_comparison.py" in comparison["run"]
    assert "git rev-parse HEAD" in comparison["run"]
    assert "continue-on-error" not in lifecycle
    assert "continue-on-error" not in comparison
    assert all(
        step.get("with", {}).get("name") != "Aruba2930F-independent-comparison-unverified"
        for step in publish["steps"]
    )

    requested = (
        "github.event_name == 'push' && github.ref == 'refs/heads/main' && "
        "startsWith(github.event.head_commit.message, '[web-release] ')"
    )
    assert upload["if"] == requested
    assert (
        publish["if"]
        == "github.repository == 'sebia1993/aruba-2930f-config-backup' && " + requested
    )
    assert set(publish["needs"]) == {"windows-validate-and-package", "windows-distribution"}
    assert ci["permissions"] == {"contents": "read"}
    assert publish["permissions"] == {"contents": "write"}
    assert all(
        not step.get("uses", "").startswith("actions/checkout@") for step in publish["steps"]
    )

    (release,) = [step for step in publish["steps"] if "gh release create" in step.get("run", "")]
    assert publish["steps"].index(download) < publish["steps"].index(release)
    assert release["working-directory"] == download["with"]["path"]
    before, command = release["run"].split("gh release create ", maxsplit=1)
    for gate in (
        "set -euo pipefail",
        "[[ ${#entries[@]} == 6 && ${#zips[@]} == 1 ]]",
        '"$filename" == "$zip"',
        'echo "$checksum  $zip" | sha256sum --check --strict -',
        "exe=Aruba2930F.exe",
        'sha256sum --check --strict "$exe.sha256"',
        'actual_exe_hash=$(sha256sum "$exe"',
        'jq -e --arg sha "$GITHUB_SHA" --arg version "$version" --arg hash "$actual_exe_hash"',
        "'.sourceCommit == $sha and .version == $version and .fixtureBuild == false and .sha256 == $hash' distribution-info.json",
        """jq -e --arg hash "$actual_exe_hash" '.ok == true and .installer_sha256 == $hash' windows-distribution-evidence.json""",
        'tag="web-v$version"',
        '[[ "$(gh api "repos/$REPO/git/ref/heads/main" --jq .object.sha)" == "$GITHUB_SHA" ]]',
        "git/matching-refs/tags/$tag",
        'if grep -Fxq "refs/tags/$tag" <<< "$existing"; then',
    ):
        assert gate in before
    assert "exit 1" in before.split('if grep -Fxq "refs/tags/$tag"', 1)[1].split("fi", 1)[0]
    assets, target = command.split(" --repo ", maxsplit=1)
    assert shlex.split(assets) == [
        "$tag",
        "$exe",
        "$exe.sha256",
        "$zip",
        "$sidecar",
        "distribution-info.json",
        "windows-distribution-evidence.json",
    ]
    assert target.startswith('"$REPO" --target "$GITHUB_SHA"')


def test_server_2022_comparison_never_replaces_the_required_gate() -> None:
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    jobs = ci["jobs"]
    primary = jobs["windows-distribution"]
    comparison = jobs["windows-server-2022-comparison"]
    assert primary["runs-on"] == "windows-2025"
    assert primary["outputs"]["comparison_available"] == "${{ steps.comparison_upload.outcome }}"
    assert comparison["runs-on"] == "windows-2022"
    assert comparison["needs"] == ["windows-distribution"]
    assert "needs.windows-distribution.result == 'failure'" in comparison["if"]
    assert (
        "needs.windows-distribution.outputs.comparison_available == 'success'" in comparison["if"]
    )
    assert "github.event_name == 'pull_request'" in comparison["if"]
    assert "github.event.pull_request.head.repo.full_name == github.repository" in comparison["if"]
    assert "github.head_ref == 'feature/windows-unified-launcher'" in comparison["if"]
    assert "permissions" not in comparison
    assert "continue-on-error" not in comparison
    checkout, _, download, verify, trial, receipt = comparison["steps"]
    assert checkout["with"]["persist-credentials"] is False
    assert download["with"]["name"] == "Aruba2930F-independent-comparison-unverified"
    assert "run-id" not in download["with"]
    assert "$commit -cne $env:GITHUB_SHA" in verify["run"]
    assert "prepare_distribution_comparison.py" in verify["run"]
    assert "$original.Hash -cne $regenerated.Hash" in verify["run"]
    assert "--source-commit $commit" in verify["run"]
    assert "./tools/hosted_standard_user_validation.ps1" in trial["run"]
    for label in ("current", "previous", "newer"):
        assert f"(Join-Path $verified '{label}/Aruba2930F.exe')" in trial["run"]
    assert "-AllowNonHostedFixture" not in trial["run"]
    assert "-Server2022Comparison" in trial["run"]
    assert "-Server2022Comparison" not in str(primary)
    assert "-Server2022Comparison" not in str(jobs["publish-local-web"])
    assert "continue-on-error" not in trial
    assert receipt["with"]["name"] == "Aruba2930F-server-2022-comparison-diagnostic"
    assert receipt["if"] == "always()"
    assert "gh release" not in str(comparison)
    assert "build-installer.ps1" not in str(comparison)
    assert set(jobs["publish-local-web"]["needs"]) == {
        "windows-validate-and-package",
        "windows-distribution",
    }
