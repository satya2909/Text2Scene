"""Bounded transfer of a provider-hosted generated GLB into a run directory."""

from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

MAX_ASSET_BYTES = 64 * 1024 * 1024


def download_glb(url: str, path: Path, limit: int = MAX_ASSET_BYTES) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != "assets.meshy.ai" or not parsed.path.endswith(".glb"):
        raise ValueError("Untrusted generated asset URL")
    if not 0 < limit <= MAX_ASSET_BYTES:
        raise ValueError("Invalid transfer limit")
    request = Request(url, headers={"User-Agent": "SceneCheck/0.1"})
    with urlopen(request, timeout=30) as response:
        if urlparse(response.url).hostname != "assets.meshy.ai":
            raise ValueError("Generated asset redirect left Meshy")
        data = response.read(limit + 1)
    if len(data) > limit or len(data) < 12 or data[:4] != b"glTF":
        raise ValueError("Generated GLB missing or invalid")
    with path.open("xb") as target:
        target.write(data)
