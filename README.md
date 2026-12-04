# AOP-Wiki CLI

Tools for analyzing AOP-Wiki content derived from XML data along with scripts to process AOP content
from literature sources.

## Overview

This repository provides Python functions and CLI commands for analyzing content from the [AOP-Wiki](https://aopwiki.org/)
XML data export. The CLI functions extract Adverse Outcome Pathways (AOPs), Key Events (KEs), and Key Event Relationships
(KERs) from the XML, calculate completion metrics, and support various analytical workflows.

## Key Features

- **XML Data Collection**: Automated download and parsing of AOP-Wiki XML exports
- **Entity Extraction**: Extract AOPs, Key Events, and KERs with full metadata
- **Completion Scoring**: Automated calculation of data completeness metrics
- **Event Ranking**: Scoring system for prioritizing Key Events based on multiple criteria
- **Evidence Harmonization**: Tools for standardizing tabulated evidence across KERs
- **Text Search**: Search AOP-Wiki entities for terms and patterns — an ad-hoc term across AOPs,
  Events and KERs, or a saved config for a repeatable screen
- **Reference Analysis**: Search and analyze citations in AOP-Wiki content
- **CLI Interface**: Command-line tools for common analysis workflows
- **Tests**: Current test suite is limited to specific needs

## Installation

### As a tool (no clone needed)

```bash
# Run without installing
uvx --from git+https://github.com/gingin77/aop_wiki_cli aop-wiki-cli --help

# Or install the `aop-wiki-cli` command onto your PATH
uv tool install git+https://github.com/gingin77/aop_wiki_cli
pip install git+https://github.com/gingin77/aop_wiki_cli   # equivalent with pip
```

### From a clone (development)

```bash
# Optional: Drop dependencies dir
rm -rf .venv

# Install dependencies (and the project itself) with uv
uv sync

# Run CLI with help flag to view available commands
uv run aop-wiki-cli --help
```

## Where files are read and written

Every input, output, cache and log path is resolved against a single **data
directory**, chosen in this order:

1. `--data-dir <path>`, a global option that comes before the command name
2. the `AOP_WIKI_CLI_DATA_DIR` environment variable
3. the current working directory (the default)

Under that directory the tool uses `outputs/`, `outputs/cache/`, `xml_inputs/`,
`logs/`, and looks in `inputs/` and `curated/` for files you supply yourself.

```bash
# Write everything under ~/aop-work instead of the current directory
aop-wiki-cli --data-dir ~/aop-work collect-event-integration-rankings

# Same thing via the environment
export AOP_WIKI_CLI_DATA_DIR=~/aop-work
aop-wiki-cli collect-event-integration-rankings
```

The seizure workbook and the curated review files ship inside the package, so
the commands that need them work from any directory. To use your own copies,
place them at `<data-dir>/inputs/seizure_aops/behl_seizure_supp_data.xlsx` and
`<data-dir>/curated/<filename>.json`; those take precedence over the shipped ones.

## CLI Commands

Installed, the command is `aop-wiki-cli`. From a clone, prefix it with
`uv run` (`uv run aop-wiki-cli …`) or use `uv run python -m aop_wiki_cli …`.

```bash
# Collect all events and calculate integration rankings
aop-wiki-cli collect-event-integration-rankings

# Collect KER analytics
aop-wiki-cli collect-ker-analytics

# Find the KERs a key event participates in
aop-wiki-cli find-kers-for-events --ke-ids 1346

# Search a chosen set of AOPs, and their key events and KERs, for terms.
# Writes a markdown summary organized by term, a CSV of matching snippets,
# and the full JSON as the provenance record.
aop-wiki-cli search-within-aops --aop-ids 10,215 -t "patch clamp" -t "patch-clamp"
aop-wiki-cli search-within-aops --ke-title-terms seizure,epilepsy -t "microelectrode array"

# The seizure AOPs from the shipped Behl workbook, asking whether microelectrode
# arrays and iPSCs appear in the same record. Prefix an acronym with cs: to match
# case-sensitively: cs:iPSCs does not match IPSCs, inhibitory postsynaptic currents.
aop-wiki-cli search-within-aops --behl-seizure-aops \
  -g "mea=microelectrode array|micro-electrode array|cs:MEA" \
  -g "ipsc=cs:iPSC|cs:hiPSC|induced pluripotent"

# Search KERs for concordance evidence
aop-wiki-cli search-kers-for-concordance-text

# Harmonize KER evidence tables
aop-wiki-cli harmonize-ker-evidence

# Search a term across AOPs, Events and KERs
aop-wiki-cli search "apoptosis"

# Narrow to one entity type, or to specific fields on it
aop-wiki-cli search "apoptosis" --entity-type aop
aop-wiki-cli search "oxidative stress" --entity-type ker --fields empirical_support,description

# Match inside words, so 'apopto' also finds 'apoptotic'
aop-wiki-cli search "apopto" --substring

# Run a saved config instead of an ad-hoc term
aop-wiki-cli search --config regulatory_relevance

# See which fields each entity type exposes to the search
aop-wiki-cli search --list-fields

# Collect the AOPs, KEs and KERs for a term set, then pair each AOP's MIEs with its AOs
aop-wiki-cli pair-mies-and-aos dili_aops

# Check a Key Event's assigned level of biological organization against its own
# description. Offline and free: it searches the description for words drawn from
# the EMOD LinkML schema's definition of each level. Defaults to every Event.
aop-wiki-cli event-content-internal-alignment
aop-wiki-cli event-content-internal-alignment --ke-ids 1908,1909

# A second opinion on the same level check, from a model. Opt-in and costs one
# Anthropic API request per Event (needs ANTHROPIC_API_KEY or an `ant auth login`
# profile). One of --ke-ids or --limit is required, so a whole-snapshot run is
# never accidental.
aop-wiki-cli event-level-llm-review --ke-ids 97,1908
aop-wiki-cli event-level-llm-review --limit 10

# Collect and harmonize seizure AOP data (interactive review)
uv run python scripts/seizure_aops/runner.py collect-harmonized-seizure-aops
uv run python scripts/seizure_aops/runner.py collect-harmonized-seizure-aops --date 02-20-2026

# Manually review match results from a JSON file
uv run python scripts/seizure_aops/runner.py manually-review-matches <input_file.json> [--threshold 0.9]

# Concrete example - with future oriented date
uv run python scripts/seizure_aops/runner.py manually-review-matches outputs/seizure_aops/03-14-2026/mapping_ke_description_to_harmonized_ke_03-14-2026.json --threshold 0.9
```

## DILI AOP Collection

`aop-wiki-cli pair-mies-and-aos dili_aops` collects every AOP whose key events include a hepatic term,
along with those AOPs' key events and KERs, and writes a table pairing each AOP's molecular initiating
events with its adverse outcomes. See [docs/dili_aop_collection.md](docs/dili_aop_collection.md) for the
search terms, the outputs, and how to adapt the config to another organ or disease area.

## Database identifiers

The XML export gives an Event's level of biological organization by name only. The
AOP-Wiki production database identifies each level by an integer, which a record
written for that database needs. The ids are kept in
`src/aop_wiki_cli/database_ids.py`:

| Database id | Level of biological organization |
|---|---|
| 1 | Molecular |
| 2 | Cellular |
| 3 | Tissue |
| 4 | Organ |
| 5 | Individual |
| 6 | Population |

```python
from aop_wiki_cli.database_ids import LEVEL_OF_BIOLOGICAL_ORGANIZATION_IDS

LEVEL_OF_BIOLOGICAL_ORGANIZATION_IDS["Organ"]  # 4
```

## Search

`search` is the one text-search command. Give it a term to search ad hoc, or
`--config` to run a saved set of search parameters from `aop_wiki_cli.configs`.

```bash
aop-wiki-cli search "oxidative stress" [--entity-type aop,ker] [--fields abstract,description]
aop-wiki-cli search --config regulatory_relevance
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--config` | none | Run a saved config instead of an ad-hoc term |
| `--entity-type` / `-e` | all | `aop`, `event`, `ker`, comma-separated for several |
| `--fields` | all text fields | Field names to search on each entity type |
| `--substring` | off | Match inside words (`apopto` finds `apoptotic`) |
| `--format` | `both` | `both`, `csv` or `json` (ad-hoc searches) |
| `--co-occurrence-only` / `-c` | off | Config searches: keep only co-occurrence matches |
| `--date` / `-d` | today | Date of the cached entity data to search (MM-DD-YYYY) |
| `--force-refresh` / `-f` | off | Re-parse the XML instead of using the cache |
| `--list-fields` | off | Print the searchable fields and exit |

**Matching.** Terms are case-insensitive and whole-word by default, matched
after HTML is stripped, so `apoptosis` does not match `apoptotic` unless
`--substring` is passed. Multi-word phrases tolerate any whitespace between
words. Each match carries the sentence it was found in; a match inside a
sentence the extractor cannot close cleanly is still reported, with a snippet
count of 0.

**Fields.** With no `--fields`, each entity type searches its own curated list
of text-bearing fields — free text, titles and references, not IDs, counts or
scores. Run `--list-fields` to see them. When several entity types are searched
and a named field belongs to only some of them, the others search whatever of
the named fields they do have, and say so. A type with none of the named
fields is skipped.

**Configs.** `--config` loads `SEARCH_PARAMS` and `OUTPUT_CONFIG` from a module
in `aop_wiki_cli.configs`, giving you multi-term screens, co-occurrence pairs,
exclusion terms and priority fields. `--entity-type`, `--fields` and
`--substring` narrow or redirect a config's own parameters, and a run narrowed
that way writes to its own filename so it cannot overwrite the config's
results. `--substring` applies to the config's terms and co-occurrence pairs;
exclusion terms stay whole-word, so a short exclusion term can't knock out
unrelated entities. Unknown `--fields` names are refused. Redirecting a config at an entity type that has none of its fields is
refused rather than silently returning nothing. Configs using the
`entities_and_fields` or `event_to_aop` modes define their own entities and
fields, so they reject those overrides outright.

**Output.** An ad-hoc term writes to `<data-dir>/outputs/full_text_search/`:
one CSV/JSON pair per entity type with matches, plus a combined pair when more
than one type was searched. `--format` and `--co-occurrence-only` each belong
to one mode (term and config respectively) and are refused in the other. A CSV row is one entity + field, with the snippets from
that field joined by ` | `; per-entity CSVs add that type's own metadata columns
(event `integration_score`, KER `has_any_tables`, and so on). The JSON keeps the
full per-entity results, grouped by field, alongside the flattened rows. A
config search writes to the directory its `OUTPUT_CONFIG` names.

**Not yet covered.** Stressors are not searchable: the XML carries `<stressor>`
records, but no parser collects them into entities yet.

## Seizure AOP Workflow

Use this workflow to generate seizure-specific outputs, then move the selected files to the target project input folder.

### Two-Stage Human Review Process

The seizure workflow includes interactive human review for quality control:

1. **Stage 1: KE Descriptions → Harmonized KEs** - Review fuzzy matches between Key Event
   descriptions from the source workbook and harmonized KE titles
2. **Stage 2: Target Families → Events** - Review fuzzy matches between target family labels
   and AOP-Wiki event titles

During each stage, you'll be prompted to accept (`y`), reject (`n`), or quit (`q`) each match
below the confidence threshold. Rejected matches allow you to suggest a better match.

### Seizure AOP Workflow-Specific Caching Behavior

The workflow uses two curated input files:

- **KE description mappings**: `reviewed_ke_description_to_harmonized_ke_mapping.json`
- **Event-target family mappings**: `curated_event-target_family_mappings.json`

Both ship with the tool (`src/aop_wiki_cli/data/curated/`). A copy placed at
`<data-dir>/curated/<filename>` overrides the shipped one, which is how a fresh
round of review is adopted: copy the reviewed file out of the dated output
folder into `<data-dir>/curated/` (and into `src/aop_wiki_cli/data/curated/` to
ship it). Whenever a curated file is found, interactive review is skipped.

To regenerate matches (bypass curated inputs), use `--skip-curated`.

### CLI Options

```bash
# Basic usage (uses cached curations if available)
uv run python scripts/seizure_aops/runner.py collect-harmonized-seizure-aops

# Specify a cache date for AOP-Wiki data
uv run python scripts/seizure_aops/runner.py collect-harmonized-seizure-aops --date MM-DD-YYYY

# Force refresh of AOP-Wiki XML data
uv run python scripts/seizure_aops/runner.py collect-harmonized-seizure-aops --force-refresh

# Skip curated inputs and regenerate via fuzzy matching + review
uv run python scripts/seizure_aops/runner.py collect-harmonized-seizure-aops --skip-curated
```

### Export to Target Project

```bash
# Preview file moves (recommended)
./export_ready_for_emod_upload.sh --date MM-DD-YYYY --output /path/to/target/inputs/seizure_aops --dry-run

# Execute file moves
./export_ready_for_emod_upload.sh --date MM-DD-YYYY --output /path/to/target/inputs/seizure_aops
```

### Output Files

Outputs are written to `<data-dir>/outputs/seizure_aops/{date}/`:

| File | Description |
| ---- | ----------- |
| `harmonized_events_{date}.csv` | Harmonized key events ready for analysis |
| `harmonized_events_with_wiki_content_{date}.json` | Events enriched with AOP-Wiki metadata |
| `assays_{date}.csv` | Assay data mapped to events |
| `seizure_aop_events_{date}.xlsx` | Combined workbook with all seizure AOP data |
| `mapping_ke_description_to_harmonized_ke_{date}.json` | KE description to harmonized KE mappings |
| `post_analysis_event_to_assays_{date}.json` | Event-to-assay mappings via target families |
| `biological_target_families_{date}.json` | Target family definitions |
| `aop_to_harmonized_events_validation_{date}.json` | Validation results comparing with AOP-Wiki |

## LLM-based annotation options

The `src/aop_wiki_cli/annotation_scripts` subpackage includes scripts that run a series of content
parsing steps, followed by a combination of calls to BioPortal and the Anthropic API for the purpose
of structuring free text to align with the KE and Assay data model, while also adding bio-ontology
annotations. LLM prompt templates live in `prompts.py` and API plumbing in `llm.py`, so the workflow
modules read as control flow.

### API keys

The annotation scripts read two keys from a `.env` file in the repository root
(loaded via python-dotenv). Copy the sample and fill in both values:

```sh
cp .env.sample .env
```

| Variable | Where to get it | What happens without it |
|---|---|---|
| `BIOPORTAL_API_KEY` | Shown on your [BioPortal account page](https://bioportal.bioontology.org/account) after registering | `annotate_ke` exits immediately — BioPortal search is required |
| `ANTHROPIC_API_KEY` | [Anthropic Console](https://console.anthropic.com/) → API keys | Title extraction and term ranking fall back to rule-based parsing and interactive manual selection; assay extraction (opt-in via `--with-assays`) refuses to run |

```sh
# List an AOP's KEs with annotation status (read-only; cache date defaults to today)
uv run python -m aop_wiki_cli.annotation_scripts.annotate_ke --aop 173

# Annotate every pending KE in an AOP
uv run python -m aop_wiki_cli.annotation_scripts.annotate_ke --aop 173 --annotate-all

# Annotate a single KE by ID
uv run python -m aop_wiki_cli.annotation_scripts.annotate_ke --ke-id 1702

# Annotate a cluster of KEs across AOPs in one run
uv run python -m aop_wiki_cli.annotation_scripts.annotate_ke --ke-ids 68,177,227

# Re-annotate a specific field while keeping all other values
uv run python -m aop_wiki_cli.annotation_scripts.annotate_ke --ke-id 1702 --force-on assays

# Re-annotate all fields from scratch
uv run python -m aop_wiki_cli.annotation_scripts.annotate_ke --ke-id 1702 --force

# Add a comment to an existing KE annotation
uv run python -m aop_wiki_cli.annotation_scripts.annotate_ke --ke-id 1702 --add-comment "needs review"

# Specify a cache date (default: today)
uv run python -m aop_wiki_cli.annotation_scripts.annotate_ke --aop 173 --date 04-28-2026

# Collects summary stats from the annotations & produces a standalone assays file
uv run python -m aop_wiki_cli.annotation_scripts.summarize_annotations

# Converts the assays JSON to a CSV
uv run python -m aop_wiki_cli.annotation_scripts.export_assays_to_csv

# Compare KE annotations against the AOP-Wiki cache
uv run python -m aop_wiki_cli.annotation_scripts.compare_ke_annotations
```

Valid `--force-on` fields: `biological_organization`, `cell_term`, `organ_term`,
`cellular_component`, `biological_object`, `biological_process`, `phenotype`, `assays`.
(`biological_action` is always recomputed from the title.)

### Interactive annotation via Claude Code

When working in Claude Code, invoke the `annotate-kes` skill
(`/annotate-kes <aop_id>` or `/annotate-kes <ke_id,ke_id,...>`) to interactively annotate
Key Events one at a time, with the opportunity to review and comment after each KE.

### Grouping similar Key Events

`collect_similar_events.py` groups AOP-Wiki Key Events that describe the same underlying
biology, using a three-pass LLM workflow: intra-batch grouping, cross-batch consolidation,
and a straggler sweep. Each group is classified as `merge`, `soda` (same object, directionally
opposite), `same_object_different_process`, or `similar_event_different_biological_context`,
and records whether its members co-occur in the same AOP (distinguishing non-OFA from
open-for-adoption AOPs). Results are written to `outputs/ke_groupings/<date>/`; per-batch
caches let interrupted runs resume without re-calling the LLM.

```sh
# Group similar KEs (uses today's event cache by default)
uv run python -m aop_wiki_cli.annotation_scripts.collect_similar_events
uv run python -m aop_wiki_cli.annotation_scripts.collect_similar_events --date 11-25-2026

# Sample logs at end of run 
2026-11-25 19:01:11,756 - INFO - Done. 
108 merge groups (282 events), 
30 SODA groups (69 events), 
154 similar-object groups (345 events), 
180 different-context groups (431 events). 
1478 processed events (402 ungrouped, 0 not yet processed).
Final output: outputs/ke_groupings/11-25-2026/ke_similar_events_11-25-2026_pass3.json

# Compare the Pass 2 and Pass 3 groupings, optionally exporting the changes (JSON/CSV)
uv run python -m aop_wiki_cli.annotation_scripts.compare_pass_2_vs_pass_3 \
    <path>/ke_similar_events_<date>_pass2.json \
    <path>/ke_similar_events_<date>_pass3.json \
    --changes-json changes_pass2_to_pass3.json --changes-csv changes_pass2_to_pass3.csv

# Compare two full grouping runs (e.g. different models or dates) by member overlap
uv run python -m aop_wiki_cli.annotation_scripts.compare_grouping_runs \
    --file-a <path>/ke_similar_events_<date>_pass3.json \
    --file-b <path>/ke_similar_events_<date>_pass3.json \
    --crosswalk-csv crosswalk.csv
```

For the November 2026 comparison of the Opus 4.5 baseline against
`claude-sonnet-5-5` (thinking off vs on) — methodology, results, caveats, and the
decision on which run feeds downstream steps — see
[docs/ke_grouping_model_comparison.md](docs/ke_grouping_model_comparison.md).

## Development

### Project Organization

- **Entry point**: the `aop-wiki-cli` console script, defined by `aop_wiki_cli.cli:app`
- **Source code**: all production code is in `src/aop_wiki_cli/`, organized by functional domain
- **Configuration**: analysis configurations are in `src/aop_wiki_cli/configs/`
- **Path resolution**: `src/aop_wiki_cli/paths.py` resolves every input, output,
  cache and log root; modules never build paths from bare relative strings
- **Tests**:
  - Unit and integration tests are in `tests/` at project root
  - One test has been created as a shell script at project root
- **Scripts**: Catch all space for "scripts"

### Testing

```bash
# Run the test suite
uv run pytest

# Run a test that all CLI functions are running with standard params
bash test_cli_integration.sh

# Alt version - just view results, using grep
bash test_cli_integration.sh 2>&1 | grep -E "(Testing:|PASSED|FAILED|Test Summary)"
```

Packaging itself is not covered by the test suite. To verify that the tool still installs and runs from outside a
clone — after any change to the package layout, the entry point, or `src/aop_wiki_cli/paths.py` — work through
[docs/module_testing.md](docs/module_testing.md).

## Project Structure ()

```sh
aop_wiki_cli/
├── pyproject.toml                      # Project metadata, dependencies, entry point
├── test_cli_integration.sh             # CLI integration tests
├── export_ready_for_emod_upload.sh     # Seizure output export script
│
├── src/aop_wiki_cli/             # The installable package
│   ├── cli.py                    # Typer app; the `aop-wiki-cli` entry point
│   ├── __main__.py               # `python -m aop_wiki_cli`
│   ├── paths.py                  # Data-directory and package-data resolution
│   ├── analysis/                 # Post-extraction analytics
│   ├── collection/               # Needs refactoring
│   ├── parsers/                  # Parser for the XML and other sources
│   ├── search/                   # Text and reference searching
│   ├── harmonization/            # KER Evidence table standardization
│   ├── data_export/              # File generation (CSV, Excel, JSON)
│   ├── utilities/                # Shared helper functions
│   ├── configs/                  # Analysis configuration files
│   └── data/                     # Files shipped in the wheel
│       ├── seizure_aops/         # Behl seizure AOP workbook
│       └── curated/              # Human-reviewed mapping inputs
│
├── tests/                        # Unit and integration tests
├── docs/                         # Project documentation
├── outputs_for_vc/               # Curated outputs for version control
└── ...
```

At runtime, under the data directory (`--data-dir`, `$AOP_WIKI_CLI_DATA_DIR`, or cwd):

```sh
<data-dir>/
├── inputs/                       # Optional user-supplied inputs
├── curated/                      # Optional overrides of the shipped curated files
├── outputs/                      # Generated outputs
│   ├── seizure_aops/             # Seizure workflow outputs
│   ├── event_rankings/           # Event ranking results
│   ├── ker_evidence/             # KER evidence data
│   ├── ker_lookups/              # KER lookups by key event
│   ├── full_text_search/         # ad-hoc `search` results (CSV + JSON)
│   └── cache/                    # Cached XML/JSON data
├── xml_inputs/                   # Downloaded AOP-Wiki XML files
└── logs/                         # Log files
```

## License

This project is licensed under the [MIT License](LICENSE).

Copyright (c) 2026 Ginnie Hench
