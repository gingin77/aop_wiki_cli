"""
Tests for analysis/compare_event_scores.py and the `compare-event-scores` command.

Key Events are parsed from the XML fixture (tests/mock_data/mini_aop_wiki.xml), so
the completion and integration scores are the ones the parser attaches, and the
quality score is linkml-aop's score of the converted record.

Run with::

    $ uv run pytest tests/test_compare_event_scores.py
"""

import csv
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from typer.testing import CliRunner

from aop_wiki_cli import cli, paths
from aop_wiki_cli.analysis.compare_event_scores import REPORT_COLUMNS, compare_event, compare_event_scores
from aop_wiki_cli.collection.get_aop_wiki_xml_data import collect_refs
from aop_wiki_cli.data_export.convert_prod_key_event_to_emod_yml import convert_event, write_event_records
from aop_wiki_cli.parsers.parse_aop_wiki_xml_data import collect_events_from_xml

NS = "{http://www.aopkb.org/aop-xml}"
FIXTURE = Path(__file__).parent / "mock_data" / "mini_aop_wiki.xml"
DATE = "12-20-2026"

runner = CliRunner()


@pytest.fixture(scope="module")
def events():
    root = ET.parse(FIXTURE).getroot()
    return collect_events_from_xml(root, NS, collect_refs(root, NS))


def test_row_holds_the_three_scores_as_the_two_sides_computed_them(events):
    row = compare_event("300", events["300"])
    assert list(row) == REPORT_COLUMNS
    assert row["completion_percent"] == round(events["300"]["completion_score"]["percent"], 1)
    assert row["integration_percent"] == round(events["300"]["percent_i_score_sans_aop_count"], 1)
    assert row["integration_score"] == events["300"]["integration_score"]
    assert row["quality_score"] == convert_event(events["300"])["quality_score"]
    assert row["quality_source"] == "converted"


def test_quality_score_is_read_from_the_generated_yaml_when_there_is_one(events, tmp_path):
    write_event_records(events, ["200"], tmp_path)
    result = compare_event_scores(events, yml_dir=tmp_path)
    sources = {row["ke_id"]: row["quality_source"] for row in result["rows"]}
    assert sources["200"] == "yml" and sources["300"] == "converted"
    assert result["summary"]["quality_from_yml"] == 1

    # What is on disk is what is compared, even if it is not what conversion gives now
    path = tmp_path / "KE-200.yml"
    path.write_text(path.read_text(encoding="utf-8").replace("quality_score: 64.3", "quality_score: 12.5"))
    row = compare_event("200", events["200"], tmp_path)
    assert (row["quality_score"], row["quality_source"]) == (12.5, "yml")


def test_differences_are_quality_minus_the_other_score(events):
    row = compare_event("200", events["200"])
    assert row["quality_minus_completion"] == round(row["quality_score"] - row["completion_percent"], 1)
    assert row["quality_minus_integration"] == round(row["quality_score"] - row["integration_percent"], 1)


def test_rows_are_ordered_by_the_gap_to_the_integration_score(events):
    rows = compare_event_scores(events)["rows"]
    gaps = [abs(row["quality_minus_integration"]) for row in rows]
    assert len(rows) == len(events) and gaps == sorted(gaps, reverse=True)


def test_summary_describes_agreement_with_each_score(events):
    summary = compare_event_scores(events)["summary"]
    assert summary["events"] == len(events)
    for name in ("completion", "integration"):
        assert set(summary[name]) == {"mean", "mean_difference", "correlation", "far_apart"}
        assert -1 <= summary[name]["correlation"] <= 1


def test_one_event_has_no_correlation(events):
    summary = compare_event_scores(events, ["200"])["summary"]
    assert (summary["events"], summary["integration"]["correlation"]) == (1, None)


def test_unknown_ids_are_named(events):
    with pytest.raises(KeyError, match="999"):
        compare_event_scores(events, ["200", "999"])


# ---------------------------------------------------------------------------
# compare-event-scores
# ---------------------------------------------------------------------------

@pytest.fixture
def data_dir(tmp_path, monkeypatch, events):
    monkeypatch.setattr(paths, "_data_dir_override", None)
    monkeypatch.setattr(cli, "collect_entity_with_cache", lambda **kwargs: events)
    return tmp_path


def invoke(data_dir, *args):
    return runner.invoke(cli.app, ["--data-dir", str(data_dir), "compare-event-scores", "--date", DATE, *args])


def test_command_writes_one_row_per_event_and_prints_the_summary(data_dir, events):
    result = invoke(data_dir)
    assert result.exit_code == 0, result.output
    path = data_dir / "outputs" / "event_score_comparison" / DATE / f"event_score_comparison_{DATE}.csv"
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert sorted(row["ke_id"] for row in rows) == sorted(events)
    assert list(rows[0]) == REPORT_COLUMNS
    assert f"{len(events)} Key Event(s) compared" in result.output
    assert "Quality score (linkml-aop): mean" in result.output


def test_command_reads_the_yaml_the_conversion_command_wrote(data_dir, events):
    converted = runner.invoke(
        cli.app, ["--data-dir", str(data_dir), "convert-prod-key-event-to-emod-yml", "--date", DATE]
    )
    assert converted.exit_code == 0, converted.output
    result = invoke(data_dir)
    assert f"read from a generated YAML record for {len(events)}." in " ".join(result.output.split())


def test_command_on_a_subset_keeps_the_full_report(data_dir):
    assert invoke(data_dir).exit_code == 0
    assert invoke(data_dir, "--ke-ids", "200").exit_code == 0
    out = data_dir / "outputs" / "event_score_comparison" / DATE
    assert len(list(out.glob("*.csv"))) == 2


def test_command_fails_on_an_unknown_id(data_dir):
    result = invoke(data_dir, "--ke-ids", "200,999")
    assert result.exit_code == 1
    assert "999" in result.output
