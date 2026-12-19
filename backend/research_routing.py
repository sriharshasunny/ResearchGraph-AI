"""Deterministic research-question routing and metadata responses."""
from __future__ import annotations

import re
from typing import Any, Sequence


QUESTION_INTENTS = {
    "workspace_metadata",
    "paper_metadata",
    "all_papers_summary",
    "paper_specific_research",
    "cross_paper_analysis",
    "general_rag_qa",
}

_ALL_PAPERS = re.compile(r"\b(each|every|all)\s+(?:of\s+)?(?:the\s+)?papers?\b|\b(?:papers?|studies)\s+(?:in|across)\s+(?:the\s+)?(?:workspace|folder|selection)\b", re.I)
_SUMMARY = re.compile(r"\b(summar(?:y|ize|ise)|explain|overview|key findings|contributions|problem statements?)\b", re.I)
_METADATA = re.compile(r"\b(how many|count|number of|list|titles?|authors?|author|wrote|authored|written by|publication years?|published|doi|external ids?|identifiers?|paper ids?|canonical ids?|pdfs?|pdf availability|abstracts?|index(?:ed|ing)?|processing|failed|abstract.only|status|metadata)\b", re.I)
_RESEARCH_CONTENT = re.compile(r"\b(problem|motivation|objective|challenge|method(?:ology)?|approach|algorithm|architecture|dataset|data set|corpus|experimental setup|results?|findings?|performance|evaluation|metrics?|baselines?|limitations?|weakness(?:es)?|future work|contributions?|explain|why|how does|trade.?offs?|ablation|hypothesis|conclusion|solve|solves|proposed)\b", re.I)
_TITLE_ONLY = re.compile(r"\b(?:paper\s+)?titles?\b", re.I)
_SINGULAR_PAPER_REF = re.compile(r"\b(?:this|that|the|selected)\s+paper\b|\bpaper\s+title\b|\btitle\s+of\s+the\s+paper\b", re.I)
_CROSS = re.compile(r"\b(compare|comparison|contrast|common|shared|differences?|similarities|across|between|trade.?offs|connect(?:ions?)?)\b", re.I)
_ABSTRACT_EXACT = re.compile(r"\b(show|display|give|quote|provide|what is|read)\b.{0,35}\b(original\s+)?abstract\b|\babstract\b.{0,25}\b(verbatim|exact|original)\b", re.I)
_SIMPLE = re.compile(r"\b(simple|plain|beginner|layman|easy to understand|simply|non.?technical)\b", re.I)
_TECHNICAL = re.compile(r"\b(technical(?:ly)?|in depth|deep dive|rigorous|mathematical|equations?|algorithm|architecture)\b", re.I)
_CONCISE = re.compile(r"\b(two|2)[ -]line|\b(one|1)[ -]line|\bbrief(?:ly)?\b|\bconcise\b|\btl;?dr\b", re.I)
_STRUCTURED = re.compile(r"\b(complete|full)\s+(?:paper\s+)?information\b|\ball (?:the )?details\b", re.I)
_CONCEPT = re.compile(r"\b(explain|what is|how does)\b.{0,60}\b(concept|mechanism|algorithm|attention|transformer|model|method)\b", re.I)
_SECTION_CUES: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (re.compile(r"\b(problem|motivation|objective|challenge)\b", re.I), ("abstract", "introduction", "objective")),
    (re.compile(r"\b(method(?:ology)?|approach|algorithm|architecture|implementation)\b", re.I), ("method", "methodology", "approach", "architecture")),
    (re.compile(r"\b(dataset|data set|corpus|experimental setup)\b", re.I), ("dataset", "experimental setup", "data")),
    (re.compile(r"\b(result|finding|performance|evaluation|metric|baseline)\b", re.I), ("result", "evaluation", "finding", "discussion")),
    (re.compile(r"\b(limitation|weakness|future work)\b", re.I), ("limitation", "discussion", "future work", "conclusion")),
)


