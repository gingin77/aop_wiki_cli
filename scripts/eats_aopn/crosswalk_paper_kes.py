"""Crosswalk the EATS AOPN paper's merged KEs against our LLM merge sets.

For every KE ID in the paper's Table A3 (merged_ke_groups.json, written by
extract_merged_kes.py), report whether it is in one of our merge sets and, if
it is not, whether it could have been one:

  not_in_xml              not in the event cache. The cache is built from the
                          AOP-Wiki XML, which leaves out orphan KEs (KEs in no
                          AOP), so these are expected to be orphans.
  open_for_adoption_only  in the cache, but every AOP it is in is open for
                          adoption, so the grouping input filter dropped it.
  placeholder_title       dropped by the grouping input filter for a
                          placeholder title.
  in_stable_set           in a merge set found identically in every run.
  in_unstable_set         in a merge set found in some runs only (and in no
                          stable set).
  not_in_merge_set        in the grouping input, but in no merge set.

Our merge sets are the merge type's stable and unstable groups across the three
thinking-on runs, as define_stable_ke_groups.py wrote them to
outputs_for_vc/ke_groupings/across_runs/11-27-2026/merge_groups_across_runs.json.

The grouping input is rebuilt with the same filter as
collect_similar_events._load_filtered_events (copied, not imported: importing
that module currently fails on a circular import, gingin77/aop_wiki_cli#41), so "in the
input" means what the LLM was sent for that cache date.

Writes paper_ke_crosswalk.tsv (one row per paper KE) and
paper_ke_crosswalk_summary.md (the counts) beside the paper's groups.

Run from the repo root:
    uv run python scripts/eats_aopn/crosswalk_paper_kes.py
    uv run python scripts/eats_aopn/crosswalk_paper_kes.py --date 11-25-2026
"""

import argparse
import csv
import json
from pathlib import Path

from aop_wiki_cli.annotation_scripts.store import events_cache_file

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATE = "11-27-2026"
DEFAULT_PAPER = REPO_ROOT / "outputs" / "eats_aopn" / "merged_ke_groups.json"
DEFAULT_MERGE_SETS = (
    REPO_ROOT / "outputs_for_vc" / "ke_groupings" / "across_runs" / "11-27-2026" / "merge_groups_across_runs.json"
)

# Copied from collect_similar_events._load_filtered_events; keep in step with it.
PLACEHOLDER_TITLES = {"n/a, unknown", "unknown", "testjf"}


def grouping_input(cache: dict) -> set[str]:
    """IDs of the KEs the grouping script sends to the LLM for this cache."""
    kept = set()
    for ke_id, record in cache.items():
        if not record.get("aop_ids"):
            continue
        if record.get("summary_licenses", {}).get("only_open_for_adoption", False):
            continue
        title = (record.get("title") or "").strip()
        if not title or title.lower() in PLACEHOLDER_TITLES:
            continue
        kept.add(ke_id)
    return kept


# Summary rows, in the order they are reported.
SUMMARY_ROWS = [
    ("in_merge_set", "In one of our merge sets"),
    ("not_in_xml", "Couldn't be candidates: orphans not in the XML"),
    ("open_for_adoption_only", "Couldn't be candidates: open for adoption only"),
    ("placeholder_title", "Couldn't be candidates: placeholder title"),
    ("not_in_merge_set", "In our input but in no merge set"),
]


