# Manuscript file cleanup: to-do

Tracks clean-up of the KE-merge files that will be submitted with the manuscript. Nothing here has been changed yet.

## Event quality inspection

To discuss alongside the LLM-driven KE merge candidates.

- [ ] **Title quality check.** The grouping filter in [collect_similar_events.py:934](../src/aop_wiki_cli/annotation_scripts/collect_similar_events.py#L934) drops only exact placeholder titles ("n/a, unknown", "unknown", "testjf"); in the 11-27 cache that removed only KE 294. [scripts/event_quality/find_placeholder_titles.py](../scripts/event_quality/find_placeholder_titles.py) flags titles with "unknown" anywhere, or "N/A" or "test" as whole words, and writes `outputs/event_quality/placeholder_titles_<date>.tsv`. On the 11-27 cache it flags 16 KEs; 11 of them were sent to the LLM. Most are "N/A, <real content>" (for example "N/A, Liver Steatosis"); the ones that look like true placeholders are KE 119 "N/A, Gap", KE 801 "modulation, Unknown" and KE 1114 "Unknown, MIE". Decide whether these belong in the grouping input and how the paper reports them.

## LLM event merger output file cleanup

- [ ] **Confusing naming in `define_stable_ke_groups.py`.** [define_stable_ke_groups.py:390](../src/aop_wiki_cli/annotation_scripts/define_stable_ke_groups.py#L390) names each JSON `{type}_stable_groups.json` in a folder called `stable_groups/`, but each JSON holds all three sections for its type: stable groups, unstable groups and attention events. "stable_groups" is the name of the analysis, not of what the file contains. Consider a name such as `merge_groups_across_runs.json`. Tracked in [gingin77/aop_wiki_cli#43](https://github.com/gingin77/aop_wiki_cli/issues/43).
- [ ] **Leftover files from an earlier version of the script.** Four files in `outputs/ke_groupings/stable_groups/` were written by the one-type, CSV-writing version that came before commit `935a80b`. The current version doesn't write them, so they were never overwritten. Decide whether to delete them.
- [ ] **Uncurated workbook is not version-controlled.** `all_types_stable_groups.xlsx`, the workbook as it was before curation, is under `outputs/`, which git ignores. Only the curated copy is committed. Decide whether it belongs in `outputs_for_vc/` as the uncurated baseline.

### Files in `outputs/ke_groupings/stable_groups/`

All written by [define_stable_ke_groups.py](../src/aop_wiki_cli/annotation_scripts/define_stable_ke_groups.py) on 11-27-2026 from the three `claude-sonnet-5-5` thinking-on runs. Not version-controlled.

| Written | File | What it is |
|---|---|---|
| 18:57 | `merge_stable_groups.json` | merge groups: stable, unstable, attention |
| 18:57 | `soda_stable_groups.json`, `same_object_different_process_stable_groups.json`, `similar_event_different_biological_context_stable_groups.json` | the same three sections for the other three types |
| 18:57 | `all_types_stable_groups.xlsx` | the workbook that was curated: all four types plus a summary sheet |
| 18:49–18:52 | `merge_stable_groups.csv`, `merge_unstable_groups.csv`, `merge_attention_events.csv`, `merge_stable_groups.xlsx` | leftover from the earlier version of the script |

### Related files

| File | What it is |
|---|---|
| [outputs_for_vc/ke_groupings/11-25-2026_sonnet_5-5_thinking_on/ke_similar_events_11-25-2026_pass3.json](../outputs_for_vc/ke_groupings/11-25-2026_sonnet_5-5_thinking_on/ke_similar_events_11-25-2026_pass3.json) | grouping run, 11-25 |
| [outputs_for_vc/ke_groupings/11-27-2026_sonnet_5-5_thinking_on_run_a/ke_similar_events_11-27-2026_pass3.json](../outputs_for_vc/ke_groupings/11-27-2026_sonnet_5-5_thinking_on_run_a/ke_similar_events_11-27-2026_pass3.json) | grouping run, 11-27 run A |
| [outputs_for_vc/ke_groupings/11-27-2026_sonnet_5-5_thinking_on_run_b/ke_similar_events_11-27-2026_pass3.json](../outputs_for_vc/ke_groupings/11-27-2026_sonnet_5-5_thinking_on_run_b/ke_similar_events_11-27-2026_pass3.json) | grouping run, 11-27 run B |
| [inputs/manual_curations/LLM-based_Event_Groups_with_curations_11-28-26_v2.xlsx](../inputs/manual_curations/LLM-based_Event_Groups_with_curations_11-28-26_v2.xlsx) | the curated workbook |
| [outputs_for_vc/ke_merge_resolution/11-28-2026/ke_merge_group_curations_11-28-26_v2.json](../outputs_for_vc/ke_merge_resolution/11-28-2026/ke_merge_group_curations_11-28-26_v2.json) | curations extracted from it by [extract_merge_group_curations.py](../src/aop_wiki_cli/annotation_scripts/extract_merge_group_curations.py) |
