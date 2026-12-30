"""Build metadata tests; fixtures contain no real inventory or credentials."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("windows_product", ROOT / "tools/windows_product.py")
assert SPEC and SPEC.loader
product = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(product)


def test_product_constants_have_separate_binary_and_state_names(tmp_path: Path) -> None:
    config = product.read_config(ROOT / "packaging/windows-product.json")
    product.generate(config, "1.35.0", tmp_path)
    constants = (tmp_path / "ProductConfig.cs").read_text(encoding="utf-8-sig")
    metadata = (tmp_path / "BuildInfo.cs").read_text(encoding="utf-8-sig")
    assert 'PublicExe = "Aruba2930F.exe"' in constants
    assert 'ApplicationExe = "Aruba2930F.App.exe"' in constants
    assert 'DataSubdir = "Aruba2930FLocalWeb"' in constants
    assert 'Version = "1.35.0"' in metadata
    assert 'AssemblyFileVersion("1.35.0.0")' in metadata
    installed = json.loads((tmp_path / "product.json").read_text())
    assert installed == config


@pytest.mark.parametrize("value", ["1.2", "1.2.3.4", "1.2.3-beta", "1.65536.0", "-1.2.3"])
def test_rejects_versions_not_representable_in_windows_file_metadata(value: str) -> None:
    with pytest.raises(ValueError):
        product.validate_version(value)


@pytest.mark.parametrize(
    "key,value",
    [
        ("installSubdir", "../data"),
        ("dataSubdir", "C:\\Users"),
        ("publicExe", "bad/path.exe"),
        ("appId", "not-a-guid"),
        ("updateUrl", "http://example.invalid/releases"),
    ],
)
def test_product_config_rejects_ambiguous_or_unsafe_identity(
    tmp_path: Path, key: str, value: str
) -> None:
    config = json.loads((ROOT / "packaging/windows-product.json").read_text())
    config[key] = value
    path = tmp_path / "product.json"
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError):
        product.read_config(path)


def test_manifest_covers_each_payload_file_with_relative_names_and_real_hashes(
    tmp_path: Path,
) -> None:
    (tmp_path / "runtime").mkdir()
    (tmp_path / "runtime/python.exe").write_bytes(b"fixture PE bytes")
    (tmp_path / "server.py").write_text("print('safe fixture')\n")
    manifest = product.write_manifest(tmp_path, "Aruba2930FLocalWeb", "1.35.0")
    assert manifest["productId"] == "Aruba2930FLocalWeb"
    assert manifest["version"] == "1.35.0"
    assert {row["path"] for row in manifest["files"]} == {"runtime/python.exe", "server.py"}
    for row in manifest["files"]:
        assert row["sha256"] == hashlib.sha256((tmp_path / row["path"]).read_bytes()).hexdigest()
    # Re-running must not recursively add the manifest itself to its inventory.
    assert product.write_manifest(tmp_path, "Aruba2930FLocalWeb", "1.35.0") == manifest


def test_manifest_rejects_payload_links_that_escape_program_tree(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("retained")
    payload = tmp_path / "payload"
    payload.mkdir()
    try:
        (payload / "linked.txt").symlink_to(outside)
    except OSError:
        pytest.skip("Test account cannot create symbolic links")
    with pytest.raises(ValueError, match="link"):
        product.write_manifest(payload, "Aruba2930FLocalWeb", "1.35.0")


def test_stage_fixture_version_changes_only_the_staged_server(tmp_path: Path) -> None:
    server = tmp_path / "server.py"
    server.write_text('VERSION = "1.35.0"\nmessage = "1.35.0"\n')
    product.stage_version(tmp_path, "1.34.0", fixture=True)
    assert server.read_text() == 'VERSION = "1.34.0"\nmessage = "1.35.0"\n'
    assert (tmp_path / "VERSION.txt").read_text().strip() == "1.34.0"


def test_production_stage_rejects_source_version_mismatch(tmp_path: Path) -> None:
    (tmp_path / "server.py").write_text('VERSION = "1.34.0"\n')
    with pytest.raises(ValueError, match="version"):
        product.stage_version(tmp_path, "1.35.0")


def test_installer_inventory_quotes_real_file_names_without_including_build_inputs(
    tmp_path: Path,
) -> None:
    inventory = {"files": [{"path": "runtime/python.exe"}, {"path": "docs/operator's-guide.txt"}]}
    product.write_installer_inventory(inventory, tmp_path)
    content = (tmp_path / "PayloadInventory.iss").read_text(encoding="utf-8-sig")
    assert "PayloadFiles.Add('runtime\\python.exe');" in content
    assert "PayloadFiles.Add('docs\\operator''s-guide.txt');" in content
    assert "ProductConfig.cs" not in content


def test_rebuilt_uninstall_log_owns_all_existing_payload_directories(tmp_path: Path) -> None:
    inventory = {
        "files": [
            {"path": "runtime/Lib/site-packages/pkg/module.py"},
            {"path": "runtime/python.exe"},
            {"path": "static/index.html"},
        ]
    }
    product.write_installer_inventory(inventory, tmp_path)
    directories = (tmp_path / "PayloadDirectories.iss").read_text(encoding="utf-8-sig")
    expected = [
        "runtime",
        "static",
        "runtime/Lib",
        "runtime/Lib/site-packages",
        "runtime/Lib/site-packages/pkg",
    ]
    assert directories.splitlines() == [
        f'Name: "{{app}}\\{path.replace("/", chr(92))}"; Flags: uninsalwaysuninstall'
        for path in expected
    ]


def test_installed_page_title_matches_configured_window_identity(tmp_path: Path) -> None:
    (tmp_path / "static").mkdir()
    page = tmp_path / "static/index.html"
    page.write_text("<html><title>Portable title</title><body>existing content</body></html>")
    product.stage_window_title(tmp_path, {"windowTitle": "Independent <Tool> & Test"})
    assert page.read_text() == (
        "<html><title>Independent &lt;Tool&gt; &amp; Test</title>"
        "<body>existing content</body></html>"
    )


def test_installer_and_ci_safety_guards() -> None:
    repo = Path(__file__).resolve().parents[1]
    iss = (repo / "tools/windows-installer.iss").read_text(encoding="utf-8")
    assert "install-manifest.json" in iss
    assert "HasReparseAncestor(Directory + '\\instance.lock')" in iss
    init_uninstall = iss.split("function InitializeUninstall", 1)[1]
    assert "HasReparseAncestor(ProgramRoot)" in init_uninstall
    assert "ProgramTreeHasLink(ProgramRoot)" in init_uninstall
    ci = (repo / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}" in ci
    build_ps1 = (repo / "tools/build-installer.ps1").read_text(encoding="utf-8")
    assert "git status --porcelain --untracked-files=no" in build_ps1
    assert "[switch]$AllowDirty" in build_ps1
    assert "sourceTreeDirty" in build_ps1
