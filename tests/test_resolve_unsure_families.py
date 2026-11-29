"""Tests for resolve_unsure_families: the gates, the typed-evidence
validator, and the deterministic synthesis policies (domain knowledge never
decides, constraints bound recommendations, popularity only picks keepers).

Run directly:    python -m tests.test_resolve_unsure_families
Under pytest:    python -m pytest tests/test_resolve_unsure_families.py
"""

from __future__ import annotations

from aop_wiki_cli.annotation_scripts.extract_merge_group_curations import (
    recommend_partial_subset,
)
from aop_wiki_cli.annotation_scripts.resolve_unsure_families import (
    build_fact_table,
    build_prompt,
    frame_questions,
    ker_neighbors,
    member_profile,
    resolve_family,
    suggest_comment,
    synthesize,
    validate_claims,
)

_EVENTS = {
    "1": {"title": "T1", "description": "desc one",
          "measurement_method": "meth one", "aop_ids": ["10", "20", "30"],
          "role_in_aop": {"10": "MolecularInitiatingEvent", "20": "KeyEvent",
                          "30": "KeyEvent"},
          "level_of_biological_organization": "Cellular",
          "cell_term": {"term": "hepatocyte"}, "organ_term": {},
          "taxonomy_terms": [{"term": "rat"}],
          "integration_score": 7, "percent_i_score_sans_aop_count": 71.4},
    "2": {"title": "T2", "description": "", "measurement_method": "",
          "aop_ids": ["10"], "role_in_aop": {"10": "KeyEvent"},
          "integration_score": 2, "percent_i_score_sans_aop_count": 14.3},
}
_AOPS = {
    "10": {"num_kers": 2, "title": "A ten",
           "completion_score": {"percent": 50.0},
           "oecd_status": "EAGMST approved", "authors": "Author X"},
    "20": {"num_kers": 0, "title": "A twenty", "completion_score": {}},
    "30": {"num_kers": 3, "title": "A thirty", "completion_score": {}},
}
_WIRED = {"10": {"1", "2", "9"}, "30": {"7"}}
_KERS = {
    "k1": {"aop_ids": ["10"], "upstream_ke": {"id": "1", "title": "T1"},
           "downstream_ke": {"id": "9", "title": "T9"}},
    "k2": {"aop_ids": ["99"], "upstream_ke": {"id": "1", "title": "T1"},
           "downstream_ke": {"id": "8", "title": "T8"}},
}


def _profile(eid, description="", method="", integration=5, bounded=50.0):
    return {
        "event_id": eid, "title": f"title {eid}", "description": description,
        "measurement_method": method, "documented": bool(description or method),
        "level": "Cellular", "cell_term": "", "organ_term": "",
        "taxonomy_terms": [], "integration_score": integration,
        "bounded_integration_percent": bounded, "associations": [],
    }


def _family(fid, co_occurring=(), inherited=(), needs=("content_compare",)):
    return {"family_id": fid,
            "co_occurring_pairs": [{"pair": list(p), "non_ofa_aop_ids": ["9"]}
                                   for p in co_occurring],
            "inherited_verdicts": [{"set_id": s, "verdict": "yes"}
                                   for s in inherited],
            "needs": list(needs)}


def test_member_profile_classifies_each_association():
    p = member_profile("1", _EVENTS, _AOPS, _WIRED)
    assert p["documented"] and p["cell_term"] == "hepatocyte"
    assert p["taxonomy_terms"] == ["rat"]
    by_aop = {a["aop_id"]: a["classification"] for a in p["associations"]}
    # Wired in 10; AOP 20 has no KERs; AOP 30 has KERs that never touch 1.
    assert by_aop == {"10": "wired", "20": "zero_ker", "30": "orphan"}
    assert {a["aop_id"]: a["role"] for a in p["associations"]}["10"] == \
        "MolecularInitiatingEvent"
    # Without a KER cache, classification cannot go past zero-KER.
    p2 = member_profile("1", _EVENTS, _AOPS, wired=None)
    assert {a["aop_id"]: a["classification"] for a in p2["associations"]} == \
        {"10": "unknown", "20": "zero_ker", "30": "unknown"}


