"""Generate product-specific Windows build inputs from one reviewed JSON file."""

from __future__ import annotations

import argparse
import hashlib
import html
import importlib.util
import json
import re
import stat
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
from uuid import UUID
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "packaging/windows-product.json"
KEYS = (
    "productId",
    "productName",
    "publicExe",
    "applicationExe",
    "appId",
    "installSubdir",
    "dataSubdir",
    "appMutex",
    "downloadMutexPrefix",
    "windowTitle",
    "updateUrl",
)


def validate_version(value: str) -> str:
    if not re.fullmatch(
        r"(?:0|[1-9][0-9]{0,4})\.(?:0|[1-9][0-9]{0,4})\.(?:0|[1-9][0-9]{0,4})", value
    ):
        raise ValueError("Expected a canonical major.minor.patch version")
    if any(int(part) > 65535 for part in value.split(".")):
        raise ValueError("Windows version components must be at most 65535")
    return value


def read_config(path: Path) -> dict[str, str]:
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    if set(config) != set(KEYS) or any(
        not isinstance(value, str)
        or not value
        or len(value) > 512
        or any(ord(c) < 32 for c in value)
        for value in config.values()
    ):
        raise ValueError("Product configuration has missing, unknown, or invalid fields")
    for key in ("productId", "installSubdir", "dataSubdir"):
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{1,79}", config[key]):
            raise ValueError(f"Unsafe product identity: {key}")
    for key in ("publicExe", "applicationExe"):
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{1,99}\.exe", config[key]):
            raise ValueError(f"Unsafe executable name: {key}")
    if config["publicExe"].casefold() == config["applicationExe"].casefold():
        raise ValueError("Download and installed executable names must differ")
    if "{" + str(UUID(config["appId"])).upper() + "}" != config["appId"]:
        raise ValueError("AppId must be a braced uppercase GUID")
    for key in ("appMutex", "downloadMutexPrefix"):
        if not re.fullmatch(r"Local\\[A-Za-z0-9_.-]+", config[key]):
            raise ValueError(f"Invalid per-session mutex identity: {key}")
    url = urlsplit(config["updateUrl"])
    if url.scheme != "https" or url.netloc != "github.com" or not url.path.endswith("/releases"):
        raise ValueError("Update URL must identify an HTTPS GitHub Releases page")
    return config


