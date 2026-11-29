"""Resolve unsure merge families into workbook-ready recommendations.

The decision tree agreed with the curator, end to end:

  GATE 1  hard constraints — event pairs co-occurring in a (non-OFA) AOP
          cannot be merged; constraints bound every later recommendation.
  GATE 2  framing — a family holding an approved yes-core gets ADMISSION
          questions for the remaining members; otherwise an open merge
          question among the documented members.
  GATE 3  evidence routing — a member is DOCUMENTED when its description
          or measurement method has content. Documented pairs route to
          content comparison (method-first); undocumented members route to
          a closed absorption checklist; families tagged aop_context (or
          with no documents at all) also get an AOP-context question,
          scoped to wired associations only (topology gaps carry no
          positional weight).

One LLM call per family answers ONLY the framed questions, and every claim
must be typed by its evidence source:

  quote            — verbatim text from a named event document; synthesis
                     voids any quote that is not a real substring.
  cache_fact       — a citation of the numbered FACTS table this script
                     derives from the caches; grounded by construction,
                     voided if the cited id does not exist.
  domain_knowledge — the model's own biology; never verifiable here, so it
                     may inform but never decide: a verdict that loses all
                     support without its domain claims cannot become a
                     recommendation and is handed to the curator as
                     explicit expert questions instead.

Synthesis is deterministic: constraints applied, keeper = highest full
integration score (popularity metrics enter ONLY here, never the merge
judgment), a proposed merged title naming measurable biology, a suggested
comment phrased so extract_merge_group_curations' partial parser can
ingest it, and an evidence profile per family. The curator reviews the
worksheet, promotes what holds up into the workbook, and re-extraction
retires the family — this module recommends, it never writes verdicts.

The default run writes the assembled prompts and skeleton records without
calling the API; --live sends them.

Usage:
    python -m aop_wiki_cli.annotation_scripts.resolve_unsure_families
    python -m aop_wiki_cli.annotation_scripts.resolve_unsure_families --live
    ... --family 491+774+1171 --family 1477+1545
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import sys
from datetime import date
from pathlib import Path

from aop_wiki_cli.analysis.event_content_internal_alignment import (
    FLAG,
    NOTE,
    UNCHECKED,
    check_event,
)
from aop_wiki_cli.annotation_scripts import llm
from aop_wiki_cli.annotation_scripts.store import (
    aops_cache_file,
    find_cache_file,
    kers_cache_file,
)

DEFAULT_CURATIONS = Path(
    "outputs_for_vc/ke_merge_resolution/11-28-2026/"
    "ke_merge_group_curations_11-28-26_v2.json")
OUTPUT_ROOT = Path("outputs_for_vc/ke_merge_resolution")
MAX_TOKENS = 4000
# Bumped whenever the prompt's decision rules change, so every record says
# which rules its saved answer was produced under. 1: annotations (level,
# role, ontology terms) were checklist tests that could exclude a member.
# 2: content-only wording (superseded). 3: annotations as supporting
# evidence, role grouped with them (superseded). 4: content leads; the
# event's own structured annotations (level, event components, cell /
# organ / taxonomy terms) support but alone do not keep events apart —
# they are flagged instead; AOP role is pathway-position evidence (where
# the event sits in an AOP) and decides through the role test and the
# AOP-context question. 5: absorption answers may also be broader_narrower
# (scope nesting of an empty event), routed to the curator like the
# content comparison's nesting. 6: the wiki's HTML fields (descriptions,
# methods, titles, AOP authors) are rendered to plain text in the prompt;
# the decision rules are unchanged.
PROMPT_VERSION = 6

RESOLUTION_CSV_COLUMNS = [
    "family", "recommendation", "position", "recommended_set", "excluded",
    "exclusion_reasons", "annotation_deviations", "merge_strategy", "keeper", "content_sources",
    "proposed_title", "suggested_comment", "expert_questions", "flags",
    "evidence_profile", "question_verdicts", "prompt_version",
]


def exclusion_reasons(record: dict) -> str:
    """One compact line per excluded member: the verdict that kept it out,
    its direction if any, and the checklist tests that failed — so the
    reviewer sees WHY without opening the JSON. Renders the causes recorded
    by synthesize; records synthesized before those were kept fall back to
    the member's first question."""
    recorded = record.get("exclusion_causes")
    if recorded is not None:
        return " | ".join(f"{e}: {'; '.join(recorded.get(e, []))}"
                          for e in record.get("excluded", []))
    by_subject: dict[str, dict] = {}
    for q in record.get("question_results", []):
        for s in q.get("subjects", []):
            by_subject.setdefault(s, q)
    parts = []
    for e in record.get("excluded", []):
        q = by_subject.get(e)
        if q is None:
            parts.append(f"{e}: not admitted by any question")
            continue
        reason = q.get("verdict") or "unanswered"
        if q.get("direction"):
            reason += f" ({q['direction']})"
        failed = [t for t, v in (q.get("checklist") or {}).items() if v == "fail"]
        if failed:
            reason += "; failed: " + ", ".join(failed)
        parts.append(f"{e}: {reason}")
    return " | ".join(parts)


# ---------------------------------------------------------------------------
# Member profiles and the cache-derived facts table
# ---------------------------------------------------------------------------

def _sorted_ids(ids) -> list[str]:
    return sorted(ids, key=lambda x: (int(x) if x.isdigit() else float("inf"), x))


def _text(value) -> str:
    return (value or "").strip()


# A tag starts with '<' then a letter (or '/'): a literal '<' in prose is
# stored as &lt;, and once decoded it reads "p < 0.05", which this leaves be,
# so rendering already-plain text again is harmless.
_TAG_RE = re.compile(r"</?[A-Za-z][^<>]*>")
_BLOCK_TAG_RE = re.compile(r"</?(?:p|div|br|li|ul|ol|tr|table|h[1-6]|blockquote)\b[^<>]*>", re.I)
_LIST_ITEM_RE = re.compile(r"<li\b[^<>]*>", re.I)
# Comments, including the Word field codes pasted into some descriptions
# (<!--[if supportFields]> ... EndNote XML ... <![endif]-->), which are
# hidden on the wiki page; the visible citation sits outside them.
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)


