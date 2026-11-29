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
    frame_questions,
    suggest_comment,
    synthesize,
    validate_claims,
)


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
