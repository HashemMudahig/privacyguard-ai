# PrivacyGuard AI — Frontend Integration Guide

This guide explains how a TypeScript/React frontend should integrate with the PrivacyGuard AI platform API.

---

## Table of Contents

1. [TypeScript Type Definitions](#typescript-type-definitions)
2. [API Client Setup](#api-client-setup)
3. [Calling Each Endpoint](#calling-each-endpoint)
4. [Entity Lifecycle](#entity-lifecycle)
5. [Error Handling Patterns](#error-handling-patterns)
6. [What NOT to Assume](#what-not-to-assume)

---

## TypeScript Type Definitions

These types mirror the backend Pydantic schemas exactly.

```typescript
// ---- Workspace ----

export interface WorkspaceCreate {
  id: string;   // 1–64 chars, client-chosen slug
  name: string; // 1–255 chars
}

export interface Workspace {
  id: string;
  name: string;
  created_at: string; // ISO 8601
}

// ---- Audit Request ----

export interface AuditRequestCreate {
  request_id: string;   // 1–128 chars, unique within workspace
  email: string;        // must contain '@'
  audit_at: string;     // ISO 8601
  request_text: string; // ≥ 1 char
}

export interface AuditRequest {
  id: string;             // UUID — internal PK (server-generated)
  workspace_id: string;
  request_id: string;     // caller-facing business ID
  email: string;
  audit_at: string;       // ISO 8601
  request_text: string;
  created_at: string;     // ISO 8601
}

// ---- Audit Run ----

export type RunStatus = "PENDING" | "RUNNING" | "COMPLETED" | "FAILED";

export interface AuditRun {
  id: string;
  audit_request_id: string;
  status: RunStatus;
  step_count: number;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  verification_status: string | null;  // e.g. "VERIFIED_DELETED", "NOT_DELETED"
  summary: string | null;
  error_message: string | null;
  findings: Record<string, unknown> | null;
}

// ---- Evidence ----

export interface Evidence {
  id: string;
  audit_run_id: string;
  source: string;
  resource_id: string;
  observed_state: string;
  evidence_id: string | null;
  evidence_type: string | null;
  location: string | null;
  confidence: number | null;
  is_direct: boolean | null;
  observed_at: string | null;
  provenance: Record<string, unknown> | null;
  created_at: string;
}

// ---- Audit Task ----

export type TaskStatus = "PENDING" | "COMPLETED" | "FAILED";

export interface AuditTask {
  id: string;
  audit_run_id: string;
  task_type: string;
  status: TaskStatus;
  step_no: number | null;
  phase: string | null;
  system_id: string | null;
  resource_id: string | null;
  operation: string | null;
  observed_state: string | null;
  evidence_id: string | null;
  description: string | null;
  created_at: string;
  completed_at: string | null;
}

// ---- Error ----

export interface ApiError {
  detail: string;
}
```

---

## API Client Setup

```typescript
const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`, {
    headers: { "Content-Type": "application/json", ...options.headers },
    ...options,
  });

  if (!response.ok) {
    const body: ApiError = await response.json().catch(() => ({
      detail: response.statusText,
    }));
    throw new ApiResponseError(response.status, body.detail);
  }

  return response.json() as Promise<T>;
}

class ApiResponseError extends Error {
  constructor(
    public status: number,
    public detail: string,
  ) {
    super(`API ${status}: ${detail}`);
    this.name = "ApiResponseError";
  }
}
```

---

## Calling Each Endpoint

### Workspaces

```typescript
// List workspaces
async function listWorkspaces(
  limit = 50,
  offset = 0,
): Promise<Workspace[]> {
  return apiFetch<Workspace[]>(
    `/api/v1/workspaces?limit=${limit}&offset=${offset}`,
  );
}

// Create workspace
async function createWorkspace(
  payload: WorkspaceCreate,
): Promise<Workspace> {
  return apiFetch<Workspace>("/api/v1/workspaces", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// Get single workspace
async function getWorkspace(workspaceId: string): Promise<Workspace> {
  return apiFetch<Workspace>(`/api/v1/workspaces/${workspaceId}`);
}
```

### Audit Requests

```typescript
// List audit requests for a workspace
async function listAuditRequests(
  workspaceId: string,
  limit = 50,
  offset = 0,
): Promise<AuditRequest[]> {
  const params = new URLSearchParams({
    workspace_id: workspaceId,
    limit: String(limit),
    offset: String(offset),
  });
  return apiFetch<AuditRequest[]>(`/api/v1/audit-requests?${params}`);
}

// Create audit request
async function createAuditRequest(
  workspaceId: string,
  payload: AuditRequestCreate,
): Promise<AuditRequest> {
  return apiFetch<AuditRequest>(
    `/api/v1/audit-requests?workspace_id=${encodeURIComponent(workspaceId)}`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

// Get single audit request
async function getAuditRequest(id: string): Promise<AuditRequest> {
  return apiFetch<AuditRequest>(`/api/v1/audit-requests/${id}`);
}
```

### Audit Runs

```typescript
// Trigger a new run (synchronous — may take several seconds)
async function triggerRun(auditRequestId: string): Promise<AuditRun> {
  return apiFetch<AuditRun>(
    `/api/v1/audit-requests/${auditRequestId}/runs`,
    { method: "POST" },
  );
}

// List runs with optional filters
async function listRuns(opts?: {
  auditRequestId?: string;
  status?: RunStatus;
  limit?: number;
  offset?: number;
}): Promise<AuditRun[]> {
  const params = new URLSearchParams();
  if (opts?.auditRequestId) params.set("audit_request_id", opts.auditRequestId);
  if (opts?.status) params.set("status", opts.status);
  params.set("limit", String(opts?.limit ?? 50));
  params.set("offset", String(opts?.offset ?? 0));
  return apiFetch<AuditRun[]>(`/api/v1/audit-runs?${params}`);
}

// Get single run
async function getRun(runId: string): Promise<AuditRun> {
  return apiFetch<AuditRun>(`/api/v1/audit-runs/${runId}`);
}
```

### Evidence & Tasks

```typescript
// List evidence for a run
async function listEvidence(runId: string): Promise<Evidence[]> {
  return apiFetch<Evidence[]>(`/api/v1/audit-runs/${runId}/evidence`);
}

// List tasks for a run
async function listTasks(runId: string): Promise<AuditTask[]> {
  return apiFetch<AuditTask[]>(`/api/v1/audit-runs/${runId}/tasks`);
}
```

---

## Entity Lifecycle

```
┌──────────┐     1:N      ┌──────────────┐     1:N     ┌──────────┐
│ Workspace├─────────────►│ AuditRequest ├────────────►│ AuditRun │
│          │              │              │             │          │
│ id (PK)  │              │ id (UUID PK) │             │ id (PK)  │
│ name     │              │ request_id   │             │ status   │
└──────────┘              │ email        │             │ verif.   │
                          │ audit_at     │             └────┬─────┘
                          └──────────────┘                  │
                                                    ┌──────┴──────┐
                                                    │             │
                                               1:N  ▼        1:N  ▼
                                          ┌──────────┐    ┌───────────┐
                                          │ Evidence │    │ AuditTask │
                                          │          │    │           │
                                          │ source   │    │ task_type │
                                          │ state    │    │ phase     │
                                          │ confid.  │    │ operation │
                                          └──────────┘    └───────────┘
```

### Typical Flow

1. **Create a Workspace** — `POST /api/v1/workspaces`
2. **Create an Audit Request** — `POST /api/v1/audit-requests?workspace_id=<id>` with the deletion-request details.
3. **Trigger a Run** — `POST /api/v1/audit-requests/{id}/runs`. This executes the audit engine synchronously and returns the completed run.
4. **Inspect Results** — Read `AuditRun.status`, `verification_status`, `summary`, and `findings`.
5. **Drill Into Evidence** — `GET /api/v1/audit-runs/{run_id}/evidence` to see what data points the engine observed.
6. **Drill Into Tasks** — `GET /api/v1/audit-runs/{run_id}/tasks` to see the step-by-step execution plan.

### Status Transitions

```
AuditRun.status:
  PENDING ──► RUNNING ──► COMPLETED  (happy path)
  PENDING ──► RUNNING ──► FAILED     (engine error)

AuditRun.verification_status:
  null (while PENDING/RUNNING/FAILED)
  "VERIFIED_DELETED" | "NOT_DELETED" | "PARTIALLY_DELETED" | "INCONCLUSIVE" (when COMPLETED)
```

### Idempotency

- If you call `POST .../runs` while a `PENDING` or `RUNNING` run exists for that audit request, the existing run is returned. No duplicate is created.
- If you call `POST /api/v1/workspaces` with an `id` that already exists, you get `409 Conflict`.
- If you call `POST /api/v1/audit-requests` with a `request_id` that already exists in the same workspace, you get `409 Conflict`.

---

## Error Handling Patterns

### Catching Errors

```typescript
try {
  const run = await triggerRun(auditRequestId);
  // Handle completed or failed run
  if (run.status === "FAILED") {
    console.error("Audit failed:", run.error_message);
  }
} catch (error) {
  if (error instanceof ApiResponseError) {
    switch (error.status) {
      case 404:
        // Audit request not found — invalid ID or deleted
        break;
      case 409:
        // Conflict — duplicate identifier
        break;
      case 422:
        // Validation error — fix the request payload
        break;
      case 500:
        // Audit engine crashed — retry or alert user
        break;
      case 503:
        // Service not ready — back off and retry
        break;
    }
  }
}
```

### Validation Errors (422)

FastAPI returns a structured body for 422 errors:

```json
{
  "detail": [
    {
      "loc": ["body", "email"],
      "msg": "email must contain '@'",
      "type": "value_error"
    }
  ]
}
```

You can parse `detail` as an array to show field-level errors in forms.

### Recommended Retry Strategy

| Status | Action |
|--------|--------|
| 409 | Don't retry — it's a business-logic conflict |
| 422 | Don't retry — fix the request |
| 404 | Don't retry — resource genuinely missing |
| 500 | Retry once after 2s, then alert the user |
| 503 | Exponential backoff (1s, 2s, 4s, …) up to 30s |

---

## What NOT to Assume

> [!CAUTION]
> These are critical correctness traps. Getting any wrong can produce misleading audit dashboards.

### 1. `COMPLETED` ≠ Verified Deletion

A run with `status: "COMPLETED"` only means the **engine finished executing**. Check `verification_status` for the actual audit outcome:
- `VERIFIED_DELETED` — deletion confirmed with evidence
- `NOT_DELETED` — data was found still present
- `PARTIALLY_DELETED` — some systems deleted, others did not
- `INCONCLUSIVE` — not enough evidence to decide

```typescript
// ✅ Correct
const isDeleted = run.verification_status === "VERIFIED_DELETED";

// ❌ Wrong — this only checks execution success, not the audit result
const isDeleted = run.status === "COMPLETED";
```

### 2. Missing Evidence ≠ Proof of Anything

An empty evidence array means the engine couldn't find or access evidence. It does **not** mean deletion was verified or denied.

```typescript
// ❌ Wrong
if (evidence.length === 0) showBadge("All Clear");

// ✅ Correct — rely on verification_status, not evidence count
if (run.verification_status === "VERIFIED_DELETED") showBadge("Verified");
```

### 3. `findings` Has No Guaranteed Schema

`AuditRun.findings` is an opaque JSON object whose structure depends on the audit engine version. Always access fields defensively:

```typescript
const gaps = (run.findings as any)?.coverage_gaps ?? [];
```

### 4. `id` vs `request_id`

- **`AuditRequest.id`** is the server-generated UUID used in URL paths.
- **`AuditRequest.request_id`** is the client-supplied business identifier (e.g. `"case_05"`).
- When calling `GET /api/v1/audit-requests/{request_id}`, pass the **UUID `id`**, not the business `request_id`.

### 5. No Auth Means No Access Control

The API currently has **no authentication**. Do not store sensitive tokens or display the API as user-scoped. Any client can read any workspace.

### 6. Runs Are Synchronous

`POST .../runs` blocks until the engine finishes. Set a generous client-side timeout (60s+) or implement a loading spinner. The endpoint may take several seconds for complex audits.

### 7. No Total Count in Pagination

List endpoints return a plain array with no `total` field. To build "page X of Y" UI, you must either:
- Fetch all pages incrementally, or
- Request `limit + 1` items to detect whether more exist.

### 8. `step_count` Is Not Evidence Count

`AuditRun.step_count` reflects the number of audit-pipeline **steps**, not the number of evidence records. Query the evidence endpoint separately.
