import json
import pytest
import logging
import asyncio
from pathlib import Path
from datetime import datetime, timezone
from scenecheck.contracts import AuditReport, report_to_json

from scenecheck.asset_contracts import AssetSpec
from scenecheck import consent
from scenecheck.providers.meshy import MeshyProvider, GenerationJob, spec_digest
from scenecheck import mcp_server


def test_mcp_download_records_verified_meshy_metadata(tmp_path, monkeypatch):
    spec = AssetSpec("cube", "plain", (1, 1, 1), "local scene")
    provider = MeshyProvider(request=lambda method, path, payload, key: {
        "id": "mock-job", "status": "SUCCEEDED", "consumed_credits": 24,
        "output": {"model_urls": {"glb": "https://assets.meshy.ai/mock.glb"}}},
        api_key=lambda: "fixture", download=lambda url, path, limit: path.write_bytes(b"glTF" + b"\x00" * 16))
    provider._jobs["mock-job"] = (GenerationJob("mock-job", "Meshy", spec_digest(spec), 30, "credits"), spec)
    monkeypatch.setattr(mcp_server, "_generation_provider", provider)
    calls = []
    async def bridge(operation, arguments):
        calls.append((operation, arguments))
        if operation == "consume_asset_download":
            return {"result": {"run_root": str(tmp_path), "directory": str(tmp_path / "assets"),
                               "download_nonce": "ticket"}}
        assert operation == "record_generated_download" and arguments["download_nonce"] == "ticket"
        record = arguments["asset"]
        assert record["job_id"] == "mock-job" and record["prompt"] == "plain cube"
        assert record["estimated_cost"] == 30 and record["actual_cost"] == 24
        assert Path(record["path"]).is_file()
        return {"result": {"job_id": record["job_id"], "sha256": record["sha256"]}}
    monkeypatch.setattr(mcp_server, "_call", bridge)
    result = asyncio.run(mcp_server.download_generation("mock-job"))
    assert [operation for operation, _ in calls] == ["consume_asset_download", "record_generated_download"]
    assert result["prompt"] == "plain cube" and result["actual_cost"] == 24


def test_meshy_lifecycle_and_redaction(tmp_path, caplog):
    requests = []
    replies = iter([
        {"id": "task-1", "status": "PENDING"},
        {"id": "task-1", "status": "IN_PROGRESS", "progress": 45},
        {"id": "task-1", "status": "SUCCEEDED", "consumed_credits": 30,
         "output": {"model_urls": {"glb": "https://assets.meshy.ai/model.glb?token=private"}}},
        {"id": "task-1", "status": "SUCCEEDED", "consumed_credits": 30,
         "output": {"model_urls": {"glb": "https://assets.meshy.ai/model.glb?token=private"}}},
    ])
    def request(method, path, payload, key):
        requests.append((method, path, payload, key))
        return next(replies)
    spec = AssetSpec("chair", "hand painted", (1, 1, 1))
    run = consent.begin_run("local", [])
    grant = consent.approve_generation(run.run_id, spec_digest(spec), 30, "credits")
    provider = MeshyProvider(request=request, api_key=lambda: "top-secret",
                             download=lambda url, path, limit: path.write_bytes(b"glTF" + b"\x00" * 16))
    with caplog.at_level(logging.DEBUG):
        job = provider.submit_generation(spec, grant)
    assert requests[0][0:2] == ("POST", "/openapi/v2/text-to-3d")
    assert "mode" not in requests[0][2]
    assert provider.poll_generation(job.job_id).state == "in_progress"
    status = provider.poll_generation(job.job_id)
    assert status.state == "succeeded" and status.actual_cost == 30
    asset = provider.download_generation(job.job_id, tmp_path)
    assert asset.sha256 and asset.path.exists()
    serialized = json.dumps([job.__dict__, status.__dict__, asset.__dict__], default=str)
    assert "top-secret" not in serialized and "token=private" not in serialized
    report_json = report_to_json(AuditReport("run", None, "revision", [], inventory={"generation": status.__dict__}))
    assert "top-secret" not in report_json and "top-secret" not in caplog.text
    consent.end_run()


def test_failed_and_timeout_are_not_success(tmp_path):
    spec = AssetSpec("chair", "", (1, 1, 1))
    run = consent.begin_run("local", [])
    grant = consent.approve_generation(run.run_id, spec_digest(spec), 30, "credits")
    def failed(method, path, payload, key):
        if method == "POST":
            return {"id": "failed-task"}
        return {"id": "failed-task", "status": "FAILED", "task_error": {"message": "secret"}}
    provider = MeshyProvider(request=failed, api_key=lambda: "secret")
    provider.submit_generation(spec, grant)
    status = provider.poll_generation("failed-task")
    assert status.state == "failed" and "secret" not in json.dumps(status.__dict__)
    with pytest.raises(ValueError):
        provider.download_generation("failed-task", tmp_path)
    provider._request = lambda *args: (_ for _ in ()).throw(TimeoutError())
    with pytest.raises(TimeoutError):
        provider.poll_generation("failed-task")
    consent.end_run()


def test_cancel_only_pending_task():
    spec = AssetSpec("chair", "", (1, 1, 1))
    run = consent.begin_run("local", [])
    grant = consent.approve_generation(run.run_id, spec_digest(spec), 30, "credits")
    methods = []
    def request(method, path, payload, key):
        methods.append(method)
        if method == "POST":
            return {"id": "task-2"}
        if method == "GET":
            return {"id": "task-2", "status": "PENDING" if methods.count("GET") == 1 else "IN_PROGRESS"}
        return {}
    provider = MeshyProvider(request=request, api_key=lambda: "secret")
    provider.submit_generation(spec, grant)
    assert provider.cancel_generation("task-2").state == "cancelled"
    assert provider.cancel_generation("task-2").state == "in_progress"
    assert methods == ["POST", "GET", "DELETE", "GET"]
    consent.end_run()


