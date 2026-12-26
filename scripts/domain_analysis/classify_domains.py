"""Domain analysis of AOP-Wiki: organ systems and toxicity types.

Step 1 isolates every AOP and Key Event from the AOP-Wiki XML export with the
library's own parsers (``collect_aops_from_xml`` / ``collect_events_from_xml``).
Step 2 classifies each one on two axes using the keyword rules in
``domain_taxonomy.py``:

* organ system (liver, nervous system, immune system, ...)
* toxicity type (hepatotoxicity, neurotoxicity, immunotoxicity, carcinogenicity,
  acute toxicity / lethality, ...)

A record can carry several labels on each axis. Every label is written with the
evidence that produced it, so a classification can be traced back to a rule.

Key Events are classified from:
    title + short name, the structured organ term and cell term, the event
    components (biological process / object), the level of biological
    organization (Population -> ecotoxicity) and the taxonomic applicability.

AOPs are classified from:
    the AOP title + short name, and the classifications of the AOP's adverse
    outcome Key Events. These give the *primary* labels. Labels that only come
    from the AOP's other Key Events (MIEs and intermediate KEs) are reported
    separately as *supporting* labels. An AOP with no primary label on an axis
    falls back to the label(s) carried by the largest number of its Key Events.

Run from a clone::

    uv run python scripts/domain_analysis/classify_domains.py
    uv run python scripts/domain_analysis/classify_domains.py --date 12-26-2026 \
        --output-dir outputs_for_vc/domain_analysis/12-26-2026
"""
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Optional

import typer

import aop_wiki_cli.cli  # noqa: F401  (imports the subpackages in a cycle-safe order)
from aop_wiki_cli.parsers import (
    collect_aops_from_xml,
    collect_entity_with_cache,
    collect_events_from_xml,
)
from aop_wiki_cli.paths import cache_root, ensure_dir, outputs_dir, set_data_dir
from aop_wiki_cli.utilities import get_dated_cache_dir

sys.path.insert(0, str(Path(__file__).resolve().parent))
from domain_taxonomy import (  # noqa: E402
    ECOTOX_TAXA,
    ORGAN_SYSTEM_RULES,
    ORGAN_SYSTEM_TO_TOXICITY_TYPE,
    TOXICITY_TYPE_RULES,
    UNCLASSIFIED_ORGAN_SYSTEM,
    UNCLASSIFIED_TOXICITY_TYPE,
)

ECOTOX = "Ecotoxicity / population-level effects"
CELL_STRESS = "Cytotoxicity / cellular stress / proliferation (non-organ-specific mechanism)"
MAMMAL_TAXA = ["human", "homo", "mouse", "mice", "mus ", "rat", "rodent", "mammal", "dog",
               "monkey", "macaca", "rabbit", "guinea pig", "hamster", "pig", "sus ", "cow",
               "cattle", "cat", "vertebrate"]

app = typer.Typer(add_completion=False)


# --------------------------------------------------------------------------
# Rule matching
# --------------------------------------------------------------------------

def compile_rules(rules):
    """{label: [fragment]} -> {label: [(fragment, compiled regex)]}."""
    compiled = {}
    for label, fragments in rules.items():
        compiled[label] = []
        for fragment in fragments:
            case_sensitive = fragment.startswith("cs:")
            body = fragment[3:] if case_sensitive else fragment
            flags = 0 if case_sensitive else re.IGNORECASE
            # Left word boundary on ASCII letters only, so a Greek letter or a
            # digit next to the term does not block the match.
            compiled[label].append((body, re.compile(r"(?<![A-Za-z])(?:" + body + ")", flags)))
    return compiled


ORGAN_RULES = compile_rules(ORGAN_SYSTEM_RULES)
TOX_RULES = compile_rules(TOXICITY_TYPE_RULES)


def match_rules(text, compiled_rules):
    """Return {label: matched text} for every label with a rule that fires."""
    hits = {}
    if not text:
        return hits
    for label, patterns in compiled_rules.items():
        for _, regex in patterns:
            found = regex.search(text)
            if found:
                hits[label] = found.group(0)
                break
    return hits


