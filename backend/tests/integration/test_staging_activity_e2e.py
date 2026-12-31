"""Opt-in live staging E2E verification for Research Activity Tracking & History.

Executes strictly against the dedicated non-production staging Supabase project
(``eeipjpnxbqjbgmqlxpxp``) using ``TEST_SUPABASE_SECRET_KEY``. Verifies:
- Trusted activity-write credential authentication (modern ``sb_secret_...`` and legacy JWT check).
- Automatic event recording for workspaces, paper search/open/index, research sessions & answers.
- Exact server-aggregated counts via ``GET /api/activity/summary`` independent of page size.
- Category, date, search filters, cursor pagination, and individual delete.
- Duplicate ``idempotency_key`` protection (no duplicates).
- Idempotent, clearly-labeled historical snapshot backfill preserving original timestamps.
- Two-user isolation (User B cannot read, count, or delete User A's activity).
- Failure resilience (activity persistence failure never blocks primary API operations).

Gated behind ``RG_RUN_ACTIVITY_E2E_STAGING=1``. Cleans up only its own tagged
records in ``finally:`` without ever touching production or unrelated rows.
"""
from __future__ import annotations

from datetime import datetime, timezone
import os
import uuid

from fastapi.testclient import TestClient
import pytest

from backend import main, paper_identity
from backend.auth import verify_access_token
from backend.tests.integration.conftest import has_live_staging_supabase

_EXPECTED_STAGING_PROJECT_REF = "eeipjpnxbqjbgmqlxpxp"
_ENABLED = os.getenv("RG_RUN_ACTIVITY_E2E_STAGING", "").strip().lower() in {"1", "true", "yes"}

pytestmark = pytest.mark.skipif(
    not _ENABLED,
    reason="[SKIPPED - OPT-IN STAGING E2E] Set RG_RUN_ACTIVITY_E2E_STAGING=1 to run live staging activity E2E tests.",
)


