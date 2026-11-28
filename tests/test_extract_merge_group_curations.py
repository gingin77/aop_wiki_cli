"""Tests for extract_merge_group_curations: verdict normalization, events-cell
parsing, and a workbook round trip including ragged read-only-style rows.

Run directly:    python -m tests.test_extract_merge_group_curations
Under pytest:    python -m pytest tests/test_extract_merge_group_curations.py
"""

from __future__ import annotations

from openpyxl import Workbook

from aop_wiki_cli.annotation_scripts.extract_merge_group_curations import (
    extract,
    normalize_verdict,
    parse_events_cell,
)


def test_normalize_verdict_controlled_set():
    assert normalize_verdict("yes") == ("yes", "yes")
    assert normalize_verdict("Yes") == ("yes", "Yes")
    assert normalize_verdict("Partial") == ("partial", "Partial")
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
    path = tmp_path / "curated.xlsx"
    wb.save(path)
    return path


def test_extract_round_trip(tmp_path):
    result = extract(_workbook(tmp_path))
    by_id = {r["set_id"]: r for r in result["curations"]}
    assert set(by_id) == {"1+2", "3+4", "5+6"}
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
    assert by_id["5+6"]["events"] == {"5": "e", "6": "f"}
    assert result["metadata"]["verdict_counts"] == {
        "yes": 1, "partial": 1, "uncurated": 1}
    # Primary grouping by verdict (review order), then set_id: the uncurated
    # row sorts last even though it appears earlier in its sheet.
    assert [(r["verdict"], r["set_id"]) for r in result["curations"]] == [
        ("yes", "1+2"), ("partial", "5+6"), (None, "3+4")]


if __name__ == "__main__":
    import pathlib
    import tempfile
    test_normalize_verdict_controlled_set()
    test_parse_events_cell()
    with tempfile.TemporaryDirectory() as td:
        test_extract_round_trip(pathlib.Path(td))
    print("ALL TESTS PASSED ✓")
