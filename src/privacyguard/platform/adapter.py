"""Adapter connecting the PrivacyGuard audit pipeline to the platform runner."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import Settings
from ..context.models import AuditContext
from ..decision.models import AuditResult
from ..evidence.models import EvidenceLocation, EvidenceObservation
from ..models import DeletionRequest, ReportedStatus
from ..pipeline.service import AuditPipeline
from .service import AuditOutcome

_CASE_ID_RE = re.compile(r"^case_\d+$")


@dataclass(frozen=True)
class EvidenceItem:
    evidence_id: str
    source: str
    resource_id: str
    observed_state: str
    evidence_type: str | None = None
    location: str | None = None
    confidence: float | None = None
    is_direct: bool | None = None
    observed_at: datetime | None = None
    provenance: dict[str, Any] | None = None


@dataclass(frozen=True)
class TaskItem:
    task_type: str
    step_no: int | None = None
    phase: str | None = None
    system_id: str | None = None
    resource_id: str | None = None
    operation: str | None = None
    observed_state: str | None = None
    evidence_id: str | None = None
    description: str | None = None


def _format_location(location: EvidenceLocation) -> str | None:
    parts: list[str] = []
    if location.table:
        parts.append(f"table={location.table}")
    if location.row_number is not None:
        parts.append(f"row={location.row_number}")
    if location.line_number is not None:
        parts.append(f"line={location.line_number}")
    if location.page_number is not None:
        parts.append(f"page={location.page_number}")
    if location.record_index is not None:
        parts.append(f"record={location.record_index}")
    if location.json_path:
        parts.append(f"json_path={location.json_path}")
    return ", ".join(parts) if parts else None


def _map_observation(
    obs: EvidenceObservation,
    verified_by_resource: dict[str, bool],
) -> EvidenceItem:
    location_str = _format_location(obs.provenance.location)
    is_direct = verified_by_resource.get(
        obs.resource_id or "",
        obs.provenance.extraction_method is None and obs.confidence >= 0.8,
    )
    provenance_dict = obs.provenance.model_dump(mode="json")
    return EvidenceItem(
        evidence_id=obs.observation_id,
        source=obs.system_id or obs.file_id,
        resource_id=obs.resource_id or obs.file_id,
        observed_state=obs.observed_state.value,
        evidence_type=obs.format.value,
        location=location_str[:512] if location_str else None,
        confidence=obs.confidence,
        is_direct=is_direct,
        observed_at=obs.observed_at or obs.captured_at,
        provenance=provenance_dict,
    )


def _map_result(context: AuditContext, result: AuditResult) -> AuditOutcome:
    verified_by_resource = {
        state.resource_id: state.verified for state in context.states
    }
    evidence_items = tuple(
        _map_observation(obs, verified_by_resource)
        for obs in context.relevant_observations
    )
    tasks = tuple(
        TaskItem(
            task_type=f"{step.phase.value.lower()}:{step.operation.value.lower()}",
            step_no=step.step_no,
            phase=step.phase.value,
            system_id=step.system_id,
            resource_id=step.resource_id,
            operation=step.operation.value,
            observed_state=step.state.value,
            evidence_id=step.evidence_id or None,
            description=(
                f"Step {step.step_no}: {step.operation.value} on "
                f"{step.system_id}/{step.resource_id} ({step.state.value})"
            ),
        )
        for step in result.steps
    )
    warnings = tuple(result.coverage_gaps) + tuple(result.uncertainties)
    summary = (
        "; ".join(result.status_reasons)
        if result.status_reasons
        else f"Deletion status: {result.deletion_status.value}"
    )
    findings_metadata: dict[str, Any] = {
        "case_id": result.case_id,
        "deletion_status": result.deletion_status.value,
        "provisional": result.provisional,
        "coverage_gaps": list(result.coverage_gaps),
        "uncertainties": list(result.uncertainties),
        "status_reasons": list(result.status_reasons),
    }
    return AuditOutcome(
        status=result.deletion_status.value,
        step_count=len(result.steps),
        evidence_ids=tuple(item.evidence_id for item in evidence_items),
        evidence_items=evidence_items,
        tasks=tasks,
        warnings=warnings,
        summary=summary,
        findings_metadata=findings_metadata,
    )


class PrivacyGuardEngineAdapter:
    """AuditRunner adapter backed by the PrivacyGuard AuditPipeline."""

    def __init__(self, pipeline: AuditPipeline) -> None:
        self.pipeline = pipeline

    @classmethod
    def from_settings(
        cls, dataset_dir: str | Path | None = None
    ) -> "PrivacyGuardEngineAdapter":
        settings = Settings.from_environment(dataset_dir=dataset_dir)
        return cls(AuditPipeline(settings.dataset_dir))

    def is_ready(self) -> bool:
        return (
            self.pipeline is not None
            and self.pipeline.context_service is not None
            and self.pipeline.decision_engine is not None
        )

    def run(self, audit_request) -> AuditOutcome:
        if audit_request.request_id in self.pipeline.context_service._requests:
            context, result = self.pipeline.audit_case_with_context(
                audit_request.request_id
            )
        else:
            case_id = (
                audit_request.request_id
                if _CASE_ID_RE.fullmatch(audit_request.request_id)
                else "case_0"
            )
            deletion_request = DeletionRequest(
                case_id=case_id,
                email=audit_request.email,
                requested_at=audit_request.audit_at,
                reported_status=ReportedStatus.COMPLETE,
                reported_at=audit_request.audit_at,
                audit_at=audit_request.audit_at,
                request_text=audit_request.request_text,
            )
            context, result = self.pipeline.audit_request(deletion_request)
        return _map_result(context, result)
