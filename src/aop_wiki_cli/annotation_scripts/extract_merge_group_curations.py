#!/usr/bin/env python3
"""Extract manual merge-group curations from a reviewed stable-groups workbook.

define_stable_ke_groups.py produces the review workbook; the curator adds
verdict/comment columns in Excel. This script reads the curated copy back and
writes the curation work in machine-readable form: one JSON (keyed records
with provenance metadata) and one flat CSV, into the curation round's
folder, outputs_for_vc/ke_merge_resolution/<workbook date>/, where the
resolution stage then writes beside them. inputs/manual_curations holds
only the hand-edited workbook.

Scope: the merge tabs only for now (merge_stable_groups has an approval
column; merge_unstable_groups has a recommendation and a comment column).
Comments are captured verbatim. For partial verdicts, a conservative
clause-level parser (recommend_partial_subset) reads the subset decision
out of the comment — which members merge, which are excluded — and
apply_partial_recommendations rewrites set_id/member_ids to the recommended
subset, keeping the workbook row as original_set_id. A comment the parser
cannot resolve unambiguously leaves the set untouched; replacements and any
other free-text intent are not parsed.

Verdicts are normalized to a controlled set (yes, partial, unsure, no,
skip — out of the curation's scope, e.g. plant AOPs in an animal-focused
effort),
with the original cell text preserved in verdict_raw — "execute LLM content
compare" normalizes to unsure, its intent staying legible in the raw text.
An unrecognized verdict is kept raw with verdict null and a warning. Output
records are grouped by verdict first (in that review order, uncurated last)
and by set_id (numerically) within each verdict.

Usage:
    uv run python -m aop_wiki_cli.annotation_scripts.extract_merge_group_curations
    uv run python -m aop_wiki_cli.annotation_scripts.extract_merge_group_curations \\
        --workbook inputs/manual_curations/LLM-based_Event_Groups_with_curations_11-28-26_v2.xlsx
"""

import argparse
import csv
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import load_workbook

from aop_wiki_cli.annotation_scripts.analyze_unsure_merge_sets import analyze_unsure_sets
from aop_wiki_cli.annotation_scripts.define_stable_ke_groups import DEFAULT_FILES as DEFAULT_RUN_FILES
from aop_wiki_cli.annotation_scripts.store import (
    aops_cache_file,
    find_cache_file,
    kers_cache_file,
)

DEFAULT_WORKBOOK = Path(
    "inputs/manual_curations/LLM-based_Event_Groups_with_curations_11-28-26_v2.xlsx")

# sheet -> (verdict column header, comment column header or None)
CURATION_COLUMNS = {
    "merge_stable_groups": ("approved by Ginnie", None),
    "merge_unstable_groups": ("Manual Merge Recommendation", "Curation Comment from Ginnie"),
}

# Normalized controlled vocabulary; keys are casefolded cell text.
VERDICT_MAP = {
    "yes": "yes",
    "no": "no",
    "unsure": "unsure",
    "partial": "partial",
    "skip": "skip",
    "execute llm content compare": "unsure",
}

# Review order for the primary grouping of the outputs; uncurated/unrecognized
# records sort last under "uncurated".
VERDICT_ORDER = ["yes", "partial", "unsure", "no", "skip", "uncurated"]


def _verdict_bucket(record: dict) -> str:
    return record["verdict"] or "uncurated"


def _set_sort_key(record: dict):
    return [int(i) if i.isdigit() else float("inf") for i in record["member_ids"]]


def sort_curations(curations: list[dict]) -> list[dict]:
    """Primary grouping by verdict (VERDICT_ORDER), then by set_id numerically."""
    return sorted(curations,
                  key=lambda r: (VERDICT_ORDER.index(_verdict_bucket(r)), _set_sort_key(r)))

# Leading columns are the review reading order: verdict, which group, what
# the curator said, which events; the remaining columns are supporting detail.
# group_keys holds the LLM-assigned group names where the workbook records
# them (the stable tab's per-run key columns); names drift between runs, so
# set_id stays the durable identifier and unstable rows have no keys.
CSV_COLUMNS = ["verdict", "set_id", "original_set_id", "duplicate", "comment",
               "events", "group_keys", "verdict_raw", "sheet", "size"]


