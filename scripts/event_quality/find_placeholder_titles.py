"""List KEs whose titles contain placeholder-like text, for a title quality check.

Flags any KE in an event cache whose title contains "unknown" anywhere, or
"N/A" or "test" as a whole word (so "expression/abundance", "testosterone"
and "testis" are not flagged). Case is ignored. For each flagged KE it reports whether
collect_similar_events.py's own filter would have dropped it, either for a
placeholder title (an exact match) or for being used only in AOPs open for
adoption, so the KEs that reached the LLM can be told apart.

Run from the repo root:
    uv run python scripts/event_quality/find_placeholder_titles.py
    uv run python scripts/event_quality/find_placeholder_titles.py --date 11-25-2026
"""

import argparse
import csv
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATE = "11-27-2026"

PATTERNS = {
    "n/a": re.compile(r"\bn/a\b", re.I),
    "unknown": re.compile(r"unknown", re.I),
    "test": re.compile(r"\btest(jf)?\b", re.I),
}
# The exact-match placeholders collect_similar_events._load_filtered_events drops.
GROUPING_PLACEHOLDERS = {"n/a, unknown", "unknown", "testjf"}


def find_flagged(events: dict) -> list[dict]:
    rows = []
    for ke_id, record in events.items():
        title = (record.get("title") or "").strip()
        matched = [name for name, pat in PATTERNS.items() if pat.search(title)]
        if not title:
            matched = ["blank"]
        if not matched:
            continue
        rows.append({
            "ke_id": ke_id,
            "title": title,
            "matched": ",".join(matched),
            "dropped_as_placeholder": not title or title.lower() in GROUPING_PLACEHOLDERS,
            "only_open_for_adoption": record.get("summary_licenses", {}).get("only_open_for_adoption", False),
            "aop_ids": ",".join(map(str, record.get("aop_ids") or [])),
        })
    return sorted(rows, key=lambda r: int(r["ke_id"]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--date", default=DEFAULT_DATE, help=f"event cache date (default {DEFAULT_DATE})")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "outputs" / "event_quality")
    args = parser.parse_args()

    cache = REPO_ROOT / "outputs" / "cache" / args.date / f"all_events_{args.date}.json"
    if not cache.exists():
        sys.exit(f"No event cache at {cache}")
    rows = find_flagged(json.loads(cache.read_text()))

    args.out.mkdir(parents=True, exist_ok=True)
    out_path = args.out / f"placeholder_titles_{args.date}.tsv"
    with out_path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["ke_id"], delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)

    sent = [r for r in rows if not r["dropped_as_placeholder"] and not r["only_open_for_adoption"]]
    print(f"{len(rows)} KEs flagged in {cache.name}; {len(sent)} of them were sent to the LLM")
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
