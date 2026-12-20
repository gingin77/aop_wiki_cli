"""Convert Key Events from the production AOP-Wiki into AOP EMOD YAML records.

Each Key Event in the events cache (``outputs/cache/<MM-DD-YYYY>/all_events_<MM-DD-YYYY>.json``,
written from one AOP-Wiki XML export) becomes one YAML file in the shape of an
``Event`` in the linkml-aop schema (EHS-Data-Standards/linkml-aop, v0.3.0).

The conversion only reshapes a record. It does not check it: whether a record
reaches the schema's minimal level (``MinEvent``) or its EMOD level (``Event``)
is decided by linkml-aop. A Key Event with no measurement text is still
converted, and fails the minimal level there.

What is converted:

==================================  ==================================
Events cache                        Event record
==================================  ==================================
ke_id                               id (integer)
title                               title
short_name                          short_name
level_of_biological_organization    level_of_biological_organization
cell_term (source_id, term)         cell_term (id, label)
organ_term (source_id, term)        organ_term (id, label)
description (HTML)                  description (plain text)
measurement_method (HTML)           measurement_method (plain text)
completion_score.percent            completion_score
integration_score                   integration_score
aop_count                           aop_count
aop_ids                             aop_ids (integers)
summary_oecd_statuses               summary_oecd_statuses
summary_licenses                    summary_licenses
==================================  ==================================

The last four are the properties the parser derives from the AOPs a Key Event is
part of. They are copied as they are; nothing about them is worked out here or
in linkml-aop.

Two fields are added that the events cache does not hold, both from linkml-aop:

- ``lobo_screening``: the result of linkml-aop's Event level check on the
  converted record, a keyword screen of the level of biological organization
  against the description (``linkml_aop.checks.event_level.screen_level``).
- ``quality_score``: the score linkml-aop gives the converted record against the
  quality criteria in the schema (``linkml_aop.checks.quality``). The completion and integration scores
are the CLI's own, computed from the raw AOP-Wiki data.

A field that is empty in the wiki is left out of the record rather than written
blank, because the schema checks that a field is present, not that it has
content. An ontology identifier is written as the wiki gives it, so a wrong one
(``UBERON_0004811`` as a cell term) reaches the schema's check unchanged.

What is not converted yet:

- event components (``ecs``): the schema's EventComponent needs an id, and the
  wiki has none for the combination of process, object and action;
- domain of applicability (sex, life stage, taxon and its free text) and
  references, which the schema is to attach to an Observation.
"""

import json
from pathlib import Path

import yaml

from linkml_aop.checks.event_level import screen_level
from linkml_aop.checks.quality import score_event

from aop_wiki_cli.utilities.html_text import html_to_text

# Events cache key -> Event attribute, for the location terms.
LOCATION_TERMS = ("cell_term", "organ_term")
# Events cache key -> Event attribute, for the wiki's HTML fields.
TEXT_FIELDS = ("description", "measurement_method")
WIDTH = 88


class _RecordDumper(yaml.SafeDumper):
    """Writes text as a block: literal when it has paragraphs, folded when it is one long line."""


def _represent_str(dumper, value):
    if "\n" in value:
        style = "|"
    elif len(value) > WIDTH:
        style = ">"
    else:
        style = None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_RecordDumper.add_representer(str, _represent_str)


def _clean(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def convert_location_term(term: dict | None) -> dict | None:
    """A cell or organ term as the schema's ontology term: ``id`` and ``label``.

    Returns None when the Key Event has no such term. A term with a label but no
    identifier (an events cache written before the parser kept ``source_id``) is
    returned with the label alone, so it fails the schema's check rather than
    disappearing.
    """
    term = term or {}
    converted = {}
    if _clean(term.get("source_id")):
        converted["id"] = _clean(term["source_id"])
    if _clean(term.get("term")):
        converted["label"] = _clean(term["term"])
    return converted or None


def convert_event(event: dict, screened_on: str | None = None) -> dict:
    """One Key Event from the events cache, in the shape of a linkml-aop Event.

    ``screened_on`` is the date to record on the level screening result; it is
    left off when not given.
    """
    record = {"id": int(event["ke_id"])}

    for key in ("title", "short_name", "level_of_biological_organization"):
        value = _clean(event.get(key))
        if value:
            record[key] = value

    for key in LOCATION_TERMS:
        term = convert_location_term(event.get(key))
        if term:
            record[key] = term

    for key in TEXT_FIELDS:
        text = html_to_text(event.get(key))
        if text:
            record[key] = text

    percent = (event.get("completion_score") or {}).get("percent")
    if percent is not None:
        record["completion_score"] = float(percent)
    if event.get("integration_score") is not None:
        record["integration_score"] = float(event["integration_score"])

    record.update(convert_aop_derived_properties(event))

    record["lobo_screening"] = screen_level(record, screened_on=screened_on)
    record["quality_score"] = score_event(record)["score"]
    return record


def convert_aop_derived_properties(event: dict) -> dict:
    """The properties the parser derived from a Key Event's AOPs, copied across.

    The schema's fields mirror the events cache, so this only tidies: AOP ids
    become integers, blank statuses and empty lists are left out, and licenses
    are sorted so the same Event always writes the same file. A cache entry
    without these properties yields nothing.
    """
    derived = {}
    if event.get("aop_count") is not None:
        derived["aop_count"] = int(event["aop_count"])
    if event.get("aop_ids"):
        derived["aop_ids"] = [int(aop_id) for aop_id in event["aop_ids"]]
    for key, list_field in (("summary_oecd_statuses", "statuses"), ("summary_licenses", "licenses")):
        summary = dict(event.get(key) or {})
        if not summary:
            continue
        values = [value for value in summary.pop(list_field, None) or [] if _clean(value)]
        if values:
            summary = {list_field: sorted(values) if list_field == "licenses" else values, **summary}
        derived[key] = summary
    return derived


def event_to_yaml(event: dict, screened_on: str | None = None) -> str:
    """The converted Key Event as YAML text."""
    return yaml.dump(
        convert_event(event, screened_on=screened_on),
        Dumper=_RecordDumper,
        sort_keys=False,
        allow_unicode=True,
        width=WIDTH,
    )


def write_event_records(events: dict, ke_ids, output_dir, screened_on: str | None = None) -> list[Path]:
    """Write ``KE-<id>.yml`` under output_dir for each id in ke_ids.

    ``screened_on`` is recorded as the date of each level screening result.

    Raises KeyError naming the ids that are not in the events cache; nothing is
    written in that case.
    """
    ke_ids = [str(ke_id) for ke_id in ke_ids]
    missing = [ke_id for ke_id in ke_ids if ke_id not in events]
    if missing:
        raise KeyError(f"Key Event id(s) not in the events cache: {', '.join(missing)}")

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for ke_id in ke_ids:
        path = output_dir / f"KE-{ke_id}.yml"
        path.write_text(event_to_yaml(events[ke_id], screened_on=screened_on), encoding="utf-8")
        written.append(path)
    return written


def load_events(events_json) -> dict:
    """The events cache as a dictionary keyed by Key Event id."""
    return json.loads(Path(events_json).read_text(encoding="utf-8"))
