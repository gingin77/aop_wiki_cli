#!/usr/bin/env python3
"""Extract manual merge-group curations from a reviewed stable-groups workbook.

define_stable_ke_groups.py produces the review workbook; the curator adds
verdict/comment columns in Excel. This script reads the curated copy back and
writes the curation work in machine-readable form: one JSON (keyed records
with provenance metadata) and one flat CSV, beside the workbook.

Scope: the merge tabs only for now (merge_stable_groups has an approval
column; merge_unstable_groups has a recommendation and a comment column).
Comments are captured verbatim — subset decisions, exclusions, and
replacements written inside them are deliberately NOT parsed; interpreting
free text is a curator/LLM step, not an extraction step.

Verdicts are normalized to a controlled set (yes, partial, unsure, no),
with the original cell text preserved in verdict_raw — "execute LLM content
compare" normalizes to unsure, its intent staying legible in the raw text.
An unrecognized verdict is kept raw with verdict null and a warning. Output
records are grouped by verdict first (in that review order, uncurated last)
and by set_id (numerically) within each verdict.

Usage:
    uv run python -m aop_wiki_cli.annotation_scripts.extract_merge_group_curations
    uv run python -m aop_wiki_cli.annotation_scripts.extract_merge_group_curations \\
        --workbook inputs/manual_curations/LLM-based_Event_Groups_with_curations_11-28-26.xlsx
"""

import argparse
import csv
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import load_workbook

DEFAULT_WORKBOOK = Path(
    "inputs/manual_curations/LLM-based_Event_Groups_with_curations_11-28-26.xlsx")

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
    "execute llm content compare": "unsure",
}

# Review order for the primary grouping of the outputs; uncurated/unrecognized
# records sort last under "uncurated".
VERDICT_ORDER = ["yes", "partial", "unsure", "no", "uncurated"]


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
_NEGATE_RE = re.compile(r"\bnot\b|\bexclud|\bopposite\b|\bnarrower\b", re.I)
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


def _default_stem(workbook_path: Path) -> str:
    m = re.search(r"(\d{2}-\d{2}-\d{2,4})", workbook_path.name)
    date_part = f"_{m.group(1)}" if m else ""
    return f"ke_merge_group_curations{date_part}"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract manual merge-group curations from a reviewed workbook.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--workbook", default=str(DEFAULT_WORKBOOK),
                        help=f"Curated stable-groups workbook (default: {DEFAULT_WORKBOOK})")
    parser.add_argument("--output-dir", default=None,
                        help="Where to write the JSON and CSV (default: beside the workbook)")
    args = parser.parse_args()

    workbook_path = Path(args.workbook)
    if not workbook_path.exists():
        sys.exit(f"Error: workbook not found: {workbook_path}")

    result = extract(workbook_path)
    out_dir = Path(args.output_dir) if args.output_dir else workbook_path.parent
    json_path, csv_path = write_outputs(result, out_dir, _default_stem(workbook_path))

    counts = result["metadata"]["verdict_counts"]
    print(f"Extracted {len(result['curations'])} curated group(s): "
          + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    print(f"JSON written to: {json_path}")
    print(f"CSV written to:  {csv_path}")


if __name__ == "__main__":
    main()
