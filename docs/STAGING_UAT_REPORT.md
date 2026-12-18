# ResearchGraph AI — Staging User Acceptance Testing (UAT) Matrix

Status legend:
- `NOT_EXECUTED — Pending Staging Environment`: Human browser UAT against deployed staging URLs has not been run locally.
- Unexecuted UAT items are explicitly **never** marked as `PASS`.

## Journey A — Workspace Organizer
| Test ID | Preconditions | Steps | Expected Result | Actual Result | Status | Defect Severity |
|---|---|---|---|---|---|---|
| UAT-A1 | Staging account signed in | Create workspace, add folder, attach paper, switch views (Cards / Board / Matrix), change status to `Reading`, save notes, refresh | Workspace, folder assignment, status, and notes persist from cloud | Pending live browser session against staging Supabase | `NOT_EXECUTED — Pending Staging Environment` | — |

## Journey B — Private PDF Upload & Ingestion
| Test ID | Preconditions | Steps | Expected Result | Actual Result | Status | Defect Severity |
|---|---|---|---|---|---|---|
| UAT-B1 | Workspace created | Upload valid <40 MB academic PDF; poll status; open Paper Examiner; preview/download PDF | PDF uploads privately, indexes via ChromaDB & Neo4j, shows authentic text/chunks, streams PDF cleanly | Pending live staging upload; mocked + local PersistentClient path verified in pytest | `NOT_EXECUTED — Pending Staging Environment` | — |

## Journey C — Grounded Research Assistant
| Test ID | Preconditions | Steps | Expected Result | Actual Result | Status | Defect Severity |
|---|---|---|---|---|---|---|
| UAT-C1 | >=1 indexed paper | Ask workspace-scoped question, click citation chip, ask follow-up, reload page | Grounded answer with valid `[S#]` links to exact passage; history survives reload | Pending live LLM/staging test | `NOT_EXECUTED — Pending Staging Environment` | — |

## Journey D — Knowledge Graph Explorer
| Test ID | Preconditions | Steps | Expected Result | Actual Result | Status | Defect Severity |
|---|---|---|---|---|---|---|
| UAT-D1 | Graph indexed | Open Graph Explorer, filter by Entity type, click edge to inspect supporting passage, open paper details | Entity nodes, relationships, and exact chunk provenance render accurately | Pending live Neo4j staging run | `NOT_EXECUTED — Pending Staging Environment` | — |

## Journey E — Research Intelligence Workflows
| Test ID | Preconditions | Steps | Expected Result | Actual Result | Status | Defect Severity |
|---|---|---|---|---|---|---|
| UAT-E1 | >=2 indexed papers | Run Literature Review, Compare (12+ dimensions + Cell Evidence Inspector), and Research Gap Analysis; save deliverables and reopen | Validated citations, safe `"Not reported in the selected source"`, `verified_global_novelty: false`, cloud deliverables reopen | Pending live staging execution | `NOT_EXECUTED — Pending Staging Environment` | — |

## Journey F — Cross-User Security & Isolation
| Test ID | Preconditions | Steps | Expected Result | Actual Result | Status | Defect Severity |
|---|---|---|---|---|---|---|
| UAT-F1 | Staging Users A & B | As User B, request User A's workspace/paper/PDF/chat/deliverable IDs | All requests fail closed (`404`) without leaking titles, passages, Storage paths, or stack traces | Pending live two-user browser/API run against staging | `NOT_EXECUTED — Pending Staging Environment` | — |
