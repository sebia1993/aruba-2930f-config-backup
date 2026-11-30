"""Comparison packages must not mix candidates or claim release qualification."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "prepare_distribution_comparison",
    Path(__file__).resolve().parents[1] / "tools/prepare_distribution_comparison.py",
)
assert SPEC and SPEC.loader
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)
EXE, LABELS, digest, prepare = module.EXE, module.LABELS, module.digest, module.prepare

SHA = "a" * 40


@pytest.fixture()
def builds(tmp_path):
    source = tmp_path / "source"
    (source / "tools").mkdir(parents=True)
    (source / "packaging").mkdir()
    (source / "tools/installed_distribution_validation.py").write_text("# fixture\n")
    (source / "packaging/windows-product.json").write_text(
        json.dumps({"publicExe": EXE, "productId": "Synthetic"})
    )
    for label, number in zip(LABELS, ("1.35.0", "1.34.0", "1.36.0"), strict=True):
        root = tmp_path / f"unified-{label}"
        root.mkdir()
        exe = root / EXE
        exe.write_bytes(label.encode())
        checksum = digest(exe)
        (root / f"{EXE}.sha256").write_text(f"{checksum}  {EXE}\n")
        (root / "distribution-info.json").write_text(
            json.dumps(
                {
                    "productId": "Synthetic",
                    "artifact": EXE,
                    "sourceCommit": SHA,
                    "architecture": "windows-x64",
                    "fixtureBuild": label != "current",
                    "sha256": checksum,
                    "portableSha256": "b" * 64,
                    "version": number,
                }
            )
        )
    return source, tmp_path / "comparison"


def test_comparison_copies_exact_bytes_and_manifest(tmp_path, builds):
    source, output = builds
    prepare(tmp_path, source, output, SHA)
    manifest = json.loads((output / "comparison-manifest.json").read_text())
    assert manifest["sourceCommit"] == SHA
    assert "not verified release" in manifest["scope"]
    assert len(manifest["files"]) == 11
    for name, checksum in manifest["files"].items():
        assert digest(output / name) == checksum
    for label in LABELS:
        assert (output / label / EXE).read_bytes() == label.encode()
    with pytest.raises(FileExistsError):
        prepare(tmp_path, source, output, SHA)


@pytest.mark.parametrize(
    "field,value",
    [
        ("sourceCommit", "c" * 40),
        ("fixtureBuild", False),
        ("portableSha256", "d" * 64),
        ("version", "1.37.0"),
        ("sha256", "e" * 64),
    ],
)
def test_comparison_rejects_mixed_or_invalid_builds(tmp_path, builds, field, value):
    source, output = builds
    path = tmp_path / "unified-previous/distribution-info.json"
    info = json.loads(path.read_text())
    info[field] = value
    path.write_text(json.dumps(info))
    with pytest.raises(ValueError):
        prepare(tmp_path, source, output, SHA)
    assert not output.exists()


def test_comparison_rejects_changed_exe(tmp_path, builds):
    source, output = builds
    (tmp_path / "unified-newer" / EXE).write_bytes(b"changed")
    with pytest.raises(ValueError, match="newer"):
        prepare(tmp_path, source, output, SHA)
    assert not output.exists()