def test_ker_neighbors_phrase_adjacency_per_aop():
    # Only KERs of the named AOP count; direction is phrased for a reader.
    assert ker_neighbors("1", "10", _KERS) == ["leads to 9 (T9)"]
    assert ker_neighbors("9", "10", _KERS) == ["follows 1 (T1)"]
    assert ker_neighbors("1", "30", _KERS) == []


def test_fact_table_aop_context_adds_neighbors_and_development_state():
    profiles = [member_profile(e, _EVENTS, _AOPS, _WIRED) for e in ("1", "2")]
    fam = _family("1+2")
    texts = [f["text"] for f in build_fact_table(profiles, fam, _KERS, True)]
    assert any("leads to 9 (T9)" in t for t in texts)
    assert any("completion 50.0%" in t and "Author X" in t for t in texts)
    # Without AOP context, neither neighbors nor development state appear.
    lean = [f["text"] for f in build_fact_table(profiles, fam, _KERS, False)]
    assert not any("leads to" in t or "completion" in t for t in lean)


def test_build_prompt_carries_documents_facts_and_questions():
    profiles = {e: member_profile(e, _EVENTS, _AOPS, _WIRED) for e in ("1", "2")}
    fam = _family("1+2")
    questions = frame_questions(fam, profiles)
    facts = build_fact_table(list(profiles.values()), fam, None, False)
    prompt = build_prompt(fam, profiles, facts, questions)
    assert "### Event 1: T1" in prompt and "desc one" in prompt
    assert "(no description or measurement method in the wiki)" in prompt
    assert "F1." in prompt and "Q1 [absorption]" in prompt
    assert '"position"' in prompt  # response schema included


def test_resolve_family_without_client_assembles_but_does_not_resolve():
    fam = _family("1+2")
    record, prompt = resolve_family(fam, _EVENTS, _AOPS, _KERS, _WIRED,
                                    client=None)
    assert record["recommendation"] == "unresolved"
    assert record["flags"] == ["no LLM response"]
    assert [q["id"] for q in record["questions"]] == ["Q1"]
    assert record["raw_response"] is None
    assert "## Questions" in prompt


def test_framing_open_family_routes_by_documentation():
    profiles = {"1": _profile("1", description="d1"),
                "2": _profile("2", method="m2"),
                "3": _profile("3")}
    qs = frame_questions(_family("1+2+3"), profiles)
    # Documented pair -> content compare; the empty member -> absorption.
    assert [(q["kind"], q["subjects"]) for q in qs] == [
        ("content_compare", ["1", "2"]), ("absorption", ["3"])]


def test_framing_yes_core_asks_admission_questions():
    profiles = {"1": _profile("1", description="d"),
                "2": _profile("2", description="d"),
                "5": _profile("5", description="d"), "6": _profile("6")}
    qs = frame_questions(_family("1+2+5+6", inherited=("1+2",)), profiles)
    assert [(q["kind"], q["subjects"], q["versus"]) for q in qs] == [
        ("content_compare", ["5"], ["1", "2"]),
        ("absorption", ["6"], ["1", "2"])]


def test_framing_adds_aop_context_when_needed_or_blind():
    profiles = {"1": _profile("1"), "2": _profile("2")}
    qs = frame_questions(_family("1+2"), profiles)  # nothing documented
    assert [q["kind"] for q in qs] == ["aop_context"]
    profiles = {"1": _profile("1", description="d"),
                "2": _profile("2", description="d")}
    qs = frame_questions(_family("1+2", needs=("aop_context",)), profiles)
    assert [q["kind"] for q in qs] == ["content_compare", "aop_context"]


def test_fact_table_marks_gaps_and_constraints():
    p = _profile("1")
    p["associations"] = [
        {"aop_id": "10", "aop_title": "A", "role": "KeyEvent",
         "classification": "orphan", "completion_percent": 20.0,
         "oecd_status": "", "authors": ""}]
    facts = build_fact_table([p], _family("1+2", co_occurring=(("1", "2"),)),
                             kers=None, include_aop_context=False)
    text = " ".join(f["text"] for f in facts)
    assert "orphan association" in text
    assert "CANNOT be merged" in text
    assert all(f["id"].startswith("F") for f in facts)


