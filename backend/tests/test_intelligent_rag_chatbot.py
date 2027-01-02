"""Regression tests for intelligent RAG chatbot routing, PDF title extraction, and grounding."""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from backend import main, paper_identity, pipeline
from backend.private_assets import (
    extract_title_from_pdf_pages,
    is_suspicious_pdf_title,
    resolve_pdf_title_hint,
    suggest_paper_title_repair,
)
from backend.research_routing import (
    answer_metadata_question,
    build_answer_plan,
    classify_question,
    validate_source_references,
)


TEST_USER = "00000000-0000-4000-8000-000000000001"
WS_ID = str(uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"))
FOREIGN_WS_ID = str(uuid.UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"))
P1_ID = str(uuid.UUID("11111111-1111-4111-8111-111111111111"))
P2_ID = str(uuid.UUID("22222222-2222-4222-8222-222222222222"))

client = TestClient(main.app)


def test_pdf_title_rejects_shujuanzhang_and_extracts_first_page_title():
    assert is_suspicious_pdf_title("SHUJUANZHANG") is True
    assert is_suspicious_pdf_title("Untitled Document") is True
    assert is_suspicious_pdf_title("Microsoft Word - final.docx") is True
    assert is_suspicious_pdf_title("paper_final_v2") is True
    assert is_suspicious_pdf_title("Inclusive Pedagogy and Academic Self-Concept") is False

    pages = [
        {
            "page": 1,
            "text": (
                "Journal of Educational Research\n"
                "Inclusive Pedagogy and Academic\n"
                "and Social Self-Concept\n"
                "Jane Doe, John Smith\n"
                "Department of Education, Example University\n"
                "Abstract\n"
                "This study investigates conditional learner interpretation..."
            ),
        }
    ]
    extracted = extract_title_from_pdf_pages(pages)
    assert extracted == "Inclusive Pedagogy and Academic and Social Self-Concept"

    resolved = resolve_pdf_title_hint("SHUJUANZHANG", pages)
    assert resolved == "Inclusive Pedagogy and Academic and Social Self-Concept"

    # Valid metadata title matching page 1 is preserved
    assert resolve_pdf_title_hint("Inclusive Pedagogy and Academic and Social Self-Concept", pages) == (
        "Inclusive Pedagogy and Academic and Social Self-Concept"
    )

    # Safe read-only repair recommendation for existing bad record
    repair = suggest_paper_title_repair("SHUJUANZHANG", pages)
    assert repair["should_repair"] is True
    assert repair["suggested_title"] == "Inclusive Pedagogy and Academic and Social Self-Concept"
    assert repair["reason"] == "stored_title_suspicious_or_missing"

    good_repair = suggest_paper_title_repair("Inclusive Pedagogy and Academic and Social Self-Concept", pages)
    assert good_repair["should_repair"] is False


def test_classify_question_distinguishes_metadata_research_and_multipart():
    titles = ["Inclusive Pedagogy and Academic Self-Concept"]

    # 1. Exact single-paper metadata questions
    assert classify_question(
        "What is the title of the paper that exists in the workspace?",
        paper_titles=titles,
        scoped_paper_count=1,
    ) == "paper_metadata"
    assert classify_question(
        "paper title",
        paper_titles=titles,
        scoped_paper_count=1,
    ) == "paper_metadata"
    assert classify_question(
        "Who are the authors?",
        paper_titles=titles,
        scoped_paper_count=1,
    ) == "paper_metadata"

    # 2. Research content questions MUST NOT short-circuit to metadata
    assert classify_question(
        "What problem does this paper solve?",
        paper_titles=titles,
        scoped_paper_count=1,
    ) == "paper_specific_research"
    assert classify_question(
        "Explain the methodology and dataset.",
        paper_titles=titles,
        scoped_paper_count=1,
    ) == "general_rag_qa"
    assert classify_question(
        "What are the experimental results?",
        paper_titles=titles,
        scoped_paper_count=1,
    ) == "general_rag_qa"
    assert classify_question(
        "What are the limitations?",
        paper_titles=titles,
        scoped_paper_count=1,
    ) == "general_rag_qa"

    # 3. Multi-part mixed question (title + methodology + dataset) routes to RAG + Gemini
    multipart = "What is the title, research problem, methodology, and dataset?"
    intent = classify_question(multipart, paper_titles=titles, scoped_paper_count=1)
    assert intent not in {"paper_metadata", "workspace_metadata"}
    plan = build_answer_plan(multipart, intent=intent, scope_mode="workspace")
    assert "research_problem" in plan["requested_information"]
    assert "methodology" in plan["requested_information"]
    assert "dataset" in plan["requested_information"]


def test_single_and_multi_paper_metadata_answers_are_clean_and_disambiguate():
    p1 = {
        "paper_id": P1_ID,
        "title": "GraphRAG for Scientific Discovery",
        "authors": ["Alice Mercer", "Bob Lin"],
        "status": "indexed",
        "vector_ready": True,
    }
    p2 = {
        "paper_id": P2_ID,
        "title": "Attention Is All You Need",
        "authors": [],
        "status": "metadata_available",
        "vector_ready": False,
    }

    # Single paper title omits canonical ID and plural workspace wording
    ans_title = answer_metadata_question("What is the title of the paper that exists in the workspace?", [p1], scope_label="paper")
    assert ans_title == 'The title of this paper is: "GraphRAG for Scientific Discovery".'
    assert "canonical paper ID" not in ans_title
    assert "Papers in this" not in ans_title

    # Single paper authors clean answer
    ans_authors = answer_metadata_question("Who are the authors?", [p1], scope_label="paper")
    assert 'The authors of "GraphRAG for Scientific Discovery" are: Alice Mercer, Bob Lin.' == ans_authors

    # Missing authors handled gracefully
    ans_missing_authors = answer_metadata_question("Who are the authors?", [p2], scope_label="paper")
    assert "not reported" in ans_missing_authors.lower()

    # Multiple papers ambiguous title asks which paper
    ans_ambig = answer_metadata_question("What is the title of the paper?", [p1, p2], scope_label="workspace")
    assert "which paper" in ans_ambig.lower()
    assert "GraphRAG for Scientific Discovery" in ans_ambig
    assert "Attention Is All You Need" in ans_ambig


def test_rag_ambiguous_isolation_provenance_and_followup_history(monkeypatch):
    caller = paper_identity.AuthenticatedCaller(user_id=TEST_USER, access_token="test-token")
    main.app.dependency_overrides[main.get_authenticated_caller] = lambda: caller
    try:
        meta_p1 = {
            "paper_id": P1_ID,
            "title": "GraphRAG for Scientific Discovery",
            "authors": ["Alice Mercer"],
            "year": 2025,
            "venue": "NeurIPS",
            "doi": "10.1000/graphrag",
            "external_id": None,
            "source_url": None,
            "abstract": "We propose GraphRAG.",
            "status": "indexed",
            "status_label": "Indexed",
            "vector_ready": True,
            "pdf_available": True,
            "access_type": "private_upload",
        }
        meta_p2 = {
            **meta_p1,
            "paper_id": P2_ID,
            "title": "Attention Is All You Need",
            "doi": "10.1000/attention",
        }

        monkeypatch.setattr(
            main,
            "resolve_authorized_paper_uuids",
            lambda _c, workspace_id=None, paper_ids=None: (
                (_ for _ in ()).throw(paper_identity.WorkspaceNotFoundError("Workspace not found."))
                if str(workspace_id) == FOREIGN_WS_ID
                else (P1_ID, P2_ID)
            ),
        )
        monkeypatch.setattr(
            main,
            "_load_authorized_paper_metadata",
            lambda _c, pids: [meta_p1, meta_p2],
        )

        # Foreign workspace fails closed with 404
        foreign = client.post(
            "/api/rag/query",
            json={"question": "What are the limitations?", "workspace_id": FOREIGN_WS_ID, "scope_mode": "workspace"},
        )
        assert foreign.status_code == 404

        # Ambiguous singular title question with 2 papers asks which paper
        ambig = client.post(
            "/api/rag/query",
            json={"question": "What is the title of the paper?", "workspace_id": WS_ID, "scope_mode": "workspace", "allow_private_ai": True},
        )
        assert ambig.status_code == 200
        assert "which paper" in ambig.json()["answer"].lower()
        assert ambig.json()["scope_metadata"]["intent"] == "ambiguous_paper_selection"

        # Follow-up question forwards conversation_history to query_research
        captured_history: list = []

        def _fake_query(owner_id, question, paper_ids, *, answer_plan=None, conversation_history=None):
            captured_history.append(conversation_history)
            return {
                "answer": "The main limitation is evaluation on small corpora [S1].",
                "answer_type": "grounded_generation",
                "citations": [{
                    "index": 1,
                    "source_id": "S1",
                    "paper_id": P1_ID,
                    "title": meta_p1["title"],
                    "chunk_id": "chunk-1",
                    "page": 8,
                    "section": "Limitations",
                    "supporting_passage": "Evaluation is limited to small corpora.",
                }],
                "graph_evidence": [],
                "graph_partial": False,
                "rag_metadata": {"retrieval_mode": "hybrid", "retrieved_count": 1},
            }

        monkeypatch.setattr(main, "query_research", _fake_query)
        follow = client.post(
            "/api/rag/query",
            json={
                "question": "What are its limitations?",
                "allow_private_ai": True,
                "workspace_id": WS_ID,
                "scope_mode": "workspace",
                "conversation_history": [
                    {"role": "user", "content": "Explain GraphRAG for Scientific Discovery."},
                    {"role": "assistant", "content": "GraphRAG combines vector and graph retrieval."},
                ],
            },
        )
        assert follow.status_code == 200
        assert captured_history and len(captured_history[0]) == 2
        assert follow.json()["citations"][0]["page"] == 8
        assert follow.json()["citations"][0]["section"] == "Limitations"
    finally:
        main.app.dependency_overrides.pop(main.get_authenticated_caller, None)


def test_citation_validation_rejects_fabricated_references():
    sources = [{"source_id": "S1", "title": "Paper A"}]
    valid, invalid = validate_source_references("Supported claim [S1] and fake [S9].", sources)
    assert [s["source_id"] for s in valid] == ["S1"]
    assert invalid == ["S9"]


def test_query_research_missing_evidence_returns_insufficient_context(monkeypatch):
    monkeypatch.setattr(pipeline, "_query_chunks", lambda *args, **kwargs: [])
    res = pipeline.query_research(TEST_USER, "What are the experimental results?", [P1_ID])
    assert res["answer_type"] == "insufficient_context"
    assert res["citations"] == []
def test_valid_uppercase_pdf_titles_preserved_and_page2_never_used():
    # Legitimate 2-word uppercase academic title is preserved even as metadata alone
    assert is_suspicious_pdf_title("DEEP LEARNING") is False
    assert resolve_pdf_title_hint("DEEP LEARNING", []) == "DEEP LEARNING"

    # Single-word uppercase title confirmed on page 1 is preserved
    page_transformers = [{"page": 1, "text": "TRANSFORMERS\nJane Doe, John Smith\nAbstract\nSequence modeling."}]
    assert extract_title_from_pdf_pages(page_transformers) == "TRANSFORMERS"
    assert resolve_pdf_title_hint("TRANSFORMERS", page_transformers) == "TRANSFORMERS"
    assert suggest_paper_title_repair("TRANSFORMERS", page_transformers)["should_repair"] is False

    # Concatenated author-name metadata "SHUJUANZHANG" is still rejected
    assert is_suspicious_pdf_title("SHUJUANZHANG") is True
    assert resolve_pdf_title_hint("SHUJUANZHANG", page_transformers) == "TRANSFORMERS"

    # Page 1 empty + page 2 has body text -> NEVER infer title from page 2
    blank_p1_with_p2 = [
        {"page": 1, "text": "   "},
        {"page": 2, "text": "This Body Paragraph On Page Two Should Never Become The Paper Title\nMore text."},
    ]
    assert extract_title_from_pdf_pages(blank_p1_with_p2) is None
    # When page 1 has no extractable text, preserve valid metadata /Title
    assert resolve_pdf_title_hint("DEEP LEARNING", blank_p1_with_p2) == "DEEP LEARNING"
    # When page 1 has no extractable text and metadata /Title is suspicious, return None
    assert resolve_pdf_title_hint("SHUJUANZHANG", blank_p1_with_p2) is None


def test_combined_metadata_questions_return_all_requested_fields():
    paper = {
        "paper_id": P1_ID,
        "title": "GraphRAG for Scientific Discovery",
        "authors": ["Alice Mercer", "Bob Lin"],
        "year": 2025,
        "doi": "10.1000/graphrag",
        "external_id": "W12345",
        "status": "indexed",
        "status_label": "Indexed",
        "vector_ready": True,
        "pdf_available": True,
    }

    ta = answer_metadata_question("What are the title and authors?", [paper], scope_label="paper")
    assert "Title: GraphRAG for Scientific Discovery" in ta
    assert "Authors: Alice Mercer, Bob Lin" in ta

    td = answer_metadata_question("Give me the title and DOI", [paper], scope_label="paper")
    assert "Title: GraphRAG for Scientific Discovery" in td
    assert "DOI: 10.1000/graphrag" in td

    ty = answer_metadata_question("What is the title and publication year?", [paper], scope_label="paper")
    assert "Title: GraphRAG for Scientific Discovery" in ty
    assert "Publication year: 2025" in ty

    ay = answer_metadata_question("Who are the authors and publication year?", [paper], scope_label="paper")
    assert "Authors: Alice Mercer, Bob Lin" in ay
    assert "Publication year: 2025" in ay


def test_research_session_ask_fetches_newest_6_messages_descending_and_restores_order(monkeypatch):
    caller = paper_identity.AuthenticatedCaller(user_id=TEST_USER, access_token="test-token")
    main.app.dependency_overrides[main.get_authenticated_caller] = lambda: caller
    session_id = str(uuid.UUID("cccccccc-cccc-4ccc-8ccc-cccccccccccc"))
    captured_query_kwargs: list[dict] = []
    captured_history: list[list[dict]] = []

    session_row = {
        "id": session_id,
        "owner_id": TEST_USER,
        "title": "Long Research Session",
        "scope_mode": "workspace",
        "workspace_id": WS_ID,
        "scoped_paper_ids": [],
        "pinned": False,
        "created_at": "2026-12-19T09:00:00Z",
        "updated_at": "2026-12-19T10:00:00Z",
    }

    # Build a 20-message conversation; newest 6 include the just-appended user msg + 1 failed error msg
    current_user_msg = {
        "id": "msg-21",
        "session_id": session_id,
        "role": "user",
        "content": "What about its limitations?",
        "answer_type": None,
        "created_at": "2026-12-19T10:21:00Z",
    }
    newest_6_desc = [
        current_user_msg,
        {"id": "msg-20", "session_id": session_id, "role": "assistant", "content": "Error message", "answer_type": "error"},
        {"id": "msg-19", "session_id": session_id, "role": "assistant", "content": "Turn 19 answer", "answer_type": "grounded_generation"},
        {"id": "msg-18", "session_id": session_id, "role": "user", "content": "Turn 18 question", "answer_type": None},
        {"id": "msg-17", "session_id": session_id, "role": "assistant", "content": "Turn 17 answer", "answer_type": "grounded_generation"},
        {"id": "msg-16", "session_id": session_id, "role": "user", "content": "Turn 16 question", "answer_type": None},
    ]

    try:
        monkeypatch.setattr(main, "get_research_chat_session", lambda _c, sid: session_row if sid == session_id else None)
        monkeypatch.setattr(main, "append_research_chat_message", lambda _c, sid, values: (
            current_user_msg if values.get("role") == "user" else {"id": "msg-22", "session_id": sid, **values}
        ))
        monkeypatch.setattr(main, "_record_activity_after_success", lambda _c, _p: None)

        def _fake_list_messages(_c, sid, *, limit=1000, descending=False):
            captured_query_kwargs.append({"sid": sid, "limit": limit, "descending": descending})
            return newest_6_desc[:limit]

        monkeypatch.setattr(main, "list_research_chat_messages", _fake_list_messages)

        def _fake_rag(req, _caller):
            captured_history.append(list(req.conversation_history))
            return {
                "answer": "Grounded follow-up answer [S1].",
                "answer_type": "grounded_generation",
                "citations": [],
                "graph_evidence": [],
                "shared_entities": [],
            }

        monkeypatch.setattr(main, "rag", _fake_rag)

        without_consent = client.post(
            f"/api/research/sessions/{session_id}/ask",
            json={"question": "What about its limitations?"},
        )
        assert without_consent.status_code == 200
        assert captured_history == [[]]
        assert captured_query_kwargs == []
        captured_history.clear()

        res = client.post(
            f"/api/research/sessions/{session_id}/ask",
            json={"question": "What about its limitations?", "allow_private_ai": True},
        )
        assert res.status_code == 200
        # Requested ONLY the newest 6 messages in descending order
        assert captured_query_kwargs == [{"sid": session_id, "limit": 6, "descending": True}]
        # Current user message and failed error message excluded; remaining restored to chronological order
        assert captured_history == [[
            {"role": "user", "content": "Turn 16 question"},
            {"role": "assistant", "content": "Turn 17 answer"},
            {"role": "user", "content": "Turn 18 question"},
            {"role": "assistant", "content": "Turn 19 answer"},
        ]]
    finally:
        main.app.dependency_overrides.pop(main.get_authenticated_caller, None)