_ID_RE = re.compile(r"\b\d{1,5}\b")  # membership check filters non-id numbers
# Clause-level cues for partial-verdict comments. A clause naming member ids
# with an affirmative cue includes them in the recommendation; a clause with
# a negating cue excludes them.
_AFFIRM_RE = re.compile(r"can be merged|comfortable merging|merging|merge|look the same|the same", re.I)
# Contracted and modal negations are listed explicitly: "cannot be merged"
# contains the affirmative cue "merge", so missing the negation would read
# it as a recommendation — the opposite of the curator's intent.
_NEGATE_RE = re.compile(
    r"\bnot\b|\bcannot\b|n't\b|n’t\b|\bnever\b|\bno longer\b"
    r"|\bexclud|\bopposite\b|\bnarrower\b", re.I)
_CLAUSE_SPLIT = re.compile(r"[;.]|,|\bbut\b|\band\b", re.I)


def _sorted_ids(ids) -> list[str]:
    return sorted(ids, key=lambda x: (int(x) if x.isdigit() else float("inf"), x))


def recommend_partial_subset(member_ids: list[str], comment: str | None) -> dict | None:
    """Derive the recommended subset a partial-verdict comment describes.

    Conservative by design: returns {"recommended": [...], "excluded": [...]}
    only when the clauses resolve every member into exactly one of the two
    sides and at least two members remain; anything ambiguous returns None
    and the caller keeps the original set untouched.
    """
    if not comment:
        return None
    members = set(member_ids)
    include: set[str] = set()
    exclude: set[str] = set()
    for clause in _CLAUSE_SPLIT.split(comment):
        ids = {m for m in _ID_RE.findall(clause) if m in members}
        if not ids:
            continue
        if _NEGATE_RE.search(clause):
            exclude |= ids
        elif _AFFIRM_RE.search(clause):
            include |= ids
    if include & exclude:
        return None
    if include and not exclude:
        exclude = members - include
    elif exclude and not include:
        include = members - exclude
    if not include or not exclude or include | exclude != members or len(include) < 2:
        return None
    return {"recommended": _sorted_ids(include), "excluded": _sorted_ids(exclude)}


def apply_partial_recommendations(curations: list[dict]) -> None:
    """For partial verdicts, replace set_id/members with the comment's
    recommended subset, keeping the original under original_set_id and the
    dropped members under excluded_member_ids. Unparseable comments leave
    the record untouched, with a warning."""
    for rec in curations:
        if rec["verdict"] != "partial":
            continue
        parsed = recommend_partial_subset(rec["member_ids"], rec["comment"])
        if parsed is None:
            print(f"  ! partial {rec['set_id']}: could not derive a recommended "
                  f"subset from the comment — set_id left unchanged")
            continue
        rec["original_set_id"] = rec["set_id"]
        rec["excluded_member_ids"] = parsed["excluded"]
        rec["member_ids"] = parsed["recommended"]
        rec["set_id"] = "+".join(parsed["recommended"])
        rec["size"] = len(parsed["recommended"])
        rec["events"] = {i: rec["events"].get(i, "") for i in parsed["recommended"]}
        print(f"  partial {rec['original_set_id']} -> recommended {rec['set_id']} "
              f"(excluded {', '.join(parsed['excluded'])})")


def flag_duplicate_recommendations(curations: list[dict]) -> int:
    """Flag a partial whose (possibly rewritten) set matches a yes row.

    The yes row is authoritative; the partial stays in the output for
    provenance — it is an independent curation act that reached the same
    set — but carries duplicate_of so consumers know not to count it twice.
    Returns the number of rows flagged.
    """
    yes_sets = {r["set_id"] for r in curations if r["verdict"] == "yes"}
    flagged = 0
    for rec in curations:
        if rec["verdict"] == "partial" and rec["set_id"] in yes_sets:
            rec["duplicate_of"] = {"set_id": rec["set_id"], "verdict": "yes"}
            flagged += 1
            print(f"  partial {rec.get('original_set_id', rec['set_id'])}: recommended "
                  f"{rec['set_id']} duplicates an authoritative yes row — flagged")
    return flagged


def normalize_verdict(raw) -> tuple[str | None, str | None]:
    """Return (normalized, raw_text). Unknown wording normalizes to None."""
    if raw is None or str(raw).strip() == "":
        return None, None
    text = str(raw).strip()
    return VERDICT_MAP.get(text.casefold()), text


