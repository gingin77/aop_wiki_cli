# Comparing our LLM KE merge candidates with the EATS AOPN paper

The EATS AOP network paper (supplemental Appendix S1, `bcpt70331-sup-0001-appendix_s1.docx`) harmonized the KEs of an
endocrine-disruption AOP network and published, in Table A3, the 21 groups of KEs its authors merged by hand. We use
those groups as an outside reference for the merge candidates our LLM grouping produced. Because the paper covers only
endocrine-disruption AOPs and our grouping covered every KE in the AOP-Wiki, only a subset of our candidates can overlap
with it.

How our candidates were made is in [llm_ke_merge_candidates_method.md](llm_ke_merge_candidates_method.md).

## How the comparison works

```text
 PAPER SIDE                                          OUR SIDE

 Appendix S1 (docx), Table A3                        3 LLM grouping runs (claude-sonnet-5-5, thinking on)
          │                                          11-25, 11-27 run A, 11-27 run B
          │ extract_merged_kes.py                             │
          ▼                                                   │ define_stable_ke_groups.py
 merged_ke_groups.json                                        ▼
 21 paper groups, 46 KEs                             merge_groups_across_runs.json  (merge-type groups only)
          │                                            ├─ stable_groups:   16 sets, identical in all 3 runs
          │                                            ├─ unstable_groups: 44 sets, in 1 or 2 runs
          │                                            └─ attention_events: flagged per paper KE
          │                                                   │
          │                          ┌────────────────────────┤
          │                          │                        └──► curation workbook ──► LLM resolution
          │                          │                             (verdicts; NOT compared here)
          ▼                          ▼
          crosswalk_paper_kes.py  ◄── event cache 11-27-2026 (which KEs were in the LLM's input)
                    │
                    ▼
          5 output files (see below)
```

**What is compared:** the paper's 21 groups against all 60 of our merge-type sets, stable and unstable alike. Both come
from `merge_groups_across_runs.json`, which holds the stable sets, the unstable sets and the attention events for the
merge type. The attention events are not compared as sets: `paper_ke_crosswalk.tsv` only flags, in its `attention_event`
column, each paper KE that is one.

**What is not compared:**

- the other three group types (opposite directions, same object different process, similar event different context)
- the curator's verdicts on the 60 sets and the LLM's resolution of the unsure sets

So this compares the raw LLM merge output, before any review.

**Statuses given to each paper KE:**

| Status | Meaning |
|---|---|
| `in_stable_set` | in one of our stable merge sets |
| `in_unstable_set` | in one of our unstable merge sets only |
| `not_in_xml` | not in the event cache; orphan KEs, which the AOP-Wiki XML leaves out |
| `open_for_adoption_only` | every AOP it is in is open for adoption, so the grouping input filter dropped it |
| `placeholder_title` | dropped by the grouping input filter for a placeholder title (none so far) |
| `not_in_merge_set` | sent to the LLM, but in none of our merge sets |

## Files

| Step | File | Tracked by git? |
|---|---|---|
| Paper input | `external_inputs/ke_merge_reference/bcpt70331-sup-0001-appendix_s1.docx` | no (`external_inputs/` ignored) |
| Extract Table A3 | [scripts/eats_aopn/extract_merged_kes.py](../scripts/eats_aopn/extract_merged_kes.py) | yes |
| Paper groups | `outputs/eats_aopn/merged_ke_groups.json` and `.tsv` | no |
| Our grouping runs | `outputs_for_vc/ke_groupings/11-25-2026_sonnet_5-5_thinking_on/`, `..._11-27-2026_sonnet_5-5_thinking_on_run_a/`, `..._run_b/` (`ke_similar_events_<date>_pass3.json` in each) | yes |
| Combine the runs | [src/aop_wiki_cli/annotation_scripts/define_stable_ke_groups.py](../src/aop_wiki_cli/annotation_scripts/define_stable_ke_groups.py) | yes |
| Our merge sets | `outputs_for_vc/ke_groupings/across_runs/11-27-2026/merge_groups_across_runs.json` | yes |
| Event cache | `outputs/cache/11-27-2026/all_events_11-27-2026.json` | no |
| Crosswalk | [scripts/eats_aopn/crosswalk_paper_kes.py](../scripts/eats_aopn/crosswalk_paper_kes.py) | yes |
| Outputs | in `outputs/eats_aopn/`: `paper_ke_crosswalk.tsv`, `paper_ke_crosswalk_summary.md`, `paper_ke_set_comparison.md` and `.tsv`, `paper_groups_not_in_merge_sets.md` | no |

To regenerate, from the repo root:

```bash
uv run python scripts/eats_aopn/extract_merged_kes.py
uv run python scripts/eats_aopn/crosswalk_paper_kes.py
```

## Results so far (event cache 11-27-2026)

### Paper KEs

| Paper KEs | Count | KE IDs |
|---|--:|---|
| In one of our merge sets | 16 | 307, 350, 351, 406, 414, 415, 520, 531, 754, 791, 1050, 1072, 1074, 1078, 1758, 1798 |
| Couldn't be candidates: orphans not in the XML | 3 | 1637, 1641, 1642 |
| Couldn't be candidates: open for adoption only | 1 | 240 |
| In our input but in no merge set | 26 | |

Of the 16 in a merge set, 2 are in a stable set (350, 351) and 14 only in unstable sets.

### Paper groups against our merge sets

10 of the 21 paper groups share at least one KE with one of our merge sets, giving 13 (paper group, our set) pairs:

| How the sets relate | Pairs | Examples |
|---|--:|---|
| identical | 3 | `350+351` (stable), `1758+1798`, `414+754+791+1050` |
| ours includes the paper's group plus more | 1 | `531+970+1072` adds 970 |
| partial overlap | 9 | |

- Our sets `406+505+520`, `406+505+520+543` and `505+520` span two paper groups, "decreased, Fertility" (406+675) and
  "Decreased sperm quantity or quality" (520+1757). Here the LLM combined what the authors kept apart. These sets make
  up 5 of the 9 partial overlaps.
- In the other 4 partial overlaps one of our sets shares one KE with one paper group and each side adds a different
  second KE (for example, paper 415+744, ours 415+416).

### Paper groups with no KE in any of our merge sets

11 of the 21 paper groups. In 2 of them (Decreased ALDH1A activity, Decreased atRA concentration) only one KE was in our
input, because the others are orphans, so no merge was possible. The other 9 had at least two KEs in our input, but the
LLM merged none of them:

Decreased, Aromatase (Cyp19a1); Inhibition, Aromatase; Decreased, Gonadotropins; Malformation, Male reproductive tract;
Decreased, GnRH pulsatility/release; Reduction, Cumulative fecundity and spawning; Mitochondrial dysfunction; decreased
oocyte maturation; Increased, estrogens.

## Open questions

- Did the LLM put the 26 unmerged paper KEs into one of the other three group types (a deliberate "don't merge"), or
  leave them ungrouped?
- Should the comparison also use the curator's verdicts, to see whether review moved our sets closer to the paper's?
- The LLM saw only titles; the authors could read full KE pages. How many of the 9 missed groups have titles that look
  different even though the KEs are the same?