def ecological_taxa(taxonomy_terms):
    """Names of non-mammalian taxa, only when no mammalian taxon is listed."""
    names = [(t.get("title") or "").lower() for t in taxonomy_terms or []]
    if any(m in name for name in names for m in MAMMAL_TAXA):
        return []
    return [name for name in names if any(taxon in name for taxon in ECOTOX_TAXA)]


class Labels:
    """Labels on both axes for one record, each with its list of evidence."""

    def __init__(self):
        self.organ = defaultdict(list)
        self.tox = defaultdict(list)

    def add_text(self, text, source):
        for label, matched in match_rules(text, ORGAN_RULES).items():
            self.organ[label].append(f"{source}:'{matched}'")
        for label, matched in match_rules(text, TOX_RULES).items():
            self.tox[label].append(f"{source}:'{matched}'")

    def finish(self):
        """Derive the organ-directed toxicity type from each organ system."""
        for organ_label, evidence in self.organ.items():
            self.tox[ORGAN_SYSTEM_TO_TOXICITY_TYPE[organ_label]].extend(evidence)
        return self


# --------------------------------------------------------------------------
# Key Events
# --------------------------------------------------------------------------

def classify_event(event):
    labels = Labels()
    labels.add_text(" | ".join(filter(None, [event.get("title"), event.get("short_name")])), "title")
    for field in ("organ_term", "cell_term"):
        term = (event.get(field) or {}).get("term")
        labels.add_text(term, field)
    for component in event.get("ecs") or []:
        for part in ("biological_process", "biological_object"):
            labels.add_text((component.get(part) or {}).get("term"), f"event_component_{part.split('_')[1]}")
    if event.get("level_of_biological_organization") == "Population":
        labels.tox[ECOTOX].append("level:Population")
    eco_taxa = ecological_taxa(event.get("taxonomy_terms"))
    if eco_taxa:
        labels.tox[ECOTOX].append("taxonomy:" + ",".join(sorted(set(eco_taxa))[:3]))
    return labels.finish()


# --------------------------------------------------------------------------
# AOPs
# --------------------------------------------------------------------------

def majority_labels(counter, exclude=()):
    """Label(s) carried by the largest number of an AOP's Key Events."""
    candidates = {k: v for k, v in counter.items() if k not in exclude} or dict(counter)
    if not candidates:
        return {}
    top = max(candidates.values())
    return {k: v for k, v in candidates.items() if v == top}


def classify_aop(aop, event_labels):
    primary = Labels()
    primary.add_text(" | ".join(filter(None, [aop.get("title"), aop.get("short_name")])), "aop_title")
    eco_taxa = ecological_taxa(aop.get("taxonomy_applicability"))
    if eco_taxa:
        primary.tox[ECOTOX].append("taxonomy:" + ",".join(sorted(set(eco_taxa))[:3]))
    primary.finish()

    ao_ids = set(aop.get("ao_ids") or [])
    event_ids = [ke for ke in aop.get("event_ids") or [] if ke in event_labels]
    organ_counts, tox_counts = Counter(), Counter()
    for ke_id in event_ids:
        ke = event_labels[ke_id]
        organ_counts.update(ke.organ.keys())
        tox_counts.update(ke.tox.keys())
        if ke_id in ao_ids:
            for label in ke.organ:
                primary.organ[label].append(f"AO KE {ke_id}")
            for label in ke.tox:
                primary.tox[label].append(f"AO KE {ke_id}")

    n = len(event_ids)
    if not primary.organ:
        for label, count in majority_labels(organ_counts).items():
            primary.organ[label].append(f"KE majority ({count}/{n} KEs)")
            primary.tox[ORGAN_SYSTEM_TO_TOXICITY_TYPE[label]].append(f"KE majority ({count}/{n} KEs)")
    if not primary.tox:
        for label, count in majority_labels(tox_counts, exclude=(CELL_STRESS,)).items():
            primary.tox[label].append(f"KE majority ({count}/{n} KEs)")

    supporting_organ = {k: f"{v}/{n} KEs" for k, v in organ_counts.items() if k not in primary.organ}
    supporting_tox = {k: f"{v}/{n} KEs" for k, v in tox_counts.items() if k not in primary.tox}
    return primary, supporting_organ, supporting_tox


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------

