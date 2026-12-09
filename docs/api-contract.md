# PrivacyGuard AI — API Contract Reference

> **Version:** 0.1.0 &nbsp;|&nbsp; **Base URL:** `http://<host>:<port>` &nbsp;|&nbsp; **Content-Type:** `application/json`

---

## Table of Contents

1. [Key Concepts](#key-concepts)
2. [Health Endpoints](#health-endpoints)
3. [Workspace Endpoints](#workspace-endpoints)
4. [Audit Request Endpoints](#audit-request-endpoints)
5. [Audit Run Endpoints](#audit-run-endpoints)
6. [Evidence Endpoints](#evidence-endpoints)
7. [Audit Task Endpoints](#audit-task-endpoints)
8. [Pagination](#pagination)
9. [Error Responses](#error-responses)
10. [Known Limitations](#known-limitations)

---

## Key Concepts

### ID Semantics

| Field | Type | Meaning |
|-------|------|---------|
| `AuditRequest.id` | UUID (server-generated) | Internal primary key. Used in all API paths (`/audit-requests/{request_id}`) and foreign-key relationships. |
| `AuditRequest.request_id` | Caller-supplied string (max 128) | Business-facing identifier provided by the client (e.g. `case_01`). Unique within a workspace (`uq_workspace_request` constraint). |
| `AuditRun.id` | UUID (server-generated) | Primary key for a single execution of an audit. |
| `EvidenceRecord.id` | Composite `{run_id}:{evidence_id}` (truncated to 128 chars) | Deterministic PK derived from the run and evidence identifiers. |
| `AuditTask.id` | UUID (server-generated) | Primary key for an individual task within a run. |
| `Workspace.id` | Caller-supplied string (max 64) | Slug-style identifier chosen by the client at creation time. |

> **Important:** The path parameter `{request_id}` in `/api/v1/audit-requests/{request_id}` refers to `AuditRequest.id` (the UUID PK), **not** the caller-facing `request_id` field.

### Status vs Verification Status

| Field | Lives On | Values | Meaning |
|-------|----------|--------|---------|
| `status` | `AuditRun` | `PENDING`, `RUNNING`, `COMPLETED`, `FAILED` | **Execution state** — where the run is in its lifecycle. |
| `verification_status` | `AuditRun` | Domain values from the audit engine (e.g. `VERIFIED_DELETED`, `NOT_DELETED`, `PARTIALLY_DELETED`, `INCONCLUSIVE`) or `null` | **Audit outcome** — the privacy-deletion verdict. Only populated when `status = COMPLETED`. |

---

## Health Endpoints

### `GET /health/live`

Liveness probe. Always returns 200 when the process is running.

**Response `200 OK`**
```json
{ "status": "ok" }
```

---

### `GET /health/ready`

Readiness probe. Checks database connectivity **and** audit-engine availability.

**Response `200 OK`**
```json
{ "status": "ready" }
```

**Response `503 Service Unavailable`**
```json
{ "detail": "database unavailable" }
```
```json
{ "detail": "audit engine unavailable" }
```

---

## Workspace Endpoints

### `GET /api/v1/workspaces`

List all workspaces ordered by `created_at` ascending.

| Parameter | In | Type | Default | Constraints |
|-----------|----|------|---------|-------------|
| `limit` | query | int | 50 | 1 – 200 |
| `offset` | query | int | 0 | ≥ 0 |

**Response `200 OK`** — `WorkspaceRead[]`
```json
[
  {
    "id": "smartshop",
    "name": "SmartShop Retail",
    "created_at": "2026-01-15T10:30:00Z"
  }
]
```

---

### `POST /api/v1/workspaces`

Create a new workspace.

**Request Body** — `WorkspaceCreate`
```json
{
  "id": "smartshop",
  "name": "SmartShop Retail"
}
```

| Field | Type | Constraints |
|-------|------|-------------|
| `id` | string | 1 – 64 chars, whitespace-stripped |
| `name` | string | 1 – 255 chars, whitespace-stripped |

**Response `201 Created`** — `WorkspaceRead`
```json
{
  "id": "smartshop",
  "name": "SmartShop Retail",
  "created_at": "2026-01-15T10:30:00Z"
}
```

**Response `409 Conflict`** — workspace ID already exists
```json
{ "detail": "conflicting identifier" }
```

---

### `GET /api/v1/workspaces/{workspace_id}`

Retrieve a single workspace by its `id`.

**Response `200 OK`** — `WorkspaceRead`
```json
{
  "id": "smartshop",
  "name": "SmartShop Retail",
  "created_at": "2026-01-15T10:30:00Z"
}
```

**Response `404 Not Found`**
```json
{ "detail": "workspace not found" }
```

---

## Audit Request Endpoints

### `GET /api/v1/audit-requests`

List audit requests within a workspace, ordered by `created_at` ascending.

| Parameter | In | Type | Default | Constraints |
|-----------|----|------|---------|-------------|
| `workspace_id` | query | string | **required** | — |
| `limit` | query | int | 50 | 1 – 200 |
| `offset` | query | int | 0 | ≥ 0 |

**Response `200 OK`** — `AuditRequestRead[]`
```json
[
  {
    "id": "b7f3c2a1-8d4e-4f5a-9c6b-1234567890ab",
    "workspace_id": "smartshop",
    "request_id": "case_05",
    "email": "user@example.com",
    "audit_at": "2025-06-01T00:00:00Z",
    "request_text": "Please verify deletion of my personal data.",
    "created_at": "2026-01-15T10:35:00Z"
  }
]
```

---

### `POST /api/v1/audit-requests`

Create an audit request within a workspace.

| Parameter | In | Type | Default | Constraints |
|-----------|----|------|---------|-------------|
| `workspace_id` | query | string | **required** | Must reference an existing workspace |

**Request Body** — `AuditRequestCreate`
```json
{
  "request_id": "case_05",
  "email": "user@example.com",
  "audit_at": "2025-06-01T00:00:00Z",
  "request_text": "Please verify deletion of my personal data."
}
```

| Field | Type | Constraints |
|-------|------|-------------|
| `request_id` | string | 1 – 128 chars; unique within workspace |
| `email` | string | 3 – 255 chars; must contain `@` |
| `audit_at` | datetime (ISO 8601) | Required |
| `request_text` | string | ≥ 1 char |

**Response `201 Created`** — `AuditRequestRead`
```json
{
  "id": "b7f3c2a1-8d4e-4f5a-9c6b-1234567890ab",
  "workspace_id": "smartshop",
  "request_id": "case_05",
  "email": "user@example.com",
  "audit_at": "2025-06-01T00:00:00Z",
  "request_text": "Please verify deletion of my personal data.",
  "created_at": "2026-01-15T10:35:00Z"
}
```

**Response `404 Not Found`** — workspace does not exist
```json
{ "detail": "workspace not found" }
```

**Response `409 Conflict`** — `request_id` already exists in this workspace
```json
{ "detail": "conflicting identifier" }
```

**Response `422 Unprocessable Entity`** — validation errors (missing fields, bad email, etc.)

---

### `GET /api/v1/audit-requests/{request_id}`

Retrieve a single audit request by its **internal UUID** (`AuditRequest.id`).

**Response `200 OK`** — `AuditRequestRead`

**Response `404 Not Found`**
```json
{ "detail": "audit request not found" }
```

---

## Audit Run Endpoints

### `POST /api/v1/audit-requests/{request_id}/runs`

Trigger an audit execution for the given audit request (looked up by `AuditRequest.id`).

**Idempotency:** If a run with status `PENDING` or `RUNNING` already exists for this request, it is returned without creating a duplicate.

**Response `201 Created`** — `AuditRunRead`
```json
{
  "id": "e9a1b2c3-4d5e-6f7a-8b9c-0d1e2f3a4b5c",
  "audit_request_id": "b7f3c2a1-8d4e-4f5a-9c6b-1234567890ab",
  "status": "COMPLETED",
  "step_count": 7,
  "created_at": "2026-01-15T10:36:00Z",
  "started_at": "2026-01-15T10:36:00Z",
  "completed_at": "2026-01-15T10:36:02Z",
  "verification_status": "VERIFIED_DELETED",
  "summary": "Deletion status: VERIFIED_DELETED",
  "error_message": null,
  "findings": {
    "case_id": "case_05",
    "deletion_status": "VERIFIED_DELETED",
    "provisional": false,
    "coverage_gaps": [],
    "uncertainties": [],
    "status_reasons": []
  }
}
```

> **Note:** The trigger endpoint runs the audit **synchronously**. The response already reflects the final `COMPLETED` or `FAILED` status.

**Response `404 Not Found`** — audit request does not exist
```json
{ "detail": "audit request not found" }
```

**Response `500 Internal Server Error`** — audit engine failure
```json
{ "detail": "audit execution failed" }
```

---

### `GET /api/v1/audit-runs`

List audit runs with optional filters, ordered by `created_at` ascending.

| Parameter | In | Type | Default | Constraints |
|-----------|----|------|---------|-------------|
| `audit_request_id` | query | string | `null` | Filter by parent audit request UUID |
| `status` | query | string | `null` | Filter by execution status (e.g. `COMPLETED`, `FAILED`) |
| `limit` | query | int | 50 | 1 – 200 |
| `offset` | query | int | 0 | ≥ 0 |

**Response `200 OK`** — `AuditRunRead[]`

---

### `GET /api/v1/audit-runs/{run_id}`

Retrieve a single audit run.

**Response `200 OK`** — `AuditRunRead`

**Response `404 Not Found`**
```json
{ "detail": "audit run not found" }
```

---

## Evidence Endpoints

### `GET /api/v1/audit-runs/{run_id}/evidence`

List all evidence records collected during a specific audit run, ordered by `created_at` ascending.

**Response `200 OK`** — `EvidenceRead[]`
```json
[
  {
    "id": "e9a1b2c3-...:obs-users-row-42",
    "audit_run_id": "e9a1b2c3-4d5e-6f7a-8b9c-0d1e2f3a4b5c",
    "source": "smartshop_db",
    "resource_id": "users:42",
    "observed_state": "DELETED",
    "evidence_id": "obs-users-row-42",
    "evidence_type": "database",
    "location": "table=users, row=42",
    "confidence": 0.95,
    "is_direct": true,
    "observed_at": "2025-06-02T12:00:00Z",
    "provenance": {
      "extraction_method": "sql_query",
      "location": { "table": "users", "row_number": 42 }
    },
    "created_at": "2026-01-15T10:36:01Z"
  }
]
```

**Response `404 Not Found`** — run does not exist
```json
{ "detail": "audit run not found" }
```

---

## Audit Task Endpoints

### `GET /api/v1/audit-runs/{run_id}/tasks`

List all tasks within a specific audit run, ordered by `step_no` ascending then `created_at` ascending.

**Response `200 OK`** — `AuditTaskRead[]`
```json
[
  {
    "id": "d4e5f6a7-b8c9-0d1e-2f3a-4b5c6d7e8f9a",
    "audit_run_id": "e9a1b2c3-4d5e-6f7a-8b9c-0d1e2f3a4b5c",
    "task_type": "discovery:scan",
    "status": "COMPLETED",
    "step_no": 1,
    "phase": "DISCOVERY",
    "system_id": "smartshop_db",
    "resource_id": "users:42",
    "operation": "SCAN",
    "observed_state": "DELETED",
    "evidence_id": "obs-users-row-42",
    "description": "Step 1: SCAN on smartshop_db/users:42 (DELETED)",
    "created_at": "2026-01-15T10:36:00Z",
    "completed_at": "2026-01-15T10:36:01Z"
  }
]
```

**Response `404 Not Found`** — run does not exist
```json
{ "detail": "audit run not found" }
```

---

## Pagination

All list endpoints support offset-based pagination with `limit` and `offset` query parameters.

| Parameter | Type | Default | Min | Max |
|-----------|------|---------|-----|-----|
| `limit` | integer | 50 | 1 | 200 |
| `offset` | integer | 0 | 0 | — |

- Results are returned as a **plain JSON array** (no wrapping envelope, no `total` count).
- If fewer items than `limit` are returned, you have reached the end.
- Results are ordered by `created_at` ascending (evidence and tasks may also sort by `step_no`).

> **No total count is exposed.** To detect "more data available", request `limit + 1` items and check the array length, or simply page forward until a response returns fewer than `limit` items.

---

## Error Responses

All errors follow the FastAPI/Starlette convention:

```json
{ "detail": "<human-readable message>" }
```

| Status | Meaning | Triggers |
|--------|---------|----------|
| `404` | Resource not found | Invalid UUID path param; workspace/request/run doesn't exist |
| `409` | Conflict | Duplicate workspace `id` or duplicate `(workspace_id, request_id)` pair |
| `422` | Validation error | Missing required fields, field too short/long, email without `@` |
| `500` | Server error | Audit engine crash during synchronous execution |
| `503` | Service unavailable | Database unreachable or audit engine not initialized (readiness probe) |

### Error Message Sanitization

When the audit runner raises an exception, the error message stored in `AuditRun.error_message` is sanitized:
- If the message is empty or contains `://` (potential credential leak), only the exception class name is stored.
- Otherwise: `"<ExceptionClass>: <first 200 chars of message>"`.

---

## Schema Summary

### `WorkspaceCreate`
| Field | Type | Required | Constraints |
|-------|------|----------|-------------|
| `id` | string | yes | 1–64 chars |
| `name` | string | yes | 1–255 chars |

### `WorkspaceRead`
| Field | Type | Nullable |
|-------|------|----------|
| `id` | string | no |
| `name` | string | no |
| `created_at` | datetime | no |

### `AuditRequestCreate`
| Field | Type | Required | Constraints |
|-------|------|----------|-------------|
| `request_id` | string | yes | 1–128 chars; unique per workspace |
| `email` | string | yes | 3–255 chars; must contain `@` |
| `audit_at` | datetime | yes | ISO 8601 |
| `request_text` | string | yes | ≥ 1 char |

### `AuditRequestRead`
| Field | Type | Nullable |
|-------|------|----------|
| `id` | string | no |
| `workspace_id` | string | no |
| `request_id` | string | no |
| `email` | string | no |
| `audit_at` | datetime | no |
| `request_text` | string | no |
| `created_at` | datetime | no |

### `AuditRunRead`
| Field | Type | Nullable |
|-------|------|----------|
| `id` | string | no |
| `audit_request_id` | string | no |
| `status` | string | no |
| `step_count` | integer | no |
| `created_at` | datetime | no |
| `started_at` | datetime | yes |
| `completed_at` | datetime | yes |
| `verification_status` | string | yes |
| `summary` | string | yes |
| `error_message` | string | yes |
| `findings` | object | yes |

### `EvidenceRead`
| Field | Type | Nullable |
|-------|------|----------|
| `id` | string | no |
| `audit_run_id` | string | no |
| `source` | string | no |
| `resource_id` | string | no |
| `observed_state` | string | no |
| `evidence_id` | string | yes |
| `evidence_type` | string | yes |
| `location` | string | yes |
| `confidence` | float | yes |
| `is_direct` | boolean | yes |
| `observed_at` | datetime | yes |
| `provenance` | object | yes |
| `created_at` | datetime | no |

### `AuditTaskRead`
| Field | Type | Nullable |
|-------|------|----------|
| `id` | string | no |
| `audit_run_id` | string | no |
| `task_type` | string | no |
| `status` | string | no |
| `step_no` | integer | yes |
| `phase` | string | yes |
| `system_id` | string | yes |
| `resource_id` | string | yes |
| `operation` | string | yes |
| `observed_state` | string | yes |
| `evidence_id` | string | yes |
| `description` | string | yes |
| `created_at` | datetime | no |
| `completed_at` | datetime | yes |

---

## Known Limitations

1. **No authentication or authorization.** All endpoints are publicly accessible. There is no concept of a logged-in user, API key, or bearer token.
2. **No tenant isolation.** Any caller can read/write any workspace. Workspace IDs provide logical grouping only, not access control.
3. **Synchronous audit execution.** `POST /audit-requests/{request_id}/runs` blocks until the audit engine finishes. Long-running audits will hold the HTTP connection open.
4. **No DELETE or PATCH endpoints.** Workspaces, audit requests, runs, evidence, and tasks are immutable once created. Cascade deletes exist at the database level but are not exposed via the API.
5. **No total count in list responses.** Pagination cannot display "page X of Y" without client-side heuristics.
6. **Email validation is minimal.** Only checks for the presence of `@`; no RFC 5322 compliance.
7. **No rate limiting.** The API does not throttle requests.
8. **`findings` is an opaque JSON blob.** Its internal structure depends on the audit engine and is not schema-validated by the API layer.