def test_validate_claims_types_and_checks_each_source():
    profiles = {"1": _profile("1", description="Measured by qPCR in liver.")}
    answer = {"claims": [
        {"claim": "a", "evidence_type": "quote", "event_id": "1",
         "field": "description", "quote": "measured by  qPCR"},
        {"claim": "b", "evidence_type": "quote", "event_id": "1",
         "field": "description", "quote": "not in the text"},
        {"claim": "c", "evidence_type": "cache_fact", "fact_id": "F2"},
        {"claim": "d", "evidence_type": "cache_fact", "fact_id": "F99"},
        {"claim": "e", "evidence_type": "domain_knowledge"},
    ]}
    statuses = [c["status"] for c in
                validate_claims(answer, profiles, {"F1", "F2"})]
    # Whitespace/case-normalized substring passes; fabrications are voided;
    # domain knowledge is never valid, only unverified.
    assert statuses == ["valid", "voided", "valid", "voided", "unverified"]


def test_validate_claims_decodes_html_entities():
    # The wiki fields hold raw HTML: a model faithfully quoting "(ΔΨm)"
    # against a source holding "(&Delta;&Psi;m)" must validate (the pilot
    # run's false positive).
    profiles = {"1": _profile(
        "1", description="potential (&Delta;&Psi;m), assessed with probes")}
    answer = {"claims": [
        {"claim": "a", "evidence_type": "quote", "event_id": "1",
         "field": "description",
         "quote": "potential (ΔΨm), assessed with probes"}]}
    assert validate_claims(answer, profiles, set())[0]["status"] == "valid"


def test_validate_claims_strips_interleaved_markup():
    # Wiki HTML interrupts sentences and even words with inline tags; a
    # model quoting the rendered text must validate (491-family false
    # positive: "glucose-6-phos<span ...>phase").
    profiles = {"1": _profile(
        "1", description='positive for <span style="x">GGT</span>, and '
        'negative for glucose-6-phos<span style="y">phase (Pitot, 1990)</span>')}
    answer = {"claims": [
        {"claim": "a", "evidence_type": "quote", "event_id": "1",
         "field": "description",
         "quote": "positive for GGT, and negative for glucose-6-phosphase"}]}
    assert validate_claims(answer, profiles, set())[0]["status"] == "valid"


def _response(verdicts, title="Merged title", extra_claims=None):
    return {"answers": [
        {"question_id": qid, "verdict": v,
         "claims": extra_claims or [
             {"claim": "grounded", "evidence_type": "cache_fact",
              "fact_id": "F1"}]}
        for qid, v in verdicts.items()], "proposed_title": title}


def test_synthesis_merges_and_picks_keeper_by_integration():
    profiles = {"1": _profile("1", "d", integration=9),
                "2": _profile("2", "d", integration=4)}
    fam = _family("1+2")
    qs = frame_questions(fam, profiles)
    rec = synthesize(fam, qs, _response({"Q1": "same_state"}),
                     profiles, {"F1"}, [])
    assert rec["recommendation"] == "merge"
    assert rec["recommended_set"] == ["1", "2"]
    assert rec["keeper"] == "1"
    # Both members documented -> content must be consolidated, not absorbed.
    assert rec["merge_strategy"] == "consolidate content"
    assert rec["content_sources"]["2"]["description_chars"] == 1
    assert rec["suggested_comment"] == "1+2 can be merged"
    assert rec["evidence_profile"]["cache_fact"] == 1


def test_merge_strategy_absorb_when_one_member_documented():
    profiles = {"1": _profile("1", "rich description", integration=9),
                "2": _profile("2")}
    fam = _family("1+2")
    qs = frame_questions(fam, profiles)
    rec = synthesize(fam, qs, _response({"Q1": "no_contradiction"}),
                     profiles, {"F1"}, [])
    assert rec["recommendation"] == "merge"
    # One documented member: its record IS the merged record; the keeper
    # question (which id survives) is decided separately.
    assert rec["merge_strategy"] == "absorb into 1"


