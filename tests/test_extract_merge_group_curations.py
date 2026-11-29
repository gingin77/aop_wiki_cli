"""Tests for extract_merge_group_curations: verdict normalization, events-cell
parsing, and a workbook round trip including ragged read-only-style rows.

Run directly:    python -m tests.test_extract_merge_group_curations
Under pytest:    python -m pytest tests/test_extract_merge_group_curations.py
"""

from __future__ import annotations

from openpyxl import Workbook

from aop_wiki_cli.annotation_scripts.extract_merge_group_curations import (
    _default_stem,
    extract,
    normalize_verdict,
    parse_events_cell,
    recommend_partial_subset,
    write_outputs,
    write_unsure_worklist_csv,
)


def test_normalize_verdict_controlled_set():
    assert normalize_verdict("yes") == ("yes", "yes")
    assert normalize_verdict("Yes") == ("yes", "Yes")
    assert normalize_verdict("Partial") == ("partial", "Partial")
    # Out-of-scope families (e.g. plant AOPs in an animal-focused effort).
    assert normalize_verdict("Skip") == ("skip", "Skip")
    # The LLM-compare disposition normalizes to unsure; raw keeps the intent.
    assert normalize_verdict("execute LLM content compare") == \
        ("unsure", "execute LLM content compare")
    # Unknown wording keeps the raw text but normalizes to None.
    assert normalize_verdict("maybe later") == (None, "maybe later")
    assert normalize_verdict(None) == (None, None)
    assert normalize_verdict("   ") == (None, None)


def test_parse_events_cell():
    cell = "414: Increase, Luteinizing hormone (LH)\n1050: Increased, secretion of LH"
    assert parse_events_cell(cell) == {
        "414": "Increase, Luteinizing hormone (LH)",
        "1050": "Increased, secretion of LH",
    }
    assert parse_events_cell(None) == {}


def test_recommend_partial_subset_real_comment_forms():
    """The three phrasings the curated workbook actually uses."""
    assert recommend_partial_subset(
        ["414", "754", "791", "1050"],
        "I am comfortable merging 414+754+791, but not 1050",
    ) == {"recommended": ["414", "754", "791"], "excluded": ["1050"]}
    assert recommend_partial_subset(
        ["454", "881", "1772"],
        "454 + 881 can be merged; 1772 has the opposite direction",
    ) == {"recommended": ["454", "881"], "excluded": ["1772"]}
    assert recommend_partial_subset(
        ["406", "505", "520"],
        "505 & 520 look the same and have a narrower meanng than 406",
    ) == {"recommended": ["505", "520"], "excluded": ["406"]}


def test_recommend_partial_subset_refuses_ambiguity():
    # No member ids mentioned at all.
    assert recommend_partial_subset(["1", "2", "3"], "mostly fine I think") is None
    # A recommendation of fewer than two members is not a merge.
    assert recommend_partial_subset(["5", "6"], "merge 5 only") is None
    # Empty comment.
    assert recommend_partial_subset(["1", "2"], None) is None


def test_recommend_partial_subset_reads_contracted_negations():
    # "cannot be merged" contains the affirmative cue "merge": without the
    # negation the parser would invert the curator's intent.
    for phrase in ("cannot be merged with", "can't be merged with",
                   "can’t be merged with", "shouldn't be merged with",
                   "should never be merged with", "don't merge with"):
        assert recommend_partial_subset(
            ["1", "2", "3"], f"1+2 can be merged; 3 {phrase} them",
        ) == {"recommended": ["1", "2"], "excluded": ["3"]}, phrase
    # The review's example used to invert (2+3 merged, 1 excluded); with the
    # negation read it is ambiguous, so the set is left untouched.
    assert recommend_partial_subset(
        ["1", "2", "3"], "1, 2 cannot be merged with 3") is None


