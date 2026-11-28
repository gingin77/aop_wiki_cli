"""Tests for analyze_unsure_merge_sets — the deterministic unsure stage of
the curation-extraction workflow: family collapse, core/marginal split,
co-occurrence constraints, inherited verdicts, and the recommend_no rule.

Run directly:    python -m tests.test_analyze_unsure_merge_sets
Under pytest:    python -m pytest tests/test_analyze_unsure_merge_sets.py
"""

from __future__ import annotations

from aop_wiki_cli.annotation_scripts.analyze_unsure_merge_sets import (
    analyze_unsure_sets,
    build_families,
    co_occurring_pairs,
    core_and_marginals,
    family_needs,
)


def _rec(set_id, verdict="unsure", comment=None):
    ids = set_id.split("+")
    return {"set_id": set_id, "member_ids": ids, "verdict": verdict,
            "comment": comment, "events": {i: f"title {i}" for i in ids}}


def test_families_collapse_overlapping_sets():
    fams = build_families([_rec("1+2"), _rec("1+2+3"), _rec("9+10"), _rec("4+5")])
    # Overlapping sets collapse into one family; families order by lowest id.
    assert [[r["set_id"] for r in f] for f in fams] == [
        ["1+2", "1+2+3"], ["4+5"], ["9+10"]]


def test_core_and_marginals():
    core, marginals = core_and_marginals([_rec("1+2"), _rec("1+2+3")])
    assert core == ["1", "2"] and marginals == ["3"]
    core, marginals = core_and_marginals([_rec("4+5")])
    assert core == ["4", "5"] and marginals == []


def test_co_occurring_pairs_ignore_ofa_only_overlap():
    eaop = {"1": {"10", "20"}, "2": {"20"}, "3": {"30"}}
    pairs = co_occurring_pairs(["1", "2", "3"], eaop, ofa_aop_ids={"20"})
    assert pairs == []  # the only shared AOP is open-for-adoption
    pairs = co_occurring_pairs(["1", "2", "3"], eaop, ofa_aop_ids=set())
    assert pairs == [{"pair": ["1", "2"], "non_ofa_aop_ids": ["20"]}]


def test_family_needs_from_comment_cues():
    assert family_needs([_rec("1+2", comment="evaluate content of these")]) == ["content_compare"]
    assert family_needs([_rec("1+2", comment="both are in multiple AOPs")]) == ["aop_context"]
    assert family_needs([_rec("1+2", comment="check AOP context and evaluate content")]) == [
        "aop_context", "content_compare"]
    assert family_needs([_rec("1+2")]) == ["content_compare"]


def test_whole_set_co_occurrence_recommends_no():
    curations = [_rec("1+2"), _rec("4+5"), _rec("7+8", verdict="yes")]
    eaop = {"1": {"100"}, "2": {"100"}, "4": {"200"}, "5": {"300"}, "7": {"100"}}
    result = analyze_unsure_sets(curations, eaop, ofa_aop_ids=set(), run_snapshots={})
    fams = {f["family_id"]: f for f in result["families"]}
    # Families identify by their full member set, like every other set id.
    assert fams["1+2"]["status"] == "recommend_no"         # 1 and 2 share AOP 100
    assert fams["4+5"]["status"] == "open"                 # no shared AOP
    # The yes record is not an unsure family, but counts as inherited context
    # for families sharing its events (none here).
    assert result["summary"] == {"families": 2, "recommend_no": 1,
                                 "with_co_occurrence_constraints": 1,
                                 "needing_aop_context": 0}


def test_inherited_verdicts_attach_to_families():
    curations = [_rec("1+2+3"), _rec("1+2", verdict="yes"), _rec("5+6", verdict="no")]
    result = analyze_unsure_sets(curations, {}, set(), {})
    fam = result["families"][0]
    assert [v["set_id"] for v in fam["inherited_verdicts"]] == ["1+2"]


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"✓ {name}")
    print("ALL TESTS PASSED ✓")
