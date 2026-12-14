"""Narrow search provider interface; retrieval/import is a separate authorization."""

from typing import Protocol

from ..asset_contracts import AssetCandidate, AssetSpec


class AssetSearchProvider(Protocol):
    name: str

    def search_assets(self, spec: AssetSpec, limit: int) -> list[AssetCandidate]: ...
