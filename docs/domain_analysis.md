# Domain analysis: organ systems and toxicity types

`scripts/domain_analysis/` classifies every AOP and Key Event in the AOP-Wiki XML export by organ system and
by type of toxicity (hepatotoxicity, neurotoxicity, immunotoxicity, acute toxicity and so on).

```bash
uv run python scripts/domain_analysis/classify_domains.py
uv run python scripts/domain_analysis/classify_domains.py --date 12-26-2026 \
    --output-dir outputs_for_vc/domain_analysis/12-26-2026
```

## Files

| File | Purpose |
|---|---|
| `scripts/domain_analysis/classify_domains.py` | Collects AOPs and Key Events with the library parsers, classifies them, writes the outputs |
| `scripts/domain_analysis/domain_taxonomy.py` | The keyword rules. Edit this file to change a classification |

## Method

1. AOPs and Key Events are isolated with `collect_aops_from_xml` and `collect_events_from_xml`.
2. Each Key Event is matched against the keyword rules using its title and short name, its structured organ
   term and cell term, and its event components (biological process and object). A Key Event at the
   Population level, or one whose taxonomic applicability lists only non-mammalian taxa, is also labelled
   ecotoxicity.
3. Each AOP gets its *primary* labels from its own title and short name and from the labels of its adverse
   outcome Key Events. Labels that only come from its other Key Events are reported as *supporting* labels.
   An AOP with no primary label on an axis falls back to the label carried by most of its Key Events.
4. Every organ system implies an organ-directed toxicity type (liver gives hepatotoxicity). Cross-cutting
   toxicity types (carcinogenicity, genotoxicity, developmental toxicity, acute toxicity / lethality,
   ecotoxicity, cytotoxicity / cellular stress, fibrosis, systemic toxicity) have their own rules.

A record can carry several labels on each axis. The evidence columns name the rule and the field that
produced each label.

## Outputs

Written to `<data-dir>/outputs/domain_analysis/<date>/`, or to `--output-dir`.

| File | Content |
|---|---|
| `aop_classifications_<date>.csv` | One row per AOP: id, title, primary and supporting labels, evidence |
| `ke_classifications_<date>.csv` | One row per Key Event: id, title, labels, evidence |
| `aop_groupings_<date>.json` / `.md` | AOP ids and titles grouped by toxicity type and by organ system |
| `ke_groupings_<date>.json` / `.md` | Key Event ids and titles grouped the same way |
| `domain_summary_<date>.md` | Counts of AOPs and Key Events per label |

## Limitations

- The rules are keywords, not curation. Nothing has been reviewed by a toxicologist, so treat a label as a
  screening result and check the evidence column before relying on it.
- Key Event descriptions are not searched, to keep false matches down. A Key Event whose title names only a
  gene or pathway (for example "Activation, AhR") is left without an organ system.
- The ecotoxicity label depends partly on taxonomic applicability, which many records leave empty, and
  zebrafish-only records are labelled ecotoxicity even where the fish is a human-health model.
- "Acute toxicity / lethality" is matched from mortality and lethality wording. AOP-Wiki does not record
  exposure duration, so the label cannot separate acute from chronic lethality.