def build_answer_plan(
    question: str,
    *,
    intent: str,
    papers: Sequence[dict[str, Any]] = (),
    scope_mode: str = "selected",
) -> dict[str, Any]:
    """Build a compact deterministic plan that steers evidence and answer style."""
    text = " ".join(str(question or "").split())
    simple = bool(_SIMPLE.search(text))
    technical = bool(_TECHNICAL.search(text))
    concise = bool(_CONCISE.search(text))
    exact_abstract = bool(_ABSTRACT_EXACT.search(text))
    structured = bool(_STRUCTURED.search(text))
    section_preferences = next((sections for cue, sections in _SECTION_CUES if cue.search(text)), ())

    if exact_abstract:
        answer_intent = "abstract_extraction"
        style, depth, output_format = "exact_source_text", "verbatim", "source_block"
        source_types = ["abstract", "metadata"]
    elif _CONCEPT.search(text) and not technical:
        answer_intent = "concept_explanation"
        style, depth, output_format = ("beginner_friendly" if simple else "clear_explanation"), ("concise" if concise else "standard"), "structured_explanation"
        source_types = ["full_text", "abstract", "graph"]
    elif "abstract" in text.casefold() and re.search(r"\b(explain|describe|summari[sz]e|in simple|simply)\b", text, re.I):
        answer_intent = "abstract_explanation"
        style, depth, output_format = ("beginner_friendly" if simple else "academic"), ("concise" if concise else "standard"), "structured_explanation"
        source_types = ["abstract"]
    elif structured:
        answer_intent = "structured_paper_information"
        style, depth, output_format = "structured_factual", "comprehensive", "labeled_sections"
        source_types = ["metadata", "abstract", "full_text"]
        if not section_preferences:
            section_preferences = ("abstract", "introduction", "methodology", "dataset", "results", "discussion", "limitations", "conclusion")
    elif concise:
        answer_intent = "concise_summary"
        style, depth, output_format = ("beginner_friendly" if simple else "academic"), "concise", "exactly_two_lines" if re.search(r"\b(two|2)[ -]line", text, re.I) else "concise_paragraph"
        source_types = ["abstract", "full_text"]
    elif simple:
        answer_intent = "simple_explanation"
        style, depth, output_format = "beginner_friendly", "standard", "structured_explanation"
        source_types = ["abstract", "full_text"]
    elif technical:
        answer_intent = "technical_explanation"
        style, depth, output_format = "technical", "detailed", "structured_sections"
        source_types = ["full_text", "abstract", "graph"]
        if not section_preferences:
            section_preferences = ("introduction", "methodology", "architecture", "dataset", "experimental setup", "results", "evaluation", "limitations", "future work")
    else:
        answer_intent = intent
        style, depth, output_format = "academic", "standard", "evidence_led"
        source_types = ["full_text", "abstract", "graph"]

    if answer_intent == "abstract_extraction":
        source_types = ["abstract"]
    if answer_intent == "abstract_explanation":
        source_types = ["abstract"]
    requested = [
        label for cue, label in (
            (r"problem|motivation|challenge", "research_problem"),
            (r"method(?:ology)?|approach|algorithm|architecture", "methodology"),
            (r"dataset|data set", "dataset"),
            (r"results?|findings?|performance|evaluation", "results"),
            (r"limitations?|weakness(?:es)?", "limitations"),
            (r"future work", "future_work"),
            (r"contribution", "contribution"),
        ) if re.search(rf"\b(?:{cue})\b", text, re.I)
    ]
    if answer_intent == "concept_explanation" and re.search(r"\b(example|analogy|for instance)\b", text, re.I):
        requested.extend(["concept_definition", "illustrative_example"])
    if "structured_paper_information" == answer_intent:
        requested = ["title", "authors", "publication_year", "venue", "doi", "abstract", "research_problem", "methodology", "dataset", "results", "limitations"]
    elif answer_intent == "technical_explanation":
        requested = ["motivation", "problem_formulation", "objectives", "architecture", "methodology", "algorithms", "equations", "dataset", "experimental_setup", "metrics", "results", "baselines", "limitations", "future_work"]

    return {
        "intent": answer_intent,
        "route_intent": intent,
        "requested_information": requested,
        "response_style": style,
        "explanation_depth": depth,
        "output_format": output_format,
        "paper_scope": {"mode": scope_mode, "paper_ids": [str(paper.get("paper_id")) for paper in papers]},
        "evidence_requirements": {"strict_citations": True, "section_preferences": list(section_preferences), "source_types": source_types},
        "selected_source_types": source_types,
        "interpretation_mode": "deterministic" if exact_abstract or structured or requested else "llm_assisted",
        "original_question": text,
    }


