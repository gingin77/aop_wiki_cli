"""
Unit tests for the full-text search command's building blocks.

Tests cover:
- Entity type and field resolution from CLI-style strings
- Substring vs. word-boundary matching
- Flattening search results into one row per entity + field
- Multi-entity orchestration and summary counts
- Output filename construction
- Narrowing a saved config with CLI overrides

Examples:
    Run all tests::

        $ uv run python -m tests.test_full_text_search

    Or directly::

        $ python -m pytest tests/test_full_text_search.py
"""

import pytest

# Import directly from submodules to match the other search tests and avoid
# the circular import between parsers and analysis at package level.
from aop_wiki_cli.search.full_text_fields import (
    SEARCHABLE_FIELDS,
    normalize_entity_types,
    resolve_fields,
    describe_fields,
)
from aop_wiki_cli.search.full_text_search import build_match_rows, entity_title
from aop_wiki_cli.search.search_text_by_field import (
    build_term_pattern,
    search_entity_data,
    seek_search_phrase_in_field_text,
)
from aop_wiki_cli.data_export.full_text_search_export import (
    full_text_results_filename,
    slugify_term,
)


# ============================================================================
# Entity type resolution
# ============================================================================

def test_normalize_entity_types_defaults_to_all():
    """No entity type given means all three searchable types."""
    assert normalize_entity_types(None) == ['aops', 'events', 'kers']
    assert normalize_entity_types('') == ['aops', 'events', 'kers']


def test_normalize_entity_types_accepts_singular_and_plural():
    """Both 'ker' and 'kers' resolve to the internal plural key."""
    assert normalize_entity_types('ker') == ['kers']
    assert normalize_entity_types('kers') == ['kers']
    assert normalize_entity_types('AOP') == ['aops']
    assert normalize_entity_types('event') == ['events']
    assert normalize_entity_types('key event') == ['events']


def test_normalize_entity_types_orders_and_dedupes():
    """Order is stable regardless of how the user listed the types."""
    assert normalize_entity_types('ker,aop,ker') == ['aops', 'kers']


def test_normalize_entity_types_rejects_unknown():
    """An unrecognized entity type names the valid choices."""
    with pytest.raises(ValueError) as excinfo:
        normalize_entity_types('stressor')
    assert 'stressor' in str(excinfo.value)
    assert 'aop, event, ker' in str(excinfo.value)


# ============================================================================
# Field resolution
# ============================================================================

def test_resolve_fields_defaults_to_full_curated_lists():
    """With no --fields, each entity type searches its whole curated list."""
    fields_by_entity, skipped = resolve_fields(['aops', 'kers'], None)
    assert fields_by_entity['aops'] == SEARCHABLE_FIELDS['aops']
    assert fields_by_entity['kers'] == SEARCHABLE_FIELDS['kers']
    assert skipped == {}


def test_resolve_fields_narrows_to_requested():
    """Explicit fields narrow the search."""
    fields_by_entity, skipped = resolve_fields(['kers'], 'description,empirical_support')
    assert fields_by_entity['kers'] == ['description', 'empirical_support']
    assert skipped == {}


def test_resolve_fields_skips_field_a_type_does_not_have():
    """A field valid for one selected type is skipped for the others, not fatal."""
    fields_by_entity, skipped = resolve_fields(['aops', 'kers'], 'abstract,description')
    # 'abstract' is AOP-only, 'description' is KER-only
    assert fields_by_entity['aops'] == ['abstract']
    assert fields_by_entity['kers'] == ['description']
    assert skipped == {'aops': ['description'], 'kers': ['abstract']}


def test_resolve_fields_rejects_field_no_type_has():
    """A field belonging to no selected type is an error that lists valid fields."""
    with pytest.raises(ValueError) as excinfo:
        resolve_fields(['events'], 'not_a_field')
    message = str(excinfo.value)
    assert 'not_a_field' in message
    assert 'measurement_method' in message


def test_describe_fields_uses_user_facing_labels():
    """--list-fields reports singular labels, not internal keys."""
    described = describe_fields(['kers'])
    assert list(described) == ['ker']
    assert 'empirical_support' in described['ker']


# ============================================================================
# Matching behavior
# ============================================================================

def test_word_boundary_matching_is_the_default():
    """'apoptosis' does not match 'apoptotic' without --substring."""
    text = "<p>The cells underwent apoptotic changes over 24 hours.</p>"
    assert seek_search_phrase_in_field_text(text, "apoptosis")['found'] is False


def test_substring_matching_crosses_word_boundaries():
    """--substring lets a stem match longer words."""
    text = "<p>The cells underwent apoptotic changes over 24 hours.</p>"
    assert seek_search_phrase_in_field_text(text, "apopto", substring=True)['found'] is True


