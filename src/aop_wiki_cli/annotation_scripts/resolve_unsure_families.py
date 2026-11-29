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

from aop_wiki_cli.annotation_scripts import llm
from aop_wiki_cli.annotation_scripts.store import (
    aops_cache_file,
    find_cache_file,
    kers_cache_file,
)

DEFAULT_CURATIONS = Path(
    "inputs/manual_curations/ke_merge_group_curations_11-28-26.json")
OUTPUT_ROOT = Path("outputs_for_vc/ke_merge_resolution")
MAX_TOKENS = 4000

RESOLUTION_CSV_COLUMNS = [
    "family", "recommendation", "position", "recommended_set", "excluded",
    "exclusion_reasons", "merge_strategy", "keeper", "content_sources",
    "proposed_title", "suggested_comment", "expert_questions", "flags",
    "evidence_profile", "question_verdicts",
]


def exclusion_reasons(record: dict) -> str:
    """One compact line per excluded member: the verdict that kept it out,
    its direction if any, and the checklist tests that failed — so the
    reviewer sees WHY without opening the JSON."""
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


def member_profile(eid: str, events: dict, aops: dict,
                   wired: dict[str, set] | None) -> dict:
    """Everything the gates and prompt need to know about one event."""
    rec = events.get(eid, {})
    description = _text(rec.get("description"))
    method = _text(rec.get("measurement_method"))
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
            "aop_title": aop.get("title", ""),
            "role": (rec.get("role_in_aop") or {}).get(aid, ""),
            "classification": kind,
            "completion_percent": (aop.get("completion_score") or {}).get("percent"),
            "oecd_status": aop.get("oecd_status") or "",
            "authors": _text(aop.get("authors"))[:200],
        })
    return {
        "event_id": eid,
        "title": rec.get("title", ""),
        "description": description,
        "measurement_method": method,
        "documented": bool(description or method),
        "level": rec.get("level_of_biological_organization") or "",
        "cell_term": ((rec.get("cell_term") or {}).get("term") or ""),
        "organ_term": ((rec.get("organ_term") or {}).get("term") or ""),
        "taxonomy_terms": sorted({t.get("term", "") for t in rec.get("taxonomy_terms") or []} - {""}),
        "integration_score": rec.get("integration_score", 0),
        "bounded_integration_percent": rec.get("percent_i_score_sans_aop_count", 0),
        "associations": associations,
    }


