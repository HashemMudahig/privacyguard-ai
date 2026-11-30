from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Optional, Protocol

from .models import AuditRun
from .repository import (
    AuditRequestRepository,
    AuditRunRepository,
    AuditTaskRepository,
    EvidenceRepository,
)


@dataclass(frozen=True)
class AuditOutcome:
    status: str
    step_count: int
    evidence_ids: tuple[str, ...] = ()
    summary: Optional[str] = None
    evidence_items: tuple[Any, ...] = ()
    tasks: tuple[Any, ...] = ()
    warnings: tuple[str, ...] = ()
    findings_metadata: dict[str, Any] | None = None


class AuditRunner(Protocol):
    def run(self, audit_request) -> AuditOutcome: ...


def _sanitize_error_message(exc: Exception) -> str:
    msg = str(exc).strip()
    if not msg or "://" in msg:
        return type(exc).__name__
    return f"{type(exc).__name__}: {msg[:200]}"


class AuditExecutionService:
    def __init__(self, session_factory, runner: AuditRunner):
        self.session_factory = session_factory
        self.runner = runner

    def trigger(self, audit_request_id: str) -> AuditRun:
        session = self.session_factory()
        try:
            request = AuditRequestRepository(session).get(audit_request_id)
            if request is None:
                raise LookupError("audit request not found")

            existing = (
                session.query(AuditRun)
                .filter(
                    AuditRun.audit_request_id == request.id,
                    AuditRun.status.in_(("PENDING", "RUNNING")),
                )
                .order_by(AuditRun.created_at.desc())
                .first()
            )
            if existing is not None:
                return existing

            run_repo = AuditRunRepository(session)
            task_repo = AuditTaskRepository(session)
            evidence_repo = EvidenceRepository(session)

            run = run_repo.create(request.id)
            task = task_repo.create(run.id, "audit_execution")
            # Persist durable technical PENDING state before invoking an external
            # audit runner.
            session.commit()

            run_repo.mark_running(run)
            session.commit()

            try:
                outcome = self.runner.run(request)
            except Exception as exc:
                session.rollback()
                task_repo.update_status(task, "FAILED")
                run_repo.complete(
                    run,
                    "FAILED",
                    0,
                    error_message=_sanitize_error_message(exc),
                )
                session.commit()
                raise

            if outcome.evidence_items:
                seen_ids: set[str] = set()
                for item in outcome.evidence_items:
                    eid = item.evidence_id
                    if eid in seen_ids:
                        continue
                    seen_ids.add(eid)
                    evidence_repo.add(
                        run.id,
                        eid,
                        source=item.source,
                        resource_id=item.resource_id,
                        observed_state=item.observed_state,
                        evidence_type=item.evidence_type,
                        location=item.location,
                        confidence=item.confidence,
                        is_direct=item.is_direct,
                        observed_at=item.observed_at,
                        provenance_json=(
                            json.dumps(item.provenance)
                            if item.provenance is not None
                            else None
                        ),
                    )
            else:
                for eid in outcome.evidence_ids:
                    evidence_repo.add(run.id, eid)

            for task_item in outcome.tasks:
                task_repo.create(
                    run.id,
                    task_item.task_type,
                    step_no=task_item.step_no,
                    phase=task_item.phase,
                    system_id=task_item.system_id,
                    resource_id=task_item.resource_id,
                    operation=task_item.operation,
                    observed_state=task_item.observed_state,
                    evidence_id=task_item.evidence_id,
                    description=task_item.description,
                )

            task_repo.update_status(task, "COMPLETED")
            completed = run_repo.complete(
                run,
                "COMPLETED",
                outcome.step_count,
                verification_status=outcome.status,
                summary=outcome.summary,
                findings_json=(
                    json.dumps(outcome.findings_metadata)
                    if outcome.findings_metadata is not None
                    else None
                ),
            )
            session.commit()
            return completed
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