def html_to_text(value) -> str:
    """Render an AOP-Wiki HTML field as plain text.

    The wiki stores descriptions, methods and author lists as HTML, often
    with inline style spans that carry no content. Block tags become line
    breaks and list items become "- " lines, so paragraphs and lists stay
    readable; every other tag is dropped (tags can split a word, e.g.
    "phos<span ...>phase", so they are removed without a space) and
    entities are decoded.
    """
    text = _LIST_ITEM_RE.sub("\n- ", _COMMENT_RE.sub("", _text(value)))
    text = _BLOCK_TAG_RE.sub("\n", text)
    text = html.unescape(_TAG_RE.sub("", text)).replace("\xa0", " ")
    lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.split("\n")]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    # An item whose text sits in its own block (<li><p>…) keeps the text on
    # its "- " line, and a list's items stay on consecutive lines.
    text = re.sub(r"(?m)^-\n+(?=\S)", "- ", text)
    return re.sub(r"(?m)^(- .*)\n\n(?=- )", r"\1\n", text)


def _one_line(value) -> str:
    """html_to_text collapsed to one line, for facts-table entries."""
    return re.sub(r"\s+", " ", html_to_text(value)).strip()


def member_profile(eid: str, events: dict, aops: dict,
                   wired: dict[str, set] | None) -> dict:
    """Everything the gates and prompt need to know about one event."""
    rec = events.get(eid, {})
    description = html_to_text(rec.get("description"))
    method = html_to_text(rec.get("measurement_method"))
    associations = []
    for aid in _sorted_ids({str(a) for a in rec.get("aop_ids", [])}):
        aop = aops.get(aid, {})
        if not aop.get("num_kers"):
            kind = "zero_ker"
        elif wired is not None and eid not in wired.get(aid, ()):
            kind = "orphan"
        else:
            kind = "wired" if wired is not None else "unknown"
        associations.append({
            "aop_id": aid,
            "aop_title": _one_line(aop.get("title")),
            "role": (rec.get("role_in_aop") or {}).get(aid, ""),
            "classification": kind,
            "completion_percent": (aop.get("completion_score") or {}).get("percent"),
            "oecd_status": aop.get("oecd_status") or "",
            "authors": _one_line(aop.get("authors"))[:200],
        })
    return {
        "event_id": eid,
        "title": _one_line(rec.get("title")),
        "description": description,
        "measurement_method": method,
        "documented": bool(description or method),
        "level": rec.get("level_of_biological_organization") or "",
        "cell_term": ((rec.get("cell_term") or {}).get("term") or ""),
        "organ_term": ((rec.get("organ_term") or {}).get("term") or ""),
        "taxonomy_terms": sorted({t.get("term", "") for t in rec.get("taxonomy_terms") or []} - {""}),
        "components": _components(rec),
        # The event's assigned level checked against its OWN description
        # (event_content_internal_alignment): an annotation the event's own
        # text contradicts is the likeliest hastily-assigned one.
        "level_alignment": [
            {"severity": f["severity"], "evidence": f["evidence"],
             "message": f["message"]}
            for f in (check_event(eid, rec) if rec else [])
            if f["check"] == "level"],
        "integration_score": rec.get("integration_score", 0),
        "bounded_integration_percent": rec.get("percent_i_score_sans_aop_count", 0),
        "associations": associations,
    }


def _components(rec: dict) -> list[str]:
    """Event components as 'action process / object' strings, sorted."""
    out = set()
    for ec in rec.get("ecs") or []:
        parts = [((ec.get(k) or {}).get("term") or "").strip()
                 for k in ("biological_action", "biological_process", "biological_object")]
        if any(parts):
            action, process, obj = parts
            out.add(" ".join(filter(None, [action, process])) + (f" / {obj}" if obj else ""))
    return sorted(out)


def ker_neighbors(eid: str, aop_id: str, kers: dict) -> list[str]:
    """Human-readable adjacency for one wired (event, AOP) association."""
    out = []
    for ker in kers.values():
        if aop_id not in {str(a) for a in ker.get("aop_ids", [])}:
            continue
        up, down = ker["upstream_ke"], ker["downstream_ke"]
        if str(up["id"]) == eid:
            out.append(f"leads to {down['id']} ({_one_line(down['title'])})")
        elif str(down["id"]) == eid:
            out.append(f"follows {up['id']} ({_one_line(up['title'])})")
    return sorted(out)


def build_fact_table(profiles: list[dict], family: dict,
                     kers: dict | None, include_aop_context: bool) -> list[dict]:
    """Numbered, cache-derived facts the LLM may cite as grounded evidence.

    Everything here is re-derivable from the caches, so a claim citing a
    fact id is grounded by construction. Popularity metrics (integration
    scores, AOP counts as merit) are deliberately absent.
    """
    facts: list[str] = []
    for p in profiles:
        eid = p["event_id"]
        facts.append(f"Event {eid} title: \"{p['title']}\"")
        if p["level"]:
            facts.append(f"Event {eid} level of biological organization "
                         f"(structured annotation): {p['level']}")
        terms = "; ".join(filter(None, [
            f"cell term: {p['cell_term']}" if p["cell_term"] else "",
            f"organ term: {p['organ_term']}" if p["organ_term"] else "",
            f"taxonomy: {', '.join(p['taxonomy_terms'])}" if p["taxonomy_terms"] else "",
            f"event components: {'; '.join(p['components'])}" if p.get("components") else "",
        ]))
        if terms:
            facts.append(f"Event {eid} structured annotations — {terms}")
        if not p["documented"]:
            facts.append(f"Event {eid} has no description and no measurement "
                         "method in the wiki (absence of content, not evidence "
                         "of difference)")
        for a in p["associations"]:
            base = (f"Event {eid} is a {a['role'] or 'member'} in AOP "
                    f"{a['aop_id']} (\"{a['aop_title']}\")")
            if a["classification"] == "zero_ker":
                base += " — this AOP has no KERs, so the association carries no pathway position"
            elif a["classification"] == "orphan":
                base += " — the AOP has KERs but none touch this event (orphan association, no pathway position)"
            facts.append(base)
            if include_aop_context:
                if a["classification"] in ("wired", "unknown") and kers:
                    for n in ker_neighbors(eid, a["aop_id"], kers):
                        facts.append(f"In AOP {a['aop_id']}, event {eid} {n}")
                extra = "; ".join(filter(None, [
                    f"completion {a['completion_percent']}%" if a["completion_percent"] is not None else "",
                    a["oecd_status"],
                    f"authors: {a['authors']}" if a["authors"] else "",
                ]))
                if extra:
                    facts.append(f"AOP {a['aop_id']} development state — {extra}")
    for pair in family.get("co_occurring_pairs", []):
        a, b = pair["pair"]
        facts.append(f"Events {a} and {b} co-occur in AOP "
                     f"{','.join(pair['non_ofa_aop_ids'])}: they are distinct "
                     "nodes of one pathway and CANNOT be merged with each other")
    return [{"id": f"F{i}", "text": t} for i, t in enumerate(facts, 1)]


