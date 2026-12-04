"""
Full-text search across AOP-Wiki entity types.

Runs a single search term over one or more entity types (AOPs, Events, KERs),
using the shared matcher in search_text_by_field so that snippets, HTML
stripping and word-boundary handling behave the same as every other search in
this CLI.

The result of a run is a per-entity-type bundle of search results plus a flat
list of rows (one per matched entity + field) that the exporters turn into CSV.
"""

from aop_wiki_cli.parsers import (
    collect_aops_from_xml,
    collect_events_from_xml,
    collect_kers_from_xml,
    collect_entity_with_cache,
)
from aop_wiki_cli.search.full_text_fields import ENTITY_TYPE_LABELS, SEARCHABLE_FIELDS
from aop_wiki_cli.search.search_text_by_field import search_entity_data
from aop_wiki_cli.search.result_processors import serialize_search_results

# Multiple snippets from one field share a cell in the CSV; this keeps them
# readable without colliding with the commas CSV already uses.
SNIPPET_SEPARATOR = ' | '

COLLECTION_FUNCTIONS = {
    'aops': collect_aops_from_xml,
    'events': collect_events_from_xml,
    'kers': collect_kers_from_xml,
}


def _row_sort_key(row):
    """
    Sort rows by entity ID then field.

    AOP-Wiki IDs are numeric but held as strings, so sort digits numerically to
    keep 11 ahead of 107; anything non-numeric falls back to string order after
    the numeric IDs.
    """
    entity_id = row['entity_id']
    numeric = entity_id.isdigit()
    return (
        row['entity_type'],
        not numeric,
        int(entity_id) if numeric else 0,
        '' if numeric else entity_id,
        row['field'],
    )


def entity_title(entity_type, entity_id, entity_info, result):
    """
    Build a display title for an entity.

    KERs carry no title of their own, so they are labelled by their key event
    pair, matching how write_search_results_csv labels them.
    """
    if entity_type == 'kers':
        upstream = entity_info.get('upstream_ke', {}).get('title', '?')
        downstream = entity_info.get('downstream_ke', {}).get('title', '?')
        if entity_info:
            return f"{upstream} -> {downstream}"
    return result.get('title') or entity_info.get('title') or 'N/A'


def _entity_metadata(entity_type, entity_info):
    """Type-specific columns carried alongside each match row."""
    completion_percent = entity_info.get('completion_score', {}).get('percent', 0)

    if entity_type == 'aops':
        return {
            'oecd_status': entity_info.get('oecd_status', ''),
            'num_events': entity_info.get('num_events', 0),
            'num_kers': entity_info.get('num_kers', 0),
            'completion_percent': completion_percent,
        }
    if entity_type == 'events':
        return {
            'has_method': entity_info.get('has_method', False),
            'integration_score': entity_info.get('integration_score', 0),
            'aop_count': entity_info.get('aop_count', 0),
            'completion_percent': completion_percent,
        }
    return {
        'aop_ids': entity_info.get('aop_ids', []),
        'has_any_tables': entity_info.get('has_any_tables', False),
        'completion_percent': completion_percent,
    }


def build_match_rows(entity_type, results, entity_dict):
    """
    Flatten search results into one row per matched entity + field.

    Args:
        entity_type: Internal entity key ('aops', 'events' or 'kers').
        results: Serialized search results keyed by entity ID.
        entity_dict: Full entity data, for titles and metadata.

    Returns:
        List of row dicts, sorted by entity ID then field name.
    """
    rows = []
    for entity_id, result in results.items():
        entity_info = entity_dict.get(entity_id, {})
        title = entity_title(entity_type, entity_id, entity_info, result)
        snippets_by_field = result.get('snippets_by_field', {})

        for field in sorted(result.get('matched_fields', [])):
            snippets = list(snippets_by_field.get(field, []))
            rows.append({
                'entity_type': ENTITY_TYPE_LABELS[entity_type],
                # str so mixed int/str IDs across entity types stay sortable
                'entity_id': str(result.get('entity_id', entity_id)),
                'title': title,
                'field': field,
                # Snippets are dropped when a match sits in a sentence the
                # snippet extractor cannot close cleanly, so this can be 0
                # on a row that is still a genuine match.
                'snippet_count': len(snippets),
                'snippets': SNIPPET_SEPARATOR.join(sorted(snippets)),
                **_entity_metadata(entity_type, entity_info),
            })

    rows.sort(key=_row_sort_key)
    return rows