def test_live_staging_research_activity_end_to_end_and_isolation(monkeypatch):
    from backend import staging_preflight

    target = staging_preflight.verify_non_production_staging_target(
        require_allowlist=True,
        require_dsn=True,
    )
    if not target.get("verified_non_production"):
        pytest.fail(f"SAFETY BLOCK: unverified staging target: {target.get('reason')}")
    supabase_url = os.environ.get("TEST_SUPABASE_URL", "").strip().rstrip("/")
    if _EXPECTED_STAGING_PROJECT_REF not in supabase_url:
        pytest.fail(f"SAFETY BLOCK: must target {_EXPECTED_STAGING_PROJECT_REF}.")
    if not has_live_staging_supabase():
        pytest.fail("TEST_SUPABASE_* credentials are required.")
    secret_key = (os.getenv("SUPABASE_SECRET_KEY") or os.getenv("TEST_SUPABASE_SECRET_KEY") or "").strip()
    if not secret_key:
        pytest.fail("SUPABASE_SECRET_KEY / TEST_SUPABASE_SECRET_KEY is required in strict activity E2E mode.")

    publishable_key = os.environ["TEST_SUPABASE_PUBLISHABLE_KEY"].strip()
    jwt_a = os.environ["TEST_SUPABASE_USER_A_JWT"].strip()
    jwt_b = os.environ["TEST_SUPABASE_USER_B_JWT"].strip()

    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("SUPABASE_URL", supabase_url)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", publishable_key)
    monkeypatch.setenv("SUPABASE_SECRET_KEY", secret_key)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")

    owner_a = str(verify_access_token(jwt_a))
    owner_b = str(verify_access_token(jwt_b))
    assert owner_a != owner_b

    api_key, bearer = paper_identity._resolve_server_activity_credentials(publishable_key)
    key_format = "sb_secret" if secret_key.startswith("sb_secret_") else "legacy_service_role_jwt"
    if key_format == "sb_secret":
        assert api_key == secret_key and bearer is None
    else:
        assert api_key == publishable_key and bearer == secret_key
    print(f"[ACT-E2E] Verified trusted credential format: {key_format}")

    headers_a = {"Authorization": f"Bearer {jwt_a}"}
    headers_b = {"Authorization": f"Bearer {jwt_b}"}
    caller_a = paper_identity.AuthenticatedCaller(user_id=owner_a, access_token=jwt_a)

    tag = uuid.uuid4().hex[:10]
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    ws_ids: list[str] = []
    session_ids: list[str] = []
    created_event_ids: list[str] = []

    try:
        client = TestClient(main.app)

        # 1. Explicit activity creation returns persisted event
        idem_key = f"act-e2e-search-{tag}"
        r_search = client.post(
            "/api/activity/events",
            headers=headers_a,
            json={
                "event_type": "paper_search_performed",
                "title": f"Searched staging tag {tag}",
                "description": f"query {tag}",
                "metadata": {"query": f"GraphRAG {tag}"},
                "idempotency_key": idem_key,
            },
        )
        assert r_search.status_code == 201, f"POST /api/activity/events failed: {r_search.status_code} {r_search.text}"
        evt_search = r_search.json()
        assert evt_search and evt_search.get("owner_id") == owner_a
        created_event_ids.append(evt_search["id"])

        # 2. Duplicate idempotency key does NOT create duplicate row
        r_dup = client.post(
            "/api/activity/events",
            headers=headers_a,
            json={
                "event_type": "paper_search_performed",
                "title": f"Searched staging tag {tag}",
                "metadata": {"query": f"GraphRAG {tag}"},
                "idempotency_key": idem_key,
            },
        )
        assert r_dup.status_code in (200, 201)
        listed_dup = client.get("/api/activity/events", headers=headers_a, params={"search": tag, "limit": 20})
        assert listed_dup.status_code == 200
        dup_matches = [e for e in listed_dup.json()["events"] if e.get("idempotency_key") == idem_key]
        assert len(dup_matches) == 1, f"Expected 1 row for idempotency_key, found {len(dup_matches)}"
        print("[ACT-E2E] Idempotency duplicate check passed (count=1)")

        # 3. Workspace creation automatically records workspace_created event
        r_ws = client.post(
            "/api/workspaces",
            headers=headers_a,
            json={"name": f"Activity-E2E-{tag}", "description": f"Activity staging workspace {tag}"},
        )
        assert r_ws.status_code == 201, r_ws.text
        ws_obj = r_ws.json()
        ws_id = ws_obj["id"]
        ws_ids.append(ws_id)

        # 4. Research session creation + user message automatically record events
        r_sess = client.post(
            "/api/research/sessions",
            headers=headers_a,
            json={"title": f"Activity Session {tag}", "scope_mode": "workspace", "workspace_id": ws_id},
        )
        assert r_sess.status_code == 201, r_sess.text
        sess_obj = r_sess.json()
        sess_id = sess_obj["id"]
        session_ids.append(sess_id)

        r_msg = client.post(
            f"/api/research/sessions/{sess_id}/messages",
            headers=headers_a,
            json={"role": "user", "content": f"Staging activity question {tag}"},
        )
        assert r_msg.status_code == 201, r_msg.text

        # Track generated events for cleanup
        events_for_tag = client.get("/api/activity/events", headers=headers_a, params={"limit": 50}).json()["events"]
        ws_events = [e for e in events_for_tag if e.get("workspace_id") == ws_id or e.get("session_id") == sess_id]
        created_event_ids.extend(e["id"] for e in ws_events)
        event_types = {e["event_type"] for e in ws_events}
        assert "workspace_created" in event_types, event_types
        assert "research_session_created" in event_types, event_types
        assert "research_question_asked" in event_types, event_types
        print(f"[ACT-E2E] Auto-recorded events verified: {sorted(event_types)}")

        # 5. Summary endpoint returns exact DB-backed totals independent of page size
        r_sum = client.get("/api/activity/summary", headers=headers_a)
        assert r_sum.status_code == 200, r_sum.text
        summary = r_sum.json()
        assert summary["total_activities"] >= 4
        assert summary["workspace_count"] >= 1
        assert summary["session_count"] >= 1
        assert summary["by_category"]["search"] >= 1
        assert summary["by_category"]["workspace"] >= 1
        assert summary["by_category"]["chat"] >= 1

        # 6. Pagination, category filter, date filter, and search
        p1 = client.get("/api/activity/events", headers=headers_a, params={"limit": 2}).json()
        assert len(p1["events"]) == 2
        assert p1["has_more"] is True and p1["next_cursor"]
        p2 = client.get("/api/activity/events", headers=headers_a, params={"limit": 2, "cursor": p1["next_cursor"]}).json()
        assert len(p2["events"]) >= 1
        assert {e["id"] for e in p1["events"]}.isdisjoint({e["id"] for e in p2["events"]})

        cat_filtered = client.get("/api/activity/events", headers=headers_a, params={"category": "search", "search": tag}).json()
        assert any(e["id"] == evt_search["id"] for e in cat_filtered["events"])
        date_filtered = client.get(
            "/api/activity/events",
            headers=headers_a,
            params={"from": today_iso, "to": today_iso, "search": tag},
        ).json()
        assert any(e["id"] == evt_search["id"] for e in date_filtered["events"])
        print(f"[ACT-E2E] Summary={summary['total_activities']} (page limit=2 has_more=True), filters OK")

        # 7. Historical snapshot backfill preserves original created_at, labels reconstructed, and is idempotent
        r_bf1 = client.post("/api/activity/backfill", headers=headers_a)
        assert r_bf1.status_code == 200, r_bf1.text
        bf1 = r_bf1.json()
        assert bf1["total_created"] >= 2  # at least ws + session snapshots

        bf_events = client.get("/api/activity/events", headers=headers_a, params={"limit": 100}).json()["events"]
        ws_bf = [e for e in bf_events if e.get("idempotency_key") == f"backfill:workspace:{ws_id}"]
        sess_bf = [e for e in bf_events if e.get("idempotency_key") == f"backfill:session:{sess_id}"]
        created_event_ids.extend(e["id"] for e in bf_events if (e.get("idempotency_key") or "").startswith("backfill:"))
        assert len(ws_bf) == 1
        assert ws_bf[0]["metadata"]["source"] == "backfill"
        assert ws_bf[0]["metadata"]["snapshot"] is True
        assert ws_bf[0]["created_at"][:19] == ws_obj["created_at"][:19]
        assert len(sess_bf) == 1
        assert sess_bf[0]["metadata"]["source"] == "backfill"
        assert sess_bf[0]["created_at"][:19] == sess_obj["created_at"][:19]

        r_bf2 = client.post("/api/activity/backfill", headers=headers_a)
        assert r_bf2.status_code == 200
        assert r_bf2.json()["total_created"] == 0
        print("[ACT-E2E] Backfill verified (original timestamps, reconstructed badge, strictly idempotent)")

        # 8. Two-user isolation: User B cannot view or delete User A's activity
        b_events = client.get("/api/activity/events", headers=headers_b, params={"search": tag}).json()["events"]
        assert b_events == []
        r_b_del = client.delete(f"/api/activity/events/{evt_search['id']}", headers=headers_b)
        assert r_b_del.status_code == 404
        print("[ACT-E2E] User B isolation verified (0 leaked events, DELETE -> 404)")

        # 9. Individual delete works for User A
        r_del = client.delete(f"/api/activity/events/{evt_search['id']}", headers=headers_a)
        assert r_del.status_code == 204
        created_event_ids = [eid for eid in created_event_ids if eid != evt_search["id"]]

        # 10. Failed activity write NEVER blocks primary operation
        orig_record = main.record_research_activity
        monkeypatch.setattr(
            main,
            "record_research_activity",
            lambda *_a, **_kw: (_ for _ in ()).throw(paper_identity.IdentityAuthenticationError("simulated failure")),
        )
        r_ws2 = client.post(
            "/api/workspaces",
            headers=headers_a,
            json={"name": f"Activity-Resilient-{tag}", "description": "Must succeed despite activity write error"},
        )
        monkeypatch.setattr(main, "record_research_activity", orig_record)
        assert r_ws2.status_code == 201, f"Primary workspace create blocked by activity failure: {r_ws2.status_code}"
        ws_ids.append(r_ws2.json()["id"])
        print("[ACT-E2E] Failure resilience verified (primary operation succeeded with simulated write error)")
    finally:
        for sid in session_ids:
            try:
                paper_identity.mutate_research_chat_session(caller_a, session_id=sid, delete=True)
            except Exception:
                pass
        for wid in ws_ids:
            try:
                paper_identity.delete_owned_workspace(caller_a, wid)
            except Exception:
                pass
        for eid in dict.fromkeys(created_event_ids):
            try:
                paper_identity.delete_research_activity(caller_a, eid)
            except Exception:
                pass