def _workbook(tmp_path):
    wb = Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet("merge_stable_groups")
    ws.append(["set_id", "size", "events", "approved by Ginnie", "shared_aop_check",
               "key: runA", "key: runB"])
    ws.append(["1+2", 2, "1: a\n2: b", "yes", "", "oxidative_stress", "oxidative_stress_2"])
    # Ragged row: trailing verdict and key cells left truly empty.
    ws.append(["3+4", 2, "3: c\n4: d"])
    ws = wb.create_sheet("merge_unstable_groups")
    ws.append(["set_id", "size", "events", "present_in", "absent_from",
               "Manual Merge Recommendation", "Curation Comment from Ginnie"])
    ws.append(["5+6", 2, "5: e\n6: f", "runA", "runB", "Partial", "merge 5 only"])
    # A yes row and a partial whose parsed recommendation collides with it.
    ws.append(["7+8", 2, "7: g\n8: h", "runA", "runB", "yes", ""])
    ws.append(["7+8+9", 3, "7: g\n8: h\n9: i", "runA", "runB", "Partial",
               "7 + 8 can be merged; 9 has the opposite direction"])
    path = tmp_path / "curated.xlsx"
    wb.save(path)
    return path


def test_extract_round_trip(tmp_path):
    result = extract(_workbook(tmp_path))
    by_id = {(r["set_id"], r["verdict"]): r for r in result["curations"]}
    assert {sid for sid, _ in by_id} == {"1+2", "3+4", "5+6", "7+8"}
    by_id = {r["set_id"]: r for r in result["curations"] if r["verdict"] != "partial"
             or r["set_id"] == "5+6"}
    assert by_id["1+2"]["verdict"] == "yes" and by_id["1+2"]["comment"] is None
    # Per-run group names come from the stable tab's key columns; unstable
    # rows (and key-less rows) have none — keys drift, set_id is the identity.
    assert by_id["1+2"]["group_keys_by_run"] == {
        "runA": "oxidative_stress", "runB": "oxidative_stress_2"}
    assert by_id["3+4"]["group_keys_by_run"] == {}
    assert by_id["5+6"]["group_keys_by_run"] == {}
    # An uncurated row is kept, with verdict and raw both null.
    assert by_id["3+4"]["verdict"] is None and by_id["3+4"]["verdict_raw"] is None
    assert by_id["5+6"]["verdict"] == "partial"
    assert by_id["5+6"]["comment"] == "merge 5 only"
    # An unparseable partial comment leaves the set untouched (no guessing).
    assert "original_set_id" not in by_id["5+6"]
    assert by_id["5+6"]["member_ids"] == ["5", "6"]
    assert by_id["5+6"]["events"] == {"5": "e", "6": "f"}
    assert result["metadata"]["verdict_counts"] == {
        "yes": 2, "partial": 2, "uncurated": 1}
    # Primary grouping by verdict (review order), then set_id: the uncurated
    # row sorts last even though it appears earlier in its sheet.
    assert [(r["verdict"], r["set_id"]) for r in result["curations"]] == [
        ("yes", "1+2"), ("yes", "7+8"), ("partial", "5+6"), ("partial", "7+8"),
        (None, "3+4")]
    # The partial whose recommendation collides with a yes row is kept for
    # provenance but flagged; the authoritative yes row is not.
    partial_dup = next(r for r in result["curations"]
                       if r["verdict"] == "partial" and r["set_id"] == "7+8")
    assert partial_dup["original_set_id"] == "7+8+9"
    assert partial_dup["excluded_member_ids"] == ["9"]
    assert partial_dup["duplicate_of"] == {"set_id": "7+8", "verdict": "yes"}
    yes_row = next(r for r in result["curations"]
                   if r["verdict"] == "yes" and r["set_id"] == "7+8")
    assert "duplicate_of" not in yes_row
    assert result["metadata"]["duplicates_flagged"] == 1


