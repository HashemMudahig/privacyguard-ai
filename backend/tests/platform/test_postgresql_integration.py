"""Opt-in tests that write only synthetic records to privacyguard_platform.

Run only after read-only discovery, explicit approval, provisioning, and Alembic
migration. The fixture deletes only its UUID-namespaced synthetic workspace.
"""

from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, ProgrammingError

from privacyguard.platform.app import create_app
from privacyguard.platform.database import (
    PlatformDatabase,
    load_local_env,
    validate_database_url,
)
from privacyguard.platform.models import AuditRequest, AuditRun, Workspace
from privacyguard.platform.service import AuditOutcome

RUN_LIVE = os.getenv("PRIVACYGUARD_RUN_POSTGRES_TESTS") == "1"
pytestmark = pytest.mark.skipif(
    not RUN_LIVE,
    reason="set PRIVACYGUARD_RUN_POSTGRES_TESTS=1 for approved PostgreSQL writes",
)


class SyntheticAuditRunner:
    def run(self, audit_request) -> AuditOutcome:
        return AuditOutcome(
            status="COMPLETE",
            step_count=1,
            evidence_ids=("postgres-integration-evidence",),
        )


class IncompleteAuditRunner:
    def run(self, audit_request) -> AuditOutcome:
        return AuditOutcome(
            status="INCOMPLETE",
            step_count=1,
            evidence_ids=(),
        )


class FailingAuditRunner:
    def run(self, audit_request) -> AuditOutcome:
        raise RuntimeError("controlled integration failure")


@pytest.fixture(scope="module")
def postgres_url() -> str:
    load_local_env()
    url = os.getenv("PRIVACYGUARD_TEST_DATABASE_URL") or os.getenv(
        "PRIVACYGUARD_DATABASE_URL"
    )
    if not url:
        pytest.fail(
            "PRIVACYGUARD_TEST_DATABASE_URL or PRIVACYGUARD_DATABASE_URL is required "
            "when live tests are enabled"
        )
    validate_database_url(url)
    parsed = make_url(url)
    assert parsed.drivername.startswith("postgresql")
    assert parsed.host == "127.0.0.1"
    assert parsed.port == 5432
    assert parsed.database == "privacyguard_platform"
    assert parsed.username == "privacyguard_app"
    return url


@pytest.fixture()
def synthetic_workspace(postgres_url: str):
    workspace_id = f"pg-it-{uuid.uuid4()}"
    yield workspace_id
    database = PlatformDatabase(postgres_url)
    try:
        with database.session_factory.begin() as session:
            workspace = session.get(Workspace, workspace_id)
            if workspace is not None:
                session.delete(workspace)
    finally:
        database.dispose()


def test_postgresql_connection_and_alembic_schema(postgres_url: str) -> None:
    database = PlatformDatabase(postgres_url)
    try:
        with database.engine.connect() as connection:
            assert connection.execute(
                text("SELECT current_database()")
            ).scalar_one() == "privacyguard_platform"
            assert connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one() == "3a7c9e1d4b20"
            assert set(inspect(connection).get_table_names()).issuperset(
                {
                    "workspaces",
                    "audit_requests",
                    "audit_runs",
                    "evidence_records",
                    "audit_tasks",
                }
            )
    finally:
        database.dispose()


def test_postgresql_api_persistence_constraints_and_relationships(
    postgres_url: str,
    synthetic_workspace: str,
) -> None:
    app = create_app(postgres_url, audit_runner=SyntheticAuditRunner())
    with TestClient(app) as client:
        workspace_response = client.post(
            "/api/v1/workspaces",
            json={"id": synthetic_workspace, "name": "PostgreSQL integration"},
        )
        assert workspace_response.status_code == 201
        duplicate = client.post(
            "/api/v1/workspaces",
            json={"id": synthetic_workspace, "name": "Duplicate"},
        )
        assert duplicate.status_code == 409
        request_response = client.post(
            f"/api/v1/audit-requests?workspace_id={synthetic_workspace}",
            json={
                "request_id": "REQ-PG-INTEGRATION",
                "email": "synthetic@example.invalid",
                "audit_at": "2026-03-10T00:00:00Z",
                "request_text": "Synthetic integration request",
            },
        )
        assert request_response.status_code == 201
        request_id = request_response.json()["id"]
        run_response = client.post(f"/api/v1/audit-requests/{request_id}/runs")
        assert run_response.status_code == 201
        run_id = run_response.json()["id"]

    restarted_app = create_app(postgres_url, audit_runner=SyntheticAuditRunner())
    with TestClient(restarted_app) as restarted_client:
        assert restarted_client.get(
            f"/api/v1/audit-requests/{request_id}"
        ).status_code == 200
        persisted_run = restarted_client.get(f"/api/v1/audit-runs/{run_id}")
        assert persisted_run.status_code == 200
        assert persisted_run.json()["status"] == "COMPLETED"
        assert persisted_run.json()["verification_status"] == "COMPLETE"

    database = PlatformDatabase(postgres_url)
    try:
        session = database.session()
        try:
            run = session.get(AuditRun, run_id)
            assert run is not None
            assert len(run.evidence_records) == 1
            assert len(run.tasks) == 1
            invalid = AuditRequest(
                id=str(uuid.uuid4()),
                workspace_id="missing-workspace",
                request_id="REQ-INVALID-FK",
                email="synthetic@example.invalid",
                audit_at=run.created_at,
                request_text="Must roll back",
                created_at=run.created_at,
            )
            invalid_id = invalid.id
            session.add(invalid)
            with pytest.raises(IntegrityError):
                session.commit()
            session.rollback()
            assert session.get(AuditRequest, invalid_id) is None
        finally:
            session.close()
    finally:
        database.dispose()