def test_synthesis_partial_merge_comment_round_trips_the_parser():
    profiles = {"1": _profile("1", "d"), "2": _profile("2", "d"),
                "3": _profile("3")}
    fam = _family("1+2+3")
    qs = frame_questions(fam, profiles)
    rec = synthesize(fam, qs, _response({"Q1": "same_state",
                                         "Q2": "contradiction"}),
                     profiles, {"F1"}, [])
    assert rec["recommendation"] == "partial_merge"
    assert rec["excluded"] == ["3"]
    # The suggested comment is ingestible by the existing workbook parser.
    parsed = recommend_partial_subset(["1", "2", "3"], rec["suggested_comment"])
    assert parsed == {"recommended": ["1", "2"], "excluded": ["3"]}


def test_domain_knowledge_never_decides():
    profiles = {"1": _profile("1", "d"), "2": _profile("2", "d")}
    fam = _family("1+2")
    qs = frame_questions(fam, profiles)
    only_domain = [{"claim": "these are known synonyms",
                    "evidence_type": "domain_knowledge"}]
    rec = synthesize(fam, qs, _response({"Q1": "same_state"},
                                        extra_claims=only_domain),
                     profiles, {"F1"}, [])
    assert rec["recommendation"] == "needs_expert_review"
    assert rec["recommended_set"] == []
    assert rec["expert_questions"] == ["[Q1 1+2] these are known synonyms"]


def test_constraint_conflict_goes_to_the_expert():
    # Yes-core 5+6; both 1 and 2 admitted affirmatively, but 1 and 2
    # co-occur in an AOP, so they cannot both join.
    profiles = {"1": _profile("1", "d"), "2": _profile("2", "d"),
                "5": _profile("5", "d"), "6": _profile("6", "d")}
    fam = _family("1+2+5+6", co_occurring=(("1", "2"),), inherited=("5+6",))
    qs = frame_questions(fam, profiles)
    rec = synthesize(fam, qs, _response({"Q1": "same_state",
                                         "Q2": "same_state"}),
                     profiles, {"F1"}, [("1", "2")])
    assert rec["recommendation"] == "needs_expert_review"
    assert any("constraint conflict" in f for f in rec["flags"])
    # The recommendation falls back to the approved core alone.
    assert rec["recommended_set"] == ["5", "6"]


def test_keeper_tie_is_flagged_not_guessed():
    profiles = {"1": _profile("1", "d", integration=6),
                "2": _profile("2", "d", integration=6)}
    fam = _family("1+2")
    qs = frame_questions(fam, profiles)
    rec = synthesize(fam, qs, _response({"Q1": "same_state"}),
                     profiles, {"F1"}, [])
    assert rec["keeper"] is None
    assert any("no deterministic keeper" in f for f in rec["flags"])


def test_all_claims_voided_goes_to_expert_not_no_merge():
    # A verdict whose every claim was voided carries no evidence either way:
    # it must surface for review, never masquerade as a finding.
    profiles = {"1": _profile("1", "d"), "2": _profile("2", "d")}
    fam = _family("1+2")
    qs = frame_questions(fam, profiles)
    fabricated = [{"claim": "x", "evidence_type": "quote", "event_id": "1",
                   "field": "description", "quote": "never said this"}]
    rec = synthesize(fam, qs, _response({"Q1": "same_state"},
                                        extra_claims=fabricated),
                     profiles, {"F1"}, [])
    assert rec["recommendation"] == "needs_expert_review"
    assert any("voided" in f for f in rec["flags"])
    assert any("retained no valid evidence" in q for q in rec["expert_questions"])


def test_voided_claim_beside_grounded_support_still_counts():
    # One bad quote discards that claim, not the whole grounded verdict;
    # the flag stays visible for the reviewer.
    profiles = {"1": _profile("1", "good text here"), "2": _profile("2", "d")}
    fam = _family("1+2")
    qs = frame_questions(fam, profiles)
    claims = [
        {"claim": "ok", "evidence_type": "quote", "event_id": "1",
         "field": "description", "quote": "good text"},
        {"claim": "bad", "evidence_type": "quote", "event_id": "1",
         "field": "description", "quote": "never said this"},
    ]
    rec = synthesize(fam, qs, _response({"Q1": "same_state"},
                                        extra_claims=claims),
                     profiles, {"F1"}, [])
    assert rec["recommendation"] == "merge"
    assert rec["recommended_set"] == ["1", "2"]
    assert any("voided" in f for f in rec["flags"])


