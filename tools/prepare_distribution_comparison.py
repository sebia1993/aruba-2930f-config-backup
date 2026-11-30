"""Preserve the exact built EXEs for an independent disposable Windows VM trial."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path

LABELS = ("current", "previous", "newer")
EXE = "Aruba2930F.exe"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def version(value: str) -> tuple[int, ...]:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value):
        raise ValueError("Invalid fixture version")
    return tuple(map(int, value.split(".")))


def prepare(build_root: Path, source_root: Path, output: Path, source_commit: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{40}", source_commit):
        raise ValueError("Expected exact checkout SHA")
    product_path = source_root / "packaging/windows-product.json"
    product = json.loads(product_path.read_text(encoding="utf-8-sig"))
    validator = source_root / "tools/installed_distribution_validation.py"
    files = {}
    metadata = {}
    for label in LABELS:
        root = build_root / f"unified-{label}"
        info_path = root / "distribution-info.json"
        info = json.loads(info_path.read_text(encoding="utf-8-sig"))
        exe = root / EXE
        checksum = root / f"{EXE}.sha256"
        actual = digest(exe)
        if (
            product["publicExe"] != EXE
            or info["productId"] != product["productId"]
            or info["artifact"] != EXE
            or info["sourceCommit"] != source_commit
            or info["architecture"] != "windows-x64"
            or info["fixtureBuild"] is not (label != "current")
            or info["sha256"] != actual
            or checksum.read_text(encoding="utf-8-sig").split() != [actual, EXE]
            or not re.fullmatch(r"[0-9a-f]{64}", info["portableSha256"])
        ):
            raise ValueError(f"Comparison build provenance mismatch: {label}")
        metadata[label] = info
        for path in (exe, info_path, checksum):
            files[f"{label}/{path.name}"] = path
    if len({info["portableSha256"] for info in metadata.values()}) != 1:
        raise ValueError("Comparison builds do not share the same portable input")
    previous, current, newer = (
        version(metadata[label]["version"]) for label in ("previous", "current", "newer")
    )
    if not previous < current < newer:
        raise ValueError("Invalid comparison version ordering")
    files["windows-product.json"] = product_path
    files[validator.name] = validator
    hashes = {name: digest(path) for name, path in files.items()}
    output.mkdir(parents=True, exist_ok=False)
    for name, path in files.items():
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        if digest(target) != hashes[name]:
            raise ValueError("Comparison copy digest mismatch")
    manifest = {
        "sourceCommit": source_commit,
        "scope": "diagnostic comparison only; not verified release assets",
        "fixtureVersions": {label: info["version"] for label, info in metadata.items()},
        "files": hashes,
    }
    (output / "comparison-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("build-root", "source-root", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--source-commit", required=True)
    args = parser.parse_args()
    prepare(args.build_root, args.source_root, args.output, args.source_commit)


if __name__ == "__main__":
    main()