# ---------------------------------------------------------------------------
# Gates: constraints, framing, routing
# ---------------------------------------------------------------------------

def gate1_constraints(family: dict) -> list[tuple[str, str]]:
    """Pairs that cannot share a merged group."""
    return [tuple(p["pair"]) for p in family.get("co_occurring_pairs", [])]


def frame_questions(family: dict, profiles: dict[str, dict]) -> list[dict]:
    """Gates 2 and 3: which questions this family's LLM call must answer.

    Question kinds:
      content_compare — both subjects documented; method-first comparison
      absorption      — undocumented member vs the core/anchor; closed checklist
      aop_context     — usage comparison across wired associations only
    """
    pool = _sorted_ids(profiles)
    yes_core: list[str] | None = None
    for v in family.get("inherited_verdicts", []):
        members = v["set_id"].split("+")
        if v["verdict"] == "yes" and set(members) <= set(pool):
            if yes_core is None or len(members) > len(yes_core):
                yes_core = _sorted_ids(members)

    questions: list[dict] = []
    n = 0

    def add(kind: str, subjects: list[str], versus: list[str]) -> None:
        nonlocal n
        n += 1
        questions.append({"id": f"Q{n}", "kind": kind,
                          "subjects": _sorted_ids(subjects),
                          "versus": _sorted_ids(versus)})

    if yes_core:
        # Admission framing: each remaining member asks to join the core.
        for eid in [e for e in pool if e not in yes_core]:
            kind = ("content_compare" if profiles[eid]["documented"]
                    else "absorption")
            add(kind, [eid], yes_core)
    else:
        documented = [e for e in pool if profiles[e]["documented"]]
        undocumented = [e for e in pool if not profiles[e]["documented"]]
        if len(documented) >= 2:
            add("content_compare", documented, [])
        if documented:
            # Absorption needs a documented anchor to absorb into; with no
            # documents anywhere the family is AOP-context-only (below).
            anchor = max(documented,
                         key=lambda e: (profiles[e]["bounded_integration_percent"],
                                        len(profiles[e]["description"]),
                                        -int(e)))
            for eid in undocumented:
                add("absorption", [eid],
                    [anchor] + [d for d in documented if d != anchor])

    needs_aop = any("aop_context" in need for need in family.get("needs", []))
    nothing_documented = not any(p["documented"] for p in profiles.values())
    if needs_aop or nothing_documented:
        add("aop_context", pool, [])
    return questions


# ---------------------------------------------------------------------------
# Prompt assembly
# ---------------------------------------------------------------------------

_ABSORPTION_CHECKLIST = """\
Answer each test pass / fail / unknown, each with its evidence:
  role_mismatch        — consistently different AOP roles (e.g. always an
                         AdverseOutcome vs always a KeyEvent)? Role records
                         where the event sits in its AOPs. (facts)
  direction_mismatch   — opposite directionality in the titles? (quote the titles)
  different_object_or_process — does the title name a different biological
                         object or process than the comparison events? An
                         upstream process versus its downstream net result
                         (e.g. cellular secretion versus the tissue-level
                         increase it produces) ARE different events: that is
                         a fail, not a nesting. A title naming the same kind
                         of observable with a wider or narrower scope is
                         NOT a fail here: answer broader_narrower instead.
                         If two differently-named entities are in fact the
                         same thing, that equivalence is domain_knowledge
                         and must be typed as such."""

_QUESTION_TEXT = {
    "content_compare": (
        "Compare the subject events' documents, MEASUREMENT METHOD FIRST: do "
        "the methods quantify the same biological observable, in the same "
        "compartment, as the documents state it? Methods that align while the "
        "descriptions merely differ in wording lean same_state; descriptions "
        "that read alike while the methods measure different observables lean "
        "distinct_state. Then compare the descriptions.\n"
        "Verdicts:\n"
        "  same_state — the documents describe one biological state.\n"
        "  broader_narrower — SCOPE NESTING ONLY: one event's state is a "
        "subset of the other's state of the SAME kind of observable (e.g. "
        "its mediator set, tissue range or applicability is contained in "
        "the other's). Give \"direction\" and ground it in a quote or "
        "fact; if you cannot, use distinct_state instead. NEVER use this "
        "verdict for causally linked events.\n"
        "  distinct_state — different biological states, INCLUDING an "
        "upstream process and its downstream net result (e.g. secretion "
        "at the producing cell versus the tissue-level increase that "
        "secretion, diffusion and accumulation produce). Causally coupled "
        "events are distinct pathway nodes, not nested scopes. When the "
        "DOCUMENTS describe the events at different levels of organization, "
        "that is a cue to check for this process-vs-net-result structure — "
        "never, by itself, evidence of nesting.\n"
        "  insufficient_content — the documents cannot support any of the "
        "above."),
    "absorption": (
        "The subject event has no document. Absence of content is NEVER "
        "evidence against merging. Work the checklist below against the "
        "comparison events.\n"
        "Verdicts:\n"
        "  contradiction — a test fails on grounded evidence.\n"
        "  no_contradiction — no test fails.\n"
        "  broader_narrower — SCOPE NESTING ONLY: the subject's title names "
        "the same kind of observable as the comparison events, but a wider "
        "or narrower scope (e.g. benign and malignant tumours versus "
        "malignant only; a subset of the mediators). Give \"direction\" and "
        "ground it in the titles; if you cannot, answer by the checklist "
        "instead. Never for causally linked events — an upstream process "
        "and its downstream result fail different_object_or_process.\n"
        + _ABSORPTION_CHECKLIST),
    "aop_context": (
        "Compare how the AOPs use these events, considering ONLY wired "
        "associations (facts flag orphan and zero-KER associations, which "
        "carry no pathway position). Are the events interchangeable nodes — "
        "same kind of role, same kind of pathway, equivalent neighbors — or "
        "do the AOPs deliberately distinguish them as different stages or "
        "processes? An event whose only homes carry no pathway position is "
        "structurally weak precedent. "
        "Verdict: interchangeable | distinct_usage | insufficient_context."),
}

