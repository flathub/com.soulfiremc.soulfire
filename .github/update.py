"""Verify the desktop release before updating the Flatpak sources."""

import hashlib
import json
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

APP = "com.soulfiremc.soulfire"
REPO = "soulfiremc-com/SoulFireClient"
MANIFEST = Path(f"{APP}.yml")


def download(url, path):
    subprocess.run(
        ["curl", "-fsSL", "--retry", "3", "--output", str(path), url], check=True
    )


def verify_package(url, digest, arch, version):
    with tempfile.TemporaryDirectory() as folder:
        package = Path(folder) / "soulfire.deb"
        download(url, package)
        with package.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"Checksum mismatch for {arch}")
        fields = subprocess.check_output(
            ["dpkg-deb", "--show", "--showformat=${Package} ${Version} ${Architecture}", package],
            text=True,
        )
        if fields != f"soulfire {version} {arch}":
            raise ValueError(f"Unexpected {arch} package metadata: {fields}")


def replace_source(text, suffix, url, digest):
    updated, count = re.subn(
        rf"(?m)^( +url: )\S+{re.escape(suffix)}\n( +sha256: )[0-9a-f]{{64}}$",
        lambda match: f"{match[1]}{url}\n{match[2]}{digest}",
        text,
    )
    if count != 1:
        raise ValueError(f"Expected one manifest source for {suffix}, found {count}")
    return updated


def update(text, release):
    version = release["tag_name"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) or release["prerelease"] or release["draft"]:
        raise ValueError("Expected a published stable desktop version")

    pending = []
    for arch in ("amd64", "arm64"):
        name = f"SoulFire-{version}-{arch}.deb"
        url = f"https://github.com/{REPO}/releases/download/{version}/{name}"
        assets = [asset for asset in release["assets"] if asset["name"] == name]
        if len(assets) != 1 or assets[0]["size"] <= 0 or assets[0]["browser_download_url"] != url:
            raise ValueError(f"Missing or invalid release asset: {name}")
        digest = assets[0].get("digest") or ""
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            raise ValueError(f"Missing SHA-256 for {name}")
        digest = digest.removeprefix("sha256:")
        updated = replace_source(text, f"-{arch}.deb", url, digest)
        if updated != text:
            pending.append((url, digest, arch, version))
        text = updated

    filename = f"{APP}.metainfo.xml"
    url = f"https://raw.githubusercontent.com/{REPO}/{version}/{filename}"
    with tempfile.TemporaryDirectory() as folder:
        metadata = Path(folder) / filename
        download(url, metadata)
        data = metadata.read_bytes()
    app = ET.fromstring(data)
    latest = app.find("releases/release")
    if app.findtext("id") != APP or latest is None or latest.get("version") != version:
        raise ValueError(f"AppStream metadata does not describe {APP} {version}")
    text = replace_source(text, filename, url, hashlib.sha256(data).hexdigest())

    for package in pending:
        verify_package(*package)
    return text


if __name__ == "__main__":
    release = json.load(sys.stdin)
    original = MANIFEST.read_text()
    updated = update(original, release)
    if updated != original:
        MANIFEST.write_text(updated)
        print(f"version={release['tag_name']}")