def parse_events_cell(cell) -> dict[str, str]:
    """The generated 'events' cell holds one 'id: title' line per member."""
    events: dict[str, str] = {}
    for line in str(cell or "").splitlines():
        ke_id, sep, title = line.partition(": ")
        if sep:
            events[ke_id.strip()] = title.strip()
    return events


def _column_index(header_row, wanted: str, sheet: str) -> int:
    for idx, value in enumerate(header_row):
        if value is not None and str(value).strip() == wanted:
            return idx
    present = [str(v) for v in header_row if v is not None]
    sys.exit(f"Error: column {wanted!r} not found in sheet {sheet!r}. "
             f"Headers present: {present}")


def _cell(row: tuple, idx: int):
    """Row cell by index; None past the end (read-only rows are ragged when
    trailing cells are empty)."""
    return row[idx] if idx < len(row) else None


def extract_sheet(ws, sheet: str, verdict_col: str, comment_col: str | None) -> list[dict]:
    header = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1, values_only=False))]
    i_set = _column_index(header, "set_id", sheet)
    i_verdict = _column_index(header, verdict_col, sheet)
    i_events = _column_index(header, "events", sheet)
    i_comment = _column_index(header, comment_col, sheet) if comment_col else None
    # The stable tab names each group per run in "key: <run_label>" columns.
    key_columns = [(idx, str(v)[len("key: "):]) for idx, v in enumerate(header)
                   if v is not None and str(v).startswith("key: ")]

    records = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        set_id = _cell(row, i_set)
        if set_id is None or str(set_id).strip() == "":
            continue  # trailing blank rows
        set_id = str(set_id).strip()
        verdict, verdict_raw = normalize_verdict(_cell(row, i_verdict))
        comment = _cell(row, i_comment) if i_comment is not None else None
        comment = str(comment).strip() if comment is not None and str(comment).strip() else None
        records.append({
            "sheet": sheet,
            "set_id": set_id,
            "member_ids": set_id.split("+"),
            "size": len(set_id.split("+")),
            "verdict": verdict,
            "verdict_raw": verdict_raw,
            "comment": comment,
            "events": parse_events_cell(_cell(row, i_events)),
            "group_keys_by_run": {
                run: str(_cell(row, idx)).strip()
                for idx, run in key_columns
                if _cell(row, idx) is not None and str(_cell(row, idx)).strip()
            },
        })
        if verdict is None and verdict_raw is not None:
            print(f"  ! {sheet} {set_id}: unrecognized verdict {verdict_raw!r} — "
                  f"recorded with verdict null")
    return records


def extract(workbook_path: Path) -> dict:
    wb = load_workbook(workbook_path, read_only=True)
    curations: list[dict] = []
    for sheet, (verdict_col, comment_col) in CURATION_COLUMNS.items():
        if sheet not in wb.sheetnames:
            sys.exit(f"Error: sheet {sheet!r} not found in {workbook_path}")
        curations.extend(extract_sheet(wb[sheet], sheet, verdict_col, comment_col))

    apply_partial_recommendations(curations)
    duplicates_flagged = flag_duplicate_recommendations(curations)
    curations = sort_curations(curations)
    counts: dict[str, int] = {}
    for rec in curations:
        key = _verdict_bucket(rec)
        counts[key] = counts.get(key, 0) + 1
    counts = {v: counts[v] for v in VERDICT_ORDER if v in counts}
    return {
        "metadata": {
            "source_workbook": str(workbook_path),
            "extracted_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "sheets": list(CURATION_COLUMNS),
            "verdict_counts": counts,
            "duplicates_flagged": duplicates_flagged,
        },
        "curations": curations,
    }