_RESPONSE_SCHEMA = """\
Respond with ONLY a JSON object:
{
  "answers": [
    {
      "question_id": "Q1",
      "verdict": "<one of the verdicts that question defines>",
      "direction": "<only for broader_narrower: e.g. '1171 narrower than 491'>",
      "checklist": {"<test>": "pass|fail|unknown", ...},   // absorption only
      "claims": [
        {"claim": "<one specific proposition>",
         "evidence_type": "quote",
         "event_id": "<id>", "field": "description|measurement_method|title",
         "quote": "<verbatim substring of that field>"},
        {"claim": "<one specific proposition>",
         "evidence_type": "cache_fact", "fact_id": "F3"},
        {"claim": "<one specific proposition>",
         "evidence_type": "domain_knowledge"}
      ]
    }
  ],
  "proposed_title": "<a merged-event title naming measurable biology, not
                      chemical toxicity — only if any verdict supports merging>",
  "position": "<ONE plain-language sentence stating your overall position on
               this family, synthesizing your answers — e.g. what merging
               would actually do and why the evidence argues for or against
               it. Shown to the reviewer AS your position, not as evidence.>"
}

Weighing the evidence: start from the events' titles, descriptions and
measurement methods. The event's structured annotations in the FACTS table
— level of biological organization, event components, cell / organ /
taxonomy terms — are useful supporting evidence, and you may cite them.
When the content indicates the events describe the same biological state,
an annotation difference by itself is not a reason to keep them apart:
state the difference as a claim, and the pipeline reports it to the
curator alongside the recommendation.
AOP role (MolecularInitiatingEvent / KeyEvent / AdverseOutcome) is a
different kind of evidence: it does not define the event, it records where
the event sits in each AOP. Weigh it as pathway-position evidence, in the
role test and the AOP-context question.

Evidence rules (claims violating them are discarded by a validator):
- Every verdict needs at least one claim. Each claim is ONE proposition.
- "quote" must be a verbatim substring of the named event's named field.
- "cache_fact" must cite a fact id from the FACTS table.
- Anything resting on your own knowledge of biology — synonymy of terms,
  known equivalence of entities, typical usage — is "domain_knowledge".
  Type it honestly: untyped expertise is the failure mode this format
  exists to prevent. Domain knowledge may inform but cannot decide; a
  verdict supported only by domain_knowledge claims will not be executed,
  it will be routed to the human expert, so state such claims as precise,
  checkable propositions."""


def build_prompt(family: dict, profiles: dict[str, dict],
                 facts: list[dict], questions: list[dict]) -> str:
    parts = [
        "You are assisting a biocurator deciding whether AOP-Wiki Key Events "
        "describe the same biological state and should be merged. You answer "
        "ONLY the questions asked, from the evidence given, with every claim "
        "typed by its source.",
        "\n## Event documents\n",
    ]
    for eid in _sorted_ids(profiles):
        p = profiles[eid]
        parts.append(f"### Event {eid}: {p['title']}")
        if p["description"]:
            parts.append(f"[description]\n{p['description']}")
        if p["measurement_method"]:
            parts.append(f"[measurement_method]\n{p['measurement_method']}")
        if not p["documented"]:
            parts.append("(no description or measurement method in the wiki)")
        parts.append("")
    parts.append("## FACTS (cite by id as cache_fact evidence)\n")
    parts.extend(f"{f['id']}. {f['text']}" for f in facts)
    parts.append("\n## Questions\n")
    for q in questions:
        subj = "+".join(q["subjects"])
        vs = f" versus {'+'.join(q['versus'])}" if q["versus"] else ""
        parts.append(f"{q['id']} [{q['kind']}] Subject: {subj}{vs}\n"
                     f"{_QUESTION_TEXT[q['kind']]}\n")
    parts.append("## Response format\n")
    parts.append(_RESPONSE_SCHEMA)
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Validation and synthesis
# ---------------------------------------------------------------------------

def _normalize_ws(text: str) -> str:
    # Profiles hold rendered text (html_to_text), but a quote may still
    # carry markup or entities (an answer saved under an older prompt quoted
    # the raw HTML), so both sides go through the same rendering, then
    # whitespace is collapsed and case folded.
    return re.sub(r"\s+", " ", html_to_text(text)).strip().lower()


# A quote must carry enough text to identify a passage: a word or two
# matches almost any document and proves nothing. A quote of the WHOLE
# field is exempt — quoting a short title verbatim (the checklist asks for
# title quotes) identifies exactly what it cites.
MIN_QUOTE_CHARS = 20
_QUOTE_FIELDS = ("description", "measurement_method", "title")


def _quote_is_valid(c: dict, profiles: dict[str, dict]) -> bool:
    quote, field = c.get("quote"), c.get("field")
    p = profiles.get(str(c.get("event_id", "")))
    if p is None or field not in _QUOTE_FIELDS or not isinstance(quote, str):
        return False  # unknown event or field, or a non-string quote
    needle = _normalize_ws(quote)
    source = _normalize_ws(p.get(field) or "")
    if needle and needle == source:
        return True
    if len(needle) < MIN_QUOTE_CHARS:
        return False
    return needle in source


def validate_claims(answer: dict, profiles: dict[str, dict],
                    fact_ids: set[str]) -> list[dict]:
    """Type-check every claim; each gains status valid | voided | unverified.
    A malformed claim is voided, never raised: one bad shape must not cost
    the run's other, already-paid answers."""
    claims = answer.get("claims") if isinstance(answer, dict) else None
    out = []
    for claim in claims if isinstance(claims, list) else []:
        if not isinstance(claim, dict):
            out.append({"raw": claim, "status": "voided",
                        "void_reason": "claim is not an object"})
            continue
        c = dict(claim)
        etype = c.get("evidence_type")
        if etype == "quote":
            c["status"] = "valid" if _quote_is_valid(c, profiles) else "voided"
        elif etype == "cache_fact":
            fid = c.get("fact_id")
            c["status"] = ("valid" if isinstance(fid, str) and fid in fact_ids
                           else "voided")
        elif etype == "domain_knowledge":
            c["status"] = "unverified"
        else:
            c["status"] = "voided"
        out.append(c)
    return out


def _violates(members: set[str], constraints: list[tuple[str, str]]) -> bool:
    return any(a in members and b in members for a, b in constraints)


_AFFIRMATIVE = {"same_state", "no_contradiction", "interchangeable"}
_NEGATIVE = {"distinct_state", "contradiction", "distinct_usage"}
# The model's own "I cannot answer this" verdicts: never a recommendation.
_UNDECIDED = {"insufficient_content", "insufficient_context"}
_KNOWN_VERDICTS = _AFFIRMATIVE | _NEGATIVE | _UNDECIDED | {"broader_narrower"}


