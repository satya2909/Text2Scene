"""Poly Haven public model search. No file URLs or asset bytes are fetched here."""

from datetime import datetime, timezone
import json
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from ..asset_contracts import AssetCandidate, AssetRights, AssetSpec, rank_candidates


API = "https://api.polyhaven.com"
USER_AGENT = "SceneCheck/0.1 (Text2Scene asset search)"
API_CREDIT = "Powered by Poly Haven"
API_CREDIT_URL = "https://polyhaven.com"
MAX_RESULTS = 20


def _get_json(url: str, headers: dict[str, str]):
    request = Request(url, headers=headers)
    with urlopen(request, timeout=10) as response:
        return json.load(response)


class PolyHavenProvider:
    name = "Poly Haven"

    def __init__(self, get_json=None):
        self._get_json = get_json or _get_json

    def search_assets(self, spec: AssetSpec, limit: int) -> list[AssetCandidate]:
        if type(limit) is not int or not 1 <= limit <= MAX_RESULTS:
            raise ValueError(f"limit must be 1-{MAX_RESULTS}")
        query = spec.subject.strip().lower()
        url = API + "/search?" + urlencode({"q": query, "t": "models", "limit": limit})
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        data = self._get_json(url, headers)
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise ValueError("Poly Haven search response missing results")
        candidates = []
        for index, item in enumerate(data["results"][:limit]):
            if not isinstance(item, dict) or not isinstance(item.get("slug"), str):
                continue
            slug = item["slug"]
            if not slug or any(char not in "abcdefghijklmnopqrstuvwxyz0123456789_-" for char in slug):
                continue
            metadata = self._get_json(API + "/info/" + quote(slug), headers)
            if not isinstance(metadata, dict) or metadata.get("type") != 2:
                continue
            published = metadata.get("date_published")
            currently_published = (type(published) in (int, float) and published > 0
                                   and published <= datetime.now(timezone.utc).timestamp())
            # The official Poly Haven asset license is CC0. Require metadata that
            # identifies a published model before applying the provider-level terms.
            terms = "CC0" if currently_published else None
            tags = metadata.get("tags")
            style = " ".join(tag for tag in tags if isinstance(tag, str)) if isinstance(tags, list) else ""
            dimensions = metadata.get("dimensions")
            if not (isinstance(dimensions, list) and len(dimensions) == 3 and all(
                    isinstance(value, (int, float)) and value > 0 for value in dimensions)):
                dimensions = None
            candidates.append(AssetCandidate(
                provider=self.name, asset_id=slug, name=str(metadata.get("name") or slug),
                source_url=f"https://polyhaven.com/a/{quote(slug)}",
                usage_terms=terms, attribution_requirements="None for the asset" if terms else "Unresolved",
                format="unverified", style=style, description=str(metadata.get("description") or ""),
                dimensions=tuple(value / 1000 for value in dimensions) if dimensions else None,
                source_rank=index,
                rights=AssetRights(True, True, False) if terms else None))
        return rank_candidates(candidates, spec)[:limit]


def search_assets(spec: AssetSpec, limit: int) -> list[AssetCandidate]:
    return PolyHavenProvider().search_assets(spec, limit)