def id_sort_key(record_id):
    return int(record_id) if str(record_id).isdigit() else 10**9


def evidence_string(label_dict):
    return " || ".join(f"{label} <- {'; '.join(dict.fromkeys(ev))}" for label, ev in sorted(label_dict.items()))


def build_groupings(rows, organ_order, tox_order):
    """{axis: {label: [{id, title}]}} with labels in taxonomy order."""
    groupings = {"by_organ_system": {label: [] for label in organ_order},
                 "by_toxicity_type": {label: [] for label in tox_order}}
    for row in rows:
        entry = {"id": row["id"], "title": row["title"]}
        for label in row["organ_systems"]:
            groupings["by_organ_system"][label].append(entry)
        for label in row["toxicity_types"]:
            groupings["by_toxicity_type"][label].append(entry)
    return groupings


def write_groupings_markdown(path, heading, id_prefix, groupings, total):
    lines = [f"# {heading}", "",
             f"{total} records. A record appears under every label it carries, so group sizes sum to more than the total.", ""]
    for axis, axis_title in (("by_toxicity_type", "By toxicity type"), ("by_organ_system", "By organ system")):
        lines += [f"## {axis_title}", ""]
        for label, entries in groupings[axis].items():
            lines += [f"### {label} ({len(entries)})", ""]
            lines += [f"- {id_prefix} {e['id']}: {e['title']}" for e in entries] or ["- (none)"]
            lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def write_csv(path, rows, columns):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({c: "; ".join(row[c]) if isinstance(row[c], list) else row[c] for c in columns})