# Checklist tests that can decide: content (direction, object/process) and
# pathway position (AOP role). Tests on the event's own annotations
# (level_mismatch, applicability_disjoint — in prompt-version-1 answers)
# never decide on their own: annotation_deviations reports them.
DECIDING_TESTS = ("direction_mismatch", "different_object_or_process",
                 "role_mismatch")


def _failed_deciding_tests(checklist) -> list[str]:
    if not isinstance(checklist, dict):
        return []
    return [t for t in DECIDING_TESTS if checklist.get(t) == "fail"]


def _level_support(p: dict) -> str:
    """How an event's own description bears on its assigned level."""
    for f in p.get("level_alignment", []):
        if f["severity"] == FLAG:
            return "contradicted by its description, which cues " + ", ".join(f["evidence"])
    for f in p.get("level_alignment", []):
        if f["severity"] == UNCHECKED:
            return "no description, unchecked"
        if f["severity"] == NOTE and "no level cue words" in f["message"]:
            return "its description has no level cue words"
    return "supported by its description"


def annotation_deviations(members: list[str], profiles: dict[str, dict]) -> list[str]:
    """The event's own structured annotations that do not line up with a
    recommended merge.

    Titles, descriptions and methods lead a merge decision; level, event
    components and cell / organ / taxonomy terms support it but alone do
    not block it, so a deviation is reported for the curator. Two kinds:
    members disagreeing on an annotation, and a member whose own
    description contradicts its assigned level (even when every member
    agrees, since they may share the same value)."""
    out: list[str] = []
    ps = [profiles[e] for e in members]

    def differs(label: str, values: dict[str, str]) -> None:
        present = {e: v for e, v in values.items() if v}
        if len(set(present.values())) > 1:
            missing = [e for e in members if e not in present]
            verb = "differ" if label.endswith("s") else "differs"
            out.append(f"{label} {verb}: " + " | ".join(
                f"{e} {v}" for e, v in present.items())
                + (f" (none: {', '.join(missing)})" if missing else ""))

    levels = {p["event_id"]: p["level"] for p in ps if p["level"]}
    if len(set(levels.values())) > 1:
        out.append("level differs: " + " | ".join(
            f"{e} {lvl} ({_level_support(profiles[e])})" for e, lvl in levels.items()))
    else:
        for p in ps:
            support = _level_support(p)
            if support.startswith("contradicted"):
                out.append(f"level: {p['event_id']} is assigned {p['level']}, "
                           f"{support}")
    differs("event components",
            {p["event_id"]: "; ".join(p.get("components", [])) for p in ps})
    differs("cell term", {p["event_id"]: p["cell_term"] for p in ps})
    differs("organ term", {p["event_id"]: p["organ_term"] for p in ps})
    taxa = {p["event_id"]: set(p["taxonomy_terms"]) for p in ps if p["taxonomy_terms"]}
    if any(not (taxa[a] & taxa[b]) for a in taxa for b in taxa if a < b):
        out.append("taxonomy disjoint: " + " | ".join(
            f"{e} {', '.join(sorted(t))}" for e, t in taxa.items()))
    # AOP role is not here: it is pathway-position evidence, judged by the
    # role test and the AOP-context question, not a property of the event.
    return out


def _unknown_deciding_tests(checklist) -> list[str]:
    if not isinstance(checklist, dict):
        return []
    return [t for t in DECIDING_TESTS if checklist.get(t) == "unknown"]


def checklist_inconsistency(q: dict, verdict: str | None, checklist) -> str | None:
    """An absorption verdict must agree with its own checklist: answering
    no_contradiction while a deciding test fails, or contradiction with no
    failed deciding test, means the answer argued past its own evidence.
    Returns the disagreement as text, or None when consistent."""
    if q["kind"] != "absorption" or not isinstance(checklist, dict):
        return None
    failed = _failed_deciding_tests(checklist)
    if verdict == "no_contradiction" and failed:
        return f"no_contradiction despite failed test(s): {', '.join(failed)}"
    if verdict == "contradiction" and not failed:
        return "contradiction with no failed test (content or AOP role)"
    return None


