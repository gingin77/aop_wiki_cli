"""
Export functions for full-text search results.

Writes a combined CSV/JSON covering every entity type searched, plus one
CSV/JSON pair per entity type carrying that type's own metadata columns.
"""
import json
import re
from pathlib import Path
from typing import Dict, List, Union

from .csv_writer import write_csv
from .field_definitions import (
    FULL_TEXT_SEARCH_COMBINED_FIELDS,
    FULL_TEXT_SEARCH_FIELDS_BY_ENTITY,
)

# Longer terms still produce a usable filename; this keeps paths sane.
MAX_SLUG_LENGTH = 40


def slugify_term(term: str) -> str:
    """
    Turn a search term into a filename-safe slug.

    Examples:
        >>> slugify_term("oxidative stress")
        'oxidative_stress'
        >>> slugify_term("TNF-alpha / IL-6")
        'tnf_alpha_il_6'
    """
    slug = re.sub(r'[^a-z0-9]+', '_', term.lower()).strip('_')
    slug = slug[:MAX_SLUG_LENGTH].strip('_')
    return slug or 'search'


def full_text_results_filename(term: str, work_date_str: str, extension: str,
                               entity_label: str = None) -> str:
    """
    Build an output filename for a full-text search run.

    Args:
        term: The search term.
        work_date_str: Date string (MM-DD-YYYY).
        extension: "csv" or "json".
        entity_label: Singular entity label for a per-entity file, or None for
            the combined file.

    Returns:
        Filename string.

    Examples:
        >>> full_text_results_filename("apoptosis", "09-18-2026", "csv")
        'full_text_search_apoptosis_09-18-2026.csv'
        >>> full_text_results_filename("apoptosis", "09-18-2026", "csv", "ker")
        'full_text_search_apoptosis_kers_09-18-2026.csv'
    """
    parts = ['full_text_search', slugify_term(term)]
    if entity_label:
        parts.append(f"{entity_label}s")
    parts.append(work_date_str)
    return "_".join(parts) + f".{extension}"


def write_full_text_search_csv(rows: List[Dict], output_path: Union[str, Path],
                               entity_type: str = None) -> None:
    """
    Write full-text search match rows to CSV.

    Args:
        rows: Match rows from build_match_rows / run_full_text_search.
        output_path: Path where the CSV will be saved.
        entity_type: Internal entity key for a per-entity file, or None to use
            the shared combined columns.
    """
    field_config = (
        FULL_TEXT_SEARCH_FIELDS_BY_ENTITY[entity_type] if entity_type
        else FULL_TEXT_SEARCH_COMBINED_FIELDS
    )
    # Rows arrive already ordered by entity type, ID and field; write_csv would
    # otherwise re-sort them descending.
    write_csv(rows, field_config, output_path, sort_key=None)


def export_full_text_results_to_json(payload: Dict, output_path: Union[str, Path]) -> None:
    """Write a full-text search payload to JSON."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    print(f"✓ JSON written to {output_path}")


def build_combined_payload(search_output: Dict, work_date_str: str) -> Dict:
    """Assemble the combined JSON payload for a full-text search run."""
    return {
        'search_term': search_output['summary']['search_term'],
        'search_date': work_date_str,
        'substring': search_output['summary']['substring'],
        'summary': search_output['summary'],
        'matches': search_output['combined_rows'],
    }


def build_entity_payload(entity_label: str, bundle: Dict, search_output: Dict,
                         work_date_str: str) -> Dict:
    """
    Assemble the per-entity JSON payload.

    Keeps the nested per-entity results (snippets grouped by field) alongside
    the flattened rows, so the JSON stays the richer of the two formats.
    """
    summary = search_output['summary']
    return {
        'search_term': summary['search_term'],
        'search_date': work_date_str,
        'substring': summary['substring'],
        'entity_type': entity_label,
        'fields_searched': summary['fields_searched'].get(entity_label, []),
        'summary': summary['matches_by_entity_type'].get(entity_label, {}),
        'matches': bundle['rows'],
        'results_by_entity_id': bundle['results'],
    }


def export_full_text_search_results(search_output: Dict, output_dir: Union[str, Path],
                                    work_date_str: str, output_format: str = 'both') -> List[Path]:
    """
    Write every output file for a full-text search run.

    Per-entity files are written for each entity type that had matches. The
    combined files are written only when more than one entity type was
    searched, since with a single type they would duplicate the per-entity pair.

    Args:
        search_output: Result of run_full_text_search.
        output_dir: Directory to write into.
        work_date_str: Date string (MM-DD-YYYY).
        output_format: "both", "csv" or "json".

    Returns:
        List of paths written.
    """
    from aop_wiki_cli.search.full_text_fields import ENTITY_TYPE_LABELS

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    term = search_output['summary']['search_term']
    write_csv_files = output_format in ('both', 'csv')
    write_json_files = output_format in ('both', 'json')
    written = []

    for entity_type, bundle in search_output['by_entity_type'].items():
        entity_label = ENTITY_TYPE_LABELS[entity_type]

        # An entity type with no matches gets no files; the run's summary
        # (and the combined JSON, when written) still reports its zero count
        if not bundle['rows']:
            continue

        if write_csv_files:
            csv_path = output_dir / full_text_results_filename(
                term, work_date_str, 'csv', entity_label
            )
            write_full_text_search_csv(bundle['rows'], csv_path, entity_type)
            written.append(csv_path)

        if write_json_files:
            json_path = output_dir / full_text_results_filename(
                term, work_date_str, 'json', entity_label
            )
            export_full_text_results_to_json(
                build_entity_payload(entity_label, bundle, search_output, work_date_str),
                json_path,
            )
            written.append(json_path)

    if len(search_output['by_entity_type']) > 1:
        if write_csv_files and search_output['combined_rows']:
            csv_path = output_dir / full_text_results_filename(term, work_date_str, 'csv')
            write_full_text_search_csv(search_output['combined_rows'], csv_path)
            written.append(csv_path)

        if write_json_files:
            json_path = output_dir / full_text_results_filename(term, work_date_str, 'json')
            export_full_text_results_to_json(
                build_combined_payload(search_output, work_date_str), json_path
            )
            written.append(json_path)

    return written
