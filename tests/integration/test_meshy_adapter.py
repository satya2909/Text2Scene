import json
import pytest

from scenecheck.asset_contracts import AssetSpec
from scenecheck import consent
from scenecheck.providers.meshy import MeshyProvider, spec_digest


def test_meshy_lifecycle_and_redaction(tmp_path):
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
