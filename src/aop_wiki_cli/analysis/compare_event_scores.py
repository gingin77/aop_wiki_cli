"""Compare the scores a Key Event gets on each side of the conversion.

Three scores, all percentages, for the same Key Event:

- completion score: how many of the Event's fields are filled, computed by this
  package on the events cache (``completion_score.percent``).
- integration score: this package's ranking score, as a percentage of its
  bounded criteria, so without the count of AOPs
  (``percent_i_score_sans_aop_count``).
- quality score: what linkml-aop gives the Event once it is converted to the
  schema's shape (``linkml_aop.checks.quality``), from criteria written in the
  schema.

The first two are read from the events cache (the JSON) as they are. The third
is read from the Key Event's generated YAML record, ``KE-<id>.yml``, when a
directory of them is given and holds one for that Event; otherwise it is
computed on the converted record, exactly as ``convert-prod-key-event-to-emod-yml``
would write it. The ``quality_source`` column says which. Nothing in the JSON is
rescored here.
"""
from __future__ import annotations

from pathlib import Path
from statistics import correlation, mean

import yaml

from aop_wiki_cli.data_export.convert_prod_key_event_to_emod_yml import convert_event

REPORT_COLUMNS = [
    "ke_id",
    "title",
    "completion_percent",
    "integration_percent",
    "integration_score",
    "quality_score",
    "quality_source",
    "quality_minus_completion",
    "quality_minus_integration",
]

# A difference of this many percentage points or more counts as far apart
FAR_APART = 25


def quality_score_from_yaml(ke_id: str, yml_dir) -> float | None:
    """The quality score written in ``KE-<id>.yml`` under yml_dir, or None.

    None when no directory is given, the Event has no file there, or its file
    has no quality score.
    """
    if yml_dir is None:
        return None
    path = Path(yml_dir) / f"KE-{ke_id}.yml"
    if not path.is_file():
        return None
    score = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("quality_score")
    return None if score is None else float(score)


def compare_event(ke_id: str, event: dict, yml_dir=None) -> dict:
    """One Key Event's three scores and the differences between them."""
    completion = float((event.get("completion_score") or {}).get("percent") or 0)
    integration = float(event.get("percent_i_score_sans_aop_count") or 0)
    quality = quality_score_from_yaml(ke_id, yml_dir)
    source = "yml"
    if quality is None:
        quality, source = float(convert_event(event)["quality_score"]), "converted"
    return {
        "ke_id": str(ke_id),
        "title": event.get("title"),
        "completion_percent": round(completion, 1),
        "integration_percent": round(integration, 1),
        "integration_score": event.get("integration_score"),
        "quality_score": quality,
        "quality_source": source,
        "quality_minus_completion": round(quality - completion, 1),
        "quality_minus_integration": round(quality - integration, 1),
    }


def _agreement(rows: list[dict], other: str, difference: str) -> dict:
    quality = [row["quality_score"] for row in rows]
    values = [row[other] for row in rows]
    varies = len(rows) > 1 and len(set(quality)) > 1 and len(set(values)) > 1
    return {
        "mean": round(mean(values), 1),
        "mean_difference": round(mean(row[difference] for row in rows), 1),
        "correlation": round(correlation(quality, values), 2) if varies else None,
        "far_apart": sum(1 for row in rows if abs(row[difference]) >= FAR_APART),
    }


def compare_event_scores(events: dict, ke_ids=None, yml_dir=None) -> dict:
    """Compare the scores of the given Key Events, or of every one.

    ``yml_dir`` is a directory of generated ``KE-<id>.yml`` records to read the
    quality score from; an Event with no record there is converted instead.

    Returns ``{"rows", "summary"}``. ``rows`` has one entry per Key Event, widest
    gap between quality and integration first. ``summary`` gives, for the
    completion and the integration score, its mean, the mean difference from the
    quality score, their correlation (None when it cannot be computed) and how
    many Events are ``FAR_APART`` or more.

    Raises KeyError naming ids that are not in the events cache.
    """
    ids = [str(ke_id) for ke_id in ke_ids] if ke_ids else list(events)
    missing = [ke_id for ke_id in ids if ke_id not in events]
    if missing:
        raise KeyError(f"Key Event id(s) not in the events cache: {', '.join(missing)}")

    rows = [compare_event(ke_id, events[ke_id], yml_dir) for ke_id in ids]
    rows.sort(key=lambda row: -abs(row["quality_minus_integration"]))
    summary = {
        "events": len(rows),
        "quality_from_yml": sum(1 for row in rows if row["quality_source"] == "yml"),
        "far_apart_threshold": FAR_APART,
    }
    if rows:
        summary["quality_mean"] = round(mean(row["quality_score"] for row in rows), 1)
        summary["completion"] = _agreement(rows, "completion_percent", "quality_minus_completion")
        summary["integration"] = _agreement(rows, "integration_percent", "quality_minus_integration")
    return {"rows": rows, "summary": summary}
