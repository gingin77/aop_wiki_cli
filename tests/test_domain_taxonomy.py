"""Rule-matching checks for the domain analysis in scripts/domain_analysis/."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "domain_analysis"))

from classify_domains import ORGAN_RULES, TOX_RULES, classify_aop, classify_event, match_rules  # noqa: E402


def organs(text):
    return set(match_rules(text, ORGAN_RULES))


def tox(text):
    return set(match_rules(text, TOX_RULES))


def test_stems_match_at_word_start_only():
    assert "Liver / hepatobiliary" in organs("Increased, hepatocyte apoptosis")
    assert "Kidney / urinary system" in organs("Increased, renal tubular necrosis")
    assert "Kidney / urinary system" not in organs("Decreased, adrenal weight")


def test_greek_letter_does_not_block_a_match():
    assert "Metabolic / adipose / endocrine pancreas" in organs("Activation, PPARα")


def test_known_false_positives_are_excluded():
    assert "Endocrine system" not in organs("Increased, ER stress")
    assert "Endocrine system" not in organs("Reduction, Prostaglandin E2 concentration")
    assert "Respiratory system" not in organs("Inhibition, mitochondrial respiratory chain")
    assert "Acute toxicity / lethality" not in tox("Increase, Cell death")
    assert "Acute toxicity / lethality" not in tox("Decrease, Steroidogenic acute regulatory protein")
    assert "Acute toxicity / lethality" in tox("Increased, Mortality")


def test_event_uses_structured_terms_and_level():
    event = {"title": "Increase, Cell injury/death", "organ_term": {"term": "liver"},
             "cell_term": {"term": None}, "ecs": [], "taxonomy_terms": [],
             "level_of_biological_organization": "Population"}
    labels = classify_event(event)
    assert "Liver / hepatobiliary" in labels.organ
    assert "Hepatotoxicity" in labels.tox
    assert "Ecotoxicity / population-level effects" in labels.tox


def test_aop_primary_labels_come_from_title_and_adverse_outcome():
    events = {
        "1": {"title": "Inhibition, Acetylcholinesterase", "ecs": []},
        "2": {"title": "Increased, Mortality", "ecs": []},
        "3": {"title": "Increased, hepatocyte apoptosis", "ecs": []},
    }
    event_labels = {ke_id: classify_event(event) for ke_id, event in events.items()}
    aop = {"title": "AChE inhibition leading to mortality", "event_ids": ["1", "2", "3"], "ao_ids": ["2"]}
    primary, supporting_organ, _ = classify_aop(aop, event_labels)
    assert set(primary.organ) == {"Nervous system"}
    assert {"Neurotoxicity", "Acute toxicity / lethality"} <= set(primary.tox)
    assert "Liver / hepatobiliary" in supporting_organ
