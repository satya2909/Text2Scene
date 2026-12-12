from urllib.parse import urlparse
import asyncio

from scenecheck.asset_contracts import AssetSpec
from scenecheck.providers.polyhaven import PolyHavenProvider
from scenecheck import mcp_server


def test_search_is_bounded_and_does_not_fetch_asset_bytes():
    requests = []

    def get_json(url, headers):
        requests.append((url, headers))
        path = urlparse(url).path
        if path == "/search":
            return {"results": [{"slug": "rock_a", "score": .7},
                                {"slug": "rock_b", "score": .6},
                                {"slug": "rock_c", "score": .5}]}
        if path == "/info/rock_a":
            return {"name": "Mossy Rock A", "description": "realistic rock",
                    "tags": ["rock", "moss"], "type": 2, "date_published": 1,
                    "dimensions": [1000, 1000, 1000]}
        if path == "/info/rock_b":
            return {"name": "Mossy Rock B", "tags": ["rock"], "type": 2,
                    "date_published": 1}
        raise AssertionError(f"unexpected request: {url}")

    result = PolyHavenProvider(get_json=get_json).search_assets(
        AssetSpec("mossy rock", "realistic", (1, 1, 1), None), 2)
    assert len(result) == 2
    assert result[0].source_url == "https://polyhaven.com/a/rock_a"
    assert result[0].usage_terms == "CC0"
    assert result[0].attribution_requirements == "None for the asset"
    assert result[0].format == "unverified"
    assert result[0].dimensions == (1.0, 1.0, 1.0)
    assert result[0].ranking_reason
    assert all("SceneCheck/" in headers["User-Agent"] for _, headers in requests)
    assert all(not urlparse(url).path.startswith("/files") for url, _ in requests)
    assert all("dl.polyhaven.org" not in url for url, _ in requests)


def test_missing_metadata_is_ineligible():
    def get_json(url, headers):
        if urlparse(url).path == "/search":
            return {"results": [{"slug": "rock_a", "score": .7}]}
        return {"name": "Rock", "type": 2}

    result = PolyHavenProvider(get_json=get_json).search_assets(
        AssetSpec("rock", "realistic", (1, 1, 1), None), 1)
    assert result[0].eligibility == "unresolved_terms"


def test_mcp_result_displays_api_credit_separately_from_asset_terms(monkeypatch):
    monkeypatch.setattr(mcp_server, "search_polyhaven", lambda spec, limit: [])
    result = asyncio.run(mcp_server.search_assets("rock", "realistic", [1, 1, 1]))
    assert result["api_credit"] == "Powered by Poly Haven"
    assert "CC0" in result["asset_license_note"]