def generate(config: dict[str, str], version: str, output: Path) -> None:
    validate_version(version)
    output.mkdir(parents=True, exist_ok=True)
    constants = [
        "// Generated from packaging/windows-product.json; do not edit.",
        "internal static class ProductConfig",
        "{",
    ]
    definitions = ["// Generated product configuration."]
    for key in KEYS:
        name = key[0].upper() + key[1:]
        constants.append(f"    internal const string {name} = {json.dumps(config[key])};")
        definitions.append(f'#define {name} "{config[key].replace(chr(34), chr(34) * 2)}"')
    constants.append("}")
    (output / "ProductConfig.cs").write_text("\n".join(constants) + "\n", encoding="utf-8-sig")
    (output / "ProductConfig.iss").write_text("\n".join(definitions) + "\n", encoding="utf-8-sig")
    title = json.dumps(config["productName"])
    metadata = (
        "using System.Reflection;\n"
        f"[assembly: AssemblyTitle({title})]\n[assembly: AssemblyProduct({title})]\n"
        f'[assembly: AssemblyVersion("{version}.0")]\n'
        f'[assembly: AssemblyFileVersion("{version}.0")]\n'
        f'internal static class BuildInfo {{ internal const string Version = "{version}"; }}\n'
    )
    (output / "BuildInfo.cs").write_text(metadata, encoding="utf-8-sig")
    (output / "product.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def stage_version(payload: Path, version: str, *, fixture: bool = False) -> None:
    validate_version(version)
    server = payload / "server.py"
    source = server.read_text(encoding="utf-8")
    pattern = r'^VERSION = "([0-9]+\.[0-9]+\.[0-9]+)"$'
    matches = re.findall(pattern, source, re.MULTILINE)
    if len(matches) != 1:
        raise ValueError("Could not determine one application version")
    if fixture:
        server.write_text(
            re.sub(pattern, f'VERSION = "{version}"', source, flags=re.MULTILINE), encoding="utf-8"
        )
    elif matches[0] != version:
        raise ValueError("Source and release version mismatch")
    (payload / "VERSION.txt").write_text(version + "\n", encoding="ascii")


def stage_window_title(payload: Path, config: dict[str, str]) -> None:
    page = payload / "static/index.html"
    source = page.read_text(encoding="utf-8")
    title = "<title>" + html.escape(config["windowTitle"], quote=False) + "</title>"
    updated, count = re.subn(r"<title>[^<]*</title>", lambda _: title, source)
    if count != 1:
        raise ValueError("Expected exactly one application window title")
    page.write_text(updated, encoding="utf-8")


def write_manifest(payload: Path, product_id: str, version: str) -> dict:
    validate_version(version)
    rows = []
    names: set[str] = set()
    for path in sorted(payload.rglob("*")):
        info = path.lstat()
        if (
            path.is_symlink()
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError(f"Payload contains a link or reparse point: {path.name}")
        if not path.is_file() or path.name == "install-manifest.json":
            continue
        relative = path.relative_to(payload).as_posix()
        if relative.casefold() in names:
            raise ValueError("Case-insensitive payload name collision")
        names.add(relative.casefold())
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        rows.append({"path": relative, "sha256": digest})
    manifest = {"productId": product_id, "version": version, "files": rows}
    (payload / "install-manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def write_installer_inventory(manifest: dict, output: Path) -> None:
    lines = [
        "procedure InitializePayloadInventory;",
        "begin",
        "  PayloadFiles := TStringList.Create;",
        "  PayloadFiles.Sorted := True;",
    ]
    for row in manifest["files"]:
        path = row["path"].replace("/", "\\").replace("'", "''")
        lines.append(f"  PayloadFiles.Add('{path}');")
    lines.extend(["end;", ""])
    output.mkdir(parents=True, exist_ok=True)
    (output / "PayloadInventory.iss").write_text("\n".join(lines), encoding="utf-8-sig")
    # Repair rebuilds the uninstall log. Existing directories must explicitly be
    # owned by that new log too, or an eventual uninstall leaves an empty tree.
    directories = {
        parent
        for row in manifest["files"]
        for parent in PurePosixPath(row["path"]).parents
        if parent != PurePosixPath(".")
    }
    entries = [
        'Name: "{app}\\'
        + str(path).replace("/", "\\").replace('"', '""')
        + '"; Flags: uninsalwaysuninstall'
        for path in sorted(directories, key=lambda path: (len(path.parts), str(path)))
    ]
    (output / "PayloadDirectories.iss").write_text("\n".join(entries) + "\n", encoding="utf-8-sig")


def extract_portable(archive: Path, payload: Path) -> None:
    """Retain existing content gate and reject Windows path aliases before extraction."""
    spec = importlib.util.spec_from_file_location(
        "web_release", ROOT / "local-web/tools/build_release.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.check_payload(archive)
    if payload.exists() and any(payload.iterdir()):
        raise ValueError("Payload staging directory must be empty")
    with ZipFile(archive) as source:
        names = set()
        for entry in source.infolist():
            path = PurePosixPath(entry.filename)
            if (
                path.is_absolute()
                or "\\" in entry.filename
                or ":" in entry.filename
                or any(part in {".", ".."} or part.rstrip(". ") != part for part in path.parts)
                or stat.S_ISLNK(entry.external_attr >> 16)
                or entry.filename.casefold() in names
            ):
                raise ValueError("Unsafe portable archive member")
            names.add(entry.filename.casefold())
        source.extractall(payload)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "manifest"))
    parser.add_argument("--config", type=Path, default=CONFIG)
    parser.add_argument("--payload", type=Path, required=True)
    parser.add_argument("--version")
    parser.add_argument("--zip", type=Path)
    parser.add_argument("--definitions", type=Path)
    parser.add_argument("--fixture-version")
    args = parser.parse_args()
    config = read_config(args.config)
    if args.command == "prepare":
        if args.zip is None or args.definitions is None:
            parser.error("prepare requires --zip and --definitions")
        extract_portable(args.zip, args.payload)
        source = (args.payload / "server.py").read_text(encoding="utf-8")
        version = re.findall(r'^VERSION = "([0-9.]+)"$', source, re.MULTILINE)
        if len(version) != 1:
            raise ValueError("Could not determine application version")
        selected = args.fixture_version or args.version or version[0]
        stage_version(args.payload, selected, fixture=bool(args.fixture_version))
        stage_window_title(args.payload, config)
        generate(config, selected, args.definitions)
        (args.payload / "product.json").write_bytes(
            (args.definitions / "product.json").read_bytes()
        )
        print(selected)
    else:
        manifest = write_manifest(args.payload, config["productId"], args.version or "")
        if args.definitions:
            write_installer_inventory(manifest, args.definitions)


if __name__ == "__main__":
    main()
