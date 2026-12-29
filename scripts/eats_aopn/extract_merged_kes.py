"""Extract the merged-KE groups (Table A3) from the EATS AOP-network paper's Appendix S1.

Table A3 of bcpt70331-sup-0001-appendix_s1.docx lists the groups of KEs the
authors merged by hand while harmonizing the network. It is the reference set
for evaluating LLM KE-merge candidates.

The docx is read with the standard library (it is a zip of XML), so no new
dependency is needed. Writes merged_ke_groups.json and merged_ke_groups.tsv.

Run from the repo root:
    uv run python scripts/eats_aopn/extract_merged_kes.py
    uv run python scripts/eats_aopn/extract_merged_kes.py --docx <path> --out <dir>
"""

import argparse
import csv
import json
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DOCX = (
    REPO_ROOT / "external_inputs" / "ke_merge_reference" / "bcpt70331-sup-0001-appendix_s1.docx"
)
DEFAULT_OUT = REPO_ROOT / "outputs" / "eats_aopn"

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
HEADER = ["Merged KE titles", "Merged KE IDs"]


def _cell_text(tc) -> str:
    paragraphs = ["".join(t.text or "" for t in p.iter(f"{W}t")) for p in tc.iter(f"{W}p")]
    return " ".join(p for p in paragraphs if p).strip()


def read_merge_table(docx_path: Path) -> list[list[str]]:
    """Return the rows of the table whose header is Table A3's."""
    with zipfile.ZipFile(docx_path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    for tbl in root.iter(f"{W}tbl"):
        rows = [[_cell_text(tc) for tc in tr.iter(f"{W}tc")] for tr in tbl.iter(f"{W}tr")]
        if rows and rows[0] == HEADER:
            return rows[1:]
    raise SystemExit(f"No table with header {HEADER} in {docx_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--docx", type=Path, default=DEFAULT_DOCX)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    groups = [
        {"merged_ke_title": title.strip(), "ke_ids": [int(i) for i in re.findall(r"\d+", ids)]}
        for title, ids in read_merge_table(args.docx)
    ]

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "merged_ke_groups.json").write_text(json.dumps(groups, indent=2) + "\n")
    with (args.out / "merged_ke_groups.tsv").open("w", newline="") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow(["merged_ke_title", "ke_ids"])
        for g in groups:
            writer.writerow([g["merged_ke_title"], ",".join(map(str, g["ke_ids"]))])

    print(f"{len(groups)} merge groups covering {sum(len(g['ke_ids']) for g in groups)} KEs")
    print(f"Wrote to {args.out}")


if __name__ == "__main__":
    main()
