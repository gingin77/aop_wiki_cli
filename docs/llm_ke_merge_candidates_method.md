# How the LLM-driven KE merge candidates were derived

This is a draft.

## Method summary

We derived candidate Key Event (KE) merges by asking an LLM (`claude-sonnet-5-5` with extended thinking on) to group KEs
from the AOP-Wiki that describe the same biology, using their titles alone. The input was every KE in a cached snapshot
of the AOP-Wiki, minus those used only in AOPs open for adoption and those with blank or placeholder titles (about 1,480
KEs). The script also checks for KEs that belong to no AOP; none were expected in the AOP-Wiki XML, and each run's
metadata reports 0 skipped (`total_skipped_orphan_events`), which confirms that expectation. The grouping ran in three
passes. First, KEs were sent in batches of 200, and the LLM grouped similar ones within each batch. Second, it compared
all of those groups at once and combined duplicates found in different batches. Third, it went back over the KEs left
ungrouped, 50 at a time, and either added them to an existing group or formed new groups among them. The LLM sorted
every group into one of four types. Only "merge" groups (different names for the same event) are merge candidates. The
other three types record KEs that are related but should stay separate: the same measure changing in opposite
directions, the same target in a different process (for example, binding versus inhibition), and the same process in a
different tissue or cell type.

Separate runs of the same setup reproduced only about two-thirds of their merge groups. To deal with this, we ran the
grouping three times (the 11-25-2026 run and two runs on 11-27-2026) and compared the merge groups by their exact sets
of KEs. Groups that came out identical in all three runs were called stable (16). Groups that appeared in some runs but
not all were called unstable (44). A curator then reviewed all 60 sets and marked each one yes, partial, unsure, no, or
skip. In a last step, each family of overlapping unsure sets (13 families) went back to the LLM, which compared the KEs'
full descriptions and measurement methods and recommended whether to merge them, merge only part of them, or refer them
to an expert.

## Timeline

1. **11-25-2026: one run chosen.** After comparing Opus 4.5 with `claude-sonnet-5-5` (thinking on and off), downstream
   work was set to use the single run `11-25-2026_sonnet_5-5_thinking_on` (155 groups). See the "Decision" section of
   [ke_grouping_llm_to_curation.md](ke_grouping_llm_to_curation.md).
2. **11-27-2026: the chosen setup repeated as a check.** Two more runs with the same setup,
   `11-27-2026_sonnet_5-5_thinking_on_run_a` and `..._run_b`. Run A was compared with the 11-25 run
   ([nov25_vs_nov27.json](../outputs_for_vc/ke_groupings/nov25_vs_nov27.json)), and run B with run A
   ([nov27_a_vs_nov27_b.json](../outputs_for_vc/ke_groupings/nov27_a_vs_nov27_b.json)). A same-day repeat differed about
   as much as runs two days apart: 42–46% of groups identical, about 65% of merge groups. See the "Reproducibility"
   section of the same doc.
3. **11-27-2026 evening: the three runs combined.** Because no single run reproduced,
   [define_stable_ke_groups.py](../src/aop_wiki_cli/annotation_scripts/define_stable_ke_groups.py) (commit `3d4c707`)
   split the groups of all three runs into stable (identical in every run) and unstable (in some runs only). It wrote
   the workbook that was curated. The version-controlled copy is
   [all_types_groups_across_runs.xlsx](../outputs_for_vc/ke_groupings/across_runs/11-27-2026/all_types_groups_across_runs.xlsx),
   regenerated from the same three runs and identical, cell for cell, to the one written that evening.
4. **11-28-2026: curation.** That workbook, with curation columns added, became
   [LLM-based_Event_Groups_with_curations_11-28-26_v2.xlsx](../inputs/manual_curations/LLM-based_Event_Groups_with_curations_11-28-26_v2.xlsx).
   Its 44 unstable merge sets come from all three runs (14 from run B only, 9 from 11-25 only, 8 from run A only, 13
   from two runs), confirming it was not built from one run.

The "Decision" section of [ke_grouping_llm_to_curation.md](ke_grouping_llm_to_curation.md) records that the 11-25
decision was carried out by combining the three runs, and Part 2 of that doc describes the combined groups.

## Points that affect comparison with the EATS AOPN paper

- **The LLM saw titles only** during grouping. The authors could read full KE pages, so the paper may merge KEs whose
  titles look different.
- **KEs used only in AOPs open for adoption were left out.** Any of the paper's 46 KEs in that state could never have
  become a candidate.
- **The candidate list comes from a dated snapshot of the AOP-Wiki** (11-25 and 11-27-2026). The paper's KE IDs could
  include events that were created or retired after that.
- **The summary covers all three steps**, including the curator's review and the final LLM resolution. If the evaluation
  is meant to test only the LLM's grouping, the second paragraph should stop after the stable/unstable split.

## Sources

- [src/aop_wiki_cli/annotation_scripts/collect_similar_events.py](../src/aop_wiki_cli/annotation_scripts/collect_similar_events.py):
  the three-pass grouping, the four group types, and which KEs are left out of the input.
- [src/aop_wiki_cli/annotation_scripts/define_stable_ke_groups.py](../src/aop_wiki_cli/annotation_scripts/define_stable_ke_groups.py):
  the split into stable and unstable groups by exact KE sets across the three runs.
- [docs/ke_grouping_llm_to_curation.md](ke_grouping_llm_to_curation.md): the model choice, batch sizes, how well runs
  reproduce each other (Part 1), and how the runs were combined and curated (Part 2).
