"""Bounded transfer of a provider-hosted generated GLB into a run directory."""

from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, build_opener, HTTPRedirectHandler

MAX_ASSET_BYTES = 64 * 1024 * 1024


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


_opener = build_opener(_NoRedirect)


def _open_no_redirect(request, timeout):
    try:
        return _opener.open(request, timeout=timeout)
    except Exception as error:
        if getattr(error, "code", None) in (301, 302, 303, 307, 308):
            return error
        raise ValueError("Generated asset transfer failed") from None


def _allowed(url):
    parsed = urlparse(url)
    try:
        return (parsed.scheme == "https" and parsed.hostname == "assets.meshy.ai"
                and parsed.port in (None, 443) and parsed.username is None and parsed.password is None)
    except ValueError:
        return False


def checked_run_directory(root: Path, directory: Path) -> Path:
    """Allow an assets child only under the approved run, with no link traversal."""
    root = Path(root).absolute()
    directory = Path(directory).absolute()
    if ".." in root.parts or ".." in directory.parts:
        raise ValueError("Asset destination escapes the run")
    if directory != root and root not in directory.parents:
        raise ValueError("Asset destination escapes the run")
    if directory.resolve(strict=False) != root.resolve(strict=False) and root.resolve(strict=False) not in directory.resolve(strict=False).parents:
        raise ValueError("Asset destination escapes the run")
    if not root.is_dir() or root.is_symlink():
        raise ValueError("Run directory is unavailable or linked")
    part = root
    for segment in directory.relative_to(root).parts:
        part = part / segment
        if part.is_symlink():
            raise ValueError("Linked asset directory is not allowed")
    return directory


def download_glb(url: str, path: Path, limit: int = MAX_ASSET_BYTES) -> None:
    parsed = urlparse(url)
    if not _allowed(url) or not parsed.path.endswith(".glb"):
        raise ValueError("Untrusted generated asset URL")
    if not 0 < limit <= MAX_ASSET_BYTES:
        raise ValueError("Invalid transfer limit")
    from urllib.parse import urljoin
    for _ in range(4):
        request = Request(url, headers={"User-Agent": "SceneCheck/0.1"})
        with _open_no_redirect(request, timeout=30) as response:
            if response.status in (301, 302, 303, 307, 308):
                next_url = urljoin(url, response.headers.get("Location", ""))
                if not _allowed(next_url):
                    raise ValueError("Generated asset redirect left Meshy")
                url = next_url
                continue
            data = response.read(limit + 1)
            break
    else:
        raise ValueError("Too many generated asset redirects")
    if len(data) > limit or len(data) < 12 or data[:4] != b"glTF":
        raise ValueError("Generated GLB missing or invalid")
    with path.open("xb") as target:
        target.write(data)