def test_persisted_job_and_unknown_outcome_recovery(tmp_path, caplog):
    spec = AssetSpec("chair", "painted", (1, 1, 1))
    store = tmp_path / "jobs.json"
    run = consent.begin_run("local", [])
    grant = consent.approve_generation(run.run_id, spec_digest(spec), 30, "credits")
    provider = MeshyProvider(request=lambda *args: {"id": "task-3"}, api_key=lambda: "top-secret", store_path=store)
    provider.submit_generation(spec, grant)
    assert "top-secret" not in store.read_text()
    restarted = MeshyProvider(request=lambda *args: {"id": "task-3", "status": "SUCCEEDED"},
                              api_key=lambda: "top-secret", store_path=store)
    assert restarted.poll_generation("task-3").state == "succeeded"
    assert restarted.reservation_nonce("task-3") == grant.nonce
    grant2 = consent.approve_generation(run.run_id, spec_digest(spec), 30, "credits")
    created_at = int(datetime.now(timezone.utc).timestamp() * 1000) + 1000
    rows = {"data": [{"id": "task-4", "status": "PENDING", "created_at": created_at,
                      "input": {"prompt": "painted chair", "ai_model": "meshy-7.5",
                                "texture_model": "meshy-7"}}]}
    def ambiguous(method, path, payload, key):
        if method == "POST":
            raise TimeoutError("top-secret")
        if "?" in path:
            return rows
        return {"id": "task-4", "input": {"prompt": "painted chair", "ai_model": "meshy-7.5",
                                          "texture_model": "meshy-7"},
                "created_at": created_at, "status": "PENDING"}
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(ValueError, match="outcome unknown; do not resubmit"):
            MeshyProvider(request=ambiguous, api_key=lambda: "top-secret", store_path=store).submit_generation(spec, grant2)
    recovered = MeshyProvider(request=ambiguous, api_key=lambda: "top-secret", store_path=store)
    assert recovered.has_unknown(spec_digest(spec))
    candidate = recovered.recovery_candidates()[0]
    assert {key: candidate[key] for key in ("job_id", "state", "association", "possible_intents")} == {
        "job_id": "task-4", "state": "PENDING", "association": "unresolved", "possible_intents": 1}
    with pytest.raises(ValueError, match="manual account review"):
        recovered.recover_generation("task-4")
    assert recovered.reservation_nonce("task-4") is None
    assert recovered.has_unknown(spec_digest(spec))
    assert "top-secret" not in caplog.text and "top-secret" not in store.read_text()
    consent.end_run()


def test_same_prompt_unknown_intents_never_bind_wrong_digest_or_reservation(tmp_path):
    store = tmp_path / "jobs.json"
    spec_a = AssetSpec("chair", "painted", (1, 1, 1), "game")
    spec_b = AssetSpec("chair", "painted", (2, 1, 1), "film")
    run = consent.begin_run("local", [])
    created_at = int(datetime.now(timezone.utc).timestamp() * 1000) + 1000
    task = {"id": "possible-task", "status": "PENDING", "created_at": created_at,
            "input": {"prompt": "painted chair", "ai_model": "meshy-7.5", "texture_model": "meshy-7"}}
    def request(method, path, payload, key):
        if method == "POST":
            raise TimeoutError("lost response")
        if "?" in path:
            return {"data": [task]}
        return task
    provider = MeshyProvider(request=request, api_key=lambda: "secret", store_path=store)
    for spec in (spec_a, spec_b):
        grant = consent.approve_generation(run.run_id, spec_digest(spec), 30, "credits")
        with pytest.raises(ValueError, match="outcome unknown"):
            provider.submit_generation(spec, grant)
    assert provider.recovery_candidates()[0]["possible_intents"] == 2
    with pytest.raises(ValueError, match="manual account review"):
        provider.recover_generation("possible-task")
    assert provider.reservation_nonce("possible-task") is None
    assert provider.has_unknown(spec_digest(spec_a)) and provider.has_unknown(spec_digest(spec_b))
    assert "possible-task" not in provider._jobs
    consent.end_run()


def test_independent_same_prompt_account_task_is_unresolved(tmp_path):
    store = tmp_path / "jobs.json"
    spec = AssetSpec("chair", "painted", (1, 1, 1))
    run = consent.begin_run("local", [])
    grant = consent.approve_generation(run.run_id, spec_digest(spec), 30, "credits")
    created_at = int(datetime.now(timezone.utc).timestamp() * 1000) + 1000
    account_task = {"id": "independent-task", "status": "SUCCEEDED", "created_at": created_at,
                    "input": {"prompt": "painted chair", "ai_model": "meshy-7.5", "texture_model": "meshy-7"}}
    def request(method, path, payload, key):
        if method == "POST":
            raise TimeoutError("unknown")
        return {"data": [account_task]} if "?" in path else account_task
    provider = MeshyProvider(request=request, api_key=lambda: "secret", store_path=store)
    with pytest.raises(ValueError, match="outcome unknown"):
        provider.submit_generation(spec, grant)
    assert provider.recovery_candidates()[0]["association"] == "unresolved"
    with pytest.raises(ValueError, match="manual account review"):
        provider.recover_generation("independent-task")
    assert provider.reservation_nonce("independent-task") is None
    consent.end_run()