def add_unsure_analysis(result: dict, run_files: list[str]) -> bool:
    """Attach the deterministic unsure-family worklist to the extraction
    result (the unsure stage of this workflow). Returns False, leaving the
    result untouched, when the event/AOP caches are unavailable."""
    events_cache = find_cache_file()
    if not events_cache:
        print("  ! no event cache under outputs/cache — skipping unsure analysis")
        return False
    m = re.search(r"(\d{2}-\d{2}-\d{4})", events_cache)
    aops_cache = aops_cache_file(m.group(1)) if m else None
    if not aops_cache or not Path(aops_cache).exists():
        print("  ! no AOP cache beside the event cache — skipping unsure analysis")
        return False

    with open(events_cache) as f:
        events = json.load(f)
    with open(aops_cache) as f:
        aops = json.load(f)
    event_aop_ids = {k: {str(a) for a in v.get("aop_ids", [])} for k, v in events.items()}
    ofa = {a for a, rec in aops.items() if rec.get("wiki_license") == "Open for adoption"}
    zero_ker = {a for a, rec in aops.items() if not rec.get("num_kers")}

    # KER endpoints, when that cache exists, upgrade the topology signal from
    # zero-KER-only to the full wired/orphan classification per association.
    kers_cache = kers_cache_file(m.group(1)) if m else None
    wired: dict[str, set] | None = None
    if kers_cache and Path(kers_cache).exists():
        with open(kers_cache) as f:
            kers = json.load(f)
        wired = {}
        for ker in kers.values():
            ends = {str(ker["upstream_ke"]["id"]), str(ker["downstream_ke"]["id"])}
            for a in ker.get("aop_ids", []):
                wired.setdefault(str(a), set()).update(ends)
    else:
        print("  ! no KER cache beside the event cache — topology gaps are "
              "zero-KER only (orphan associations not detected)")

    run_snapshots: dict[str, dict] = {}
    for path in run_files:
        rp = Path(path)
        if rp.exists():
            with open(rp) as f:
                run_snapshots[rp.parent.name] = json.load(f)
        else:
            print(f"  ! run snapshot missing, excluded from cross-run flags: {path}")

    analysis = analyze_unsure_sets(result["curations"], event_aop_ids, ofa, run_snapshots,
                                   zero_ker_aop_ids=zero_ker, wired_events_by_aop=wired)
    analysis["inputs"] = {"events_cache": events_cache, "aops_cache": aops_cache,
                          "kers_cache": kers_cache if wired is not None else None,
                          "run_snapshots": sorted(run_snapshots)}
    result["unsure_analysis"] = analysis
    return True


# Reading order for review: what the events are and what the curator said
# lead; the machine-derived signals follow; run bookkeeping comes last.
UNSURE_CSV_COLUMNS = ["family", "combined", "event_titles", "comments",
                      "status", "needs", "core", "marginal_events",
                      "co_occurring_pairs", "topology_gaps", "inherited_verdicts",
                      "sets", "cross_run_groupings"]


def _topology_gap_cell(eid: str, gap: dict) -> str:
    """Render one event's structureless AOP associations for the worklist."""
    parts = []
    if gap["zero_ker_aops"]:
        parts.append(f"zero-KER AOPs {','.join(gap['zero_ker_aops'])}")
    if gap.get("orphan_aops"):
        parts.append(f"orphan in AOPs {','.join(gap['orphan_aops'])}")
    n_gaps = len(gap["zero_ker_aops"]) + len(gap.get("orphan_aops", []))
    extent = ("NO wired AOP" if gap["fully_unanchored"]
              else f"{n_gaps}/{gap['n_aops']} AOPs unwired")
    return f"{eid}: {extent} ({'; '.join(parts)})"


def write_unsure_worklist_csv(result: dict, out_dir: Path, stem: str) -> Path:
    """One row per unsure family: the reviewable worklist view."""
    csv_path = out_dir / f"{stem}_unsure_families.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=UNSURE_CSV_COLUMNS)
        writer.writeheader()
        for fam in result["unsure_analysis"]["families"]:
            writer.writerow({
                "family": fam["family_id"],
                "combined": (f"{fam['n_candidate_sets']} sets"
                             if fam["n_candidate_sets"] > 1 else ""),
                "status": fam["status"],
                "needs": "; ".join(fam["needs"]),
                "sets": " | ".join(fam["sets"]),
                "core": "+".join(fam["core"]),
                "marginal_events": "+".join(fam["marginal_events"]),
                "co_occurring_pairs": " | ".join(
                    f"{'+'.join(p['pair'])} in AOP {','.join(p['non_ofa_aop_ids'])}"
                    for p in fam["co_occurring_pairs"]),
                "topology_gaps": " | ".join(
                    _topology_gap_cell(eid, g)
                    for eid, g in fam["topology_gaps"].items()),
                "inherited_verdicts": " | ".join(
                    f"{v['verdict']}:{v['set_id']}" for v in fam["inherited_verdicts"]),
                "cross_run_groupings": " | ".join(
                    f"{run}: {'; '.join(hits) or '-'}"
                    for run, hits in fam["cross_run_groupings"].items()),
                # Same convention as the main CSV: comment newlines flatten
                # to ' / ' so one record stays one physical line.
                "comments": " / ".join(
                    f"[{sid}] " + " / ".join(filter(None, c.splitlines()))
                    for sid, c in fam["comments"].items()),
                "event_titles": " | ".join(
                    f"{i}: {t}" for i, t in fam["event_titles"].items()),
            })
    return csv_path


