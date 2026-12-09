from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from .models import AuditRequest, AuditRun, AuditTask, EvidenceRecord, Workspace


class WorkspaceRepository:
    def __init__(self, session: Session):
        self.session = session

    def create(self, workspace_id: str, name: str) -> Workspace:
        workspace = Workspace(
            id=workspace_id,
            name=name,
            created_at=datetime.now(timezone.utc),
        )
        self.session.add(workspace)
        self.session.flush()
        return workspace

    def get(self, workspace_id: str) -> Workspace | None:
        return self.session.get(Workspace, workspace_id)

    def list_workspaces(self, limit: int = 50, offset: int = 0) -> list[Workspace]:
        return (
            self.session.query(Workspace)
            .order_by(Workspace.created_at)
            .offset(offset)
            .limit(limit)
            .all()
        )


class AuditRequestRepository:
    def __init__(self, session: Session):
        self.session = session

    def create(self, workspace_id: str, payload: Any) -> AuditRequest:
        request = AuditRequest(
            id=str(uuid.uuid4()),
            workspace_id=workspace_id,
            request_id=payload.request_id,
            email=payload.email,
            audit_at=payload.audit_at,
            request_text=payload.request_text,
            created_at=datetime.now(timezone.utc),
        )
        self.session.add(request)
        self.session.flush()
        return request

    def list(self, workspace_id: str, limit: int = 50, offset: int = 0) -> list[AuditRequest]:
        return (
            self.session.query(AuditRequest)
            .filter(AuditRequest.workspace_id == workspace_id)
            .order_by(AuditRequest.created_at)
            .offset(offset)
            .limit(limit)
            .all()
        )

    def get(self, request_id: str) -> AuditRequest | None:
        return self.session.get(AuditRequest, request_id)


class AuditRunRepository:
    def __init__(self, session: Session):
        self.session = session

    def create(self, audit_request_id: str) -> AuditRun:
        run = AuditRun(
            id=str(uuid.uuid4()),
            audit_request_id=audit_request_id,
            status="PENDING",
            step_count=0,
            created_at=datetime.now(timezone.utc),
        )
        self.session.add(run)
        self.session.flush()
        return run

    def get(self, run_id: str) -> AuditRun | None:
        return self.session.get(AuditRun, run_id)

    def list_for_request(self, audit_request_id: str) -> list[AuditRun]:
        return (
            self.session.query(AuditRun)
            .filter(AuditRun.audit_request_id == audit_request_id)
            .order_by(AuditRun.created_at)
            .all()
        )

    def list_runs(
        self,
        audit_request_id: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[AuditRun]:
        query = self.session.query(AuditRun)
        if audit_request_id is not None:
            query = query.filter(AuditRun.audit_request_id == audit_request_id)
        if status is not None:
            query = query.filter(AuditRun.status == status)
        return query.order_by(AuditRun.created_at).offset(offset).limit(limit).all()

    def mark_running(self, run: AuditRun) -> AuditRun:
        run.status = "RUNNING"
        run.started_at = datetime.now(timezone.utc)
        self.session.flush()
        return run

    def complete(
        self,
        run: AuditRun,
        status: str,
        step_count: int,
        verification_status: str | None = None,
        *,
        summary: str | None = None,
        error_message: str | None = None,
        findings_json: str | None = None,
    ) -> AuditRun:
        run.status = status
        run.step_count = step_count
        run.verification_status = verification_status
        run.summary = summary
        run.error_message = error_message
        run.findings_json = findings_json
        run.completed_at = datetime.now(timezone.utc)
        self.session.flush()
        return run


class EvidenceRepository:
    def __init__(self, session: Session):
        self.session = session

    def add(
        self,
        run_id: str,
        evidence_id: str,
        source: str = "audit_runner",
        resource_id: str | None = None,
        observed_state: str = "UNKNOWN",
        *,
        evidence_type: str | None = None,
        location: str | None = None,
        confidence: float | None = None,
        is_direct: bool | None = None,
        observed_at: datetime | None = None,
        provenance_json: str | None = None,
    ) -> EvidenceRecord:
        record = EvidenceRecord(
            id=f"{run_id}:{evidence_id}"[:128],
            audit_run_id=run_id,
            source=source[:64],
            resource_id=(resource_id or evidence_id)[:128],
            observed_state=observed_state[:32],
            evidence_id=evidence_id[:128],
            evidence_type=evidence_type[:64] if evidence_type else None,
            location=location[:512] if location else None,
            confidence=confidence,
            is_direct=is_direct,
            observed_at=observed_at,
            provenance_json=provenance_json,
            created_at=datetime.now(timezone.utc),
        )
        self.session.add(record)
        self.session.flush()
        return record

    def list_for_run(self, run_id: str) -> list[EvidenceRecord]:
        return (
            self.session.query(EvidenceRecord)
            .filter(EvidenceRecord.audit_run_id == run_id)
            .order_by(EvidenceRecord.created_at)
            .all()
        )


class AuditTaskRepository:
    def __init__(self, session: Session):
        self.session = session

    def create(
        self,
        run_id: str,
        task_type: str,
        *,
        step_no: int | None = None,
        phase: str | None = None,
        system_id: str | None = None,
        resource_id: str | None = None,
        operation: str | None = None,
        observed_state: str | None = None,
        evidence_id: str | None = None,
        description: str | None = None,
    ) -> AuditTask:
        task = AuditTask(
            id=str(uuid.uuid4()),
            audit_run_id=run_id,
            task_type=task_type[:64],
            status="PENDING",
            step_no=step_no,
            phase=phase[:32] if phase else None,
            system_id=system_id[:64] if system_id else None,
            resource_id=resource_id[:128] if resource_id else None,
            operation=operation[:64] if operation else None,
            observed_state=observed_state[:32] if observed_state else None,
            evidence_id=evidence_id[:128] if evidence_id else None,
            description=description,
            created_at=datetime.now(timezone.utc),
        )
        self.session.add(task)
        self.session.flush()
        return task

    def list_for_run(self, run_id: str) -> list[AuditTask]:
        return (
            self.session.query(AuditTask)
            .filter(AuditTask.audit_run_id == run_id)
            .order_by(AuditTask.step_no.asc(), AuditTask.created_at.asc())
            .all()
        )

    def update_status(self, task: AuditTask, status: str) -> AuditTask:
        task.status = status
        if status in {"COMPLETED", "FAILED"}:
            task.completed_at = datetime.now(timezone.utc)
        self.session.flush()
        return task