def synthesize(family: dict, questions: list[dict], response: dict | None,
               profiles: dict[str, dict], fact_ids: set[str],
               constraints: list[tuple[str, str]]) -> dict:
    """Deterministic synthesis of one family's LLM answers into a
    recommendation the curator can promote into the workbook."""
    record: dict = {"family_id": family["family_id"], "flags": [],
                    "expert_questions": [], "question_results": []}
    pool = _sorted_ids(profiles)

    if response is None:
        record["recommendation"] = "unresolved"
        record["flags"].append("no LLM response")
        return record

    raw_answers = response.get("answers") if isinstance(response, dict) else None
    answers = {a.get("question_id"): a
               for a in (raw_answers if isinstance(raw_answers, list) else [])
               if isinstance(a, dict)}
    merged: set[str] = set()
    excluded: set[str] = set()
    # Why each member was kept out, recorded where the decision is made so
    # the review CSV never has to guess it back from the first question.
    causes: dict[str, list[str]] = {}

    def keep_out(subjects, cause):
        for s in subjects:
            causes.setdefault(s, []).append(cause)

    # Members whose own question did NOT affirm sameness: they must not be
    # admitted through the back door of another question's comparison
    # targets (an absorption answered "versus" them).
    unaffirmed: set[str] = set()
    needs_expert = False
    # The approved core comes from the family's inherited yes verdicts —
    # never inferred from question shape, since open families' absorption
    # questions also carry a "versus" (their content anchor, not a core).
    yes_core = None
    for v in family.get("inherited_verdicts", []):
        members = v["set_id"].split("+")
        if v["verdict"] == "yes" and set(members) <= set(pool):
            if yes_core is None or len(members) > len(yes_core):
                yes_core = _sorted_ids(members)

    for q in questions:
        a = answers.get(q["id"])
        if a is None:
            record["flags"].append(f"{q['id']} unanswered")
            needs_expert = True
            unaffirmed.update(q["subjects"])
            keep_out(q["subjects"], f"{q['id']} unanswered")
            record["question_results"].append(
                {"id": q["id"], "kind": q["kind"], "subjects": q["subjects"],
                 "verdict": None, "claims": []})
            continue
        claims = validate_claims(a, profiles, fact_ids)
        verdict = a.get("verdict")
        if not isinstance(verdict, str):
            verdict = None if verdict is None else repr(verdict)
        grounded = [c for c in claims if c["status"] == "valid"]
        domain = [c for c in claims if c["status"] == "unverified"]
        voided = [c for c in claims if c["status"] == "voided"]
        if voided:
            record["flags"].append(
                f"{q['id']}: {len(voided)} claim(s) voided by the validator")
        # A verdict stands on its surviving grounded claims: voided claims
        # are discarded individually, and only a verdict left with NO
        # grounded support is disqualified — it goes to the expert rather
        # than masquerading as a biological finding (no_merge included).
        load_bearing = not grounded
        if load_bearing:
            needs_expert = True
            record["expert_questions"].extend(
                f"[{q['id']} {'+'.join(q['subjects'])}] {c.get('claim', '')}"
                for c in domain)
            if not domain:
                record["expert_questions"].append(
                    f"[{q['id']} {'+'.join(q['subjects'])}] verdict "
                    f"'{verdict}' retained no valid evidence")
        inconsistency = checklist_inconsistency(q, verdict, a.get("checklist"))
        record["question_results"].append(
            {"id": q["id"], "kind": q["kind"], "subjects": q["subjects"],
             "versus": q["versus"], "verdict": verdict,
             "direction": a.get("direction"), "checklist": a.get("checklist"),
             "domain_load_bearing": load_bearing,
             "checklist_inconsistency": inconsistency, "claims": claims})
        if load_bearing:
            # No grounded support: the subjects were never affirmed, so no
            # other question may admit them either.
            unaffirmed.update(q["subjects"])
            keep_out(q["subjects"], f"{q['id']} {verdict}: no grounded evidence")
            continue
        if inconsistency:
            # The verdict and its own checklist disagree: undecided either
            # way, so the subjects are neither admitted nor excluded on it.
            unaffirmed.update(q["subjects"])
            needs_expert = True
            keep_out(q["subjects"], f"{q['id']} {inconsistency}: undecided")
            record["flags"].append(f"{q['id']}: verdict contradicts its checklist")
            record["expert_questions"].append(
                f"[{q['id']} {'+'.join(q['subjects'])}] {inconsistency} — "
                "the answer and its own checklist disagree")
            continue
        if verdict in _AFFIRMATIVE:
            merged.update(q["subjects"])
            merged.update(q["versus"])
            unknown = _unknown_deciding_tests(a.get("checklist"))
            if unknown:
                # Not enough to block the merge, but the answer could not
                # settle a deciding test: the curator confirms before
                # executing, with the answer's own unverified doubts.
                record["flags"].append(
                    f"{q['id']}: {', '.join(unknown)} unknown — confirm before merging")
                doubts = [c.get("claim", "") for c in domain]
                record["expert_questions"].append(
                    f"[confirm {q['id']} {'+'.join(q['subjects'])}] "
                    f"{', '.join(unknown)} could not be settled"
                    + (": " + " / ".join(doubts) if doubts else ""))
        elif verdict in _NEGATIVE and len(q["subjects"]) > 2:
            # A negative answer over three or more events does not say
            # WHICH of them differ, so it cannot exclude them all: members
            # it never distinguished would be excluded with the rest.
            unaffirmed.update(q["subjects"])
            needs_expert = True
            keep_out(q["subjects"], f"{q['id']} {verdict} over "
                     f"{len(q['subjects'])} events: which differ is undecided")
            position = _text(response.get("position"))
            record["expert_questions"].append(
                f"[{q['id']} {'+'.join(q['subjects'])}] {verdict} across the "
                "whole family does not say which members differ"
                + (f"; the model's position: {position}" if position else ""))
        elif verdict in _NEGATIVE:
            excluded.update(q["subjects"])
            cause = f"{q['id']} {verdict}"
            if a.get("direction"):
                cause += f" ({a['direction']})"
            failed = _failed_deciding_tests(a.get("checklist"))
            if failed:
                cause += "; failed: " + ", ".join(failed)
            keep_out(q["subjects"], cause)
        elif verdict == "broader_narrower":
            # Folding a narrower event into a broader one is the curator's
            # policy decision, never inferred: the subjects are neither
            # admitted nor asserted distinct — the question goes to the
            # curator. Applies to content comparisons and absorptions alike.
            unaffirmed.update(q["subjects"])
            needs_expert = True
            keep_out(q["subjects"], f"{q['id']} broader_narrower"
                     + (f" ({a['direction']})" if a.get("direction") else "")
                     + ": curator policy decision")
            record["expert_questions"].append(
                f"[{q['id']} {'+'.join(q['subjects'])}] broader_narrower"
                + (f" ({a.get('direction')})" if a.get("direction") else "")
                + " — folding a narrower event into a broader one is a"
                " policy decision for the curator")
        else:
            # The model said it could not decide, or returned a verdict
            # outside the vocabulary: undecided either way, never a
            # recommendation. The curator gets the question.
            unaffirmed.update(q["subjects"])
            needs_expert = True
            keep_out(q["subjects"], f"{q['id']} {verdict or 'no verdict'}: undecided")
            if verdict in _UNDECIDED:
                record["expert_questions"].append(
                    f"[{q['id']} {'+'.join(q['subjects'])}] {verdict} — the"
                    " evidence available could not answer this question")
            else:
                record["flags"].append(
                    f"{q['id']}: unknown verdict {verdict!r}")
                record["expert_questions"].append(
                    f"[{q['id']} {'+'.join(q['subjects'])}] unknown verdict"
                    f" {verdict!r} — treated as undecided")

    # Subtraction runs after every answer is read, so no affirmative answer
    # (an aop_context "interchangeable" over the whole pool included) can
    # admit a member another question excluded or failed to affirm.
    merged -= excluded
    merged -= unaffirmed
    if yes_core:
        merged.update(yes_core)
    if _violates(merged, constraints):
        needs_expert = True
        record["flags"].append(
            "constraint conflict: affirmative answers admit a co-occurring "
            "pair — curator must choose which member joins")
        record["expert_questions"].append(
            "Which of the mutually exclusive co-occurring events should join "
            f"the merge: {', '.join(sorted(a + '/' + b for a, b in constraints))}?")
        merged = set(yes_core or [])
        keep_out(sorted({m for pair in constraints for m in pair}),
                 "co-occurrence constraint conflict")

    record["position"] = _text(response.get("position")) or None
    record["recommended_set"] = _sorted_ids(merged) if len(merged) >= 2 else []
    record["excluded"] = _sorted_ids(set(pool) - merged)
    record["annotation_deviations"] = (
        annotation_deviations(record["recommended_set"], profiles)
        if record["recommended_set"] else [])
    if record["annotation_deviations"]:
        record["flags"].append(
            "annotations deviate from the recommended merge (not blocking) — "
            "see annotation_deviations")
    record["exclusion_causes"] = {
        e: causes.get(e) or ["not admitted by any question"]
        for e in record["excluded"]}
    if needs_expert:
        record["recommendation"] = "needs_expert_review"
    elif len(merged) >= 2 and not record["excluded"]:
        record["recommendation"] = "merge"
    elif len(merged) >= 2:
        record["recommendation"] = "partial_merge"
    else:
        record["recommendation"] = "no_merge"

    # Popularity metrics enter ONLY here: keeper, never merge judgment.
    if len(merged) >= 2:
        # Merge STRATEGY (content disposition) is separate from keeper
        # (identity survival). Absorption: one member holds the only real
        # document, so the merged record is that record. Consolidation:
        # several members contribute content, possibly in complementary
        # fields, and combining them is its own curation task — the keeper
        # id then only decides which AOP/KER references need re-pointing.
        documented = [e for e in _sorted_ids(merged) if profiles[e]["documented"]]
        if len(documented) > 1:
            record["merge_strategy"] = "consolidate content"
        elif documented:
            record["merge_strategy"] = f"absorb into {documented[0]}"
        else:
            record["merge_strategy"] = "titles only (no documents to merge)"
        record["content_sources"] = {
            e: {"description_chars": len(profiles[e]["description"]),
                "measurement_method_chars": len(profiles[e]["measurement_method"])}
            for e in _sorted_ids(merged)}
        ranked = sorted(merged, key=lambda e: (-profiles[e]["integration_score"],
                                               int(e)))
        top = profiles[ranked[0]]["integration_score"]
        ties = [e for e in ranked if profiles[e]["integration_score"] == top]
        if len(ties) > 1:
            record["keeper"] = None
            record["flags"].append(
                f"no deterministic keeper: {'+'.join(ties)} tie on "
                f"integration score {top}")
        else:
            record["keeper"] = ranked[0]
        record["proposed_title"] = response.get("proposed_title")
        if not _text(record["proposed_title"]):
            record["flags"].append(
                "merge recommended without a proposed title")
        record["suggested_comment"] = suggest_comment(
            record["recommended_set"], record["excluded"])

    profile = {"quote": 0, "cache_fact": 0, "domain_knowledge": 0, "voided": 0}
    for qr in record["question_results"]:
        for c in qr["claims"]:
            if c["status"] == "voided":
                profile["voided"] += 1
            else:
                profile[c["evidence_type"]] += 1
    record["evidence_profile"] = profile
    return record


