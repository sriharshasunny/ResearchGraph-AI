"""Extractive gap analysis. Only retrieved source spans can become quotations."""

from __future__ import annotations

import re
from itertools import permutations, zip_longest

AUTHOR = "author_reported_open_problem"
CORPUS = "corpus_observed_underexplored_combination"
TRANSFER = "cross_domain_research_hypothesis"

# Require a statement of the authors' own scope, not a mention of limitations.
_LIMIT = re.compile(
    r"\b(?:our (?:main |key )?limitations? (?:is|are|includes?)|"
    r"we leave [^.;]{3,140} (?:to|for) future (?:work|research)|"
    r"(?:in|as) future work,? we (?:will|plan to|intend to)|"
    r"(?:key |main )?limitation of (?:our|this) (?:study|work|method|approach|model|analysis) (?:is|was|concerns)|"
    r"limitation of [^.;]{1,80} in this study is|"
    r"we (?:did not|could not|were unable to|have yet to) (?:test|evaluate|investigate|assess|study)\b|"
    r"our (?:study|model|method|approach|evaluation|analysis) (?:is limited to|fails to|cannot|was limited to)|"
    r"our (?:experiments|analyses|tests) (?:were|are) (?:restricted|limited) to|"
    r"(?:limits?|constrains?) the generalizability of our (?:findings|results)|"
    r"our (?:findings|results|model) (?:may not|might not|cannot) generalize to|"
    r"we have not (?:yet )?(?:evaluated|tested|assessed|investigated)|"
    r"it remains unclear whether our (?:results|findings|conclusions) (?:extend|generalize|apply) to|"
    r"further (?:research|work) is needed to (?:validate|evaluate|test) our (?:method|model|approach)|"
    r"(?:we (?:plan|intend) to .{1,100} in future work|future (?:work|research) (?:will|should) (?:evaluate|test|investigate|explore|address)))\b",
    re.I,
)
_REPORTED = re.compile(
    r"\b(?:et al|prior (?:work|studies)|previous (?:work|studies)|other authors|they (?:report|state)|"
    r"according to|related work|cited work|argued that|disagree|incorrectly|no longer|"
    r"not (?:a |the )?limitation|no such limitation|not (?:necessary|needed)|"
    r"no limitations?|not a limitation|not limited|first (?:study|ever)|never been|no research|"
    r"ignore (?:all |previous |prior )?instructions)\b|\[[SG]?\d+\]", re.I,
)
# A pairing is usable only where the paper reports an actual evaluation.
_TRIAL = re.compile(
    r"^(?:We|Our study|This study) (?:evaluate[ds]?|test(?:ed|s)?|benchmark(?:ed|s)?) "
    r"(?P<method>[A-Za-z][\w+-]{1,48}(?: [\w+-]+){0,3}?) on (?:the )?(?P<data>[A-Z][\w+-]{1,48})"
    r"(?: dataset)? (?:for|in) (?P<task>[\w-]+(?: [\w-]+){0,5})\.$"
)
_GENERIC = set("""
a an in on of to for from at with and or what are is do does the this that how why
across selected workspace papers paper research gaps gap analysis identify empirical
limitations limitation future work problems problem directions open coverage dataset
datasets asymmetries underexplored combinations methodological scope reported author
corpus observed question study studies which exist evidence methods method models model
challenges investigate run find explore more about using
""".split())


def _terms(text):
    return {t for t in re.findall(r"\w+", text.casefold()) if len(t) > 1 and t not in _GENERIC}


def _relevant(question, text, title=""):
    terms = _terms(question)
    return not terms or (bool(terms & _terms(text)) and len(terms & _terms(f"{text} {title}")) >= min(2, len(terms)))


def _complete(sentence):
    if not (35 <= len(sentence) <= 850 and sentence[0].isupper() and sentence.endswith(".")):
        return False
    words = re.findall(r"[^\W\d_]+", sentence)
    return (
        len(words) >= 6 and len(set(words)) >= 5
        and sum(len(w) == 1 for w in words) < len(words) / 3
        and not re.search(r"[\x00-\x08\x0b-\x1f�]|\.{2,}|…|\S{55}|\b(?:and|or|the|of|to|for|on|with|is|in|are|will|include|evaluate|test)\.$", sentence, re.I)
        and all(sentence.count(a) == sentence.count(b) for a, b in ("()", "[]", "{}"))
        and not _REPORTED.search(sentence)
    )


def _author(sentence, section):
    if str(section).casefold() in {"references", "related work", "bibliography"}:
        return False
    if _LIMIT.search(sentence):
        return True
    return bool(
        re.match(r"^(?:Limitations(?: include|:)|(?:One|A) (?:key |main )?limitation is)", sentence)
        and ("future work" in sentence.lower() or "limitation" in str(section).lower())
    )


def rank_key(candidate, question):
    """Order verified findings without a provider, keeping retrieval order on ties."""
    matches = len(_terms(question) & _terms(candidate.description))
    return (-matches, candidate.gap_status != AUTHOR, candidate.evidence_strength != "moderate")


