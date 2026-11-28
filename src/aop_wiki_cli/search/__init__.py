"""
Search Module

Provides text and reference searching functionality for AOP-Wiki entities.

Public API:
    - search_entity_data: Main entity text search function
    - run_full_text_search: Single-term search across AOP/Event/KER entity types
    - find_kers_containing_events: KERs having a given key event as an endpoint
    - screen_aop_wiki_fields_for_input_terms: Search specific fields with term parameters
    - search_citations_by_field: Search references by single field
    - search_citations_cross_field: Search references across multiple fields
    - search_citations_by_combination: Search references with AND/OR logic
    
Note: seek_search_phrase_in_field_text and add_search_result are internal functions.
For testing, import directly from aop_wiki_cli.search.search_text_by_field to avoid circular imports.
"""

from aop_wiki_cli.search.search_text_by_field import (
    search_entity_data,
    screen_aop_wiki_fields_for_input_terms,
)

from aop_wiki_cli.search.result_processors import (
    serialize_search_results,
    filter_by_co_occurrence,
    sort_by_priority_field,
)

from aop_wiki_cli.search.search_references import (
    search_citations_by_field,
    search_citations_cross_field,
    search_citations_by_combination,
)

from aop_wiki_cli.search.full_text_search import (
    run_full_text_search,
    search_entity_type,
    build_match_rows,
)

from aop_wiki_cli.search.full_text_fields import (
    SEARCHABLE_FIELDS,
    DEFAULT_ENTITY_TYPES,
    ENTITY_TYPE_LABELS,
    normalize_entity_types,
    resolve_fields,
    describe_fields,
)

from aop_wiki_cli.search.event_first_search import (
    search_events_to_aops,
    find_events_by_title_terms,
    find_aops_containing_events,
    find_kers_containing_events,
)

__all__ = [
    'search_entity_data',
    'run_full_text_search',
    'search_entity_type',
    'build_match_rows',
    'SEARCHABLE_FIELDS',
    'DEFAULT_ENTITY_TYPES',
    'ENTITY_TYPE_LABELS',
    'normalize_entity_types',
    'resolve_fields',
    'describe_fields',
    'screen_aop_wiki_fields_for_input_terms',
    'search_citations_by_field',
    'search_citations_cross_field',
    'search_citations_by_combination',
    'search_events_to_aops',
    'find_events_by_title_terms',
    'find_aops_containing_events',
    'find_kers_containing_events',
]
