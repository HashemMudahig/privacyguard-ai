import logging

from fastapi.testclient import TestClient

from privacyguard.platform.app import create_app
from privacyguard.platform.models import AuditRun
from privacyguard.platform.service import AuditOutcome


class SyntheticAuditRunner:
    def run(self, audit_request) -> AuditOutcome:
        return AuditOutcome(
            status="INCOMPLETE",
            step_count=2,
            evidence_ids=("synthetic-evidence-1",),
            summary="synthetic test outcome",
        )


class FailingAuditRunner:
    def run(self, audit_request) -> AuditOutcome:
        raise RuntimeError("audit runner is not configured")


def _request_payload(request_id: str = "REQ-0001") -> dict[str, str]:
    return {
        "request_id": request_id,
        "email": "ava@example.com",
        "audit_at": "2026-03-10T00:00:00Z",
        "request_text": "Delete my account",
    }


def test_health_live_and_ready() -> None:
    with TestClient(create_app("sqlite:///:memory:")) as client:
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").status_code == 200


def test_workspace_and_audit_request_flow() -> None:
    app = create_app("sqlite:///:memory:", audit_runner=SyntheticAuditRunner())
    with TestClient(app) as client:
        create = client.post(
            "/api/v1/workspaces",
            json={"id": "w1", "name": "SmartShop"},
        )
        assert create.status_code == 201
        request_response = client.post(
            "/api/v1/audit-requests?workspace_id=w1",
            json=_request_payload(),
        )
        assert request_response.status_code == 201
        request_body = request_response.json()
        assert request_body["request_id"] == "REQ-0001"

        run_response = client.post(
            f"/api/v1/audit-requests/{request_body['id']}/runs"
        )
        assert run_response.status_code == 201
        run_body = run_response.json()
        assert run_body["status"] == "COMPLETED"
        assert run_body["verification_status"] == "INCOMPLETE"

        listed = client.get(
            "/api/v1/audit-runs",
            params={"audit_request_id": request_body["id"]},
        )
        assert listed.status_code == 200
        assert len(listed.json()) == 1

        session = app.state.platform_db.session()
        try:
            persisted = session.get(AuditRun, run_body["id"])
            assert persisted is not None
            assert len(persisted.evidence_records) == 1
            assert len(persisted.tasks) == 1
            assert persisted.tasks[0].status == "COMPLETED"
        finally:
            session.close()


def test_unconfigured_runner_fails_without_fabricating_verification() -> None:
    app = create_app("sqlite:///:memory:", audit_runner=FailingAuditRunner())
    with TestClient(app) as client:
        client.post("/api/v1/workspaces", json={"id": "w1", "name": "Test"})
        request_body = client.post(
            "/api/v1/audit-requests?workspace_id=w1",
            json=_request_payload(),
        ).json()
        response = client.post(
            f"/api/v1/audit-requests/{request_body['id']}/runs"
        )
        assert response.status_code == 500
        assert response.json() == {"detail": "audit execution failed"}

        session = app.state.platform_db.session()
        try:
            run = session.query(AuditRun).one()
            assert run.status == "FAILED"
            assert run.verification_status is None
            assert run.tasks[0].status == "FAILED"
        finally:
            session.close()


def test_duplicate_identifiers_return_409_and_rollback() -> None:
    app = create_app("sqlite:///:memory:", audit_runner=SyntheticAuditRunner())
    with TestClient(app) as client:
        payload = {"id": "w1", "name": "Original"}
        assert client.post("/api/v1/workspaces", json=payload).status_code == 201
        duplicate = client.post(
            "/api/v1/workspaces",
            json={"id": "w1", "name": "Duplicate"},
        )
        assert duplicate.status_code == 409
        assert duplicate.json() == {"detail": "conflicting identifier"}

        request_payload = _request_payload()
        assert client.post(
            "/api/v1/audit-requests?workspace_id=w1",
            json=request_payload,
        ).status_code == 201
        duplicate_request = client.post(
            "/api/v1/audit-requests?workspace_id=w1",
            json=request_payload,
        )
        assert duplicate_request.status_code == 409
        listed = client.get("/api/v1/audit-requests", params={"workspace_id": "w1"})
        assert len(listed.json()) == 1


def test_missing_workspace_returns_404() -> None:
    with TestClient(
        create_app("sqlite:///:memory:", audit_runner=SyntheticAuditRunner())
    ) as client:
        response = client.post(
            "/api/v1/audit-requests?workspace_id=missing",
            json=_request_payload("REQ-0002"),
        )
        assert response.status_code == 404


