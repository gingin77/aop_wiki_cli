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
    html_to_text,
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
    profiles = {"1": _profile("1", description="Measured by qPCR in liver tissue.")}
    answer = {"claims": [
        {"claim": "a", "evidence_type": "quote", "event_id": "1",
         "field": "description", "quote": "measured by  qPCR in liver"},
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


def test_html_to_text_keeps_structure_and_drops_markup():
    raw = ('<p><span style="font-family:Cambria">Altered</span> foci&nbsp;are '
           'glucose-6-phos<span style="y">phase</span> negative.</p>\n\n'
           '<ul>\n\t<li>GGT &amp; PCNA</li>\n\t<li>p &lt; 0.05</li>\n</ul>'
           '<p>&nbsp;</p><p>Second<br />line</p>')
    text = html_to_text(raw)
    assert text == ("Altered foci are glucose-6-phosphase negative.\n\n"
                    "- GGT & PCNA\n- p < 0.05\n\nSecond\nline")
    # Rendering already-plain text is a no-op, even with a decoded '<'.
    assert html_to_text(text) == text
    # Word field codes hide in comments (event 1771); a <li><p> item keeps
    # its text on the bullet line.
    assert html_to_text(
        'ATP is used <!--[if supportFields]><span>ADDIN EN.CITE &lt;EndNote&gt;'
        '</span><![endif]-->(Bonora 2012)') == "ATP is used (Bonora 2012)"
    assert html_to_text("<ul><li><p>First</p></li><li><p>Second</p></li></ul>") \
        == "- First\n- Second"


def test_member_profile_renders_html_fields_for_the_prompt():
    events = {"1": dict(_EVENTS["1"],
                        title="Activation, ER&alpha;",
                        description='<p style="x">Estrogen <b>receptor</b></p><p>alpha</p>',
                        measurement_method="<ul><li>ELISA</li></ul>")}
    aops = dict(_AOPS, **{"10": dict(_AOPS["10"],
                                     authors='<p><span style="font-size:12pt">Ann B</span></p><p>Cy D</p>')})
    p = member_profile("1", events, aops, _WIRED)
    assert p["title"] == "Activation, ERα"
    assert p["description"] == "Estrogen receptor\n\nalpha"
    assert p["measurement_method"] == "- ELISA"
    assert p["associations"][0]["authors"] == "Ann B Cy D"
    fam = _family("1", needs=("content_compare",))
    profiles = {"1": p}
    prompt = build_prompt(fam, profiles, build_fact_table([p], fam, _KERS, True),
                          frame_questions(fam, profiles))
    assert "<p" not in prompt and "<span" not in prompt and "&alpha;" not in prompt


def test_quote_of_raw_html_still_validates_against_rendered_profile():
    # Answers saved under prompt v5 or earlier may quote the raw markup.
    p = member_profile("1", {"1": dict(_EVENTS["1"], description=(
        '<p>foci are <span style="y">GGT</span> positive in rats</p>'))}, _AOPS, _WIRED)
    answer = {"claims": [
        {"claim": "a", "evidence_type": "quote", "event_id": "1",
         "field": "description",
         "quote": 'foci are <span style="y">GGT</span> positive in rats'}]}
    assert validate_claims(answer, {"1": p}, set())[0]["status"] == "valid"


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
    profiles = {"1": _profile("1", "good text here, long enough to quote"), "2": _profile("2", "d")}
    fam = _family("1+2")
    qs = frame_questions(fam, profiles)
    claims = [
        {"claim": "ok", "evidence_type": "quote", "event_id": "1",
         "field": "description", "quote": "good text here, long enough"},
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



# --- Review of PR #35: one regression test per finding ----------------------

def test_insufficient_verdict_routes_to_expert_not_no_merge():
    # The model saying it cannot answer is not a no_merge finding.
    profiles = {"1": _profile("1", "d"), "2": _profile("2", "d")}
    fam = _family("1+2")
    qs = frame_questions(fam, profiles)
    for verdict in ("insufficient_content", "insufficient_context"):
        rec = synthesize(fam, qs, _response({"Q1": verdict}), profiles, {"F1"}, [])
        assert rec["recommendation"] == "needs_expert_review"
        assert any(verdict in q for q in rec["expert_questions"])


def test_unknown_verdict_is_flagged_and_undecided():
    profiles = {"1": _profile("1", "d"), "2": _profile("2", "d")}
    fam = _family("1+2")
    qs = frame_questions(fam, profiles)
    rec = synthesize(fam, qs, _response({"Q1": "same_stat"}), profiles, {"F1"}, [])
    assert rec["recommendation"] == "needs_expert_review"
    assert any("unknown verdict 'same_stat'" in f for f in rec["flags"])


def test_insufficient_answer_blocks_a_merge_other_answers_affirm():
    # 531+970+1072 shape: content questions affirm, the aop_context question
    # could not decide — the merge must not be reported clean.
    profiles = {"1": _profile("1", "d"), "2": _profile("2", "d")}
    fam = _family("1+2", needs=("content_compare", "aop_context"))
    qs = frame_questions(fam, profiles)
    kinds = {q["kind"]: q["id"] for q in qs}
    assert "aop_context" in kinds
    verdicts = {q["id"]: "same_state" for q in qs}
    verdicts[kinds["aop_context"]] = "insufficient_context"
    rec = synthesize(fam, qs, _response(verdicts), profiles, {"F1"}, [])
    assert rec["recommendation"] == "needs_expert_review"


def test_unaffirmed_subject_is_not_admitted_through_versus():
    # Q1 content_compare(1,2) has only fabricated quotes; Q2 absorption of
    # the empty 3 versus [1,2] affirms. 1 and 2 were never affirmed, so the
    # absorption must not pull them in.
    profiles = {"1": _profile("1", "d"), "2": _profile("2", "d"),
                "3": _profile("3")}
    fam = _family("1+2+3")
    qs = frame_questions(fam, profiles)
    by_kind = {q["kind"]: q for q in qs}
    assert {"content_compare", "absorption"} <= set(by_kind)
    fabricated = {"claim": "x", "evidence_type": "quote", "event_id": "1",
                  "field": "description", "quote": "never said anything like this"}
    grounded = {"claim": "g", "evidence_type": "cache_fact", "fact_id": "F1"}
    response = {"answers": [
        {"question_id": by_kind["content_compare"]["id"], "verdict": "same_state",
         "claims": [fabricated]},
        {"question_id": by_kind["absorption"]["id"], "verdict": "no_contradiction",
         "claims": [grounded]}], "proposed_title": "t"}
    rec = synthesize(fam, qs, response, profiles, {"F1"}, [])
    assert rec["recommendation"] == "needs_expert_review"
    assert not set(by_kind["content_compare"]["subjects"]) & set(rec["recommended_set"])


def test_unanswered_question_blocks_its_subjects():
    profiles = {"1": _profile("1", "d"), "2": _profile("2", "d"),
                "3": _profile("3")}
    fam = _family("1+2+3")
    qs = frame_questions(fam, profiles)
    absorption = next(q for q in qs if q["kind"] == "absorption")
    rec = synthesize(fam, qs, _response({absorption["id"]: "no_contradiction"}),
                     profiles, {"F1"}, [])
    assert rec["recommendation"] == "needs_expert_review"
    assert rec["recommended_set"] == []


def test_quote_without_real_text_is_voided():
    profiles = {"1": _profile("1", description="Measured by qPCR in liver tissue.")}
    answer = {"claims": [
        # whitespace-only quote normalizes to "" — must not pass
        {"evidence_type": "quote", "event_id": "1", "field": "description",
         "quote": "   "},
        # unknown event id: no source to check against
        {"evidence_type": "quote", "event_id": "999", "field": "description",
         "quote": "measured by qPCR in liver"},
        # unknown field
        {"evidence_type": "quote", "event_id": "1", "field": "notes",
         "quote": "measured by qPCR in liver"},
        # a single word matches almost any document
        {"evidence_type": "quote", "event_id": "1", "field": "description",
         "quote": "liver"},
    ]}
    assert [c["status"] for c in validate_claims(answer, profiles, set())] == \
        ["voided"] * 4


def test_malformed_claims_are_voided_not_raised():
    profiles = {"1": _profile("1", description="Measured by qPCR in liver tissue.")}
    answer = {"claims": [
        "a bare string",
        {"evidence_type": "cache_fact", "fact_id": ["F1", "F2"]},
        {"evidence_type": "quote", "event_id": "1", "field": "description",
         "quote": ["measured by qPCR"]},
        {"evidence_type": "quote", "event_id": "1", "field": "description",
         "quote": 42},
    ]}
    assert [c["status"] for c in validate_claims(answer, profiles, {"F1"})] == \
        ["voided"] * 4
    assert validate_claims({"claims": None}, profiles, set()) == []


def test_null_answers_do_not_crash_synthesis():
    profiles = {"1": _profile("1", "d"), "2": _profile("2", "d")}
    fam = _family("1+2")
    qs = frame_questions(fam, profiles)
    rec = synthesize(fam, qs, {"answers": None}, profiles, {"F1"}, [])
    assert rec["recommendation"] == "needs_expert_review"
    rec = synthesize(fam, qs, {"answers": [{"question_id": "Q1",
                                            "verdict": "same_state",
                                            "claims": None}]},
                     profiles, {"F1"}, [])
    assert rec["recommendation"] == "needs_expert_review"


def test_exclusion_reason_names_the_question_that_excluded():
    # 748+1065 shape: the member's first question affirmed, a later one
    # excluded it — the reason must cite the later, negative verdict.
    from aop_wiki_cli.annotation_scripts.resolve_unsure_families import (
        exclusion_reasons,
    )
    profiles = {"1": _profile("1", "d"), "2": _profile("2", "d")}
    fam = _family("1+2", needs=("content_compare", "aop_context"))
    qs = frame_questions(fam, profiles)
    ids = [q["id"] for q in qs]
    verdicts = {ids[0]: "same_state"}
    verdicts.update({i: "distinct_usage" for i in ids[1:]})
    rec = synthesize(fam, qs, _response(verdicts), profiles, {"F1"}, [])
    reasons = exclusion_reasons(rec)
    assert "distinct_usage" in reasons
    assert "same_state" not in reasons


def _stored(tmp_path):
    import json
    return json.load(open(tmp_path / "resolution.json"))


def test_provenance_is_per_record_and_kept_prompts_are_not_rewritten(tmp_path):
    from aop_wiki_cli.annotation_scripts.resolve_unsure_families import write_outputs
    resolved = {"family_id": "1+2", "recommendation": "merge", "flags": [],
                "expert_questions": [], "question_results": []}
    write_outputs([resolved], {"1+2": "LIVE PROMPT"}, tmp_path, live=True)
    skeleton = {"family_id": "1+2", "recommendation": "unresolved", "flags": [],
                "expert_questions": [], "question_results": []}
    write_outputs([skeleton], {"1+2": "NEWER PROMPT"}, tmp_path, live=False)
    rec = _stored(tmp_path)["families"][0]
    # The kept record still says how it was produced ...
    assert rec["recommendation"] == "merge" and rec["mode"] == "live"
    # ... and the prompt on disk is still the one behind its raw_response.
    assert (tmp_path / "prompts" / "1_2.txt").read_text() == "LIVE PROMPT"


def test_retired_families_are_dropped(tmp_path):
    from aop_wiki_cli.annotation_scripts.resolve_unsure_families import write_outputs

    def _rec(fid):
        return {"family_id": fid, "recommendation": "merge", "flags": [],
                "expert_questions": [], "question_results": []}
    write_outputs([_rec("1+2"), _rec("3+4")], {"1+2": "p", "3+4": "p"},
                  tmp_path, live=True)
    write_outputs([_rec("1+2")], {"1+2": "p"}, tmp_path, live=True,
                  current_family_ids={"1+2"})
    assert [r["family_id"] for r in _stored(tmp_path)["families"]] == ["1+2"]
    assert not (tmp_path / "prompts" / "3_4.txt").exists()


def test_default_output_dir_is_keyed_to_the_curations_file():
    from pathlib import Path
    from aop_wiki_cli.annotation_scripts.resolve_unsure_families import (
        OUTPUT_ROOT,
        default_output_dir,
    )
    assert default_output_dir(
        "inputs/manual_curations/ke_merge_group_curations_11-28-26_v2.json") == \
        OUTPUT_ROOT / "11-28-2026"
    assert default_output_dir(Path("x_11-28-26.json")) == OUTPUT_ROOT / "11-28-2026"


def test_whole_field_quote_of_a_short_title_is_valid():
    profiles = {"1": _profile("1", description="Measured by qPCR in liver tissue.")}
    profiles["1"]["title"] = "Increase, ROS"
    answer = {"claims": [
        {"evidence_type": "quote", "event_id": "1", "field": "title",
         "quote": "Increase, ROS"},
        # a short PART of a field is still too little to identify a passage
        {"evidence_type": "quote", "event_id": "1", "field": "title",
         "quote": "ROS"},
    ]}
    assert [c["status"] for c in validate_claims(answer, profiles, set())] == \
        ["valid", "voided"]


def _absorption_case():
    profiles = {"1": _profile("1", "d"), "2": _profile("2", "d"),
                "3": _profile("3")}
    fam = _family("1+2+3")
    qs = frame_questions(fam, profiles)
    ids = {q["kind"]: q["id"] for q in qs}
    return profiles, fam, qs, ids


def _with_checklist(response, qid, checklist):
    for a in response["answers"]:
        if a["question_id"] == qid:
            a["checklist"] = checklist
    return response


def test_affirmative_absorption_with_a_failed_test_is_undecided():
    profiles, fam, qs, ids = _absorption_case()
    response = _with_checklist(
        _response({ids["content_compare"]: "same_state",
                   ids["absorption"]: "no_contradiction"}),
        ids["absorption"], {"different_object_or_process": "fail",
                            "direction_mismatch": "pass"})
    rec = synthesize(fam, qs, response, profiles, {"F1"}, [])
    assert rec["recommendation"] == "needs_expert_review"
    assert "3" not in rec["recommended_set"]
    assert any("different_object_or_process" in q for q in rec["expert_questions"])
    assert any("contradicts its checklist" in f for f in rec["flags"])


def test_contradiction_with_no_failed_test_is_undecided():
    profiles, fam, qs, ids = _absorption_case()
    response = _with_checklist(
        _response({ids["content_compare"]: "same_state",
                   ids["absorption"]: "contradiction"}),
        ids["absorption"], {"direction_mismatch": "pass",
                            "different_object_or_process": "unknown"})
    rec = synthesize(fam, qs, response, profiles, {"F1"}, [])
    assert rec["recommendation"] == "needs_expert_review"


def test_consistent_absorption_answers_still_decide():
    profiles, fam, qs, ids = _absorption_case()
    response = _with_checklist(
        _response({ids["content_compare"]: "same_state",
                   ids["absorption"]: "contradiction"}),
        ids["absorption"], {"direction_mismatch": "fail"})
    rec = synthesize(fam, qs, response, profiles, {"F1"}, [])
    assert rec["recommendation"] == "partial_merge"
    assert rec["recommended_set"] == ["1", "2"]


# --- Content decides; annotations are flagged -------------------------------

def test_annotation_tests_never_decide_an_absorption():
    # Answers produced under prompt version 1 carry annotation tests. A
    # failed level_mismatch is neither a contradiction nor an inconsistency.
    profiles, fam, qs, ids = _absorption_case()
    response = _with_checklist(
        _response({ids["content_compare"]: "same_state",
                   ids["absorption"]: "no_contradiction"}),
        ids["absorption"], {"level_mismatch": "fail",
                            "applicability_disjoint": "fail",
                            "role_mismatch": "pass",
                            "direction_mismatch": "pass",
                            "different_object_or_process": "pass"})
    rec = synthesize(fam, qs, response, profiles, {"F1"}, [])
    assert rec["recommendation"] == "merge"
    # A contradiction resting only on annotation tests is undecided.
    response = _with_checklist(
        _response({ids["content_compare"]: "same_state",
                   ids["absorption"]: "contradiction"}),
        ids["absorption"], {"level_mismatch": "fail"})
    rec = synthesize(fam, qs, response, profiles, {"F1"}, [])
    assert rec["recommendation"] == "needs_expert_review"


def test_level_deviation_is_flagged_with_each_members_own_support():
    profiles = {"1": _profile("1", "d"), "2": _profile("2", "d")}
    profiles["1"]["level"] = "Organ"
    profiles["2"]["level_alignment"] = [
        {"severity": "unchecked", "evidence": [], "message": "no description"}]
    fam = _family("1+2")
    qs = frame_questions(fam, profiles)
    rec = synthesize(fam, qs, _response({"Q1": "same_state"}), profiles, {"F1"}, [])
    # The merge stands; the deviation is reported, not enforced.
    assert rec["recommendation"] == "merge"
    assert rec["annotation_deviations"] == [
        "level differs: 1 Organ (supported by its description) | "
        "2 Cellular (no description, unchecked)"]
    assert any("not blocking" in f for f in rec["flags"])


def test_level_contradicted_by_own_description_is_flagged_even_when_members_agree():
    from aop_wiki_cli.annotation_scripts.resolve_unsure_families import (
        annotation_deviations,
    )
    profiles = {"1": _profile("1", "d"), "2": _profile("2", "d")}
    profiles["1"]["level_alignment"] = [
        {"severity": "flag", "evidence": ["Tissue: tissue"], "message": "m"}]
    assert annotation_deviations(["1", "2"], profiles) == [
        "level: 1 is assigned Cellular, contradicted by its description, "
        "which cues Tissue: tissue"]


def test_component_term_and_taxonomy_deviations_exclude_aop_role():
    from aop_wiki_cli.annotation_scripts.resolve_unsure_families import (
        annotation_deviations,
    )
    p1, p2, p3 = _profile("1"), _profile("2"), _profile("3")
    p1["components"], p2["components"] = ["increased preneoplasia / abnormal cell mass"], \
        ["increased hyperplasia / liver"]
    p1["cell_term"], p2["cell_term"] = "hepatocyte", "hepatocyte"
    p1["taxonomy_terms"], p2["taxonomy_terms"] = ["rat"], ["zebrafish"]
    p1["associations"] = [{"role": "KeyEvent"}]
    p2["associations"] = [{"role": "AdverseOutcome"}]
    out = annotation_deviations(["1", "2", "3"], {"1": p1, "2": p2, "3": p3})
    assert out == [
        "event components differ: 1 increased preneoplasia / abnormal cell mass"
        " | 2 increased hyperplasia / liver (none: 3)",
        "taxonomy disjoint: 1 rat | 2 zebrafish"]  # role is not an event property


def test_member_profile_carries_components_and_level_alignment():
    events = dict(_EVENTS)
    events["5"] = {"title": "T5", "description": "", "aop_ids": [],
                   "level_of_biological_organization": "Cellular",
                   "ecs": [{"biological_action": {"term": "increased"},
                            "biological_process": {"term": "preneoplasia"},
                            "biological_object": {"term": "abnormal cell mass"}}]}
    p = member_profile("5", events, _AOPS, _WIRED)
    assert p["components"] == ["increased preneoplasia / abnormal cell mass"]
    assert [f["severity"] for f in p["level_alignment"]] == ["unchecked"]


def test_prompt_states_that_content_decides():
    profiles = {"1": _profile("1", "d"), "2": _profile("2", "d")}
    fam = _family("1+2")
    qs = frame_questions(fam, profiles)
    facts = build_fact_table(list(profiles.values()), fam, None, False)
    prompt = build_prompt(fam, profiles, facts, qs)
    assert "an annotation difference by itself is not a reason" in prompt
    assert "level_mismatch" not in prompt
    assert "(structured annotation)" in " ".join(f["text"] for f in facts)


def test_event_components_reach_the_facts_table():
    p = _profile("1", "d")
    p["components"] = ["increased preneoplasia / abnormal cell mass"]
    facts = build_fact_table([p], _family("1"), None, False)
    assert any("event components: increased preneoplasia / abnormal cell mass"
               in f["text"] for f in facts)


def test_aop_role_is_pathway_evidence_that_decides():
    # Role says where the event sits in its AOPs: a failed role test can
    # exclude, and an affirmative answer that fails it is undecided.
    profiles, fam, qs, ids = _absorption_case()
    excluded = synthesize(fam, qs, _with_checklist(
        _response({ids["content_compare"]: "same_state",
                   ids["absorption"]: "contradiction"}),
        ids["absorption"], {"role_mismatch": "fail"}), profiles, {"F1"}, [])
    assert excluded["recommendation"] == "partial_merge"
    assert excluded["exclusion_causes"]["3"] == [
        f"{ids['absorption']} contradiction; failed: role_mismatch"]
    undecided = synthesize(fam, qs, _with_checklist(
        _response({ids["content_compare"]: "same_state",
                   ids["absorption"]: "no_contradiction"}),
        ids["absorption"], {"role_mismatch": "fail"}), profiles, {"F1"}, [])
    assert undecided["recommendation"] == "needs_expert_review"


def test_prompt_keeps_aop_role_apart_from_event_annotations():
    profiles = {"1": _profile("1", "d"), "2": _profile("2")}
    fam = _family("1+2", needs=("content_compare", "aop_context"))
    qs = frame_questions(fam, profiles)
    facts = build_fact_table(list(profiles.values()), fam, None, True)
    prompt = build_prompt(fam, profiles, facts, qs)
    assert "role_mismatch" in prompt
    assert "records where\n" in prompt or "records where" in prompt
    assert "same kind of role" in prompt


def test_absorption_nesting_goes_to_the_curator_not_exclusion():
    # 719 shape: an empty event whose title is a broader scope of the same
    # observable is neither merged nor excluded; the curator decides.
    profiles, fam, qs, ids = _absorption_case()
    response = _response({ids["content_compare"]: "same_state",
                          ids["absorption"]: "broader_narrower"})
    for a in response["answers"]:
        if a["question_id"] == ids["absorption"]:
            a["direction"] = "3 broader than 1"
            a["checklist"] = {"direction_mismatch": "pass",
                              "different_object_or_process": "pass",
                              "role_mismatch": "pass"}
    rec = synthesize(fam, qs, response, profiles, {"F1"}, [])
    assert rec["recommendation"] == "needs_expert_review"
    assert rec["exclusion_causes"]["3"] == [
        f"{ids['absorption']} broader_narrower (3 broader than 1): "
        "curator policy decision"]
    assert not any("contradicts its checklist" in f for f in rec["flags"])


def test_absorption_prompt_offers_nesting():
    profiles = {"1": _profile("1", "d"), "2": _profile("2")}
    fam = _family("1+2")
    qs = frame_questions(fam, profiles)
    assert any(q["kind"] == "absorption" for q in qs)
    prompt = build_prompt(fam, profiles, build_fact_table(
        list(profiles.values()), fam, None, False), qs)
    absorption_text = prompt[prompt.index("has no document"):]
    assert "broader_narrower — SCOPE NESTING ONLY" in absorption_text


def test_negative_answer_over_three_events_does_not_exclude_them_all():
    # 442+679+997 shape: one distinct_usage over the whole family cannot
    # say which members differ, so nobody is excluded on it.
    profiles = {e: _profile(e) for e in ("1", "2", "3")}
    fam = _family("1+2+3", needs=("aop_context",))
    qs = frame_questions(fam, profiles)
    q = next(q for q in qs if q["kind"] == "aop_context")
    assert q["subjects"] == ["1", "2", "3"]
    response = _response({q["id"]: "distinct_usage"})
    response["position"] = "1 and 2 should merge; 3 differs."
    rec = synthesize(fam, qs, response, profiles, {"F1"}, [])
    assert rec["recommendation"] == "needs_expert_review"
    assert any("does not say which members differ" in e and "1 and 2 should merge" in e
               for e in rec["expert_questions"])


def test_negative_answer_over_two_events_still_excludes():
    profiles = {e: _profile(e) for e in ("1", "2")}
    fam = _family("1+2", needs=("aop_context",))
    qs = frame_questions(fam, profiles)
    q = next(q for q in qs if q["kind"] == "aop_context")
    rec = synthesize(fam, qs, _response({q["id"]: "distinct_usage"}),
                     profiles, {"F1"}, [])
    assert rec["recommendation"] == "no_merge"


def test_unknown_deciding_test_keeps_the_merge_but_asks_to_confirm():
    # 531+970+1072 shape: no contradiction, but different_object_or_process
    # unknown and doubts typed as domain knowledge.
    profiles, fam, qs, ids = _absorption_case()
    response = _with_checklist(
        _response({ids["content_compare"]: "same_state",
                   ids["absorption"]: "no_contradiction"}),
        ids["absorption"], {"role_mismatch": "pass", "direction_mismatch": "pass",
                            "different_object_or_process": "unknown"})
    for a in response["answers"]:
        if a["question_id"] == ids["absorption"]:
            a["claims"].append({"claim": "the title also names an upstream cause",
                                "evidence_type": "domain_knowledge"})
    rec = synthesize(fam, qs, response, profiles, {"F1"}, [])
    assert rec["recommendation"] == "merge"
    assert any("unknown — confirm before merging" in f for f in rec["flags"])
    assert any(e.startswith(f"[confirm {ids['absorption']} 3]")
               and "upstream cause" in e for e in rec["expert_questions"])

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"✓ {name}")
    print("ALL TESTS PASSED ✓")