def classify(ke_id: str, cache: dict, sent: set[str], sets_by_ke: dict) -> str:
    if ke_id not in cache:
        return "not_in_xml"
    if cache[ke_id].get("summary_licenses", {}).get("only_open_for_adoption", False):
        return "open_for_adoption_only"
    if ke_id not in sent:
        return "placeholder_title"
    sections = {section for section, _ in sets_by_ke.get(ke_id, [])}
    if "stable_groups" in sections:
        return "in_stable_set"
    if "unstable_groups" in sections:
        return "in_unstable_set"
    return "not_in_merge_set"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--date", default=DEFAULT_DATE, help=f"event cache date (default {DEFAULT_DATE})")
    parser.add_argument("--paper", type=Path, default=DEFAULT_PAPER)
    parser.add_argument("--merge-sets", type=Path, default=DEFAULT_MERGE_SETS,
                        help="merge-type groups across runs from define_stable_ke_groups.py "
                             f"(default {DEFAULT_MERGE_SETS.relative_to(REPO_ROOT)})")
    parser.add_argument("--out", type=Path, default=DEFAULT_PAPER.parent)
    args = parser.parse_args()

    paper = json.loads(args.paper.read_text())
    merge_sets = json.loads(args.merge_sets.read_text())
    cache = json.loads((REPO_ROOT / events_cache_file(args.date)).read_text())
    sent = grouping_input(cache)

    sets_by_ke: dict[str, list] = {}
    for section in ("stable_groups", "unstable_groups"):
        for group in merge_sets[section]:
            for ke_id in group["member_ids"]:
                sets_by_ke.setdefault(ke_id, []).append((section, group["set_id"]))
    attention = {str(e["event_id"]) for e in merge_sets["attention_events"]}

    rows = []
    for group in paper:
        for ke_id in map(str, group["ke_ids"]):
            status = classify(ke_id, cache, sent, sets_by_ke)
            rows.append({
                "ke_id": ke_id,
                "paper_group": group["merged_ke_title"],
                "paper_group_ke_ids": "+".join(map(str, group["ke_ids"])),
                "status": status,
                "our_stable_sets": "; ".join(s for sec, s in sets_by_ke.get(ke_id, []) if sec == "stable_groups"),
                "our_unstable_sets": "; ".join(s for sec, s in sets_by_ke.get(ke_id, []) if sec == "unstable_groups"),
                "attention_event": ke_id in attention,
                "title_in_cache": (cache.get(ke_id) or {}).get("title", ""),
            })

    args.out.mkdir(parents=True, exist_ok=True)
    tsv_path = args.out / "paper_ke_crosswalk.tsv"
    with tsv_path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)

    counts = {key: 0 for key, _ in SUMMARY_ROWS}
    for r in rows:
        key = "in_merge_set" if r["status"] in ("in_stable_set", "in_unstable_set") else r["status"]
        counts[key] += 1

    def ids(*statuses):
        return ", ".join(sorted((r["ke_id"] for r in rows if r["status"] in statuses), key=int))

    lines = [
        f"Paper KEs ({len(rows)}) against our merge sets; event cache {args.date}.",
        "",
        "| Paper KEs | Count | KE IDs |",
        "|---|--:|---|",
    ]
    for key, label in SUMMARY_ROWS:
        if key == "placeholder_title" and not counts[key]:
            continue
        statuses = ("in_stable_set", "in_unstable_set") if key == "in_merge_set" else (key,)
        listed = ids(*statuses) if key != "not_in_merge_set" else ""
        lines.append(f"| {label} | {counts[key]} | {listed} |")
    n_stable = sum(r["status"] == "in_stable_set" for r in rows)
    lines += ["", f"Of the {counts['in_merge_set']} in a merge set, {n_stable} are in a stable set "
              f"and {counts['in_merge_set'] - n_stable} only in unstable sets."]
    summary = "\n".join(lines) + "\n"
    summary_path = args.out / "paper_ke_crosswalk_summary.md"
    summary_path.write_text(summary)

    title = lambda k: (cache.get(k) or {}).get("title", "").strip() or "(not in cache)"
    status_of = {r["ke_id"]: r["status"] for r in rows}
    sets = {g["set_id"]: (sec, g["member_ids"]) for sec in ("stable_groups", "unstable_groups")
            for g in merge_sets[sec]}

    comparison_rows = compare_sets(paper, sets, sets_by_ke)
    written = [tsv_path, summary_path,
               *write_set_comparison(args.out, comparison_rows, title, status_of),
               write_unmatched_groups(args.out, paper, status_of, title)]

    print(summary)
    print("Wrote:")
    for path in written:
        print(f"  {path.resolve()}")


def _ids(ids) -> str:
    return ", ".join(sorted(ids, key=int)) or "—"