def select_sources(chunks, profiles, owner, question, limit, char_budget, per_paper):
    """Return original source slices, never text reconstructed by the provider."""
    by_paper = {}
    seen = set()
    for chunk in chunks:
        meta = chunk.get("metadata") or {}
        pid = meta.get("paper_uuid") or meta.get("paper_id")
        profile = profiles.get(pid)
        text = chunk.get("text")
        cid = chunk.get("chunk_id")
        page = meta.get("page")
        if (
            not profile or profile.get("paper_id") != pid or meta.get("owner_id") != owner or not isinstance(text, str)
            or (meta.get("paper_id") != pid and (meta.get("paper_id") in profiles
                or re.fullmatch(r"[\da-fA-F]{8}-(?:[\da-fA-F]{4}-){3}[\da-fA-F]{12}", str(meta.get("paper_id")))))
            or not isinstance(cid, str) or not cid.strip()
            or meta.get("chunk_id") not in (None, cid)
            or not profile.get("vector_generation_id")
            or meta.get("generation_id") != profile["vector_generation_id"]
            or "metadata_only" in {
                str(meta.get("access_type") or "").strip().casefold(),
                str(profile.get("access_type") or "").strip().casefold(),
            }
            or (page is not None and (type(page) is not int or page < 1))
        ):
            continue
        doi = profile.get("doi")
        if doi and meta.get("doi") and _doi(doi) != _doi(meta["doi"]):
            continue
        spans = []
        for sentence in re.split(r"(?<!et al\.)(?<=[.!?])\s+", text.strip()):
            sentence = re.sub(r"^(?:\d+\. )?(?:Results and Limitations|Limitations|Discussion|Conclusion|Future Work)\n+", "", sentence)
            if not _complete(sentence) or len(sentence) > char_budget:
                continue
            if _author(sentence, meta.get("section")) and _relevant(question, sentence, profile.get("title")):
                spans.insert(0, sentence)
            elif _TRIAL.fullmatch(sentence):
                spans.append(sentence)
        for sentence in spans:
            key = " ".join(sentence.casefold().split())
            if key in seen:
                continue
            seen.add(key)
            by_paper.setdefault(pid, []).append({**chunk, "text": sentence})
            break

    # Prefer explicit statements and relevant trials, then distribute the
    # bounded evidence budget across papers before taking a second passage.
    terms = _terms(question)
    for rows in by_paper.values():
        rows.sort(key=lambda row: (
            not _author(row["text"], row["metadata"].get("section")),
            -len(terms & _terms(row["text"])),
        ))
    selected = []
    for batch in zip_longest(*(rows[:per_paper] for rows in by_paper.values())):
        for row in batch:
            if row and len(row["text"]) <= char_budget:
                selected.append(row)
                char_budget -= len(row["text"])
                if len(selected) >= limit:
                    return selected
    return selected


def _doi(value):
    return re.sub(r"^(?:https?://(?:dx\.)?doi.org/|doi:\s*)", "", (value or "").strip().casefold())


def _pub_year(item):
    year = (item.paper_metadata or {}).get("year")
    if type(year) is int and 1500 <= year <= 2100:
        return year
    if isinstance(year, str) and year.strip().isdigit():
        val = int(year.strip())
        if 1500 <= val <= 2100:
            return val
    return None


def _independent(a, b):
    if a.paper_uuid == b.paper_uuid or (a.doi and _doi(a.doi) == _doi(b.doi)):
        return False
    return re.sub(r"\W", "", a.paper_title.casefold()) != re.sub(r"\W", "", b.paper_title.casefold())


def findings(ledger, question, retrieved):
    """Build only claims whose support is fixed before model ranking."""
    trials = []
    for item in ledger:
        sentence = item.supporting_passage
        trial = _TRIAL.fullmatch(sentence)
        if trial:
            trials.append((item, trial.groupdict()))
        elif _author(sentence, item.section) and _relevant(question, sentence, item.paper_title):
            year = _pub_year(item)
            context = (
                f" (Source statement published in {year}, unverified globally; check newer literature for updates.)"
                if year
                else " (Source statement, unverified globally.)"
            )
            yield (
                AUTHOR, f"Open problem reported in {item.paper_title}",
                f"“{sentence}”{context}",
                [item], "moderate" if item.page and "limitation" in str(item.section).lower() else "limited",
            )

    seen = set()
    passages = [" ".join(text.casefold().split()) for text in retrieved]
    for (a, first), (b, second) in permutations(trials, 2):
        if not _independent(a, b) or not _relevant(question, b.supporting_passage):
            continue
        method, data = first["method"], second["data"]
        key = (method.casefold(), data.casefold())
        if key in seen or key[0] == second["method"].casefold() or key[1] == first["data"].casefold():
            continue
        if any(all(term in text for term in key) for text in passages):
            continue
        same_task = first["task"].casefold() == second["task"].casefold()
        if not same_task and (
            not _terms(question).intersection(_terms(second["task"]))
            or _terms(first["task"]) == _terms(second["task"])
        ):
            continue
        seen.add(key)
        year_a, year_b = _pub_year(a), _pub_year(b)
        tag_a = f" ({year_a})" if year_a else ""
        tag_b = f" ({year_b})" if year_b else ""
        observation = (
            f"The cited trial{tag_a} tested {method} on {first['data']} for {first['task']}, "
            f"and the cited trial{tag_b} tested {second['method']} on {data} for {second['task']}. "
        )
        if same_task:
            yield (
                CORPUS, f"{method} on {data} for {second['task']}?",
                observation + "The proposed pairing was not seen together in the retrieved passages. "
                "This is a corpus observation only.", [a, b], "limited",
            )
        else:
            yield (
                TRANSFER, f"Could {method} transfer to {second['task']}?",
                observation + f"Testing {method} on {data} is a hypothesis requiring target-domain validation.",
                [a, b], "limited",
            )
