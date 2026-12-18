from backend.research_routing import answer_metadata_question, build_answer_plan, classify_question, validate_source_references
from backend import pipeline


def test_question_router_distinguishes_required_intents():
    titles = ["Graph Retrieval for Science", "Evidence-Aware Research QA"]
    assert classify_question("How many papers are in this workspace?", paper_titles=titles, scoped_paper_count=2) == "workspace_metadata"
    assert classify_question("Who wrote Graph Retrieval for Science?", paper_titles=titles, scoped_paper_count=2) == "paper_metadata"
    assert classify_question("Explain every paper in two lines", paper_titles=titles, scoped_paper_count=2) == "all_papers_summary"
    assert classify_question("Compare the methods in these papers", paper_titles=titles, scoped_paper_count=2) == "cross_paper_analysis"
    assert classify_question("What limitation does Graph Retrieval for Science report?", paper_titles=titles, scoped_paper_count=2) == "paper_specific_research"
    assert classify_question("What is retrieval augmented generation?", paper_titles=titles, scoped_paper_count=2) == "general_rag_qa"


def test_metadata_answers_use_all_authorized_papers_and_live_status_counts():
    papers = [
        {"paper_id": "id-1", "title": "Paper A", "authors": [{"name": "Ada"}], "year": 2024, "status": "ready", "vector_ready": True, "doi": "10.1/a"},
        {"paper_id": "id-2", "title": "Paper B", "authors": ["Lin"], "year": 2023, "status": "processing"},
        {"paper_id": "id-3", "title": "Paper C", "authors": [], "status": "abstract_only", "access_type": "abstract_only"},
    ]
    answer = answer_metadata_question("How many papers are indexed in this workspace?", papers)
    assert "contains 3 papers" in answer
    assert "1 indexed" in answer
    assert "1 processing" in answer
    assert "1 abstract-only" in answer


def test_metadata_empty_scope_is_clear_and_never_fills_in_fake_counts():
    assert answer_metadata_question("How many papers?", [], scope_label="folder") == "This folder does not contain any papers yet."


def test_metadata_lists_titles_and_identifiers_and_reports_pdf_indexing_state():
    papers = [{
        "paper_id": "canonical-1", "title": "Paper One", "authors": ["A. Researcher"], "year": 2022,
        "doi": "10.1234/paper", "external_id": "W123", "pdf_available": True,
        "status": "ready", "status_label": "Indexed and ready", "vector_ready": True,
    }]
    titles = answer_metadata_question("List all paper titles", papers)
    assert "Paper One" in titles and "canonical-1" in titles
    ids = answer_metadata_question("List DOI and external IDs", papers)
    assert "10.1234/paper" in ids and "W123" in ids and "canonical-1" in ids
    pdf = answer_metadata_question("Is a PDF available?", papers)
    assert "Available" in pdf
    status = answer_metadata_question("What is the indexing status?", papers)
    assert "Indexed and ready" in status


def test_answer_planner_selects_styles_depth_format_and_source_requirements():
    paper = {"paper_id": "paper-1", "title": "Attention Study"}
    exact = build_answer_plan("Show me the original abstract", intent="paper_metadata", papers=[paper])
    assert exact["intent"] == "abstract_extraction"
    assert exact["selected_source_types"] == ["abstract"]
    assert exact["output_format"] == "source_block"

    simple = build_answer_plan("Explain this abstract in simple English", intent="paper_metadata", papers=[paper])
    assert simple["intent"] == "abstract_explanation"
    assert simple["response_style"] == "beginner_friendly"

    technical = build_answer_plan("Explain the methodology technically in depth", intent="paper_specific_research", papers=[paper])
    assert technical["response_style"] == "technical"
    assert technical["explanation_depth"] == "detailed"
    assert technical["evidence_requirements"]["section_preferences"] == ["method", "methodology", "approach", "architecture"]

    concise = build_answer_plan("Give me a two-line summary", intent="paper_specific_research", papers=[paper])
    assert concise["output_format"] == "exactly_two_lines"

    structured = build_answer_plan("Give me the complete paper information", intent="paper_specific_research", papers=[paper])
    assert structured["intent"] == "structured_paper_information"
    assert "methodology" in structured["requested_information"]

    concept = build_answer_plan("Explain attention with an example", intent="general_rag_qa", papers=[paper])
    assert concept["intent"] == "concept_explanation"
    assert "illustrative_example" in concept["requested_information"]

    multipart = build_answer_plan("Explain the problem and methodology, then list limitations", intent="paper_specific_research", papers=[paper])
    assert {"research_problem", "methodology", "limitations"}.issubset(set(multipart["requested_information"]))

    ambiguous = build_answer_plan("Can you explain this?", intent="general_rag_qa", papers=[paper])
    assert ambiguous["interpretation_mode"] == "llm_assisted"
    assert ambiguous["original_question"] == "Can you explain this?"


def test_source_reference_validation_accepts_only_supplied_typed_sources():
    sources = [
        {"source_id": "A1", "source_type": "abstract"},
        {"source_id": "S2", "source_type": "full_text"},
        {"source_id": "M3", "source_type": "metadata"},
        {"source_id": "G4", "source_type": "graph"},
    ]
    valid, invalid = validate_source_references("[A1] [S2] [M3] [G4]", sources)
    assert [item["source_id"] for item in valid] == ["A1", "S2", "M3", "G4"]
    assert invalid == []
    valid, invalid = validate_source_references("[A1] [S99]", sources)
    assert [item["source_id"] for item in valid] == ["A1"]
    assert invalid == ["S99"]


def test_section_preferences_prioritize_query_specific_evidence_without_dropping_other_chunks():
    chunks = [
        {"metadata": {"section": "Introduction"}, "chunk_id": "intro"},
        {"metadata": {"section": "Methodology"}, "chunk_id": "methods"},
        {"metadata": {"section": "Results"}, "chunk_id": "results"},
    ]
    prioritized = pipeline._prioritize_chunks_by_section(chunks, ["methodology", "methods"])
    assert [chunk["chunk_id"] for chunk in prioritized] == ["methods", "intro", "results"]
    assert len(prioritized) == len(chunks)


def test_graph_citations_are_accepted_only_for_supplied_graph_evidence():
    evidence = [{"source_id": "G1", "source_type": "graph", "evidence": "Paper A uses transformer attention."}]
    valid, invalid = pipeline._validate_graph_citations("This graph relationship is present [G1].", evidence)
    assert valid == evidence
    assert invalid == []
    valid, invalid = pipeline._validate_graph_citations("Unsupported graph claim [G2].", evidence)
    assert valid == []
    assert invalid == ["G2"]