def test_write_outputs_flattens_to_one_physical_line_per_record(tmp_path):
    import csv
    import json
    result = {
        "metadata": {"verdict_counts": {"yes": 1, "partial": 1}},
        "curations": [
            {"sheet": "merge_unstable_groups", "set_id": "7+8", "size": 2,
             "verdict": "yes", "verdict_raw": "yes", "comment": None,
             "events": {"7": "g", "8": "h"}, "group_keys_by_run": {}},
            {"sheet": "merge_unstable_groups", "set_id": "7+8",
             "original_set_id": "7+8+9", "size": 2, "verdict": "partial",
             "verdict_raw": "Partial",
             "comment": "line one\r\nline two",
             "events": {"7": "g", "8": "h"},
             "group_keys_by_run": {"runA": "k1", "runB": "k1"},
             "duplicate_of": {"set_id": "7+8", "verdict": "yes"}},
        ],
    }
    json_path, csv_path = write_outputs(result, tmp_path, "stem_01-02-26")
    assert json.load(open(json_path))["curations"][1]["comment"] == \
        "line one\r\nline two"  # JSON keeps the comment verbatim
    text = open(csv_path).read()
    rows = list(csv.DictReader(open(csv_path)))
    # One physical line per record: header + 2 records.
    assert len(text.strip().splitlines()) == 3
    assert rows[1]["comment"] == "line one / line two"
    assert rows[1]["duplicate"] == "duplicate of yes row 7+8"
    assert rows[1]["events"] == "7: g | 8: h"
    assert rows[1]["group_keys"] == "k1"  # deduped across runs


def test_write_unsure_worklist_csv_renders_every_signal(tmp_path):
    import csv
    result = {"unsure_analysis": {"families": [{
        "family_id": "1+2+3", "n_candidate_sets": 2, "status": "open",
        "needs": ["aop_context", "content_compare"],
        "sets": ["1+2", "1+2+3"], "core": ["1", "2"], "marginal_events": ["3"],
        "co_occurring_pairs": [{"pair": ["1", "2"], "non_ofa_aop_ids": ["9"]}],
        "topology_gaps": {
            "1": {"zero_ker_aops": ["9"], "orphan_aops": ["11"],
                  "n_aops": 3, "fully_unanchored": False},
            "3": {"zero_ker_aops": ["12"], "orphan_aops": [],
                  "n_aops": 1, "fully_unanchored": True}},
        "inherited_verdicts": [{"set_id": "1+2", "verdict": "yes"}],
        "cross_run_groupings": {"runA": ["merge[1+2]"], "runB": []},
        "comments": {"1+2": "first line\nsecond line"},
        "event_titles": {"1": "a", "2": "b", "3": "c"},
    }]}}
    csv_path = write_unsure_worklist_csv(result, tmp_path, "stem")
    row = next(iter(csv.DictReader(open(csv_path))))
    assert row["combined"] == "2 sets"
    assert row["co_occurring_pairs"] == "1+2 in AOP 9"
    assert row["topology_gaps"] == (
        "1: 2/3 AOPs unwired (zero-KER AOPs 9; orphan in AOPs 11) | "
        "3: NO wired AOP (zero-KER AOPs 12)")
    assert row["inherited_verdicts"] == "yes:1+2"
    assert row["cross_run_groupings"] == "runA: merge[1+2] | runB: -"
    assert row["comments"] == "[1+2] first line / second line"
    # One physical line per family row.
    assert len(open(csv_path).read().strip().splitlines()) == 2


def test_default_stem_carries_the_workbook_date():
    from pathlib import Path
    # The version suffix is carried: two versions of one day's workbook
    # must not overwrite each other's outputs.
    assert _default_stem(Path("Events_with_curations_11-28-26_v2.xlsx")) == \
        "ke_merge_group_curations_11-28-26_v2"
    assert _default_stem(Path("Events_with_curations_11-28-26.xlsx")) == \
        "ke_merge_group_curations_11-28-26"
    assert _default_stem(Path("undated.xlsx")) == "ke_merge_group_curations"


def test_default_output_dir_is_the_curation_round_folder():
    from pathlib import Path
    from aop_wiki_cli.annotation_scripts.extract_merge_group_curations import (
        OUTPUT_ROOT,
        default_output_dir,
    )
    assert default_output_dir(
        Path("LLM-based_Event_Groups_with_curations_11-28-26_v2.xlsx")) == \
        OUTPUT_ROOT / "11-28-2026"
    assert default_output_dir(Path("x_11-28-2026.xlsx")) == OUTPUT_ROOT / "11-28-2026"


if __name__ == "__main__":
    import pathlib
    import tempfile
    test_normalize_verdict_controlled_set()
    test_parse_events_cell()
    with tempfile.TemporaryDirectory() as td:
        test_extract_round_trip(pathlib.Path(td))
    print("ALL TESTS PASSED ✓")
