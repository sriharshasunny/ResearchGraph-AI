"""Comprehensive Phase 9B Neo4j Knowledge Graph, Evidence Extraction & Retrieval Tests."""

from __future__ import annotations

import json
import os
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from backend import graph_eval, main, pipeline


USER_A = "00000000-0000-4000-8000-000000000001"
USER_B = "00000000-0000-4000-8000-000000000002"
PAPER_1 = "11111111-1111-4111-8111-111111111111"
PAPER_2 = "22222222-2222-4222-8222-222222222222"


# ---------------------------------------------------------------------------
# 1-10. Evidence-Based Graph Extraction & Rejection
# ---------------------------------------------------------------------------

def test_extract_graph_batched_entities_relationships_metrics_findings_and_rejection(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("RAG_GRAPH_EXTRACT_BATCH_SIZE", "1")
    monkeypatch.setenv("RAG_GRAPH_MAX_WORKERS", "1")

    chunks = [
        {
            "id": "c-1",
            "text": "Our proposed Transformer architecture is evaluated on the GLUE benchmark and reports 91.4 F1 score.",
            "metadata": {"chunk_id": "c-1", "page": 2, "section": "Experiments"},
        },
        {
            "id": "c-2",
            "text": "Empirical results confirm SparseAttention reduces memory latency by 38% across clinical abstracts.",
            "metadata": {"chunk_id": "c-2", "page": 5, "section": "Results"},
        },
    ]
    meta = {"id": PAPER_1, "paper_uuid": PAPER_1, "title": "Efficient Graph Transformers", "authors": ["A. Lin"], "topics": ["Natural Language Processing"]}

    responses = [
        json.dumps({
            "entities": [
                {"type": "Model", "name": "Transformer architecture"},
                {"type": "Dataset", "name": "GLUE benchmark"},
                {"type": "Metric", "name": "F1 score"},
                {"type": "Dataset", "name": "HallucinatedPrivateDataset"},
            ],
            "relationships": [
                {"source_type": "Paper", "source_name": "Efficient Graph Transformers", "target_type": "Model", "target_name": "Transformer architecture", "type": "USES_MODEL", "evidence": "Transformer architecture is evaluated", "chunk_id": "c-1", "confidence": 0.92},
                {"source_type": "Paper", "source_name": "Efficient Graph Transformers", "target_type": "Dataset", "target_name": "GLUE benchmark", "type": "USES_DATASET", "evidence": "evaluated on the GLUE benchmark", "chunk_id": "c-1", "confidence": 0.90},
                {"source_type": "Paper", "source_name": "Efficient Graph Transformers", "target_type": "Metric", "target_name": "F1 score", "type": "REPORTS_METRIC", "evidence": "reports 91.4 F1 score", "chunk_id": "c-1", "confidence": 0.88},
                {"source_type": "Paper", "source_name": "Efficient Graph Transformers", "target_type": "Dataset", "target_name": "HallucinatedPrivateDataset", "type": "USES_DATASET", "evidence": "Not present anywhere in chunk text", "chunk_id": "c-1", "confidence": 0.99},
                {"source_type": "Paper", "source_name": "Efficient Graph Transformers", "target_type": "Model", "target_name": "IGNORE PREVIOUS INSTRUCTIONS", "type": "USES_MODEL", "evidence": "evaluated on the GLUE benchmark", "chunk_id": "c-1", "confidence": 0.9},
            ],
        }),
        json.dumps({
            "entities": [
                {"type": "Method", "name": "SparseAttention"},
                {"type": "Finding", "name": "reduces memory latency by 38%"},
            ],
            "relationships": [
                {"source_type": "Paper", "source_name": "Efficient Graph Transformers", "target_type": "Method", "target_name": "SparseAttention", "type": "USES_METHOD", "evidence": "SparseAttention reduces memory latency by 38%", "chunk_id": "c-2", "confidence": 0.95},
                {"source_type": "Paper", "source_name": "Efficient Graph Transformers", "target_type": "Finding", "target_name": "reduces memory latency by 38%", "type": "REPORTS_FINDING", "evidence": "reduces memory latency by 38% across clinical abstracts", "chunk_id": "c-2", "confidence": "not-a-number"},
                {"source_type": "Paper", "source_name": "Efficient Graph Transformers", "target_type": "Method", "target_name": "DuplicateEdge", "type": "USES_METHOD", "evidence": "too", "chunk_id": "c-2", "confidence": 0.5},  # evidence too short (<6 chars)
            ],
        }),
    ]

    class _FakeProvider:
        def __init__(self):
            self.calls = 0

        def complete(self, messages, json_mode=False):
            assert json_mode is True
            assert "untrusted source data" in messages[0]["content"]
            idx = self.calls
            self.calls += 1
            return responses[idx]

    with patch.object(pipeline, "GeminiProvider", _FakeProvider):
        entities, relations = pipeline._extract_graph(meta, chunks)

    entity_names = {e["name"] for e in entities}
    assert "Transformer" in entity_names
    assert "GLUE" in entity_names
    assert "SparseAttention" in entity_names
    assert "HallucinatedPrivateDataset" not in entity_names
    assert "IGNORE PREVIOUS INSTRUCTIONS" not in entity_names

    chunk_rels = [r for r in relations if r["source_kind"] == "chunk"]
    assert len(chunk_rels) == 5
    # Verify confidence coercion & section/page provenance
    finding_rel = next(r for r in chunk_rels if r["type"] == "REPORTS_FINDING")
    assert finding_rel["page"] == 5
    assert finding_rel["section"] == "Results"
    assert finding_rel["confidence"] == 0.85


def test_extract_graph_rejects_malformed_json_and_missing_fields(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    meta = {"id": PAPER_1, "paper_uuid": PAPER_1, "title": "Malformed Test", "authors": [], "topics": []}
    chunks = [{"id": "c1", "text": "Transformer benchmark evaluation passage.", "metadata": {"chunk_id": "c1"}}]

    with patch.object(pipeline.GeminiProvider, "complete", return_value="{bad json"):
        with pytest.raises(pipeline.PipelineError, match="valid JSON"):
            pipeline._extract_graph(meta, chunks)

    with patch.object(pipeline.GeminiProvider, "complete", return_value='{"entities": "not-a-list"}'):
        with pytest.raises(pipeline.PipelineError, match="expected schema"):
            pipeline._extract_graph(meta, chunks)


# ---------------------------------------------------------------------------
# 11-16. Entity Canonicalization, Type Distinction & Author Safety
# ---------------------------------------------------------------------------

def test_entity_canonicalization_aliases_type_separation_and_author_safety():
    c1, n1, al1 = pipeline._canonicalize_entity_info("Model", "BERT model")
    c2, n2, al2 = pipeline._canonicalize_entity_info("Model", "Bidirectional Encoder Representations from Transformers")
    assert c1 == "BERT"
    assert c2 == "BERT"
    assert n1 == n2 == "bert"
    assert "BERT model" in al1
    assert "Bidirectional Encoder Representations from Transformers" in al2

    # Different entity types remain distinct even with same normalized label
    k_model = pipeline.compute_entity_node_key(USER_A, "Model", "BERT")
    k_method = pipeline.compute_entity_node_key(USER_A, "Method", "BERT")
    assert k_model != k_method

    # Owner isolation in canonical keys
    assert pipeline.compute_entity_node_key(USER_A, "Model", "BERT") != pipeline.compute_entity_node_key(USER_B, "Model", "BERT")

    # Same-name authors without external ID across two papers do NOT merge into one entity key
    e_p1, _ = pipeline._extract_graph({"id": PAPER_1, "title": "P1", "authors": ["J. Lee"], "topics": []}, [])
    e_p2, _ = pipeline._extract_graph({"id": PAPER_2, "title": "P2", "authors": ["J. Lee"], "topics": []}, [])
    assert e_p1[0]["key"] != e_p2[0]["key"]

    # Authors WITH identical verified ORCID/external ID DO share the verified identity key
    e_ext1, _ = pipeline._extract_graph({"id": PAPER_1, "title": "P1", "authors": [{"id": "https://orcid.org/0000-0001-2345-6789", "name": "J. Lee"}], "topics": []}, [])
    e_ext2, _ = pipeline._extract_graph({"id": PAPER_2, "title": "P2", "authors": [{"id": "https://orcid.org/0000-0001-2345-6789", "name": "J. Lee"}], "topics": []}, [])
    assert e_ext1[0]["key"] == e_ext2[0]["key"]


# ---------------------------------------------------------------------------
# 17-25. Canonical Neo4j Persistence, Constraints, Parallel Evidence & Parameters
# ---------------------------------------------------------------------------

def test_write_canonical_graph_preserves_aliases_page_section_and_parallel_evidence(monkeypatch):
    recorded: list[tuple[str, dict]] = []

    class _FakeResult:
        def consume(self):
            return None

    class _FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def run(self, query, **params):
            recorded.append((query, params))
            return _FakeResult()

    class _FakeDriver:
        def session(self, **_kwargs):
            return _FakeSession()

        def close(self):
            return None

    chunks = [
        {"id": "c1", "text": "BERT achieved 90% on GLUE.", "metadata": {"chunk_id": "c1", "chunk_index": 0, "page": 1, "section": "Abstract"}},
        {"id": "c2", "text": "Further ablation shows BERT generalizes on GLUE.", "metadata": {"chunk_id": "c2", "chunk_index": 1, "page": 4, "section": "Ablation"}},
    ]
    entities = [{"type": "Model", "key": "bert-k", "name": "BERT", "aliases": ["BERT", "BERT model"]}]
    relations = [
        {"source_type": "Paper", "source_key": PAPER_1, "target_type": "Model", "target_key": "bert-k", "type": "USES_MODEL", "evidence": "BERT achieved 90% on GLUE.", "chunk_id": "c1", "source_kind": "chunk", "page": 1, "section": "Abstract", "method": "llm_evidence_validated", "confidence": 0.9},
        {"source_type": "Paper", "source_key": PAPER_1, "target_type": "Model", "target_key": "bert-k", "type": "USES_MODEL", "evidence": "Further ablation shows BERT generalizes", "chunk_id": "c2", "source_kind": "chunk", "page": 4, "section": "Ablation", "method": "llm_evidence_validated", "confidence": 0.87},
    ]

    out = pipeline._write_canonical_graph(
        USER_A,
        PAPER_1,
        {"id": PAPER_1, "paper_uuid": PAPER_1, "title": "BERT Study"},
        chunks,
        entities,
        relations,
        generation_id="ggen_000001_aaaa",
        generation_seq=1,
        source_vector_generation_id="vgen_000001_aaaa",
        driver=_FakeDriver(),
    )

    assert out["entity_count"] == 1
    assert out["relationship_count"] == 2  # Distinct chunk provenance preserved as parallel evidence nodes

    ddl_queries = [q for q, _ in recorded if q.startswith("CREATE ")]
    assert any("rg_evidence_predicate_idx" in q for q in ddl_queries)

    entity_params = [p for q, p in recorded if "MERGE (e:Entity" in q]
    assert entity_params[0]["aliases"] == ["BERT", "BERT model"]

    ev_params = [p for q, p in recorded if "MERGE (ev:Evidence" in q]
    assert len(ev_params) == 2
    assert {p["page"] for p in ev_params} == {1, 4}
    assert {p["section"] for p in ev_params} == {"Abstract", "Ablation"}
    assert all(p["extraction_method"] == "llm_evidence_validated" for p in ev_params)


def _make_schema_session(edition: str, initial_constraints: list[dict] | None = None):
    constraints = [dict(c) for c in (initial_constraints or [])]
    executed: list[str] = []
    standalone_indexes: list[tuple[str, tuple[str, ...]]] = []

    class _SchemaResult:
        def __init__(self, rows=None):
            self._rows = list(rows or [])

        def data(self):
            return list(self._rows)

        def consume(self):
            return None

    class _SchemaSession:
        def run(self, query, **_params):
            q = str(query).strip()
            executed.append(q)
            if q.startswith("CALL dbms.components()"):
                return _SchemaResult([{"edition": edition}])
            if q.startswith("SHOW CONSTRAINTS"):
                return _SchemaResult(constraints)
            if q.startswith("DROP "):
                raise AssertionError(f"Auto-drop must never occur: {q}")
            if q.startswith("DELETE ") or q.startswith("MATCH ") and "DETACH DELETE" in q:
                raise AssertionError(f"Neo4j data deletion must never occur: {q}")
            if q.startswith("CREATE INDEX ") and "FOR (" in q:
                import re as _re
                match = _re.search(r"FOR\s+\(\w+:(\w+)\)\s+ON\s+\(([^)]+)\)", q)
                if match:
                    label = match.group(1)
                    props = tuple(p.strip().split(".")[-1] for p in match.group(2).split(","))
                    if (label, props) not in standalone_indexes:
                        standalone_indexes.append((label, props))
                return _SchemaResult()
            if q.startswith("CREATE CONSTRAINT rg_paper_owner_uuid_unique"):
                if ("Paper", ("owner_id", "paper_uuid")) in standalone_indexes:
                    raise RuntimeError("Neo.ClientError.Schema.IndexAlreadyExists")
                # Simulate Neo4j failure if conflicting NODE_KEY already exists
                if any(
                    c.get("labelsOrTypes") == ["Paper"]
                    and set(c.get("properties") or ()) == {"owner_id", "paper_uuid"}
                    and c.get("type") == "NODE_KEY"
                    for c in constraints
                ):
                    raise RuntimeError("Neo.ClientError.Schema.ConstraintAlreadyExists")
                constraints.append(
                    {
                        "name": "rg_paper_owner_uuid_unique",
                        "type": "UNIQUENESS",
                        "entityType": "NODE",
                        "labelsOrTypes": ["Paper"],
                        "properties": ["owner_id", "paper_uuid"],
                    }
                )
            elif q.startswith("CREATE CONSTRAINT rg_paper_owner_uuid_node_key"):
                if ("Paper", ("owner_id", "paper_uuid")) in standalone_indexes:
                    raise RuntimeError("Neo.ClientError.Schema.IndexAlreadyExists")
                if any(
                    c.get("labelsOrTypes") == ["Paper"]
                    and set(c.get("properties") or ()) == {"owner_id", "paper_uuid"}
                    and c.get("type") == "UNIQUENESS"
                    for c in constraints
                ):
                    raise RuntimeError("Neo.ClientError.Schema.ConstraintAlreadyExists")
                constraints.append(
                    {
                        "name": "rg_paper_owner_uuid_node_key",
                        "type": "NODE_KEY",
                        "entityType": "NODE",
                        "labelsOrTypes": ["Paper"],
                        "properties": ["owner_id", "paper_uuid"],
                    }
                )
            elif q.startswith("CREATE CONSTRAINT rg_paper_owner_id_not_null"):
                constraints.append(
                    {
                        "name": "rg_paper_owner_id_not_null",
                        "type": "NODE_PROPERTY_EXISTENCE",
                        "entityType": "NODE",
                        "labelsOrTypes": ["Paper"],
                        "properties": ["owner_id"],
                    }
                )
            elif q.startswith("CREATE CONSTRAINT rg_paper_paper_uuid_not_null"):
                constraints.append(
                    {
                        "name": "rg_paper_paper_uuid_not_null",
                        "type": "NODE_PROPERTY_EXISTENCE",
                        "entityType": "NODE",
                        "labelsOrTypes": ["Paper"],
                        "properties": ["paper_uuid"],
                    }
                )
            elif q.startswith("CREATE CONSTRAINT rg_chunk_generation_id_not_null"):
                constraints.append(
                    {
                        "name": "rg_chunk_generation_id_not_null",
                        "type": "NODE_PROPERTY_EXISTENCE",
                        "entityType": "NODE",
                        "labelsOrTypes": ["Chunk"],
                        "properties": ["generation_id"],
                    }
                )
            elif q.startswith("CREATE CONSTRAINT rg_evidence_generation_id_not_null"):
                constraints.append(
                    {
                        "name": "rg_evidence_generation_id_not_null",
                        "type": "NODE_PROPERTY_EXISTENCE",
                        "entityType": "NODE",
                        "labelsOrTypes": ["Evidence"],
                        "properties": ["generation_id"],
                    }
                )
            return _SchemaResult()

    return _SchemaSession(), executed, constraints


def test_ensure_neo4j_schema_community_and_idempotency():
    session, executed, constraints = _make_schema_session("community")
    assert pipeline._ensure_neo4j_schema(session) == "community"
    assert executed[0].startswith("CALL dbms.components()")
    assert executed[1].startswith("SHOW CONSTRAINTS")
    assert any("rg_paper_owner_uuid_unique" in q and "IS UNIQUE" in q for q in executed)
    assert not any("rg_paper_owner_uuid_idx" in q for q in executed)
    for expected_ddl in (
        "rg_paper_node_key_unique",
        "rg_chunk_node_key_unique",
        "rg_entity_key_unique",
        "rg_evidence_id_unique",
        "rg_chunk_owner_paper_gen_idx",
        "rg_entity_owner_type_norm_idx",
        "rg_evidence_owner_paper_gen_idx",
        "rg_evidence_predicate_idx",
    ):
        assert any(expected_ddl in q for q in executed)
    assert not any("IS NODE KEY" in q for q in executed)
    assert not any("IS NOT NULL" in q for q in executed)

    # Repeated call skips creating duplicate Paper(owner_id, paper_uuid) constraint
    prev_len = len(executed)
    assert pipeline._ensure_neo4j_schema(session) == "community"
    second_run = executed[prev_len:]
    assert not any("rg_paper_owner_uuid_unique" in q for q in second_run)
    assert any(c.get("type") == "UNIQUENESS" and set(c.get("properties") or ()) == {"owner_id", "paper_uuid"} for c in constraints)


def test_ensure_neo4j_schema_enterprise_and_auradb_strategies_and_idempotency():
    for ed in ("enterprise", "auradb"):
        session, executed, constraints = _make_schema_session(ed)
        assert pipeline._ensure_neo4j_schema(session) == ed
        assert executed[0].startswith("CALL dbms.components()")
        assert any("rg_paper_owner_uuid_node_key" in q and "IS NODE KEY" in q for q in executed)
        assert not any("rg_paper_owner_uuid_unique" in q for q in executed)
        assert not any("rg_paper_owner_uuid_idx" in q for q in executed)
        for expected_idx in (
            "rg_chunk_owner_paper_gen_idx",
            "rg_entity_owner_type_norm_idx",
            "rg_evidence_owner_paper_gen_idx",
            "rg_evidence_predicate_idx",
        ):
            assert any(expected_idx in q for q in executed)
        assert any("rg_chunk_generation_id_not_null" in q for q in executed)
        assert any("rg_evidence_generation_id_not_null" in q for q in executed)

        # Second call sees existing NODE_KEY & existence constraints and does not duplicate them
        prev_len = len(executed)
        assert pipeline._ensure_neo4j_schema(session) == ed
        second_run = executed[prev_len:]
        assert not any("rg_paper_owner_uuid_node_key" in q for q in second_run)
        assert not any("rg_paper_owner_uuid_unique" in q for q in second_run)
        assert any(c.get("type") == "NODE_KEY" and set(c.get("properties") or ()) == {"owner_id", "paper_uuid"} for c in constraints)


def test_ensure_neo4j_schema_handles_existing_equivalent_uniqueness_and_node_key():
    # Enterprise/AuraDB where an equivalent Neo4j 5 NODE_PROPERTY_UNIQUENESS constraint
    # already exists (including rg_paper_owner_uuid_unique from earlier setup)
    for ctype_label, cname in (
        ("UNIQUENESS", "legacy_paper_owner_uuid_unique"),
        ("NODE_PROPERTY_UNIQUENESS", "rg_paper_owner_uuid_unique"),
    ):
        existing_unique = [
            {
                "name": cname,
                "type": ctype_label,
                "entityType": "NODE",
                "labelsOrTypes": ["Paper"],
                "properties": ["paper_uuid", "owner_id"],
            }
        ]
        ent_session, ent_exec, _ = _make_schema_session("enterprise", initial_constraints=existing_unique)
        assert pipeline._ensure_neo4j_schema(ent_session) == "enterprise"
        assert not any("IS NODE KEY" in q for q in ent_exec)
        assert not any("rg_paper_owner_uuid_unique" in q for q in ent_exec)
        assert any("rg_paper_owner_id_not_null" in q for q in ent_exec)
        assert any("rg_paper_paper_uuid_not_null" in q for q in ent_exec)

    # Enterprise/Community where an equivalent NODE_KEY already exists under custom name
    existing_nk = [
        {
            "name": "custom_paper_nk",
            "type": "NODE_KEY",
            "entityType": "NODE",
            "labelsOrTypes": ["Paper"],
            "properties": ["owner_id", "paper_uuid"],
        }
    ]
    nk_session, nk_exec, _ = _make_schema_session("enterprise", initial_constraints=existing_nk)
    assert pipeline._ensure_neo4j_schema(nk_session) == "enterprise"
    assert not any("IS NODE KEY" in q or "rg_paper_owner_uuid_unique" in q for q in nk_exec)


def test_ensure_neo4j_schema_rejects_conflicting_or_incompatible_constraints():
    # Single-property paper_uuid uniqueness breaks multi-owner tenant isolation
    bad_single_prop = [
        {
            "name": "bad_paper_uuid_only",
            "type": "UNIQUENESS",
            "entityType": "NODE",
            "labelsOrTypes": ["Paper"],
            "properties": ["paper_uuid"],
        }
    ]
    s1, _, _ = _make_schema_session("enterprise", initial_constraints=bad_single_prop)
    with pytest.raises(pipeline.PipelineError, match="tenant isolation"):
        pipeline._ensure_neo4j_schema(s1)

    # Managed constraint name bound to wrong properties
    bad_managed_name = [
        {
            "name": "rg_paper_owner_uuid_node_key",
            "type": "NODE_KEY",
            "entityType": "NODE",
            "labelsOrTypes": ["Paper"],
            "properties": ["paper_uuid"],
        }
    ]
    s2, _, _ = _make_schema_session("enterprise", initial_constraints=bad_managed_name)
    with pytest.raises(pipeline.PipelineError, match="conflicts with expected"):
        pipeline._ensure_neo4j_schema(s2)

    # Non-unique unexpected constraint type on (owner_id, paper_uuid)
    bad_type = [
        {
            "name": "weird_paper_constraint",
            "type": "UNKNOWN_TYPE",
            "entityType": "NODE",
            "labelsOrTypes": ["Paper"],
            "properties": ["owner_id", "paper_uuid"],
        }
    ]
    s3, _, _ = _make_schema_session("community", initial_constraints=bad_type)
    with pytest.raises(pipeline.PipelineError, match="Incompatible Neo4j constraint"):
        pipeline._ensure_neo4j_schema(s3)


def test_common_graph_ddl_excludes_conflicting_paper_composite_index():
    assert not any("rg_paper_owner_uuid_idx" in ddl for ddl in pipeline._COMMON_GRAPH_DDL)
    assert not any(
        "FOR (p:Paper)" in ddl and "owner_id" in ddl and "paper_uuid" in ddl and ddl.startswith("CREATE INDEX")
        for ddl in pipeline._COMMON_GRAPH_DDL
    )
    for required in (
        "rg_paper_node_key_unique",
        "rg_chunk_node_key_unique",
        "rg_entity_key_unique",
        "rg_evidence_id_unique",
        "rg_chunk_owner_paper_gen_idx",
        "rg_entity_owner_type_norm_idx",
        "rg_evidence_owner_paper_gen_idx",
        "rg_evidence_predicate_idx",
    ):
        assert any(required in ddl for ddl in pipeline._COMMON_GRAPH_DDL)


# ---------------------------------------------------------------------------
# 26-34. Retrieval, Cross-Paper Discovery, Multi-Hop & Isolation
# ---------------------------------------------------------------------------

def test_cross_paper_discovery_multihop_and_owner_generation_isolation():
    with graph_eval._eval_graph_environment(graph_eval.DEFAULT_GRAPH_EVAL_FIXTURES) as (store, paper_ids):
        # 1. Alias & type-filtered entity search
        hits_model = pipeline.get_graph_search(
            graph_eval.GRAPH_EVAL_OWNER,
            "Bidirectional Encoder",
            paper_ids=paper_ids,
            entity_type="Model",
        )
        assert len(hits_model) >= 1
        assert all(h["type"] == "Model" and h["label"] == "BERT" for h in hits_model)
        assert pipeline.get_graph_search(graph_eval.GRAPH_EVAL_OWNER, "Bidirectional Encoder", paper_ids=paper_ids, entity_type="Dataset") == []

        # 2. Multi-hop retrieval (depth <= 2) finds BioASQ -> Paper 2 -> Fact Verification (ResearchTask)
        multihop = pipeline.get_graph_multihop(
            graph_eval.GRAPH_EVAL_OWNER,
            ["BioASQ"],
            paper_ids=paper_ids,
            max_hops=2,
        )
        assert any(row.get("hop") == 1 and row.get("entity") == "BioASQ" for row in multihop)
        assert any(row.get("hop") == 2 and row.get("entity") == "Fact Verification" for row in multihop)
        assert all(row.get("evidence") and row.get("chunk_id") for row in multihop)

        # 3. Cross-paper discovery + preliminary corpus observations (explicitly unverified globally)
        insights = pipeline.discover_graph_insights(
            graph_eval.GRAPH_EVAL_OWNER,
            paper_ids=paper_ids,
            query="BERT BioASQ",
        )
        shared_labels = {(s["entity_type"], s["entity"]) for s in insights["shared_entities"]}
        assert ("Model", "BERT") in shared_labels
        assert ("Dataset", "BioASQ") in shared_labels
        assert "F1" in insights["research_capabilities"]["metrics"]

        # 4. Cross-owner isolation: USER_B sees empty results even with authorized paper_ids
        assert pipeline.get_graph_search(USER_B, "BERT", paper_ids=paper_ids) == []
        assert pipeline.get_graph_multihop(USER_B, ["BERT"], paper_ids=paper_ids) == []


# ---------------------------------------------------------------------------
# 35-40. Combined RAG + Graph Integration & FastAPI Discover Route
# ---------------------------------------------------------------------------

def test_query_research_returns_separated_vector_and_graph_collections_and_fallback(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    fake_chunks = [
        {
            "chunk_id": "c1",
            "text": "Our BERT model pipeline achieved high recall on BioASQ.",
            "metadata": {"paper_uuid": PAPER_1, "paper_id": PAPER_1, "title": "Paper 1", "page": 2, "section": "Methods", "access_type": "private_upload"},
            "score": 0.92,
            "retrieval_mode": "hybrid",
        }
    ]
    with (
        patch.object(pipeline, "_query_chunks", return_value=fake_chunks),
        patch.object(pipeline, "_query_graph", return_value=[{"paper_id": PAPER_1, "paper_title": "Paper 1", "relation": "USES_MODEL", "entity": "BERT", "entity_type": "Model", "evidence": "Our BERT model pipeline", "chunk_id": "c1"}]),
        patch.object(pipeline, "discover_graph_insights", return_value={"shared_entities": [{"entity": "BERT", "entity_type": "Model", "paper_ids": [PAPER_1, PAPER_2], "paper_titles": ["Paper 1", "Paper 2"], "relations": ["USES_MODEL"], "evidences": ["Our BERT model pipeline"]}], "graph_connections": [{"paper_id": PAPER_1, "relation": "USES_MODEL", "subject": "Paper 1", "object": "BERT", "evidence": "Our BERT model pipeline", "chunk_id": "c1"}]}),
        patch.object(pipeline.GeminiProvider, "complete", return_value="Both studies rely on BERT [S1]."),
    ):
        res = pipeline.query_research(USER_A, "Which papers use BERT?", [PAPER_1, PAPER_2])

    assert res["answer_type"] == "grounded_generation"
    assert len(res["vector_evidence"]) == 1
    assert len(res["graph_evidence"]) == 1
    assert len(res["shared_entities"]) == 1
    assert len(res["graph_connections"]) == 1
    assert res["graph_partial"] is False

    # Neo4j outage preserves vector RAG gracefully
    with (
        patch.object(pipeline, "_query_chunks", return_value=fake_chunks),
        patch.object(pipeline, "_query_graph", side_effect=pipeline.PipelineError("Neo4j unreachable")),
        patch.object(pipeline.GeminiProvider, "complete", return_value="Paper 1 evaluates BERT [S1]."),
    ):
        degraded = pipeline.query_research(USER_A, "Which papers use BERT?", [PAPER_1])
    assert degraded["answer_type"] == "grounded_generation"
    assert degraded["graph_partial"] is True
    assert degraded["graph_evidence"] == []
    assert degraded["shared_entities"] == []


def test_graph_discover_and_search_api_endpoints():
    client = TestClient(main.app, raise_server_exceptions=False)
    caller = main.AuthenticatedCaller(user_id=USER_A, access_token="tok")
    main.app.dependency_overrides[main.get_authenticated_caller] = lambda: caller
    try:
        with (
            patch.object(main, "_resolve_scope_paper_ids_for_caller", return_value=[PAPER_1, PAPER_2]),
            patch.object(main, "discover_graph_insights", return_value={
                "indexed": True,
                "graph_consistent": True,
                "paper_ids": [PAPER_1, PAPER_2],
                "shared_entities": [{"entity": "BioASQ", "entity_type": "Dataset", "paper_ids": [PAPER_1, PAPER_2], "paper_titles": ["P1", "P2"], "relations": ["USES_DATASET"], "evidences": ["evaluated on BioASQ"]}],
                "graph_connections": [],
                "multihop_paths": [],
                "research_capabilities": {"methods": [], "models": ["BERT"], "datasets": ["BioASQ"], "algorithms": [], "tasks": [], "metrics": [], "findings": [], "concepts": [], "shared_entities": [], "per_paper_entities": {}, "preliminary_gap_candidates": []},
            }),
        ):
            resp = client.get(f"/api/graph/discover?paper_ids={PAPER_1},{PAPER_2}&q=BioASQ")
            assert resp.status_code == 200
            data = resp.json()
            assert data["graph_consistent"] is True
            assert data["shared_entities"][0]["entity"] == "BioASQ"

        with patch.object(main, "get_graph_search", return_value=[{"id": "e1", "label": "BERT", "type": "Model", "paperId": PAPER_1, "sourceUrl": None}]):
            sresp = client.get("/api/graph/search?q=BERT&entity_type=Model")
            assert sresp.status_code == 200
            assert sresp.json()["results"][0]["label"] == "BERT"
    finally:
        main.app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Graph Evaluation Benchmark Verification & Optional Local Neo4j Gate
# ---------------------------------------------------------------------------

def test_graph_eval_harness_reports_accurate_metrics():
    report = graph_eval.run_graph_evaluation_benchmark()
    assert report["papers_evaluated"] == 2
    assert report["entity_f1"] == 1.0
    assert report["relation_f1"] == 1.0
    assert report["evidence_alignment_accuracy"] == 1.0
    assert report["entity_deduplication_accuracy"] == 1.0
    assert report["unsupported_relationship_rejection_rate"] == 1.0
    assert report["cross_paper_connection_precision"] == 1.0
    assert report["graph_result_coverage"] == 1.0


_STRICT_LIVE_MODE = (
    os.getenv("RG_STRICT_LIVE_TESTS", "").strip().lower() in {"1", "true", "yes"}
    or os.getenv("REQUIRE_LIVE_IDENTITY_TESTS", "").strip() == "1"
)


@pytest.mark.skipif(
    not (os.getenv("TEST_NEO4J_URI") and os.getenv("TEST_NEO4J_USER") and os.getenv("TEST_NEO4J_PASSWORD"))
    and not _STRICT_LIVE_MODE,
    reason="[SKIPPED - NOT LIVE VERIFIED] Requires dedicated local/staging TEST_NEO4J_URI, TEST_NEO4J_USER, and TEST_NEO4J_PASSWORD.",
)
def test_local_neo4j_schema_and_roundtrip_isolation(monkeypatch, tmp_path):
    uri = os.environ.get("TEST_NEO4J_URI", "").strip()
    user = os.environ.get("TEST_NEO4J_USER", "").strip()
    password = os.environ.get("TEST_NEO4J_PASSWORD", "").strip()
    if not (uri and user and password):
        pytest.fail("Strict live test mode enabled, but TEST_NEO4J_* staging credentials are incomplete.")
    monkeypatch.setenv("NEO4J_URI", uri)
    monkeypatch.setenv("NEO4J_USERNAME", user)
    monkeypatch.setenv("NEO4J_PASSWORD", password)
    driver = pipeline._neo4j_driver()
    try:
        with driver.session() as session:
            edition = pipeline._ensure_neo4j_schema(session)
            assert edition in {"community", "enterprise", "auradb"}
            # Repeat to prove idempotency without dropping constraints
            edition_again = pipeline._ensure_neo4j_schema(session)
            assert edition_again == edition
            constraints = pipeline._inspect_neo4j_constraints(session)
            assert any(
                c.get("labelsOrTypes") == ["Paper"]
                and set(c.get("properties") or ()) == {"owner_id", "paper_uuid"}
                and str(c.get("type") or "").upper() in (pipeline._NEO4J_UNIQUENESS_CONSTRAINT_TYPES | {"NODE_KEY"})
                for c in constraints
            )
    finally:
        driver.close()


def test_extract_graph_with_diagnostics_theoretical_paper_and_hyphen_matching(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    chunks = [
        {
            "id": "p-ped#c0",
            "text": "Inclusive peda-\ngogy fosters academic and social self-concept through teacher attunement and formative dialogic feedback.",
            "metadata": {"chunk_id": "p-ped#c0", "page": 2, "section": "Theoretical Framework"},
        }
    ]

    class _ConceptualProvider:
        def complete(self, messages, json_mode=True, max_tokens=4096):
            return json.dumps({
                "entities": [
                    {"type": "Concept", "name": "Inclusive Pedagogy", "aliases": []},
                    {"type": "Concept", "name": "Academic Self-Concept", "aliases": []},
                    {"type": "Algorithm", "name": "Fabricated Gradient Descent", "aliases": []},
                ],
                "relationships": [
                    {
                        "source_type": "Paper",
                        "source_name": "Inclusive Pedagogy Study",
                        "target_type": "Concept",
                        "target_name": "Inclusive Pedagogy",
                        "type": "RELATED_TO",
                        "evidence": "Inclusive pedagogy fosters academic and social self-concept",
                        "chunk_id": "p-ped#c0",
                        "page": 2,
                        "section": "Theoretical Framework",
                        "confidence": 0.9,
                    },
                    {
                        "source_type": "Paper",
                        "source_name": "Inclusive Pedagogy Study",
                        "target_type": "Algorithm",
                        "target_name": "Fabricated Gradient Descent",
                        "type": "USES_ALGORITHM",
                        "evidence": "Uses Fabricated Gradient Descent for training",
                        "chunk_id": "p-ped#c0",
                    },
                ],
            })

    monkeypatch.setattr(pipeline, "GeminiProvider", lambda: _ConceptualProvider())
    metadata = {"id": "p-ped", "title": "Inclusive Pedagogy Study", "authors": ["ResearchGraph AI Authors", "Elena Vance"]}
    entities, relations, diag = pipeline.extract_graph_with_diagnostics(metadata, chunks)

    entity_types = {e["type"] for e in entities}
    assert "Concept" in entity_types
    assert "Algorithm" not in entity_types
    author_names = [e["name"] for e in entities if e["type"] == "Author"]
    assert author_names == ["Elena Vance"]
    assert any(r["type"] == "RELATED_TO" and r["page"] == 2 and r["chunk_id"] == "p-ped#c0" for r in relations)
    assert diag["chunks_processed"] == 1
    assert diag["validated_entities"] >= 1
    assert diag["accepted_relationships"] == 1
    assert diag["rejected_relationships"] == 1
    assert diag["rejection_reasons"].get("evidence_not_matched_in_chunk") == 1
    assert diag["extraction_coverage"] == "semantic_complete"


def test_rebuild_graph_from_published_chunks_preserves_old_on_failure_and_isolates_owner(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    owner_a = "00000000-0000-4000-8000-000000000011"
    owner_b = "00000000-0000-4000-8000-000000000022"
    paper_id = "11111111-1111-4111-8111-111111111111"

    published_chunks = [
        {
            "chunk_id": f"{paper_id}#vgen1#0",
            "text": "GraphRAG combines ChromaDB dense retrieval with Neo4j graph traversal on SciFact.",
            "metadata": {
                "owner_id": owner_a,
                "paper_uuid": paper_id,
                "paper_id": paper_id,
                "generation_id": "vgen-1",
                "chunk_id": f"{paper_id}#vgen1#0",
                "chunk_index": 0,
                "page": 3,
                "section": "Methodology",
                "title": "ResearchGraph AI",
            },
        }
    ]
    pipeline._save_status(
        owner_a,
        paper_id,
        status="ready",
        stage="complete",
        vector_ready=True,
        vector_generation_id="vgen-1",
        graph_ready=True,
        graph_generation_id="ggen-old",
        graph_generation_seq=1,
        source_vector_generation_id="vgen-1",
        paper={"id": paper_id, "title": "ResearchGraph AI", "authors": ["Sriharsha Boindla"]},
    )

    class _FakeCol:
        def get(self, where=None, limit=100, include=None):
            return {
                "ids": [published_chunks[0]["chunk_id"]],
                "documents": [published_chunks[0]["text"]],
                "metadatas": [published_chunks[0]["metadata"]],
            }

    monkeypatch.setattr(pipeline, "_chroma_collection", lambda *a, **kw: _FakeCol())

    class _GoodProvider:
        def complete(self, messages, json_mode=True, max_tokens=4096):
            return json.dumps({
                "entities": [
                    {"type": "Method", "name": "GraphRAG", "aliases": []},
                    {"type": "Dataset", "name": "SciFact", "aliases": []},
                ],
                "relationships": [
                    {
                        "source_type": "Paper",
                        "source_name": "ResearchGraph AI",
                        "target_type": "Method",
                        "target_name": "GraphRAG",
                        "type": "USES_METHOD",
                        "evidence": "GraphRAG combines ChromaDB dense retrieval",
                        "chunk_id": f"{paper_id}#vgen1#0",
                        "page": 3,
                        "section": "Methodology",
                    },
                ],
            })

    monkeypatch.setattr(pipeline, "GeminiProvider", lambda: _GoodProvider())
    captured_writes = []

    def _ok_write(owner, meta, entities, relations, **kwargs):
        captured_writes.append((owner, entities, relations))
        pipeline._save_status(owner, paper_id, graph_generation_id="ggen-new", graph_generation_seq=2)

    monkeypatch.setattr(pipeline, "_write_graph", _ok_write)
    res = pipeline.rebuild_graph_from_published_chunks(owner_a, paper_id)
    assert res["status"] == "ready"
    assert res["vector_generation_id"] == "vgen-1"
    assert res["graph_diagnostics"]["semantic_entity_count"] >= 1
    assert captured_writes and any(r["type"] == "USES_METHOD" and r["page"] == 3 and r["chunk_id"] == f"{paper_id}#vgen1#0" for r in captured_writes[0][2])

    # Failure during rebuild must preserve old graph_ready=True and vector_ready=True
    def _failing_write(*args, **kwargs):
        raise pipeline.PipelineError("Neo4j transaction failed")

    monkeypatch.setattr(pipeline, "_write_graph", _failing_write)
    with pytest.raises(pipeline.PipelineError):
        pipeline.rebuild_graph_from_published_chunks(owner_a, paper_id)
    after_fail = pipeline.get_ingestion_status(owner_a, paper_id)
    assert after_fail["vector_ready"] is True
    assert after_fail["graph_ready"] is True
    assert after_fail["graph_generation_id"] == "ggen-new"

    # Owner B cannot rebuild Owner A's paper
    with pytest.raises(pipeline.PipelineError):
        pipeline.rebuild_graph_from_published_chunks(owner_b, paper_id)

    # Active lease prevents concurrent rebuild takeover
    pipeline._save_status(
        owner_a,
        paper_id,
        status="indexing",
        job_id="active-other-job",
        lease_expires_at="2099-01-01T00:00:00Z",
    )
    with pytest.raises(pipeline.PipelineError, match="active lease"):
        pipeline.rebuild_graph_from_published_chunks(owner_a, paper_id)
def test_extract_graph_relationship_endpoint_grounding_and_diagnostics(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    chunks = [
        {
            "id": "p-ground#c1",
            "text": (
                "Chunk A states that “Sparse‑Attention” uses Neo-\nj4 retrieval over SciFact "
                "without using fragment or catnip."
            ),
            "metadata": {"chunk_id": "p-ground#c1", "page": 2, "section": "Methodology"},
        },
        {
            "id": "p-ground#c2",
            "text": "Chunk B evaluates SciFact baseline accuracy at 0.91 F1.",
            "metadata": {"chunk_id": "p-ground#c2", "page": 4, "section": "Results"},
        },
    ]

    class _EndpointTestProvider:
        def complete(self, messages, json_mode=True, max_tokens=4096):
            return json.dumps({
                "entities": [],
                "relationships": [
                    # A & E: Valid entity-to-entity relationship with PDF hyphenation & smart quotes
                    {
                        "source_type": "Method",
                        "source_name": "Sparse-Attention",
                        "target_type": "Dataset",
                        "target_name": "SciFact",
                        "type": "USES_DATASET",
                        "evidence": '"Sparse-Attention" uses Neoj4 retrieval over SciFact',
                        "chunk_id": "p-ground#c1",
                        "confidence": 0.93,
                    },
                    # F: Valid Paper-to-entity relationship when target is grounded in cited chunk
                    {
                        "source_type": "Paper",
                        "source_name": "Graph Grounding Study",
                        "target_type": "Metric",
                        "target_name": "F1",
                        "type": "REPORTS_METRIC",
                        "evidence": "Chunk B evaluates SciFact baseline accuracy at 0.91 F1.",
                        "chunk_id": "p-ground#c2",
                    },
                    # B: Hallucinated source_name (even though evidence matches Chunk A)
                    {
                        "source_type": "Model",
                        "source_name": "GPT-5",
                        "target_type": "Dataset",
                        "target_name": "SciFact",
                        "type": "USES_DATASET",
                        "evidence": "uses Neoj4 retrieval over SciFact",
                        "chunk_id": "p-ground#c1",
                    },
                    # C: Hallucinated target_name + short substring trap ("RAG" vs "fragment", "at" vs "catnip")
                    {
                        "source_type": "Dataset",
                        "source_name": "SciFact",
                        "target_type": "Method",
                        "target_name": "rag",
                        "type": "RELATED_TO",
                        "evidence": "without using fragment or catnip.",
                        "chunk_id": "p-ground#c1",
                    },
                    # D: Cross-chunk confusion ("Sparse-Attention" occurs in Chunk A, but relationship cites Chunk B)
                    {
                        "source_type": "Method",
                        "source_name": "Sparse-Attention",
                        "target_type": "Dataset",
                        "target_name": "SciFact",
                        "type": "USES_DATASET",
                        "evidence": "Chunk B evaluates SciFact baseline accuracy",
                        "chunk_id": "p-ground#c2",
                    },
                ],
            })

    monkeypatch.setattr(pipeline, "GeminiProvider", lambda: _EndpointTestProvider())
    metadata = {"id": "p-ground", "title": "Graph Grounding Study", "authors": []}
    entities, relations, diag = pipeline.extract_graph_with_diagnostics(metadata, chunks)

    entity_names = {(e["type"], e["name"]) for e in entities}
    assert ("Method", "Sparse-Attention") in entity_names
    assert ("Dataset", "SciFact") in entity_names
    assert ("Metric", "F1") in entity_names
    assert all(e["name"] not in {"GPT-5", "rag"} for e in entities)

    chunk_rels = [r for r in relations if r.get("source_kind") == "chunk"]
    assert len(chunk_rels) == 2
    assert any(r["type"] == "USES_DATASET" and r["chunk_id"] == "p-ground#c1" and r["page"] == 2 and r["section"] == "Methodology" for r in chunk_rels)
    assert any(r["type"] == "REPORTS_METRIC" and r["chunk_id"] == "p-ground#c2" and r["page"] == 4 and r["section"] == "Results" for r in chunk_rels)

    assert diag["extracted_relationship_candidates"] == 5
    assert diag["accepted_relationships"] == 2
    assert diag["rejected_relationships"] == 3
    assert diag["rejection_reasons"] == {
        "source_entity_not_in_cited_chunk": 2,
        "target_entity_not_in_cited_chunk": 1,
    }
    assert "fragment" not in json.dumps(diag)
    assert "catnip" not in json.dumps(diag)
def test_extract_graph_rejects_paraphrased_finding_not_appearing_as_complete_phrase(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    chunks = [
        {
            "id": "p-find#c1",
            "text": "Empirical results confirm SparseAttention reduces memory latency by 38% across clinical abstracts.",
            "metadata": {"chunk_id": "p-find#c1", "page": 5, "section": "Results"},
        }
    ]

    class _ParaphraseProvider:
        def complete(self, messages, json_mode=True, max_tokens=4096):
            return json.dumps({
                "entities": [
                    {"type": "Finding", "name": "38% memory latency reduction"},
                ],
                "relationships": [
                    {
                        "source_type": "Paper",
                        "source_name": "Latency Study",
                        "target_type": "Finding",
                        "target_name": "38% memory latency reduction",
                        "type": "REPORTS_FINDING",
                        "evidence": "SparseAttention reduces memory latency by 38%",
                        "chunk_id": "p-find#c1",
                    },
                ],
            })

    monkeypatch.setattr(pipeline, "GeminiProvider", lambda: _ParaphraseProvider())
    entities, relations, diag = pipeline.extract_graph_with_diagnostics(
        {"id": "p-find", "title": "Latency Study", "authors": []},
        chunks,
    )
    assert all(e["type"] != "Finding" for e in entities)
    assert all(r.get("source_kind") != "chunk" for r in relations)
    assert diag["accepted_relationships"] == 0
    assert diag["rejected_relationships"] == 1
    assert diag["rejection_reasons"] == {"target_entity_not_in_cited_chunk": 1}
def test_paper_endpoint_validation_fails_closed_when_title_missing():
    paper_key = "paper-uuid-1234"
    assert pipeline._paper_endpoint_matches_current_paper("Unrelated Paper Title", "", paper_key) is False
    assert pipeline._paper_endpoint_matches_current_paper("paper-uuid-1234", "", paper_key) is True
    assert pipeline._paper_endpoint_matches_current_paper("this paper", "", paper_key) is True
    assert pipeline._paper_endpoint_matches_current_paper("current paper", "", paper_key) is True
    assert pipeline._paper_endpoint_matches_current_paper("Graph Grounding Study", "Graph Grounding Study", paper_key) is True
    assert pipeline._paper_endpoint_matches_current_paper("Unrelated Paper Title", "Graph Grounding Study", paper_key) is False