def ker_neighbors(eid: str, aop_id: str, kers: dict) -> list[str]:
    """Human-readable adjacency for one wired (event, AOP) association."""
    out = []
    for ker in kers.values():
        if aop_id not in {str(a) for a in ker.get("aop_ids", [])}:
            continue
        up, down = ker["upstream_ke"], ker["downstream_ke"]
        if str(up["id"]) == eid:
            out.append(f"leads to {down['id']} ({down['title']})")
        elif str(down["id"]) == eid:
            out.append(f"follows {up['id']} ({up['title']})")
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
            facts.append(f"Event {eid} level of biological organization: {p['level']}")
        terms = "; ".join(filter(None, [
            f"cell term: {p['cell_term']}" if p["cell_term"] else "",
            f"organ term: {p['organ_term']}" if p["organ_term"] else "",
            f"taxonomy: {', '.join(p['taxonomy_terms'])}" if p["taxonomy_terms"] else "",
        ]))
        if terms:
            facts.append(f"Event {eid} ontology annotations — {terms}")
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
  level_mismatch       — different level of biological organization? (facts)
  role_mismatch        — consistently different AOP roles (e.g. always an
                         AdverseOutcome vs always a KeyEvent)? (facts)
  applicability_disjoint — disjoint taxonomy / cell / organ context? (facts)
  direction_mismatch   — opposite directionality in the titles? (quote the titles)
  different_object_or_process — does the title name a different biological
                         object or process than the comparison events? An
                         upstream process versus its downstream net result
                         (e.g. cellular secretion versus the tissue-level
                         increase it produces) ARE different events: that is
                         a fail, not a nesting. If two differently-named
                         entities are in fact the same thing, that
                         equivalence is domain_knowledge and must be typed
                         as such."""

_QUESTION_TEXT = {
    "content_compare": (
        "Compare the subject events' documents, MEASUREMENT METHOD FIRST: do "
        "the methods quantify the same biological observable, in the same "
        "compartment, at the same level? Methods that align while the "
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
        "events are distinct pathway nodes, not nested scopes. A "
        "difference in level of biological organization is a cue to check "
        "for this process-vs-net-result structure — never, by itself, "
        "evidence of nesting.\n"
        "  insufficient_content — the documents cannot support any of the "
        "above."),
    "absorption": (
        "The subject event has no document. Absence of content is NEVER "
        "evidence against merging. Work the checklist below against the "
        "comparison events; the verdict is contradiction if any test fails "
        "on grounded evidence, otherwise no_contradiction.\n"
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
    # The wiki fields hold raw HTML, so the substring check must compare
    # rendered text: tags are stripped (they interleave mid-sentence and
    # even mid-word, e.g. "phos<span ...>phase") and entities decoded (a
    # model quoting "(ΔΨm)" against "(&Delta;&Psi;m)" quotes faithfully).
    # Tags go first: a literal '<' in prose is stored as &lt; and survives.
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", text))).strip().lower()


def validate_claims(answer: dict, profiles: dict[str, dict],
                    fact_ids: set[str]) -> list[dict]:
    """Type-check every claim; each gains status valid | voided | unverified."""
    out = []
    for claim in answer.get("claims", []):
        c = dict(claim)
        etype = c.get("evidence_type")
        if etype == "quote":
            p = profiles.get(str(c.get("event_id", "")))
            field = c.get("field", "")
            source = ("" if p is None or field not in (
                "description", "measurement_method", "title") else p[field])
            ok = bool(c.get("quote")) and _normalize_ws(c["quote"]) in _normalize_ws(source)
            c["status"] = "valid" if ok else "voided"
        elif etype == "cache_fact":
            c["status"] = "valid" if c.get("fact_id") in fact_ids else "voided"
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

    answers = {a.get("question_id"): a for a in response.get("answers", [])
               if isinstance(a, dict)}
    merged: set[str] = set()
    excluded: set[str] = set()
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
            record["question_results"].append(
                {"id": q["id"], "kind": q["kind"], "subjects": q["subjects"],
                 "verdict": None, "claims": []})
            continue
        claims = validate_claims(a, profiles, fact_ids)
        verdict = a.get("verdict")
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
        record["question_results"].append(
            {"id": q["id"], "kind": q["kind"], "subjects": q["subjects"],
             "versus": q["versus"], "verdict": verdict,
             "direction": a.get("direction"), "checklist": a.get("checklist"),
             "domain_load_bearing": load_bearing, "claims": claims})
        if load_bearing:
            continue  # this answer cannot move members
        if verdict in _AFFIRMATIVE:
            merged.update(q["subjects"])
            merged.update(q["versus"])
        elif verdict in _NEGATIVE:
            excluded.update(q["subjects"])
        elif verdict == "broader_narrower":
            # Folding a narrower event into a broader one is the curator's
            # policy decision, never inferred: the subjects are neither
            # admitted nor asserted distinct — the question goes to her.
            unaffirmed.update(q["subjects"])
            needs_expert = True
            record["expert_questions"].append(
                f"[{q['id']} {'+'.join(q['subjects'])}] broader_narrower"
                + (f" ({a.get('direction')})" if a.get("direction") else "")
                + " — folding a narrower event into a broader one is a"
                " policy decision for the curator")

    # An aop_context question covering the whole pool corroborates; it only
    # merges on its own when no other question touched the members.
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

    record["position"] = _text(response.get("position")) or None
    record["recommended_set"] = _sorted_ids(merged) if len(merged) >= 2 else []
    record["excluded"] = _sorted_ids(set(pool) - merged)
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

def _load_caches() -> tuple[dict, dict, dict | None, dict[str, set] | None]:
    events_cache = find_cache_file()
    if not events_cache:
        sys.exit("Error: no event cache under outputs/cache")
    m = re.search(r"(\d{2}-\d{2}-\d{4})", events_cache)
    with open(events_cache) as f:
        events = json.load(f)
    with open(aops_cache_file(m.group(1))) as f:
        aops = json.load(f)
    kers = wired = None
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
    return record, prompt


def write_outputs(records: list[dict], prompts: dict[str, str],
                  out_dir: Path, live: bool) -> tuple[Path, Path]:
    """Write/refresh the resolution JSON and review CSV.

    The outputs ACCUMULATE across runs: a --family run replaces only the
    records for the families it resolved, keeping every other family's
    record (and row order) intact, so the review CSV always shows the whole
    worklist."""
    out_dir.mkdir(parents=True, exist_ok=True)
    prompt_dir = out_dir / "prompts"
    prompt_dir.mkdir(exist_ok=True)
    for fid, prompt in prompts.items():
        (prompt_dir / f"{fid.replace('+', '_')}.txt").write_text(prompt)

    json_path = out_dir / "resolution.json"
    if json_path.exists():
        with open(json_path) as f:
            existing = {r["family_id"]: r for r in json.load(f).get("families", [])}
        fresh = {r["family_id"]: r for r in records}

        def merged(fid: str, old: dict) -> dict:
            new = fresh.pop(fid, None)
            if new is None:
                return old
            # A prompts-only skeleton never clobbers a resolved record.
            if (new.get("recommendation") == "unresolved"
                    and old.get("recommendation") not in (None, "unresolved")):
                return old
            return new

        records = [merged(fid, rec) for fid, rec in existing.items()]
        records.extend(fresh.values())
    with open(json_path, "w") as f:
        json.dump({"metadata": {"generated": date.today().strftime("%m-%d-%Y"),
                                "mode": "live" if live else "prompts-only",
                                "model": llm.LLM_MODEL if live else None},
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
            })
    return json_path, csv_path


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

    events, aops, kers, wired = _load_caches()
    out_dir = Path(args.output_dir) if args.output_dir else (
        OUTPUT_ROOT / date.today().strftime("%m-%d-%Y"))

    records, prompts = [], {}
    for family in families:
        fid = family["family_id"]
        print(f"  {fid} ...", flush=True)
        record, prompt = resolve_family(family, events, aops, kers, wired, client)
        records.append(record)
        prompts[fid] = prompt
        if args.live:
            print(f"    -> {record['recommendation']}"
                  + (f" {'+'.join(record['recommended_set'])}"
                     if record.get("recommended_set") else ""))

    json_path, csv_path = write_outputs(records, prompts, out_dir, args.live)
    print(f"\n{'Resolved' if args.live else 'Assembled prompts for'} "
          f"{len(records)} families")
    print(f"JSON:    {json_path}\nCSV:     {csv_path}\nPrompts: {out_dir / 'prompts'}")
    if not args.live:
        print("Prompts-only run: review the prompts, then re-run with --live.")


if __name__ == "__main__":
    main()