def test_postgresql_health_and_runtime_role_ddl_restriction(
    postgres_url: str,
) -> None:
    app = create_app(postgres_url, audit_runner=SyntheticAuditRunner())
    with TestClient(app) as client:
        live = client.get("/health/live")
        assert live.status_code == 200
        assert live.json() == {"status": "ok"}

        ready = client.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json() == {"status": "ready"}

    database = PlatformDatabase(postgres_url)
    try:
        with database.engine.connect() as connection:
            assert connection.execute(text("SELECT current_user")).scalar_one() == "privacyguard_app"
            table_name = f"pg_it_forbidden_{uuid.uuid4().hex}"
            with pytest.raises(ProgrammingError):
                connection.execute(text(f"CREATE TABLE {table_name} (id INT)"))
            connection.rollback()
    finally:
        database.dispose()


def test_postgresql_duplicate_request_conflict_and_status_distinction(
    postgres_url: str,
    synthetic_workspace: str,
) -> None:
    incomplete_app = create_app(postgres_url, audit_runner=IncompleteAuditRunner())
    with TestClient(incomplete_app) as client:
        assert (
            client.post(
                "/api/v1/workspaces",
                json={"id": synthetic_workspace, "name": "Status distinction"},
            ).status_code
            == 201
        )
        req_payload = {
            "request_id": "REQ-PG-STATUS",
            "email": "synthetic@example.invalid",
            "audit_at": "2026-03-10T00:00:00Z",
            "request_text": "Synthetic status distinction request",
        }
        req_res = client.post(
            f"/api/v1/audit-requests?workspace_id={synthetic_workspace}",
            json=req_payload,
        )
        assert req_res.status_code == 201
        req_id = req_res.json()["id"]

        dup_res = client.post(
            f"/api/v1/audit-requests?workspace_id={synthetic_workspace}",
            json=req_payload,
        )
        assert dup_res.status_code == 409

        incomplete_run = client.post(f"/api/v1/audit-requests/{req_id}/runs")
        assert incomplete_run.status_code == 201
        assert incomplete_run.json()["status"] == "COMPLETED"
        assert incomplete_run.json()["verification_status"] == "INCOMPLETE"

    failing_app = create_app(postgres_url, audit_runner=FailingAuditRunner())
    with TestClient(failing_app) as failing_client:
        fail_res = failing_client.post(f"/api/v1/audit-requests/{req_id}/runs")
        assert fail_res.status_code == 500
        assert fail_res.json() == {"detail": "audit execution failed"}
        runs = failing_client.get(f"/api/v1/audit-runs?audit_request_id={req_id}")
        assert runs.status_code == 200
        run_list = runs.json()
        statuses = {(r["status"], r["verification_status"]) for r in run_list}
        assert ("COMPLETED", "INCOMPLETE") in statuses
        assert ("FAILED", None) in statuses
        failed_run = next(r for r in run_list if r["status"] == "FAILED")
        assert failed_run["step_count"] == 0
        assert failed_run["verification_status"] is None
        assert failed_run["error_message"] == "RuntimeError: controlled integration failure"
        assert "synthetic@example.invalid" not in (failed_run["error_message"] or "")
        assert "://" not in (failed_run["error_message"] or "")
        assert failing_client.get(f"/api/v1/audit-runs/{failed_run['id']}/evidence").json() == []
        assert failing_client.get(f"/api/v1/audit-requests/{req_id}").status_code == 200