def compare_sets(paper: list[dict], sets: dict, sets_by_ke: dict) -> list[dict]:
    """One row per (paper group, our merge set) that share at least one KE."""
    out = []
    for group in paper:
        paper_ids = set(map(str, group["ke_ids"]))
        our_set_ids = dict.fromkeys(s for k in map(str, group["ke_ids"]) for _, s in sets_by_ke.get(k, []))
        for set_id in our_set_ids:
            section, members = sets[set_id]
            ours = set(members)
            shared = paper_ids & ours
            if ours == paper_ids:
                relation = "identical"
            elif ours < paper_ids:
                relation = "ours is a subset of the paper's"
            elif ours > paper_ids:
                relation = "ours is a superset of the paper's"
            else:
                relation = "partial overlap"
            out.append({
                "paper_group": group["merged_ke_title"],
                "paper_group_ke_ids": "+".join(map(str, group["ke_ids"])),
                "our_set": set_id,
                "stability": "stable" if section == "stable_groups" else "unstable",
                "relation": relation,
                "shared": sorted(shared, key=int),
                "paper_only": sorted(paper_ids - ours, key=int),
                "ours_only": sorted(ours - paper_ids, key=int),
            })
    return out


def write_set_comparison(out_dir: Path, rows: list[dict], title, status_of: dict) -> list[Path]:
    tsv_path = out_dir / "paper_ke_set_comparison.tsv"
    with tsv_path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), delimiter="\t")
        writer.writeheader()
        writer.writerows({k: ",".join(v) if isinstance(v, list) else v for k, v in r.items()} for r in rows)

    by_relation = {}
    for r in rows:
        by_relation[r["relation"]] = by_relation.get(r["relation"], 0) + 1
    lines = [
        "# Paper groups compared with our merge sets",
        "",
        "Each paper group with at least one KE in one of our merge sets, and every merge set of ours "
        "that shares a KE with it.",
        "",
        "| Relation | Pairs |", "|---|--:|",
        *(f"| {rel} | {n} |" for rel, n in by_relation.items()),
        "",
        "| Paper group | Paper KEs | Our set | Stable? | Relation | Shared | Paper only | Ours only |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(f"| {r['paper_group']} | {r['paper_group_ke_ids']} | {r['our_set']} | {r['stability']} "
                     f"| {r['relation']} | {_ids(r['shared'])} | {_ids(r['paper_only'])} | {_ids(r['ours_only'])} |")

    lines += ["", "## KE titles", ""]
    for paper_group in dict.fromkeys(r["paper_group"] for r in rows):
        group_rows = [r for r in rows if r["paper_group"] == paper_group]
        lines.append(f"### {paper_group} ({group_rows[0]['paper_group_ke_ids']})")
        lines.append("")
        for r in group_rows:
            lines.append(f"Our set {r['our_set']} ({r['stability']}, {r['relation']}):")
            for label, ids in (("shared", r["shared"]), ("paper only", r["paper_only"]),
                               ("ours only", r["ours_only"])):
                for k in ids:
                    note = f", {status_of[k]}" if label == "paper only" else ""
                    lines.append(f"- {k}: {title(k)} ({label}{note})")
            lines.append("")
    md_path = out_dir / "paper_ke_set_comparison.md"
    md_path.write_text("\n".join(lines))
    return [md_path, tsv_path]


def write_unmatched_groups(out_dir: Path, paper: list[dict], status_of: dict, title) -> Path:
    """Paper groups with at least one KE that was in our input but in no merge set."""
    lines = [
        "# Paper groups with KEs in our input but in no merge set",
        "",
        "Every KE of each group is listed with its status, so groups where some KEs did land in a "
        "merge set show that too.",
        "",
    ]
    n = 0
    for group in paper:
        ids = list(map(str, group["ke_ids"]))
        if not any(status_of[k] == "not_in_merge_set" for k in ids):
            continue
        n += 1
        lines += [f"## {group['merged_ke_title']} ({'+'.join(ids)})", "",
                  "| KE | Title | Status |", "|---|---|---|"]
        lines += [f"| {k} | {title(k)} | {status_of[k]} |" for k in ids]
        lines.append("")
    lines.insert(2, f"{n} of {len(paper)} paper groups.")
    lines.insert(3, "")
    path = out_dir / "paper_groups_not_in_merge_sets.md"
    path.write_text("\n".join(lines))
    return path


if __name__ == "__main__":
    main()
