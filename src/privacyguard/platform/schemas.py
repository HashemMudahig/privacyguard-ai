from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class WorkspaceCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)


class WorkspaceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    created_at: datetime


class AuditRequestCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    request_id: str = Field(min_length=1, max_length=128)
    email: str = Field(min_length=3, max_length=255)
    audit_at: datetime
    request_text: str = Field(min_length=1)

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        if "@" not in value:
            raise ValueError("email must contain '@'")
        return value


class AuditRequestRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    workspace_id: str
    request_id: str
    email: str
    audit_at: datetime
    request_text: str
    created_at: datetime


class AuditRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    audit_request_id: str
    status: str
    step_count: int
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    verification_status: str | None = None
    summary: str | None = None
    error_message: str | None = None
    findings: dict[str, Any] | None = None


class EvidenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    audit_run_id: str
    source: str
    resource_id: str
    observed_state: str
    evidence_id: str | None = None
    evidence_type: str | None = None
    location: str | None = None
    confidence: float | None = None
    is_direct: bool | None = None
    observed_at: datetime | None = None
    provenance: dict[str, Any] | None = None
    created_at: datetime


class AuditTaskRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    audit_run_id: str
    task_type: str
    status: str
    step_no: int | None = None
    phase: str | None = None
    system_id: str | None = None
    resource_id: str | None = None
    operation: str | None = None
    observed_state: str | None = None
    evidence_id: str | None = None
    description: str | None = None
    created_at: datetime
    completed_at: datetime | None = None
