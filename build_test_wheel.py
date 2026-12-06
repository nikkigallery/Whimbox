"""Build a local test wheel (3.2.1) from the current Whimbox sources.

Why this exists: setuptools' build_wheel takes many minutes on this checkout,
so we reuse the official 3.2.0 wheel as the asset baseline (guaranteeing no
resource is accidentally dropped), overlay every current source file, append
new modules, swap only the version in dist-info, and rebuild RECORD.

Run with the App's embedded Python:
    E:\\GameSoft\\whimbox_app\\python-embedded\\python.exe build_test_wheel.py
"""
from __future__ import annotations

import base64
import hashlib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OFFICIAL = Path(
    "I:/Projects/Individual/whimbox_auto_download/downloads/"
    "whimbox-3.2.0-py3-none-any.whl"
)
OUT_DIR = ROOT / "output" / "wheels"
VERSION = "3.2.1"
OLD_INFO = "whimbox-3.2.0.dist-info"
NEW_INFO = f"whimbox-{VERSION}.dist-info"
OUT = OUT_DIR / f"whimbox-{VERSION}-py3-none-any.whl"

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
    if not OFFICIAL.is_file():
        raise SystemExit(f"official wheel not found: {OFFICIAL}")

    entries: dict[str, bytes] = {}
    with zipfile.ZipFile(OFFICIAL) as archive:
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

    with zipfile.ZipFile(OFFICIAL) as archive:
        metadata = archive.read(f"{OLD_INFO}/METADATA").decode("utf-8")
        wheel_meta = archive.read(f"{OLD_INFO}/WHEEL")
        entry_points = archive.read(f"{OLD_INFO}/entry_points.txt")
        top_level = archive.read(f"{OLD_INFO}/top_level.txt")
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
    files[f"{NEW_INFO}/METADATA"] = metadata.encode("utf-8")
    files[f"{NEW_INFO}/WHEEL"] = wheel_meta
    files[f"{NEW_INFO}/entry_points.txt"] = entry_points
    files[f"{NEW_INFO}/top_level.txt"] = top_level

    record_lines = []
    for name in sorted(files):
        digest, size = record_hash(files[name])
        record_lines.append(f"{name},{digest},{size}")
    record_lines.append(f"{NEW_INFO}/RECORD,,")
    files[f"{NEW_INFO}/RECORD"] = ("\n".join(record_lines) + "\n").encode("utf-8")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name in sorted(files):
            archive.writestr(name, files[name])

    print(f"built: {OUT}")
    print(f"size: {OUT.stat().st_size} bytes, {len(files)} files")


if __name__ == "__main__":
    main()
