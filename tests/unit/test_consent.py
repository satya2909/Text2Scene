from dataclasses import replace

from scenecheck import consent
from scenecheck.contracts import AuditReport


def test_report_requires_current_hosted_run():
    local = consent.begin_run("local", [])
    report = AuditReport(local.run_id, None, "revision", [])
    assert not consent.authorize_report(local, report)
    hosted = consent.begin_run("hosted", [])
    assert not consent.authorize_report(hosted, report)
    current = replace(report, run_id=hosted.run_id)
    assert consent.authorize_report(hosted, current)
    consent.end_run()
    assert not consent.authorize_report(hosted, current)


def test_save_approval_matches_run_plan_and_destination(tmp_path):
    run = consent.begin_run("local", [])
    digest = "a" * 64
    path = str(tmp_path / "approved.blend")
    grant = consent.approve_save(run.run_id, digest, path)
    assert consent.authorize_save(grant, run.run_id, digest, path)
    assert not consent.authorize_save(grant, run.run_id, "b" * 64, path)
    assert not consent.authorize_save(grant, run.run_id, digest, str(tmp_path / "other.blend"))
    assert not consent.authorize_save(grant, "another", digest, path)
    consent.begin_run("local", [])
    assert not consent.authorize_save(grant, run.run_id, digest, path)