def suggest_comment(recommended: list[str], excluded: list[str]) -> str:
    """Phrase the recommendation so the workbook's partial parser ingests it.

    Ids join with '+' because the parser splits clauses on 'and', so a
    prose list would scatter the members across clauses."""
    if excluded:
        return (f"{'+'.join(recommended)} can be merged, "
                f"but not {'+'.join(excluded)}")
    return f"{'+'.join(recommended)} can be merged"


# ---------------------------------------------------------------------------
# Orchestration and output
# ---------------------------------------------------------------------------

def _load_caches(inputs: dict | None = None
                 ) -> tuple[dict, dict, dict | None, dict[str, set] | None]:
    """Load the caches the extraction's unsure analysis was built from
    (``unsure_analysis.inputs``), so the topology the prompts describe is the
    topology the families were segmented on. Falls back to the latest cache
    only when the extraction does not name one or it is gone."""
    inputs = inputs or {}
    events_cache = inputs.get("events_cache")
    if not (events_cache and Path(events_cache).exists()):
        events_cache = find_cache_file()
    if not events_cache:
        sys.exit("Error: no event cache under outputs/cache")
    m = re.search(r"(\d{2}-\d{2}-\d{4})", events_cache)
    with open(events_cache) as f:
        events = json.load(f)
    apath = inputs.get("aops_cache")
    if not (apath and Path(apath).exists()):
        apath = aops_cache_file(m.group(1))
    with open(apath) as f:
        aops = json.load(f)
    kers = wired = None
    kpath = inputs.get("kers_cache")
    if not (kpath and Path(kpath).exists()):
        kpath = kers_cache_file(m.group(1))
    if Path(kpath).exists():
        with open(kpath) as f:
            kers = json.load(f)
        wired = {}
        for ker in kers.values():
            ends = {str(ker["upstream_ke"]["id"]), str(ker["downstream_ke"]["id"])}
            for a in ker.get("aop_ids", []):
                wired.setdefault(str(a), set()).update(ends)
    return events, aops, kers, wired


def resolve_family(family: dict, events: dict, aops: dict, kers: dict | None,
                   wired: dict[str, set] | None,
                   client=None) -> tuple[dict, str]:
    """Run one family through the tree. Returns (record, prompt)."""
    pool = family["family_id"].split("+")
    profiles = {e: member_profile(e, events, aops, wired) for e in pool}
    constraints = gate1_constraints(family)
    questions = frame_questions(family, profiles)
    include_aop = any(q["kind"] == "aop_context" for q in questions)
    facts = build_fact_table(list(profiles.values()), family, kers, include_aop)
    prompt = build_prompt(family, profiles, facts, questions)
    response = (llm.call_json(client, prompt, MAX_TOKENS)
                if client is not None else None)
    record = synthesize(family, questions, response, profiles,
                        {f["id"] for f in facts}, constraints)
    record["questions"] = [{k: q[k] for k in ("id", "kind", "subjects", "versus")}
                           for q in questions]
    record["raw_response"] = response
    record["prompt_version"] = PROMPT_VERSION
    return record, prompt


def _prompt_path(prompt_dir: Path, fid: str) -> Path:
    return prompt_dir / f"{fid.replace('+', '_')}.txt"