def search_entity_type(entity_type, term, fields, work_date, cache_dir,
                       force_refresh=False, logger=None, substring=False):
    """
    Run the full-text search over a single entity type.

    Returns:
        Dict with 'summary', 'results' (serialized, by entity ID), 'entities'
        (the full entity dict) and 'rows' (flattened match rows).
    """
    if entity_type not in COLLECTION_FUNCTIONS:
        raise ValueError(
            f"Entity type '{entity_type}' is not searchable. "
            f"Choose from: {', '.join(sorted(COLLECTION_FUNCTIONS))}"
        )

    entities = collect_entity_with_cache(
        entity_type,
        COLLECTION_FUNCTIONS[entity_type],
        work_date,
        cache_dir,
        force_refresh,
        logger,
    )

    search_params = {
        # An explicit empty list means "no fields", not "all fields"
        'fields_to_search': list(SEARCHABLE_FIELDS[entity_type]) if fields is None else list(fields),
        'terms': [term],
        'substring': substring,
    }
    summary, results = search_entity_data(entities, search_params)
    results = serialize_search_results(results)

    return {
        'summary': summary,
        'results': results,
        'entities': entities,
        'rows': build_match_rows(entity_type, results, entities),
    }


def run_full_text_search(term, entity_types, fields_by_entity, work_date, cache_dir,
                         force_refresh=False, logger=None, substring=False):
    """
    Run the full-text search across several entity types.

    Args:
        term: The single search term or phrase.
        entity_types: List of internal entity keys to search.
        fields_by_entity: Dict of entity key -> list of fields to search.
        work_date: Date used for cache lookups.
        cache_dir: Directory holding the dated entity caches.
        force_refresh: Re-collect from XML instead of using the cache.
        logger: Optional logger passed to the collectors.
        substring: Match inside words instead of on word boundaries.

    Returns:
        Dict with 'by_entity_type' (entity key -> bundle from
        search_entity_type), 'combined_rows' and an overall 'summary'.
    """
    by_entity_type = {}
    combined_rows = []

    for entity_type in entity_types:
        if logger:
            logger.info(f"Searching {entity_type} for '{term}'...")
        bundle = search_entity_type(
            entity_type,
            term,
            fields_by_entity.get(entity_type),
            work_date,
            cache_dir,
            force_refresh,
            logger,
            substring,
        )
        by_entity_type[entity_type] = bundle
        combined_rows.extend(bundle['rows'])

    combined_rows.sort(key=_row_sort_key)

    summary = {
        'search_term': term,
        'substring': substring,
        'entity_types_searched': [ENTITY_TYPE_LABELS[e] for e in entity_types],
        'fields_searched': {
            ENTITY_TYPE_LABELS[e]: fields_by_entity.get(e, list(SEARCHABLE_FIELDS[e]))
            for e in entity_types
        },
        'matches_by_entity_type': {
            ENTITY_TYPE_LABELS[e]: {
                'entities_with_matches': len(by_entity_type[e]['results']),
                'field_matches': len(by_entity_type[e]['rows']),
                'entities_searched': len(by_entity_type[e]['entities']),
            }
            for e in entity_types
        },
        'total_entities_with_matches': sum(
            len(by_entity_type[e]['results']) for e in entity_types
        ),
        'total_field_matches': len(combined_rows),
    }

    return {
        'by_entity_type': by_entity_type,
        'combined_rows': combined_rows,
        'summary': summary,
    }
