from scenecheck.asset_contracts import AssetCandidate, AssetSpec, eligibility_state, eligible, rank_candidates


def candidate(name, terms="CC0", style="realistic"):
    return AssetCandidate(provider="test", asset_id=name, name=name,
                          source_url=f"https://example.org/{name}", usage_terms=terms,
                          attribution_requirements="None", format="glb", style=style)


def test_missing_and_incompatible_terms_never_auto_select():
    assert not eligible(candidate("missing", None), "commercial scene")
    assert not eligible(candidate("incompatible", "non-commercial only"), "commercial scene")
    assert eligibility_state(candidate("missing", None), None) == "unresolved_terms"
    assert eligibility_state(candidate("incompatible", "non-commercial only"), "commercial scene") == "incompatible_terms"


def test_unknown_use_is_visible_and_cc0_can_be_selected():
    assert eligibility_state(candidate("restricted", "personal use only"), None) == "unresolved_use"
    assert not eligible(candidate("restricted", "personal use only"), None)
    assert eligible(candidate("open"), None)


def test_compatible_candidate_ranks_above_style_mismatch():
    spec = AssetSpec("rock", "realistic", (1.0, 1.0, 1.0), None)
    good = candidate("good")
    bad = candidate("bad", style="cartoon")
    ranked = rank_candidates([bad, good], spec)
    assert [item.asset_id for item in ranked] == ["good", "bad"]
    assert ranked[0].ranking_reason


def test_dimensions_break_ties_when_known():
    spec = AssetSpec("rock", "realistic", (1.0, 1.0, 1.0), None)
    close = candidate("close")
    far = candidate("far")
    from dataclasses import replace
    ranked = rank_candidates([replace(far, dimensions=(10, 10, 10)),
                              replace(close, dimensions=(1, 1, 1))], spec)
    assert ranked[0].asset_id == "close"
    assert "size" in ranked[0].ranking_reason
