"""
Tests for data_export/convert_prod_key_event_to_emod_yml.py and its CLI command.

Key Events are parsed from the XML fixture (tests/mock_data/mini_aop_wiki.xml),
converted, and checked against the linkml-aop schema the package is pinned to:
a converted record has to be accepted by the schema, and the schema's two levels
(MinEvent, Event) have to treat it as the conversion's docstring says.

Run with::

    $ uv run pytest tests/test_convert_prod_key_event_to_emod_yml.py
"""

import xml.etree.ElementTree as ET
from importlib.resources import files
from pathlib import Path

import pytest
import yaml
from linkml.validator import validate
from linkml_aop.checks.event_level import SCREEN_METHOD
from typer.testing import CliRunner

from aop_wiki_cli import cli, paths
from aop_wiki_cli.collection.get_aop_wiki_xml_data import collect_refs
from aop_wiki_cli.data_export.convert_prod_key_event_to_emod_yml import (
    convert_event,
    convert_location_term,
    event_to_yaml,
    write_event_records,
)
from aop_wiki_cli.parsers.parse_aop_wiki_xml_data import collect_events_from_xml

NS = "{http://www.aopkb.org/aop-xml}"
FIXTURE = Path(__file__).parent / "mock_data" / "mini_aop_wiki.xml"
SCHEMA = str(files("linkml_aop") / "schema" / "aop_emod_linkml.yaml")

runner = CliRunner()


@pytest.fixture(scope="module")
def events():
    root = ET.parse(FIXTURE).getroot()
    return collect_events_from_xml(root, NS, collect_refs(root, NS))


def problems(record: dict, target_class: str) -> list[str]:
    return [result.message for result in validate(record, SCHEMA, target_class).results]


# ---------------------------------------------------------------------------
# convert_event
# ---------------------------------------------------------------------------

def test_converted_event_has_the_schema_field_names(events):
    assert convert_event(events["200"]) == {
        "id": 200,
        "title": "Increased, apoptosis",
        "short_name": "Apoptosis",
        "level_of_biological_organization": "Tissue",
        "organ_term": {"id": "UBERON:0002107", "label": "liver"},
        "description": "Programmed cell death increases in the tissue.",
        "measurement_method": "TUNEL assay",
        "completion_score": 100.0,
        "integration_score": float(events["200"]["integration_score"]),
        "aop_count": 1,
        "aop_ids": [1],
        "summary_oecd_statuses": {
            "statuses": ["WPHA/WNT Endorsed"],
            "any_oecd_endorsed": True,
            "in_oecd_aop_program": True,
        },
        "summary_licenses": {
            "licenses": ["Open for adoption"],
            "only_all_rights_reserved": False,
            "only_open_for_adoption": True,
            "any_open_for_adoption": True,
            "any_all_rights_reserved": False,
        },
        # linkml-aop's keyword screen finds nothing against the Tissue level
        "lobo_screening": {"outcome": "LEVEL_FITS", "method": SCREEN_METHOD},
        # title, level, measurement method (2), description, location, a
        # completion score of 100 (3), an endorsed AOP (3) and a level that fits
        # earn 13; only open for adoption takes 4 off: 9 of 14
        "quality_score": 64.3,
    }


def test_aop_derived_properties_are_copied_from_the_events_cache(events):
    # KE 300 is in two AOPs; one has no OECD status and the licenses differ
    record = convert_event(events["300"])
    assert (record["aop_count"], record["aop_ids"]) == (2, [1, 2])
    assert record["summary_oecd_statuses"] == {
        "statuses": ["WPHA/WNT Endorsed"],
        "any_oecd_endorsed": True,
        "in_oecd_aop_program": True,
    }
    assert record["summary_licenses"] == {
        "licenses": ["All rights reserved", "Open for adoption"],
        "only_all_rights_reserved": False,
        "only_open_for_adoption": False,
        "any_open_for_adoption": True,
        "any_all_rights_reserved": True,
    }
    # The cache's own values, not recomputed ones
    assert record["summary_licenses"]["only_open_for_adoption"] is events["300"]["summary_licenses"]["only_open_for_adoption"]


def test_level_screening_is_linkml_aops_and_carries_the_date_given(events):
    record = convert_event(events["300"], screened_on="2026-12-20")
    assert record["lobo_screening"]["outcome"] == "LEVEL_UNCONFIRMED"
    assert record["lobo_screening"]["screened_on"] == "2026-12-20"
    assert "no level cue words" in record["lobo_screening"]["note"]
    assert "screened_on" not in convert_event(events["300"])["lobo_screening"]


def test_cell_term_keeps_the_ontology_identifier(events):
    assert convert_event(events["100"])["cell_term"] == {"id": "CL:0000182", "label": "hepatocyte"}


def test_absent_terms_are_left_out(events):
    # KE 200 has an organ term and no cell term
    assert "cell_term" not in convert_event(events["200"])