def write_outputs(result: dict, out_dir: Path, stem: str) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{stem}.json"
    with open(json_path, "w") as f:
        json.dump(result, f, indent=2)

    csv_path = out_dir / f"{stem}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for rec in result["curations"]:
            writer.writerow({
                "sheet": rec["sheet"],
                "set_id": rec["set_id"],
                "original_set_id": rec.get("original_set_id", ""),
                "duplicate": (f"duplicate of yes row {rec['duplicate_of']['set_id']}"
                              if rec.get("duplicate_of") else ""),
                "size": rec["size"],
                "verdict": rec["verdict"] or "",
                "verdict_raw": rec["verdict_raw"] or "",
                # Newlines typed in Excel flatten to ' / ' in the CSV view;
                # the JSON keeps the comment verbatim.
                "comment": (rec["comment"] or "").replace("\r\n", "\n").replace("\n", " / "),
                # ' | '-joined, not newline-joined: embedded newlines make one
                # record span several visual lines in any text view of the CSV.
                "events": " | ".join(f"{i}: {t}" for i, t in rec["events"].items()),
                "group_keys": "; ".join(dict.fromkeys(rec["group_keys_by_run"].values())),
            })
    return json_path, csv_path


OUTPUT_ROOT = Path("outputs_for_vc/ke_merge_resolution")


def default_output_dir(workbook_path: Path) -> Path:
    """One folder per curation round, named for the workbook's date
    (MM-DD-YY in the workbook name -> MM-DD-YYYY)."""
    m = re.search(r"(\d{2})-(\d{2})-(\d{2}|\d{4})(?!\d)", workbook_path.stem)
    if not m:
        sys.exit(f"Error: no date in workbook name {workbook_path.name}; "
                 "pass --output-dir")
    year = m.group(3) if len(m.group(3)) == 4 else f"20{m.group(3)}"
    return OUTPUT_ROOT / f"{m.group(1)}-{m.group(2)}-{year}"


def _default_stem(workbook_path: Path) -> str:
    """Output stem from the workbook's date and version suffix, so two
    versions of one day's workbook never overwrite each other's outputs."""
    m = re.search(r"(\d{2}-\d{2}-\d{2,4})(_v\d+)?", workbook_path.stem)
    if not m:
        return "ke_merge_group_curations"
    return f"ke_merge_group_curations_{m.group(1)}{m.group(2) or ''}"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract manual merge-group curations from a reviewed workbook.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--workbook", default=str(DEFAULT_WORKBOOK),
                        help=f"Curated stable-groups workbook (default: {DEFAULT_WORKBOOK})")
    parser.add_argument("--output-dir", default=None,
                        help="Where to write the JSON and CSVs (default: "
                             f"{OUTPUT_ROOT}/<workbook date>)")
    args = parser.parse_args()

    workbook_path = Path(args.workbook)
    if not workbook_path.exists():
        sys.exit(f"Error: workbook not found: {workbook_path}")

    result = extract(workbook_path)
    has_analysis = add_unsure_analysis(result, DEFAULT_RUN_FILES)
    out_dir = (Path(args.output_dir) if args.output_dir
               else default_output_dir(workbook_path))
    stem = _default_stem(workbook_path)
    json_path, csv_path = write_outputs(result, out_dir, stem)

    counts = result["metadata"]["verdict_counts"]
    print(f"Extracted {len(result['curations'])} curated group(s): "
          + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    print(f"JSON written to: {json_path}")
    print(f"CSV written to:  {csv_path}")
    if has_analysis:
        s = result["unsure_analysis"]["summary"]
        print(f"Unsure analysis: {result['unsure_analysis']['unsure_sets']} sets -> "
              f"{s['families']} families ({s['recommend_no']} recommend_no, "
              f"{s['with_co_occurrence_constraints']} with co-occurrence constraints, "
              f"{s['needing_aop_context']} needing AOP context)")
        print(f"Unsure worklist: {write_unsure_worklist_csv(result, out_dir, stem)}")


if __name__ == "__main__":
    main()