def test_write_outputs_accumulates_across_partial_runs(tmp_path):
    import csv as csvmod
    import json
    from aop_wiki_cli.annotation_scripts.resolve_unsure_families import write_outputs

    def _rec(fid, recommendation):
        return {"family_id": fid, "recommendation": recommendation,
                "flags": [], "expert_questions": [], "question_results": []}

    # Full prompts-only run: two skeleton records.
    write_outputs([_rec("1+2", "unresolved"), _rec("3+4", "unresolved")],
                  {}, tmp_path, live=False)
    # Live run on ONE family replaces only that record.
    write_outputs([_rec("1+2", "merge")], {}, tmp_path, live=True)
    rows = list(csvmod.DictReader(open(tmp_path / "resolution_review.csv")))
    assert [(r["family"], r["recommendation"]) for r in rows] == [
        ("1+2", "merge"), ("3+4", "unresolved")]
    # A later prompts-only refresh must not clobber the resolved record.
    write_outputs([_rec("1+2", "unresolved"), _rec("3+4", "unresolved"),
                   _rec("5+6", "unresolved")], {}, tmp_path, live=False)
    data = json.load(open(tmp_path / "resolution.json"))
    assert [(r["family_id"], r["recommendation"]) for r in data["families"]] == [
        ("1+2", "merge"), ("3+4", "unresolved"), ("5+6", "unresolved")]


def test_broader_narrower_routes_to_expert_and_blocks_backdoor_admission():
    # Core pair 1+2 came back broader_narrower; the empty member 3 absorbed
    # "versus" them. The pair must NOT be admitted through that back door,
    # and the nesting question goes to the curator.
    profiles = {"1": _profile("1", "d"), "2": _profile("2", "d"),
                "3": _profile("3")}
    fam = _family("1+2+3")
    qs = frame_questions(fam, profiles)
    resp = _response({"Q1": "broader_narrower", "Q2": "no_contradiction"})
    resp["answers"][0]["direction"] = "1 narrower than 2"
    rec = synthesize(fam, qs, resp, profiles, {"F1"}, [])
    assert rec["recommendation"] == "needs_expert_review"
    assert rec["recommended_set"] == []
    assert any("policy decision" in q and "1 narrower than 2" in q
               for q in rec["expert_questions"])


def test_merge_without_proposed_title_is_flagged():
    profiles = {"1": _profile("1", "d"), "2": _profile("2", "d")}
    fam = _family("1+2")
    qs = frame_questions(fam, profiles)
    rec = synthesize(fam, qs, _response({"Q1": "same_state"}, title=None),
                     profiles, {"F1"}, [])
    assert rec["recommendation"] == "merge"
    assert any("without a proposed title" in f for f in rec["flags"])


def test_exclusion_reasons_summarize_verdict_and_failed_tests():
    from aop_wiki_cli.annotation_scripts.resolve_unsure_families import (
        exclusion_reasons,
    )
    record = {
        "excluded": ["719", "9"],
        "question_results": [
            {"id": "Q2", "subjects": ["719"], "verdict": "contradiction",
             "checklist": {"level_mismatch": "fail", "role_mismatch": "pass",
                           "different_object_or_process": "fail"}},
        ],
    }
    assert exclusion_reasons(record) == (
        "719: contradiction; failed: level_mismatch, "
        "different_object_or_process | 9: not admitted by any question")


def test_suggest_comment_phrasings():
    assert suggest_comment(["505", "520", "543"], []) == \
        "505+520+543 can be merged"
    assert suggest_comment(["414", "754"], ["1050"]) == \
        "414+754 can be merged, but not 1050"


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"✓ {name}")
    print("ALL TESTS PASSED ✓")