def test_database_connectivity_failure_returns_503() -> None:
    app = create_app(
        "postgresql+psycopg://unavailable@127.0.0.1:1/privacyguard_platform"
        "?connect_timeout=1",
        audit_runner=SyntheticAuditRunner(),
    )
    with TestClient(app) as client:
        assert client.get("/health/live").status_code == 200
        response = client.get("/health/ready")
        assert response.status_code == 503
        assert response.json() == {"detail": "database unavailable"}


def test_trigger_run_logs_exception_without_leaking_sensitive_data(caplog) -> None:
    app = create_app("sqlite:///:memory:", audit_runner=FailingAuditRunner())
    with TestClient(app) as client:
        client.post("/api/v1/workspaces", json={"id": "w1", "name": "Test"})
        payload = _request_payload("REQ-LOG-500")
        request_body = client.post(
            "/api/v1/audit-requests?workspace_id=w1",
            json=payload,
        ).json()
        audit_request_id = request_body["id"]

        with caplog.at_level(logging.ERROR, logger="privacyguard.platform.app"):
            first = client.post(f"/api/v1/audit-requests/{audit_request_id}/runs")
            second = client.post(f"/api/v1/audit-requests/{audit_request_id}/runs")

        for response in (first, second):
            assert response.status_code == 500
            assert response.json() == {"detail": "audit execution failed"}
            assert payload["email"] not in response.text
            assert payload["request_text"] not in response.text
            assert "sqlite:///:memory:" not in response.text

        assert f"audit_request_id={audit_request_id}" in caplog.text
        assert "RuntimeError: audit runner is not configured" in caplog.text
        assert "Traceback" in caplog.text
        assert payload["email"] not in caplog.text
        assert payload["request_text"] not in caplog.text
        assert "sqlite:///:memory:" not in caplog.text

        session = app.state.platform_db.session()
        try:
            runs = (
                session.query(AuditRun)
                .filter(AuditRun.audit_request_id == audit_request_id)
                .all()
            )
            assert len(runs) == 2
            assert all(run.status == "FAILED" for run in runs)
            assert all(run.step_count == 0 for run in runs)
            assert all(run.verification_status is None for run in runs)
        finally:
            session.close()


def test_workspace_run_evidence_and_task_read_endpoints_and_validation(tmp_path) -> None:
    app = create_app("sqlite:///:memory:", audit_runner=SyntheticAuditRunner())
    with TestClient(app) as client:
        assert client.post("/api/v1/workspaces", json={"id": "   ", "name": "Bad"}).status_code == 422
        assert client.post("/api/v1/workspaces", json={"id": "w1", "name": "Workspace 1"}).status_code == 201
        assert client.post(
            "/api/v1/audit-requests?workspace_id=w1",
            json={
                "request_id": "REQ-BAD-EMAIL",
                "email": "not-an-email",
                "audit_at": "2026-03-10T00:00:00Z",
                "request_text": "Delete my account",
            },
        ).status_code == 422

        workspaces = client.get("/api/v1/workspaces?limit=10&offset=0")
        assert workspaces.status_code == 200
        assert [w["id"] for w in workspaces.json()] == ["w1"]
        assert client.get("/api/v1/workspaces/w1").status_code == 200
        assert client.get("/api/v1/workspaces/missing").status_code == 404

        req = client.post(
            "/api/v1/audit-requests?workspace_id=w1",
            json=_request_payload("REQ-READ-1"),
        ).json()
        run = client.post(f"/api/v1/audit-requests/{req['id']}/runs").json()
        assert run["status"] == "COMPLETED"

        runs = client.get("/api/v1/audit-runs?status=COMPLETED&limit=10&offset=0")
        assert runs.status_code == 200
        assert len(runs.json()) == 1

        ev = client.get(f"/api/v1/audit-runs/{run['id']}/evidence")
        assert ev.status_code == 200
        assert len(ev.json()) == 1

        tasks = client.get(f"/api/v1/audit-runs/{run['id']}/tasks")
        assert tasks.status_code == 200
        assert len(tasks.json()) == 1
        assert tasks.json()[0]["status"] == "COMPLETED"

        assert client.get("/api/v1/audit-runs/missing/evidence").status_code == 404
        assert client.get("/api/v1/audit-runs/missing/tasks").status_code == 404

    broken_app = create_app("sqlite:///:memory:", dataset_dir=tmp_path / "missing_dataset")
    with TestClient(broken_app) as broken_client:
        ready = broken_client.get("/health/ready")
        assert ready.status_code == 503
        assert ready.json() == {"detail": "audit engine unavailable"}