def test_html_becomes_plain_text_and_empty_fields_are_left_out():
    record = convert_event({
        "ke_id": "7",
        "title": "  Decreased, signalling ",
        "short_name": None,
        "level_of_biological_organization": "Cellular",
        "description": "<p>First&nbsp;paragraph.</p><ul><li>one</li><li>two</li></ul>",
        "measurement_method": "<p> </p>",
        "cell_term": {"source": None, "source_id": None, "term": None},
        "organ_term": {"source": "UBERON", "source_id": "", "term": ""},
    })
    # The description has no words the keyword screen can judge the level from
    assert record.pop("lobo_screening")["outcome"] == "LEVEL_UNCONFIRMED"
    assert record == {
        "id": 7,
        "title": "Decreased, signalling",
        "level_of_biological_organization": "Cellular",
        "description": "First paragraph.\n\n- one\n- two",
        # title, level and description: 3 of 14 points
        "quality_score": 21.4,
    }


def test_term_without_identifier_keeps_its_label():
    # An events cache from before the parser kept source_id
    assert convert_location_term({"source": "CL", "term": "hepatocyte"}) == {"label": "hepatocyte"}
    assert convert_location_term(None) is None


def test_quality_score_is_linkml_aops_score_of_the_converted_record(events):
    from linkml_aop.checks.quality import score_event

    record = convert_event(events["100"])
    assert record["quality_score"] == score_event(record)["score"]


# ---------------------------------------------------------------------------
# converted records against the linkml-aop schema
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("ke_id", ["100", "200", "300"])
def test_converted_events_reach_the_minimal_level(events, ke_id):
    assert problems(convert_event(events[ke_id]), "MinEvent") == []


def test_converted_wiki_event_does_not_reach_the_emod_level(events):
    # The wiki has no structured Assays, which the EMOD level requires.
    found = problems(convert_event(events["200"]), "Event")
    assert any("assays" in message for message in found)


def test_event_without_measurement_text_fails_the_minimal_level(events):
    record = convert_event({**events["200"], "measurement_method": "<p></p>"})
    assert "measurement_method" not in record
    assert problems(record, "MinEvent")


def test_wrong_ontology_identifier_reaches_the_schema_check(events):
    cell_term = {"source": "UBERON", "source_id": "UBERON_0004811", "term": "anatomical cluster"}
    record = convert_event({**events["100"], "cell_term": cell_term})
    assert record["cell_term"]["id"] == "UBERON_0004811"
    assert problems(record, "MinEvent")


def test_term_without_identifier_fails_the_schema_check(events):
    record = convert_event({**events["100"], "cell_term": {"source": "CL", "term": "hepatocyte"}})
    assert problems(record, "MinEvent")


# ---------------------------------------------------------------------------
# YAML output
# ---------------------------------------------------------------------------

def test_yaml_round_trips_and_keeps_paragraphs_as_a_block(events):
    event = {**events["200"], "description": "<p>One.</p><p>Two.</p>"}
    text = event_to_yaml(event)
    assert "description: |-\n  One.\n\n  Two.\n" in text
    assert yaml.safe_load(text) == convert_event(event)
    long_line = "word " * 40
    folded = event_to_yaml({**events["200"], "description": long_line})
    assert "description: >-\n  word word" in folded
    assert yaml.safe_load(folded)["description"] == long_line.strip()
    assert text.startswith("id: 200\ntitle: Increased, apoptosis\n")


def test_write_event_records(events, tmp_path):
    written = write_event_records(events, ["100", 300], tmp_path / "key_events")
    assert [path.name for path in written] == ["KE-100.yml", "KE-300.yml"]
    assert yaml.safe_load(written[0].read_text(encoding="utf-8"))["id"] == 100


def test_write_event_records_names_unknown_ids_and_writes_nothing(events, tmp_path):
    with pytest.raises(KeyError, match="999"):
        write_event_records(events, ["100", "999"], tmp_path)
    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------------
# convert-prod-key-event-to-emod-yml
# ---------------------------------------------------------------------------

DATE = "12-20-2026"


@pytest.fixture
def data_dir(tmp_path, monkeypatch, events):
    monkeypatch.setattr(paths, "_data_dir_override", None)
    monkeypatch.setattr(cli, "collect_entity_with_cache", lambda **kwargs: events)
    return tmp_path


def invoke(data_dir, *args):
    return runner.invoke(
        cli.app, ["--data-dir", str(data_dir), "convert-prod-key-event-to-emod-yml", "--date", DATE, *args]
    )


def test_command_converts_every_event_by_default(data_dir):
    result = invoke(data_dir)
    assert result.exit_code == 0, result.output
    out = data_dir / "outputs" / "emod_yml" / DATE / "key_events"
    assert sorted(path.name for path in out.iterdir()) == ["KE-100.yml", "KE-200.yml", "KE-300.yml"]


def test_command_converts_only_the_ids_asked_for(data_dir):
    result = invoke(data_dir, "--ke-ids", "200")
    assert result.exit_code == 0, result.output
    out = data_dir / "outputs" / "emod_yml" / DATE / "key_events"
    assert [path.name for path in out.iterdir()] == ["KE-200.yml"]


def test_command_fails_on_an_unknown_id(data_dir):
    result = invoke(data_dir, "--ke-ids", "200,999")
    assert result.exit_code == 1
    assert "999" in result.output
