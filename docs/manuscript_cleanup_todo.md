# Manuscript file cleanup: to-do

Tracks clean-up of the KE-merge files that will be submitted with the manuscript.

## Event quality inspection

To discuss alongside the LLM-driven KE merge candidates.

- [ ] **Title quality check.** The grouping filter in
      [collect_similar_events.py:934](../src/aop_wiki_cli/annotation_scripts/collect_similar_events.py#L934) drops only
      exact placeholder titles ("n/a, unknown", "unknown", "testjf"); in the 11-27 cache that removed only KE 294.
      [scripts/event_quality/find_placeholder_titles.py](../scripts/event_quality/find_placeholder_titles.py) flags
      titles with "unknown" anywhere, or "N/A" or "test" as whole words, and writes
      `outputs/event_quality/placeholder_titles_<date>.tsv`. On the 11-27 cache it flags 16 KEs; 11 of them were sent to
      the LLM. Most are "N/A, `<real content>`" (for example "N/A, Liver Steatosis"); the ones that look like true
      placeholders are KE 119 "N/A, Gap", KE 801 "modulation, Unknown" and KE 1114 "Unknown, MIE". Decide whether these
      belong in the grouping input and how the paper reports them.

## LLM event merger output file cleanup

- [x] **Confusing naming in `define_stable_ke_groups.py`.** Each JSON was named `{type}_stable_groups.json` in a folder
      called `stable_groups/`, though it holds all three sections for its type. Renamed to
      `{type}_groups_across_runs.json` in [gingin77/aop_wiki_cli#43](https://github.com/gingin77/aop_wiki_cli/issues/43)
      ([#44](https://github.com/gingin77/aop_wiki_cli/pull/44)).
- [x] **Leftover files from an earlier version of the script.** The four files written by the one-type, CSV-writing
      version that came before commit `935a80b` were deleted with the old `outputs/ke_groupings/stable_groups/` folder.
- [x] **Uncurated workbook is not version-controlled.** The workbook as it was before curation is now tracked as
      [all_types_groups_across_runs.xlsx](../outputs_for_vc/ke_groupings/across_runs/11-27-2026/all_types_groups_across_runs.xlsx),
      regenerated from the same three runs and identical, cell for cell, to the 11-27-2026 original
      ([#44](https://github.com/gingin77/aop_wiki_cli/pull/44)).

### Files in `outputs_for_vc/ke_groupings/across_runs/11-27-2026/`

Written by [define_stable_ke_groups.py](../src/aop_wiki_cli/annotation_scripts/define_stable_ke_groups.py) from the
three `claude-sonnet-5-5` thinking-on runs. See Part 2 of
[ke_grouping_llm_to_curation.md](ke_grouping_llm_to_curation.md).

| File | What it is |
|---|---|
| `merge_groups_across_runs.json` | merge groups: stable, unstable, attention |
| `soda_groups_across_runs.json`, `same_object_different_process_groups_across_runs.json`, `similar_event_different_biological_context_groups_across_runs.json` | the same three sections for the other three types |
| `all_types_groups_across_runs.xlsx` | the workbook that was curated: all four types plus a summary sheet |

### Related files

| File | What it is |
|---|---|
| [outputs_for_vc/ke_groupings/11-25-2026_sonnet_5-5_thinking_on/ke_similar_events_11-25-2026_pass3.json](../outputs_for_vc/ke_groupings/11-25-2026_sonnet_5-5_thinking_on/ke_similar_events_11-25-2026_pass3.json) | grouping run, 11-25 |
| [outputs_for_vc/ke_groupings/11-27-2026_sonnet_5-5_thinking_on_run_a/ke_similar_events_11-27-2026_pass3.json](../outputs_for_vc/ke_groupings/11-27-2026_sonnet_5-5_thinking_on_run_a/ke_similar_events_11-27-2026_pass3.json) | grouping run, 11-27 run A |
| [outputs_for_vc/ke_groupings/11-27-2026_sonnet_5-5_thinking_on_run_b/ke_similar_events_11-27-2026_pass3.json](../outputs_for_vc/ke_groupings/11-27-2026_sonnet_5-5_thinking_on_run_b/ke_similar_events_11-27-2026_pass3.json) | grouping run, 11-27 run B |
| [inputs/manual_curations/LLM-based_Event_Groups_with_curations_11-28-26_v2.xlsx](../inputs/manual_curations/LLM-based_Event_Groups_with_curations_11-28-26_v2.xlsx) | the curated workbook |
| [outputs_for_vc/ke_merge_resolution/11-28-2026/ke_merge_group_curations_11-28-26_v2.json](../outputs_for_vc/ke_merge_resolution/11-28-2026/ke_merge_group_curations_11-28-26_v2.json) | curations extracted from it by [extract_merge_group_curations.py](../src/aop_wiki_cli/annotation_scripts/extract_merge_group_curations.py) |