def validate_source_references(answer: str, sources: Sequence[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Accept only typed source markers present in the evidence supplied to the generator."""
    refs = list(dict.fromkeys(re.findall(r"\[([ASMG]\d+)\]", str(answer or ""))))
    by_id = {str(source.get("source_id")): source for source in sources if source.get("source_id")}
    return [by_id[ref] for ref in refs if ref in by_id], [ref for ref in refs if ref not in by_id]


def classify_question(question: str, *, paper_titles: Sequence[str] = (), scoped_paper_count: int | None = None) -> str:
    """Route pure metadata lookups deterministically; send research and multi-part questions to RAG + Gemini."""
    text = " ".join(str(question or "").split())
    lowered = text.casefold()
    matched_title = any(title and title.casefold() in lowered for title in paper_titles)
    all_scope = bool(_ALL_PAPERS.search(text))
    has_research_content = bool(_RESEARCH_CONTENT.search(text))

    if _CROSS.search(text) and re.search(r"\b(compare|comparison|contrast|differences?|similarities|trade.?offs)\b", text, re.I):
        return "cross_paper_analysis"
    # Multi-part or mixed questions (e.g. "title and methodology", "authors and dataset")
    # must go through RAG + Gemini so every requested part is answered with evidence.
    if _METADATA.search(text) and not has_research_content:
        if matched_title or (
            scoped_paper_count == 1
            and (_SINGULAR_PAPER_REF.search(text) or _TITLE_ONLY.search(text) or re.search(r"\bauthors?\b|\bwho\s+(?:wrote|authored)\b", text, re.I))
        ):
            return "paper_metadata"
        if (scoped_paper_count or 0) > 1 and _SINGULAR_PAPER_REF.search(text) and not all_scope:
            return "paper_metadata"
        return "workspace_metadata"
    if _SUMMARY.search(text) and (all_scope or ((scoped_paper_count or 0) > 1 and not matched_title and not has_research_content)):
        return "all_papers_summary"
    if _CROSS.search(text) or (all_scope and not _SUMMARY.search(text) and not has_research_content):
        return "cross_paper_analysis"
    if matched_title or re.search(r"\b(this|that|selected)\s+paper\b", text, re.I):
        return "paper_specific_research"
    return "general_rag_qa"


def answer_metadata_question(question: str, papers: Sequence[dict[str, Any]], *, scope_label: str = "workspace") -> str:
    """Render metadata solely from owner-authorized paper records and live status values."""
    text = question.casefold()
    count = len(papers)
    if not count:
        return f"This {scope_label} does not contain any papers yet."

    statuses = [str(paper.get("status") or "discovered").casefold() for paper in papers]
    abstract_only = sum(1 for paper, status in zip(papers, statuses) if status == "abstract_only" or paper.get("access_type") == "abstract_only")
    failed = sum(status == "failed" for status in statuses)
    processing = sum(status in {"metadata_available", "downloading", "extracting", "indexing", "processing", "uploaded"} for status in statuses)
    indexed = sum(status in {"ready", "indexed"} or bool(paper.get("vector_ready")) for paper, status in zip(papers, statuses))

    if re.search(r"\b(how many|count|number of|total)\b", text):
        answer = f"This {scope_label} contains {count} {('paper' if count == 1 else 'papers')}."
        return answer + f" Indexing status: {indexed} indexed, {processing} processing or awaiting indexing, {failed} failed, and {abstract_only} abstract-only."

    def authors_for(paper: dict[str, Any]) -> str:
        try:
            from .private_assets import is_generic_author_placeholder
        except ImportError:
            from private_assets import is_generic_author_placeholder
        authors = paper.get("authors") or []
        if isinstance(authors, str):
            authors = [authors]
        names = []
        for item in authors:
            raw_name = str(item.get("name") or "").strip() if isinstance(item, dict) else str(item).strip()
            if raw_name and not is_generic_author_placeholder(raw_name):
                names.append(raw_name)
        return ", ".join(names) or "Not reported"

    requested_fields: list[str] = []
    if re.search(r"\btitles?\b", text):
        requested_fields.append("title")
    if re.search(r"\bauthor|\bwrote\b|\bauthored\b|\bwritten by\b", text):
        requested_fields.append("authors")
    if re.search(r"\b(year|published)\b", text):
        requested_fields.append("year")
    if re.search(r"\bdoi\b", text):
        requested_fields.append("doi")
    if re.search(r"\b(external ids?|identifiers?|paper ids?|canonical ids?)\b", text):
        requested_fields.append("identifiers")
    if re.search(r"\bpdf", text):
        requested_fields.append("pdf")
    if re.search(r"\b(index|processing|failed|abstract.only|status)\b", text):
        requested_fields.append("status")

    if len(requested_fields) >= 2 and not re.search(r"\b(how many|count|number of|total)\b", text):
        wants_ids = "identifiers" in requested_fields
        def _fmt_paper_fields(paper: dict[str, Any]) -> list[str]:
            parts: list[str] = []
            for field in requested_fields:
                if field == "title":
                    parts.append(f"Title: {paper.get('title') or 'Not reported'}")
                elif field == "authors":
                    parts.append(f"Authors: {authors_for(paper)}")
                elif field == "year":
                    parts.append(f"Publication year: {paper.get('year') or 'Not reported'}")
                elif field == "doi":
                    parts.append(f"DOI: {paper.get('doi') or 'Not reported'}")
                elif field == "identifiers":
                    parts.append(f"External ID: {paper.get('external_id') or 'Not reported'}")
                    parts.append(f"Canonical paper ID: {paper.get('paper_id')}")
                elif field == "pdf":
                    parts.append(f"PDF: {'Available' if paper.get('pdf_available') else 'Not available'}")
                elif field == "status":
                    parts.append(f"Status: {paper.get('status_label') or paper.get('status') or 'Not indexed'}")
            return parts

        if count == 1:
            return "\n".join(_fmt_paper_fields(papers[0]))
        return f"Requested metadata for the {count} papers in this {scope_label}:\n" + "\n".join(
            "- " + "; ".join(_fmt_paper_fields(paper))
            + ("" if wants_ids else f" · canonical paper ID: {paper.get('paper_id')}")
            for paper in papers
        )

    if re.search(r"\bauthor|\bwrote\b|\bauthored\b|\bwritten by\b", text):
        if count == 1:
            paper = papers[0]
            auth_str = authors_for(paper)
            title = paper.get('title') or 'Untitled paper'
            if auth_str == "Not reported":
                return f'Authors are not reported for "{title}".'
            return f'The authors of "{title}" are: {auth_str}.'
        return "Authors recorded for the papers in this " + scope_label + ":\n" + "\n".join(
            f"- {paper.get('title') or 'Untitled paper'} — {authors_for(paper)} · canonical paper ID: {paper.get('paper_id')}" for paper in papers
        )
    if re.search(r"\b(year|published)\b", text) and not re.search(r"\b(title|doi|identifier)\b", text):
        return "Publication years recorded for the papers in this " + scope_label + ":\n" + "\n".join(
            f"- {paper.get('title') or 'Untitled paper'} — {paper.get('year') or 'Not reported'}" for paper in papers
        )
    if re.search(r"\bdoi\b|\bexternal ids?\b|\bidentifiers?\b|\bpaper ids?\b|\bcanonical ids?\b", text):
        return "Identifiers recorded for the papers in this " + scope_label + ":\n" + "\n".join(
            f"- {paper.get('title') or 'Untitled paper'} — DOI: {paper.get('doi') or 'Not reported'}; external ID: {paper.get('external_id') or 'Not reported'}; canonical paper ID: {paper.get('paper_id')}"
            for paper in papers
        )
    if re.search(r"\bpdf", text):
        return "PDF availability recorded for the papers in this " + scope_label + ":\n" + "\n".join(
            f"- {paper.get('title') or 'Untitled paper'} — {'Available' if paper.get('pdf_available') else 'Not available'}"
            for paper in papers
        )
    if re.search(r"\b(index|processing|failed|abstract.only|status)\b", text):
        return f"This {scope_label} contains {count} papers: {indexed} indexed, {processing} processing or awaiting indexing, {failed} failed, and {abstract_only} abstract-only.\n" + "\n".join(
            f"- {paper.get('title') or 'Untitled paper'} — {paper.get('status_label') or paper.get('status') or 'Not indexed'}" for paper in papers
        )
    wants_explicit_ids = bool(re.search(r"\b(canonical|paper ids?|uuids?|identifiers?)\b", text))
    if re.search(r"\btitles?\b", text) and not re.search(r"\b(list|all papers|what papers)\b", text):
        if count == 1:
            title = papers[0].get('title') or 'Untitled paper'
            if wants_explicit_ids:
                return f'The title of this paper is: "{title}" (canonical paper ID: {papers[0].get("paper_id")}).'
            return f'The title of this paper is: "{title}".'
        return (
            f"There are {count} papers in this {scope_label}. Which paper do you mean?\n"
            + "\n".join(f"- {paper.get('title') or 'Untitled paper'}" for paper in papers)
        )
    if re.search(r"\b(list|titles?|what papers)\b", text):
        return f"Papers in this {scope_label} ({count}):\n" + "\n".join(
            f"- {paper.get('title') or 'Untitled paper'} · canonical paper ID: {paper.get('paper_id')}" for paper in papers
        )
    return f"Metadata for the {count} papers in this {scope_label}:\n" + "\n".join(
        f"- {paper.get('title') or 'Untitled paper'} — authors: {authors_for(paper)}; year: {paper.get('year') or 'Not reported'}; DOI: {paper.get('doi') or 'Not reported'}; canonical paper ID: {paper.get('paper_id')}"
        for paper in papers
    )