def test_substring_pattern_drops_anchors_but_keeps_whitespace_flexibility():
    """The pattern builder keeps multi-word phrases tolerant of whitespace."""
    assert build_term_pattern('oxidative stress') == r'\boxidative\s+stress\b'
    assert build_term_pattern('oxidative stress', substring=True) == r'oxidative\s+stress'


def test_search_entity_data_honors_substring_param():
    """search_params['substring'] reaches the matcher."""
    entities = {
        "1": {"title": "Mitochondrial dysfunction", "description": "Leads to apoptotic cell death."},
    }
    params = {"fields_to_search": ["description"], "terms": ["apopto"]}

    _, strict_results = search_entity_data(entities, params)
    assert strict_results == {}

    _, loose_results = search_entity_data(entities, {**params, "substring": True})
    assert "1" in loose_results


# ============================================================================
# Row flattening
# ============================================================================

def _ker_fixture():
    """A KER search result plus the entity data the rows draw metadata from."""
    results = {
        "1234": {
            "entity_id": "1234",
            "title": "",
            "terms_found": ["apoptosis"],
            "matched_fields": ["empirical_support", "description"],
            "snippets_by_field": {
                "empirical_support": ["Rats showed apoptosis.", "Also apoptosis in mice."],
                "description": ["Apoptosis of hepatocytes follows."],
            },
        }
    }
    entities = {
        "1234": {
            "upstream_ke": {"id": "55", "title": "Oxidative stress"},
            "downstream_ke": {"id": "66", "title": "Cell death"},
            "has_any_tables": True,
            "aop_ids": ["37", "38"],
            "completion_score": {"percent": 72.5},
        }
    }
    return results, entities


def test_build_match_rows_makes_one_row_per_entity_and_field():
    """Two matched fields on one KER produce two rows, not one and not three."""
    results, entities = _ker_fixture()
    rows = build_match_rows('kers', results, entities)

    assert len(rows) == 2
    assert [row['field'] for row in rows] == ['description', 'empirical_support']
    assert all(row['entity_id'] == '1234' for row in rows)
    assert all(row['entity_type'] == 'ker' for row in rows)


def test_build_match_rows_joins_snippets_within_a_field():
    """Multiple snippets from one field share a cell and are counted."""
    results, entities = _ker_fixture()
    rows = {row['field']: row for row in build_match_rows('kers', results, entities)}

    empirical = rows['empirical_support']
    assert empirical['snippet_count'] == 2
    assert ' | ' in empirical['snippets']
    assert rows['description']['snippet_count'] == 1


def test_build_match_rows_carries_entity_metadata():
    """Type-specific metadata rides along on every row for that entity."""
    results, entities = _ker_fixture()
    rows = build_match_rows('kers', results, entities)

    for row in rows:
        assert row['has_any_tables'] is True
        assert row['aop_ids'] == ['37', '38']
        assert row['completion_percent'] == 72.5


def test_ker_rows_are_titled_by_their_key_event_pair():
    """KERs carry no title, so they are labelled upstream -> downstream."""
    results, entities = _ker_fixture()
    rows = build_match_rows('kers', results, entities)
    assert all(row['title'] == 'Oxidative stress -> Cell death' for row in rows)


def test_entity_title_falls_back_when_entity_data_is_missing():
    """A result with no matching entity record still gets a usable title."""
    assert entity_title('kers', '9', {}, {'title': ''}) == 'N/A'
    assert entity_title('events', '9', {'title': 'Cell death'}, {}) == 'Cell death'


def test_build_match_rows_sorts_numeric_ids_numerically():
    """Rows sort by entity ID as a number, so 11 precedes 107, then by field."""
    results = {
        "107": {"entity_id": "107", "title": "C", "matched_fields": ["title"], "snippets_by_field": {}},
        "11": {"entity_id": "11", "title": "B", "matched_fields": ["title", "abstract"], "snippets_by_field": {}},
        "2": {"entity_id": "2", "title": "A", "matched_fields": ["title"], "snippets_by_field": {}},
    }
    rows = build_match_rows('aops', results, {})
    assert [(r['entity_id'], r['field']) for r in rows] == [
        ('2', 'title'), ('11', 'abstract'), ('11', 'title'), ('107', 'title')
    ]


def test_build_match_rows_sorts_non_numeric_ids_after_numeric_ones():
    """Non-numeric IDs still sort deterministically, just behind the numbers."""
    results = {
        "ker_b": {"entity_id": "ker_b", "title": "B", "matched_fields": ["title"], "snippets_by_field": {}},
        "3": {"entity_id": "3", "title": "A", "matched_fields": ["title"], "snippets_by_field": {}},
        "ker_a": {"entity_id": "ker_a", "title": "C", "matched_fields": ["title"], "snippets_by_field": {}},
    }
    rows = build_match_rows('aops', results, {})
    assert [r['entity_id'] for r in rows] == ['3', 'ker_a', 'ker_b']


