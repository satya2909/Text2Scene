import pytest

from scenecheck.asset_contracts import AssetSpec
from scenecheck import consent
from scenecheck.providers.meshy import MeshyProvider, spec_digest


def test_grant_must_match_active_run_and_spec_and_cost():
    spec = AssetSpec("wooden chair", "painted", (1, 1, 1))
    calls = []
    provider = MeshyProvider(request=lambda *args: calls.append(args) or {"id": "task-1"}, api_key=lambda: "secret")
    with pytest.raises(ValueError):
        provider.submit_generation(spec, None)
    run = consent.begin_run("local", [])
    grant = consent.approve_generation(run.run_id, spec_digest(spec), 30, "credits")
    with pytest.raises(ValueError):
        provider.submit_generation(AssetSpec("table", "painted", (1, 1, 1)), grant)
    with pytest.raises(ValueError):
        provider.submit_generation(spec, consent.approve_generation(run.run_id, spec_digest(spec), 29, "credits"))
    with pytest.raises(ValueError):
        provider.submit_generation(spec, consent.approve_generation(run.run_id, spec_digest(spec), 30, "USD"))
    assert not calls
    grant = consent.approve_generation(run.run_id, spec_digest(spec), 30, "credits")
    assert provider.submit_generation(spec, grant).job_id == "task-1"
    with pytest.raises(ValueError):
        provider.submit_generation(spec, grant)
    assert len(calls) == 1
    consent.end_run()


def test_expired_grant_prevents_submission():
    spec = AssetSpec("chair", "", (1, 1, 1))
    run = consent.begin_run("local", [])
    grant = consent.approve_generation(run.run_id, spec_digest(spec), 30, "credits")
    consent.end_run()
    provider = MeshyProvider(request=lambda *args: pytest.fail("network called"), api_key=lambda: "secret")
    with pytest.raises(ValueError):
        provider.submit_generation(spec, grant)


def test_newest_grant_and_run_budget():
    spec = AssetSpec("chair", "", (1, 1, 1))
    run = consent.begin_run("local", [])
    consent.approve_generation(run.run_id, spec_digest(spec), 29, "credits", run_budget=60)
    corrected = consent.approve_generation(run.run_id, spec_digest(spec), 30, "credits", run_budget=60)
    assert consent.release_generation(run.run_id, spec_digest(spec), 30, "credits") == corrected
    assert consent.generation_budget()["reserved"] == 30
    consent.bind_generation_job(corrected.nonce, "task-budget")
    consent.reconcile_generation("task-budget", 25)
    assert consent.generation_budget()["reserved"] == 25
    second = consent.approve_generation(run.run_id, spec_digest(spec), 30, "credits", run_budget=60)
    consent.release_generation(run.run_id, spec_digest(spec), 30, "credits")
    assert consent.generation_budget()["reserved"] == 55
    consent.approve_generation(run.run_id, spec_digest(spec), 30, "credits", run_budget=60)
    with pytest.raises(ValueError):
        consent.release_generation(run.run_id, spec_digest(spec), 30, "credits")
    consent.end_run()
