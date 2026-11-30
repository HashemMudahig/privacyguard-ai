"""Unit and service tests for PrivacyGuardEngineAdapter and AuditExecutionService."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from privacyguard.context.models import AuditContext
from privacyguard.decision.models import AuditResult, DeletionStatus
from privacyguard.evidence.models import (
    EvidenceFormat,
    EvidenceLocation,
    EvidenceObservation,
    EvidenceProvenance,
    ObservedState,
)
from privacyguard.intent.models import IntentStatus, RequestIntent
from privacyguard.models import (
    DeletionRequest,
    IdentifierKind,
    IdentityResolution,
    ReportedStatus,
    ResolutionMethod,
    ResolutionStatus,
)
from privacyguard.planning.models import AuditStep, Operation, Phase
from privacyguard.platform.adapter import PrivacyGuardEngineAdapter
from privacyguard.platform.database import PlatformDatabase, init_test_schema
from privacyguard.platform.models import AuditRequest, AuditRun, AuditTask, EvidenceRecord, Workspace
from privacyguard.platform.repository import AuditTaskRepository, EvidenceRepository
from privacyguard.platform.service import AuditExecutionService, AuditOutcome
from privacyguard.policy.models import PolicyEvaluation
from privacyguard.state.models import ResourceKind, ResourceState


def _now() -> datetime:
    return datetime(2026, 3, 10, 12, 0, tzinfo=timezone.utc)


def _make_deletion_request(case_id: str = "case_001") -> DeletionRequest:
    now = _now()
    return DeletionRequest(
        case_id=case_id,
        email="ava@example.com",
        requested_at=now,
        reported_status=ReportedStatus.COMPLETE,
        reported_at=now,
        audit_at=now,
        request_text="Please delete all my personal data.",
    )


def _make_context_and_result(request: DeletionRequest) -> tuple[AuditContext, AuditResult]:
    obs_direct = EvidenceObservation(
        observation_id="obs-direct-1",
        file_id="ev_sql_1",
        file_path="evidence/users.sql",
        captured_at=_now(),
        observed_at=_now(),
        format=EvidenceFormat.SQL,
        system_id="core_db",
        resource_id="user_42",
        observed_state=ObservedState.PRESENT,
        provenance=EvidenceProvenance(
            file_id="ev_sql_1",
            file_path="evidence/users.sql",
            captured_at=_now(),
            source_format=EvidenceFormat.SQL,
            location=EvidenceLocation(table="users", row_number=7),
        ),
        confidence=0.95,
    )
    obs_ocr = EvidenceObservation(
        observation_id="obs-ocr-2",
        file_id="ev_png_2",
        file_path="evidence/shot.png",
        captured_at=_now(),
        observed_at=_now(),
        format=EvidenceFormat.PNG,
        system_id="support_portal",
        resource_id="ticket_9",
        observed_state=ObservedState.ACTIVE,
        provenance=EvidenceProvenance(
            file_id="ev_png_2",
            file_path="evidence/shot.png",
            captured_at=_now(),
            source_format=EvidenceFormat.PNG,
            extraction_method="windows_ocr",
            location=EvidenceLocation(line_number=2),
        ),
        confidence=0.6,
    )
    context = AuditContext(
        case_id=request.case_id,
        audit_at=request.audit_at,
        request=request,
        resolution=IdentityResolution(
            status=ResolutionStatus.RESOLVED,
            identifier=request.email,
            normalized_identifier=request.email.lower(),
            kind=IdentifierKind.EMAIL,
            method=ResolutionMethod.CURRENT_EMAIL,
            user_id="user_42",
        ),
        identity=None,
        states=(
            ResourceState(
                resource_id="user_42",
                kind=ResourceKind.RECORD,
                system_ids=("core_db",),
                state=ObservedState.PRESENT,
                confidence=0.95,
                verified=True,
                evidence_ids=("ev_sql_1",),
            ),
            ResourceState(
                resource_id="ticket_9",
                kind=ResourceKind.RECORD,
                system_ids=("support_portal",),
                state=ObservedState.ACTIVE,
                confidence=0.6,
                verified=False,
                evidence_ids=("ev_png_2",),
            ),
        ),
        relevant_observations=(obs_direct, obs_ocr),
    )
    steps = (
        AuditStep(
            step_no=1,
            phase=Phase.FINDING,
            system_id="core_db",
            resource_id="user_42",
            operation=Operation.REPORT_REMAINING_RECORD,
            state=ObservedState.PRESENT,
            evidence_id="ev_sql_1",
        ),
        AuditStep(
            step_no=2,
            phase=Phase.REMEDIATION,
            system_id="core_db",
            resource_id="user_42",
            operation=Operation.DELETE_RECORD,
            state=ObservedState.ABSENT,
            evidence_id="ev_sql_1",
        ),
    )
    result = AuditResult(
        case_id=request.case_id,
        deletion_status=DeletionStatus.INCOMPLETE,
        steps=steps,
        intent=RequestIntent(
            case_id=request.case_id,
            status=IntentStatus.DELETION_AUTHORIZED,
            authorizes_deletion=True,
            confidence=1.0,
            method="keyword",
        ),
        policy=PolicyEvaluation(
            case_id=request.case_id,
        ),
        coverage_gaps=("missing_backup_snapshot",),
        uncertainties=("ocr_low_confidence",),
        status_reasons=("Active record remains in core_db",),
        provisional=True,
    )
    return context, result


class _FakePipeline:
    def __init__(self, known_cases: dict[str, DeletionRequest] | None = None, *, error: Exception | None = None, malformed: bool = False) -> None:
        self.context_service = SimpleNamespace(_requests=known_cases or {})
        self.decision_engine = object()
        self.error = error
        self.malformed = malformed
        self.calls: list[tuple[str, object]] = []

    def audit_case_with_context(self, case_id: str):
        self.calls.append(("case", case_id))
        if self.error:
            raise self.error
        if self.malformed:
            return None
        return _make_context_and_result(self.context_service._requests[case_id])

    def audit_request(self, request: DeletionRequest):
        self.calls.append(("request", request))
        if self.error:
            raise self.error
        if self.malformed:
            return ("only-one-element",)
        return _make_context_and_result(request)


def test_adapter_maps_known_case_and_adhoc_request_with_provenance() -> None:
    known_req = _make_deletion_request("case_001")
    pipeline = _FakePipeline({"case_001": known_req})
    adapter = PrivacyGuardEngineAdapter(pipeline)
    assert adapter.is_ready() is True

    known_outcome = adapter.run(
        SimpleNamespace(
            request_id="case_001",
            email="ava@example.com",
            audit_at=_now(),
            request_text="Delete my data",
        )
    )
    assert pipeline.calls[0] == ("case", "case_001")
    assert known_outcome.status == "INCOMPLETE"
    assert known_outcome.step_count == 2
    assert len(known_outcome.evidence_items) == 2
    assert known_outcome.evidence_items[0].is_direct is True
    assert known_outcome.evidence_items[0].confidence == 0.95
    assert known_outcome.evidence_items[0].location == "table=users, row=7"
    assert known_outcome.evidence_items[1].is_direct is False
    assert [t.step_no for t in known_outcome.tasks] == [1, 2]
    assert known_outcome.warnings == ("missing_backup_snapshot", "ocr_low_confidence")
    assert known_outcome.findings_metadata["provisional"] is True

    adhoc_outcome = adapter.run(
        SimpleNamespace(
            request_id="REQ-CUSTOM-9",
            email="bob@example.com",
            audit_at=_now(),
            request_text="Erase my account",
        )
    )
    kind, req_obj = pipeline.calls[1]
    assert kind == "request"
    assert isinstance(req_obj, DeletionRequest)
    assert req_obj.case_id == "case_0"
    assert req_obj.email == "bob@example.com"
    assert adhoc_outcome.step_count == 2


def test_adapter_propagates_exceptions_and_rejects_malformed_output() -> None:
    failing_adapter = PrivacyGuardEngineAdapter(_FakePipeline(error=RuntimeError("pipeline boom")))
    with pytest.raises(RuntimeError, match="pipeline boom"):
        failing_adapter.run(
            SimpleNamespace(
                request_id="REQ-ERR",
                email="ava@example.com",
                audit_at=_now(),
                request_text="Delete",
            )
        )

    malformed_adapter = PrivacyGuardEngineAdapter(_FakePipeline(malformed=True))
    with pytest.raises((TypeError, ValueError)):
        malformed_adapter.run(
            SimpleNamespace(
                request_id="REQ-BAD",
                email="ava@example.com",
                audit_at=_now(),
                request_text="Delete",
            )
        )


def _setup_memory_db_with_request() -> tuple[PlatformDatabase, str]:
    db = PlatformDatabase("sqlite:///:memory:")
    init_test_schema(db.engine)
    req_id = str(uuid.uuid4())
    with db.session_factory.begin() as session:
        session.add(Workspace(id="w1", name="Test", created_at=_now()))
        session.add(
            AuditRequest(
                id=req_id,
                workspace_id="w1",
                request_id="case_001",
                email="ava@example.com",
                audit_at=_now(),
                request_text="Delete my data",
                created_at=_now(),
            )
        )
    return db, req_id


def test_execution_service_lifecycle_retry_and_failure_states() -> None:
    db, req_id = _setup_memory_db_with_request()
    observed_running_status: list[tuple[str, bool]] = []

    class _InspectingRunner:
        def run(self, audit_request) -> AuditOutcome:
            with db.session() as s:
                row = s.query(AuditRun).order_by(AuditRun.created_at.desc()).first()
                assert row is not None
                observed_running_status.append((row.status, row.started_at is not None))
            return PrivacyGuardEngineAdapter(
                _FakePipeline({"case_001": _make_deletion_request("case_001")})
            ).run(audit_request)

    try:
        service = AuditExecutionService(db.session_factory, _InspectingRunner())
        run1 = service.trigger(req_id)
        assert observed_running_status == [("RUNNING", True)]
        assert run1.status == "COMPLETED"
        assert run1.started_at is not None
        assert run1.completed_at is not None
        assert run1.verification_status == "INCOMPLETE"
        assert run1.summary == "Active record remains in core_db"
        assert json.loads(run1.findings_json)["provisional"] is True

        # Retry after COMPLETED creates a new run without altering run1 or duplicating evidence
        run2 = service.trigger(req_id)
        assert run2.id != run1.id
        with db.session() as s:
            ev1 = EvidenceRepository(s).list_for_run(run1.id)
            ev2 = EvidenceRepository(s).list_for_run(run2.id)
            assert len(ev1) == 2
            assert len(ev2) == 2
            tasks1 = AuditTaskRepository(s).list_for_run(run1.id)
            assert len(tasks1) == 3  # 2 generated PENDING tasks + 1 audit_execution COMPLETED
            assert [t.status for t in tasks1 if t.step_no is not None] == ["PENDING", "PENDING"]
            assert [t.status for t in tasks1 if t.step_no is None] == ["COMPLETED"]

        # Failure path records FAILED, error_message, step_count=0, verification_status=None
        failing_service = AuditExecutionService(
            db.session_factory,
            PrivacyGuardEngineAdapter(_FakePipeline(error=RuntimeError("runner failed"))),
        )
        with pytest.raises(RuntimeError, match="runner failed"):
            failing_service.trigger(req_id)
        with db.session() as s:
            failed_run = s.query(AuditRun).filter(AuditRun.status == "FAILED").one()
            assert failed_run.step_count == 0
            assert failed_run.verification_status is None
            assert failed_run.error_message == "RuntimeError: runner failed"
            assert s.get(AuditRun, run1.id).status == "COMPLETED"
    finally:
        db.dispose()


def test_execution_service_rolls_back_on_persistence_failure(monkeypatch) -> None:
    db, req_id = _setup_memory_db_with_request()
    try:
        adapter = PrivacyGuardEngineAdapter(
            _FakePipeline({"case_001": _make_deletion_request("case_001")})
        )
        monkeypatch.setattr(
            EvidenceRepository,
            "add",
            lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("db write error")),
        )
        service = AuditExecutionService(db.session_factory, adapter)
        with pytest.raises(RuntimeError, match="db write error"):
            service.trigger(req_id)

        with db.session() as s:
            assert s.query(EvidenceRecord).count() == 0
            runs = s.query(AuditRun).all()
            assert len(runs) == 1
            assert runs[0].status == "RUNNING"  # pre-commit RUNNING not promoted to COMPLETED
    finally:
        db.dispose()