def test_match_row_with_no_snippet_is_still_a_row():
    """A match whose sentence could not be closed cleanly still reports the field."""
    results = {
        "7": {"entity_id": "7", "title": "An event", "matched_fields": ["description"],
              "snippets_by_field": {}}
    }
    rows = build_match_rows('events', results, {})
    assert len(rows) == 1
    assert rows[0]['snippet_count'] == 0
    assert rows[0]['snippets'] == ''


# ============================================================================
# Output filenames
# ============================================================================

def test_slugify_term_handles_punctuation_and_spaces():
    assert slugify_term('oxidative stress') == 'oxidative_stress'
    assert slugify_term('TNF-alpha / IL-6') == 'tnf_alpha_il_6'
    assert slugify_term('!!!') == 'search'


def test_slugify_term_truncates_without_trailing_underscore():
    slug = slugify_term('a' * 30 + ' ' + 'b' * 30)
    assert len(slug) <= 40
    assert not slug.endswith('_')


def test_filenames_distinguish_combined_from_per_entity():
    assert full_text_results_filename('apoptosis', '09-18-2026', 'csv') == \
        'full_text_search_apoptosis_09-18-2026.csv'
    assert full_text_results_filename('apoptosis', '09-18-2026', 'json', 'ker') == \
        'full_text_search_apoptosis_kers_09-18-2026.json'



# ============================================================================
# Config overrides on the unified `search` command
# ============================================================================

def _regulatory_style_params():
    """A config shaped like the shipped event-oriented screens."""
    return {
        "entity": ["events"],
        "fields_to_search": ["measurement_method", "regulatory_relevance"],
        "terms": ["OECD", "test guideline"],
        "priority_field": "measurement_method",
    }


def test_config_overrides_left_alone_when_nothing_is_passed():
    """A plain config run is untouched by the override step."""
    from aop_wiki_cli.cli import _apply_config_overrides
    params = _regulatory_style_params()
    result = _apply_config_overrides(params, None, None, False)
    assert result == params


def test_entity_override_redirects_the_config():
    """--entity-type replaces the config's own entity list."""
    from aop_wiki_cli.cli import _apply_config_overrides
    params = _regulatory_style_params()
    params["fields_to_search"] = ["description"]  # a field KERs do have
    result = _apply_config_overrides(params, 'ker', None, False)
    assert result["entity"] == ["kers"]
    # the original is not mutated
    assert params["entity"] == ["events"]


def test_fields_override_replaces_and_drops_stale_priority_field():
    """A priority_field that is no longer searched is dropped, not left dangling."""
    from aop_wiki_cli.cli import _apply_config_overrides
    result = _apply_config_overrides(_regulatory_style_params(), None, 'description', False)
    assert result["fields_to_search"] == ['description']
    assert 'priority_field' not in result


def test_fields_override_keeps_priority_field_when_still_searched():
    """A priority_field inside the new field list survives."""
    from aop_wiki_cli.cli import _apply_config_overrides
    result = _apply_config_overrides(
        _regulatory_style_params(), None, 'measurement_method,description', False
    )
    assert result["priority_field"] == 'measurement_method'


def test_substring_override_sets_the_flag():
    """--substring reaches the search params the config produced."""
    from aop_wiki_cli.cli import _apply_config_overrides
    result = _apply_config_overrides(_regulatory_style_params(), None, None, True)
    assert result["substring"] is True


def test_entity_override_refuses_when_no_field_survives():
    """
    Redirecting a config at an entity type without any of its fields is an
    error, not a silent zero-match run that overwrites the config's output.
    """
    import typer
    from aop_wiki_cli.cli import _apply_config_overrides
    with pytest.raises(typer.Exit):
        # measurement_method / regulatory_relevance are event-only fields
        _apply_config_overrides(_regulatory_style_params(), 'ker', None, False)


def test_entity_override_allowed_when_fields_are_named_too():
    """Naming fields explicitly is the documented way to redirect a config."""
    from aop_wiki_cli.cli import _apply_config_overrides
    result = _apply_config_overrides(_regulatory_style_params(), 'ker', 'description', False)
    assert result["entity"] == ["kers"]
    assert result["fields_to_search"] == ['description']


def run_all_tests():
    """Run all test functions."""
    print("\n" + "=" * 60)
    print("RUNNING FULL TEXT SEARCH TESTS")
    print("=" * 60)

    for name, func in sorted(globals().items()):
        if name.startswith('test_') and callable(func):
            func()
            print(f"✓ {name}")

    print("\n" + "=" * 60)
    print("ALL TESTS PASSED ✓")
    print("=" * 60 + "\n")


if __name__ == "__main__":
    run_all_tests()
