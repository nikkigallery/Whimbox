"""Build a local test wheel from the current Whimbox sources.

Why this exists: setuptools' build_wheel takes many minutes on this checkout,
so we reuse the newest official wheel as the asset baseline (guaranteeing no
resource is accidentally dropped), overlay every current source file, append
new modules, swap only the version in dist-info, and rebuild RECORD.

Version note: upstream shipped 3.2.1 for real, so the local test build uses
3.2.2. A PEP 440 local suffix (``3.2.1+pr1``) would NOT work here: the App
compares versions with semver, which ignores ``+build`` metadata and would
treat it as equal to the official 3.2.1.

Run with the App's embedded Python:
    E:\\GameSoft\\whimbox_app\\python-embedded\\python.exe build_test_wheel.py
"""
from __future__ import annotations

import base64
import hashlib
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DOWNLOAD_DIR = Path("I:/Projects/Individual/whimbox_auto_download/downloads")
OUT_DIR = ROOT / "output" / "wheels"
VERSION = "3.2.2"


def _version_tuple(name: str) -> tuple[int, ...]:
    match = re.search(r"whimbox-(\d+(?:\.\d+)*)-", name)
    if not match:
        return ()
    return tuple(int(part) for part in match.group(1).split("."))


def pick_official_wheel() -> tuple[Path, str]:
    """Newest official wheel in the download dir (baseline for assets)."""
    candidates = [p for p in DOWNLOAD_DIR.glob("whimbox-*.whl") if _version_tuple(p.name)]
    if not candidates:
        raise SystemExit(f"no official wheel found in: {DOWNLOAD_DIR}")
    newest = max(candidates, key=lambda item: _version_tuple(item.name))
    version = newest.name[len("whimbox-") :].split("-py3-none-any.whl")[0]
    return newest, version

# Same list as pyproject.toml [tool.setuptools.exclude-package-data].
EXCLUDED_MAPS = {
    "whimbox/assets/imgs/Maps/w01_v11.png",
    "whimbox/assets/imgs/Maps/w01_v12.png",
    "whimbox/assets/imgs/Maps/w14000000_v2.png",
    "whimbox/assets/imgs/Maps/w8000001_v1.png",
    "whimbox/assets/imgs/Maps/w4020034.png",
}
DATA_SUFFIXES = {".json", ".txt", ".yaml", ".yml", ".md", ".ico", ".png", ".jpg"}


def record_hash(data: bytes) -> tuple[str, int]:
    encoded = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=")
    return f"sha256={encoded.decode('ascii')}", len(data)


def main() -> None:
    official, official_version = pick_official_wheel()
    old_info = f"whimbox-{official_version}.dist-info"
    new_info = f"whimbox-{VERSION}.dist-info"
    out = OUT_DIR / f"whimbox-{VERSION}-py3-none-any.whl"
    print(f"baseline: {official.name} -> {VERSION}")

    entries: dict[str, bytes] = {}
    with zipfile.ZipFile(official) as archive:
        for info in archive.infolist():
            if info.is_dir() or not info.filename.startswith("whimbox/"):
                continue
            # Current sources always win; official bytes survive only for
            # resources that no longer exist locally.
            source = ROOT / info.filename
            entries[info.filename] = (
                source.read_bytes() if source.is_file() else archive.read(info)
            )

    # Overlay current sources and append new modules / package data.
    for path in (ROOT / "whimbox").rglob("*"):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        rel = path.relative_to(ROOT).as_posix()
        suffix = path.suffix.lower()
        is_code = suffix == ".py"
        is_data = suffix in DATA_SUFFIXES or (
            rel.startswith("whimbox/assets/sounds/") and suffix == ".mp3"
        )
        if not (is_code or is_data) or rel in EXCLUDED_MAPS:
            continue
        entries[rel] = path.read_bytes()

    with zipfile.ZipFile(official) as archive:
        metadata = archive.read(f"{old_info}/METADATA").decode("utf-8")
        wheel_meta = archive.read(f"{old_info}/WHEEL")
        entry_points = archive.read(f"{old_info}/entry_points.txt")
        top_level = archive.read(f"{old_info}/top_level.txt")
    # Official METADATA uses CRLF; replace only the real Version line
    # (not "Metadata-Version") while preserving its line ending.
    metadata_lines = metadata.splitlines(keepends=True)
    for index, line in enumerate(metadata_lines):
        if line.startswith("Version:"):
            ending = "\r\n" if line.endswith("\r\n") else "\n"
            metadata_lines[index] = f"Version: {VERSION}{ending}"
            break
    else:
        raise SystemExit("unexpected official METADATA version header")
    metadata = "".join(metadata_lines)

    files = dict(entries)
    files[f"{new_info}/METADATA"] = metadata.encode("utf-8")
    files[f"{new_info}/WHEEL"] = wheel_meta
    files[f"{new_info}/entry_points.txt"] = entry_points
    files[f"{new_info}/top_level.txt"] = top_level

    record_lines = []
    for name in sorted(files):
        digest, size = record_hash(files[name])
        record_lines.append(f"{name},{digest},{size}")
    record_lines.append(f"{new_info}/RECORD,,")
    files[f"{new_info}/RECORD"] = ("\n".join(record_lines) + "\n").encode("utf-8")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name in sorted(files):
            archive.writestr(name, files[name])

    print(f"built: {out}")
    print(f"size: {out.stat().st_size} bytes, {len(files)} files")


if __name__ == "__main__":
    main()