@pytest.fixture()
def synthetic_dataset(tmp_path):
    (tmp_path / "evidence").mkdir(parents=True, exist_ok=True)
    (tmp_path / "user_identities.csv").write_text(
        "user_id,name,email,phone,email_hash,updated_at\n"
        "user_syn_1,Synthetic User,syn-user@example.invalid,+1 555 010 0001,"
        "0000000000000000000000000000000000000000000000000000000000000001,"
        "2026-01-01T00:00:00Z\n",
        encoding="utf-8",
    )
    (tmp_path / "user_audit_log.csv").write_text(
        "audit_id,user_id,event_time,field_name,old_value,new_value\n",
        encoding="utf-8",
    )
    (tmp_path / "sample_deletion_requests.csv").write_text(
        "case_id,email,requested_at,reported_status,reported_at,audit_at,request_text\n",
        encoding="utf-8",
    )
    (tmp_path / "deletion_requests.csv").write_text(
        "case_id,email,requested_at,reported_status,reported_at,audit_at,request_text\n",
        encoding="utf-8",
    )
    (tmp_path / "system_activity.csv").write_text(
        "activity_id,event_time,event_type,source_system,target_system,resource_id,reported_result,details\n",
        encoding="utf-8",
    )
    (tmp_path / "evidence_files.csv").write_text(
        "file_id,file_path,origin,captured_at\n"
        "ev_syn_1,evidence/customer_profiles.json,customer_profiles,2026-03-10T00:00:00Z\n",
        encoding="utf-8",
    )
    (tmp_path / "deletion_rules.csv").write_text(
        "rule_id,data_category,condition,required_action\n"
        "rule_01,USER_PROFILE,Always,DELETE\n",
        encoding="utf-8",
    )
    (tmp_path / "evidence" / "customer_profiles.json").write_text(
        '{\n'
        '  "captured_at": "2026-03-10T00:00:00Z",\n'
        '  "source": "account_service",\n'
        '  "collection": "customer_profiles",\n'
        '  "records": [\n'
        '    {\n'
        '      "resource_id": "profile_syn_1",\n'
        '      "user_id": "user_syn_1",\n'
        '      "email": "syn-user@example.invalid",\n'
        '      "status": "PRESENT",\n'
        '      "observed_at": "2026-03-09T12:00:00Z"\n'
        '    }\n'
        '  ]\n'
        '}\n',
        encoding="utf-8",
    )
    return tmp_path


def test_postgresql_new_read_endpoints_and_real_engine_e2e(
    postgres_url: str,
    synthetic_workspace: str,
    synthetic_dataset,
) -> None:
    app = create_app(postgres_url, dataset_dir=synthetic_dataset)
    with TestClient(app) as client:
        assert client.post(
            "/api/v1/workspaces",
            json={"id": synthetic_workspace, "name": "Real Engine PG E2E"},
        ).status_code == 201

        ws_list = client.get("/api/v1/workspaces?limit=50&offset=0")
        assert ws_list.status_code == 200
        assert any(w["id"] == synthetic_workspace for w in ws_list.json())
        assert client.get(f"/api/v1/workspaces/{synthetic_workspace}").status_code == 200

        req_res = client.post(
            f"/api/v1/audit-requests?workspace_id={synthetic_workspace}",
            json={
                "request_id": "REQ-SYN-PG-E2E",
                "email": "syn-user@example.invalid",
                "audit_at": "2026-03-10T00:00:00Z",
                "request_text": "Please delete all my personal data.",
            },
        )
        assert req_res.status_code == 201
        req_id = req_res.json()["id"]

        run_res = client.post(f"/api/v1/audit-requests/{req_id}/runs")
        assert run_res.status_code == 201
        run_data = run_res.json()
        run_id = run_data["id"]
        assert run_data["status"] == "COMPLETED"
        assert run_data["verification_status"] in {"COMPLETE", "INCOMPLETE", "NOT_APPLICABLE"}

    restarted_app = create_app(postgres_url, dataset_dir=synthetic_dataset)
    with TestClient(restarted_app) as restarted_client:
        fetched_run = restarted_client.get(f"/api/v1/audit-runs/{run_id}")
        assert fetched_run.status_code == 200
        assert fetched_run.json()["id"] == run_id

        ev_res = restarted_client.get(f"/api/v1/audit-runs/{run_id}/evidence")
        assert ev_res.status_code == 200
        evidence = ev_res.json()
        assert len(evidence) >= 1
        assert all(item["evidence_id"] for item in evidence)
        assert all(item["evidence_type"] for item in evidence)
        assert all(item["location"] for item in evidence)
        assert all(item["confidence"] is not None for item in evidence)
        assert all(item["is_direct"] is not None for item in evidence)
        assert all(item["provenance"] is not None for item in evidence)

        tasks_res = restarted_client.get(f"/api/v1/audit-runs/{run_id}/tasks")
        assert tasks_res.status_code == 200
        tasks = tasks_res.json()
        assert len(tasks) >= 2
        assert any(t["task_type"] == "audit_execution" and t["status"] == "COMPLETED" for t in tasks)
        assert any(t["step_no"] is not None and t["status"] == "PENDING" for t in tasks)