@app.command()
def main(
    date_str: Optional[str] = typer.Option(None, "--date", help="Cache date MM-DD-YYYY (default: today)"),
    data_dir: Optional[Path] = typer.Option(None, "--data-dir", help="Where the XML and caches are kept"),
    output_dir: Optional[Path] = typer.Option(None, "--output-dir", help="Default: <data-dir>/outputs/domain_analysis/<date>"),
    force_refresh: bool = typer.Option(False, "--force-refresh", help="Re-parse the XML instead of using the cache"),
):
    if data_dir:
        set_data_dir(data_dir)
    work_date = datetime.strptime(date_str, "%m-%d-%Y").date() if date_str else date.today()
    stamp = work_date.strftime("%m-%d-%Y")
    out = ensure_dir(output_dir or outputs_dir("domain_analysis", stamp))

    # Step 1: isolate AOPs and Key Events with the repository's parsers.
    cache_dir = get_dated_cache_dir(cache_root(), work_date)
    aops = collect_entity_with_cache("aops", collect_aops_from_xml, work_date, cache_dir, force_refresh)
    events = collect_entity_with_cache("events", collect_events_from_xml, work_date, cache_dir, force_refresh)

    organ_order = list(ORGAN_SYSTEM_RULES) + [UNCLASSIFIED_ORGAN_SYSTEM]
    tox_order = (list(ORGAN_SYSTEM_TO_TOXICITY_TYPE.values()) + list(TOXICITY_TYPE_RULES)
                 + [UNCLASSIFIED_TOXICITY_TYPE])

    def ordered(labels, order, fallback):
        return [label for label in order if label in labels] or [fallback]

    # Step 2a: classify Key Events.
    event_labels = {ke_id: classify_event(event) for ke_id, event in events.items()}
    ke_rows = []
    for ke_id in sorted(events, key=id_sort_key):
        event, labels = events[ke_id], event_labels[ke_id]
        ke_rows.append({
            "id": ke_id,
            "title": (event.get("title") or "").strip(),
            "level_of_biological_organization": event.get("level_of_biological_organization") or "",
            "aop_ids": sorted(event.get("aop_ids") or [], key=id_sort_key),
            "organ_systems": ordered(labels.organ, organ_order, UNCLASSIFIED_ORGAN_SYSTEM),
            "toxicity_types": ordered(labels.tox, tox_order, UNCLASSIFIED_TOXICITY_TYPE),
            "organ_system_evidence": evidence_string(labels.organ),
            "toxicity_type_evidence": evidence_string(labels.tox),
        })

    # Step 2b: classify AOPs.
    aop_rows = []
    for aop_id in sorted(aops, key=id_sort_key):
        aop = aops[aop_id]
        primary, supporting_organ, supporting_tox = classify_aop(aop, event_labels)
        aop_rows.append({
            "id": aop_id,
            "title": (aop.get("title") or "").strip(),
            "oecd_status": aop.get("oecd_status") or "",
            "num_key_events": len(aop.get("event_ids") or []),
            "adverse_outcome_ke_ids": sorted(aop.get("ao_ids") or [], key=id_sort_key),
            "organ_systems": ordered(primary.organ, organ_order, UNCLASSIFIED_ORGAN_SYSTEM),
            "toxicity_types": ordered(primary.tox, tox_order, UNCLASSIFIED_TOXICITY_TYPE),
            "supporting_organ_systems": [f"{k} ({supporting_organ[k]})" for k in organ_order if k in supporting_organ],
            "supporting_toxicity_types": [f"{k} ({supporting_tox[k]})" for k in tox_order if k in supporting_tox],
            "organ_system_evidence": evidence_string(primary.organ),
            "toxicity_type_evidence": evidence_string(primary.tox),
        })

    # Step 3: write classifications, groupings and a summary.
    write_csv(out / f"ke_classifications_{stamp}.csv", ke_rows,
              ["id", "title", "level_of_biological_organization", "aop_ids", "organ_systems",
               "toxicity_types", "organ_system_evidence", "toxicity_type_evidence"])
    write_csv(out / f"aop_classifications_{stamp}.csv", aop_rows,
              ["id", "title", "oecd_status", "num_key_events", "adverse_outcome_ke_ids",
               "organ_systems", "toxicity_types", "supporting_organ_systems",
               "supporting_toxicity_types", "organ_system_evidence", "toxicity_type_evidence"])

    ke_groups = build_groupings(ke_rows, organ_order, tox_order)
    aop_groups = build_groupings(aop_rows, organ_order, tox_order)
    (out / f"ke_groupings_{stamp}.json").write_text(json.dumps(ke_groups, indent=2, ensure_ascii=False), encoding="utf-8")
    (out / f"aop_groupings_{stamp}.json").write_text(json.dumps(aop_groups, indent=2, ensure_ascii=False), encoding="utf-8")
    write_groupings_markdown(out / f"ke_groupings_{stamp}.md", "Key Event groupings by domain", "KE", ke_groups, len(ke_rows))
    write_groupings_markdown(out / f"aop_groupings_{stamp}.md", "AOP groupings by domain", "AOP", aop_groups, len(aop_rows))

    summary = [f"# AOP-Wiki domain analysis ({stamp})", "",
               f"Source: AOP-Wiki XML export, parsed {stamp}. {len(aop_rows)} AOPs, {len(ke_rows)} Key Events.",
               "A record can carry several labels, so columns sum to more than the totals.", ""]
    for axis, title, order in (("by_toxicity_type", "Toxicity type", tox_order),
                               ("by_organ_system", "Organ system", organ_order)):
        summary += [f"## {title}", "", f"| {title} | AOPs | % of AOPs | Key Events | % of KEs |", "|---|---:|---:|---:|---:|"]
        for label in order:
            a, k = len(aop_groups[axis][label]), len(ke_groups[axis][label])
            summary.append(f"| {label} | {a} | {100 * a / len(aop_rows):.1f} | {k} | {100 * k / len(ke_rows):.1f} |")
        summary.append("")
    (out / f"domain_summary_{stamp}.md").write_text("\n".join(summary), encoding="utf-8")

    typer.echo("\n".join(summary))
    typer.echo(f"Outputs written to {out}")


if __name__ == "__main__":
    app()