def write_outputs(records: list[dict], prompts: dict[str, str],
                  out_dir: Path, live: bool,
                  current_family_ids: set[str] | None = None,
                  curations: str | None = None) -> tuple[Path, Path]:
    """Write/refresh the resolution JSON and review CSV.

    The outputs ACCUMULATE across runs: a --family run replaces only the
    records for the families it resolved, keeping every other family's
    record (and row order) intact, so the review CSV always shows the whole
    worklist. Provenance (generated / mode / model) lives on each record,
    because a kept record was produced by an earlier run than the file.
    A prompt file is written only when its record is the one stored, so
    the prompt on disk is always the one behind that record's
    raw_response. When ``current_family_ids`` is given, families the
    extraction no longer holds (settled and retired) are dropped."""
    out_dir.mkdir(parents=True, exist_ok=True)
    prompt_dir = out_dir / "prompts"
    prompt_dir.mkdir(exist_ok=True)
    provenance = {"generated": date.today().strftime("%m-%d-%Y"),
                  "mode": "live" if live else "prompts-only",
                  "model": llm.LLM_MODEL if live else None}
    for r in records:
        for k, v in provenance.items():
            r.setdefault(k, v)

    json_path = out_dir / "resolution.json"
    fresh = {r["family_id"]: r for r in records}
    stored_fresh = set(fresh)
    if json_path.exists():
        with open(json_path) as f:
            old_doc = json.load(f)
        old_meta = old_doc.get("metadata", {})
        existing = {}
        for r in old_doc.get("families", []):
            # Records written before provenance moved per record inherit
            # the file header that described them.
            for k in ("generated", "mode", "model"):
                r.setdefault(k, old_meta.get(k))
            existing[r["family_id"]] = r

        def merged(fid: str, old: dict) -> dict:
            new = fresh.pop(fid, None)
            if new is None:
                return old
            # A prompts-only skeleton never clobbers a resolved record.
            if (new.get("recommendation") == "unresolved"
                    and old.get("recommendation") not in (None, "unresolved")):
                stored_fresh.discard(fid)
                return old
            return new

        records = [merged(fid, rec) for fid, rec in existing.items()]
        records.extend(fresh.values())
    if current_family_ids is not None:
        for r in records:
            if r["family_id"] not in current_family_ids:
                _prompt_path(prompt_dir, r["family_id"]).unlink(missing_ok=True)
        records = [r for r in records if r["family_id"] in current_family_ids]
    for fid in stored_fresh:
        if fid in prompts:
            _prompt_path(prompt_dir, fid).write_text(prompts[fid])
    with open(json_path, "w") as f:
        json.dump({"metadata": {"last_written": provenance["generated"],
                                "curations": curations},
                   "families": records}, f, indent=1)
    csv_path = out_dir / "resolution_review.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=RESOLUTION_CSV_COLUMNS)
        writer.writeheader()
        for r in records:
            writer.writerow({
                "family": r["family_id"],
                "recommendation": r.get("recommendation", ""),
                "recommended_set": "+".join(r.get("recommended_set", [])),
                "excluded": "+".join(r.get("excluded", [])),
                "position": _text(r.get("position")),
                "exclusion_reasons": exclusion_reasons(r),
                "annotation_deviations": " | ".join(r.get("annotation_deviations", [])),
                "merge_strategy": r.get("merge_strategy", ""),
                "keeper": r.get("keeper") or "",
                "content_sources": " | ".join(
                    f"{e}: desc {c['description_chars']}ch, "
                    f"method {c['measurement_method_chars']}ch"
                    for e, c in r.get("content_sources", {}).items()),
                "proposed_title": _text(r.get("proposed_title")),
                "suggested_comment": r.get("suggested_comment", ""),
                "expert_questions": " | ".join(r.get("expert_questions", [])),
                "flags": " | ".join(r.get("flags", [])),
                "evidence_profile": "; ".join(
                    f"{k}={v}" for k, v in r.get("evidence_profile", {}).items()),
                "question_verdicts": " | ".join(
                    f"{q['id']}[{q['kind']} {'+'.join(q['subjects'])}]: "
                    f"{q['verdict'] or '-'}"
                    + (f" ({q['direction']})" if q.get("direction") else "")
                    for q in r.get("question_results", [])),
                "prompt_version": r.get("prompt_version", ""),
            })
    return json_path, csv_path


def default_output_dir(curations: str | Path) -> Path:
    """The resolution directory belongs to the extraction it resolves, not
    to the calendar day it ran: keyed to the curations file's date, so a
    run on a later day still accumulates into the same outputs."""
    m = re.search(r"(\d{2})-(\d{2})-(\d{2})(?!\d)", Path(curations).stem)
    if m:
        return OUTPUT_ROOT / f"{m.group(1)}-{m.group(2)}-20{m.group(3)}"
    return OUTPUT_ROOT / date.today().strftime("%m-%d-%Y")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Resolve unsure merge families into recommendations.")
    parser.add_argument("--curations", default=str(DEFAULT_CURATIONS),
                        help="Extraction JSON holding unsure_analysis")
    parser.add_argument("--live", action="store_true",
                        help="Call the LLM (default assembles prompts only)")
    parser.add_argument("--family", action="append", default=None,
                        help="Limit to these family ids (repeatable)")
    parser.add_argument("--output-dir", default=None)
    args = parser.parse_args()

    with open(args.curations) as f:
        extraction = json.load(f)
    families = extraction.get("unsure_analysis", {}).get("families", [])
    if args.family:
        families = [f for f in families if f["family_id"] in set(args.family)]
    if not families:
        sys.exit("No matching unsure families in the extraction JSON.")

    client = None
    if args.live:
        from dotenv import load_dotenv
        load_dotenv()
        client = llm.make_client()
        if client is None:
            sys.exit("Error: --live requires ANTHROPIC_API_KEY "
                     "(in the environment or .env)")

    events, aops, kers, wired = _load_caches(
        extraction.get("unsure_analysis", {}).get("inputs"))
    out_dir = (Path(args.output_dir) if args.output_dir
               else default_output_dir(args.curations))
    current = {f["family_id"]
               for f in extraction.get("unsure_analysis", {}).get("families", [])}

    n = 0
    for family in families:
        fid = family["family_id"]
        print(f"  {fid} ...", flush=True)
        try:
            record, prompt = resolve_family(family, events, aops, kers, wired, client)
        except Exception as exc:  # one family's failure must not cost the rest
            record = {"family_id": fid, "recommendation": "unresolved",
                      "flags": [f"resolution failed: {type(exc).__name__}: {exc}"],
                      "expert_questions": [], "question_results": []}
            prompt = None
        # Written per family, so an interrupted run keeps the answers paid for.
        json_path, csv_path = write_outputs(
            [record], {fid: prompt} if prompt else {}, out_dir, args.live,
            current_family_ids=current, curations=args.curations)
        n += 1
        if args.live:
            print(f"    -> {record['recommendation']}"
                  + (f" {'+'.join(record['recommended_set'])}"
                     if record.get("recommended_set") else ""))

    print(f"\n{'Resolved' if args.live else 'Assembled prompts for'} "
          f"{n} families")
    print(f"JSON:    {json_path}\nCSV:     {csv_path}\nPrompts: {out_dir / 'prompts'}")
    if not args.live:
        print("Prompts-only run: review the prompts, then re-run with --live.")


if __name__ == "__main__":
    main()
