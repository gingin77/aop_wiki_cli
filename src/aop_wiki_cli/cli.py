"""CLI interface for AOP-Wiki CLI using Typer."""
import typer
import os
import logging
import importlib
import csv
import json
import pprint as pp
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from aop_wiki_cli.utilities import set_up_logger, write_dict_to_json, get_dated_cache_dir
from aop_wiki_cli.analysis import (
    get_average_completion_score,
    filter_kers_by_tables,
)
from aop_wiki_cli.analysis.pair_mies_and_aos import (
    build_mie_ao_pairs,
    summarize_mie_ao_pairs,
    filter_kers_by_aop_ids,
    render_mie_ao_markdown_table,
)
from aop_wiki_cli.analysis.collect_event_rankings import collect_and_rank_events
from aop_wiki_cli.data_export import (
    write_csv,
    write_concordance_csv,
    write_summary_stats_csv,
    EVENT_FIELDS_MIN,
    prepare_concordance_results_for_export,
    export_search_results_to_json,
    write_search_results_csv,
    write_combined_search_events_csv,
    generate_search_results_filename,
    export_full_text_search_results,
    initiate_workbook_creation_for_harmonized_kers,
)
from aop_wiki_cli.parsers import (
    collect_aops_from_xml,
    collect_events_from_xml,
    collect_kers_from_xml,
    collect_entity_with_cache,
)
from aop_wiki_cli.parsers.seizure_harmonization import read_behl_seizure_aop_ids
from aop_wiki_cli.analysis.event_level_llm_review import (
    DEFAULT_MODEL as EVENT_LEVEL_REVIEW_MODEL,
    review_events as review_event_levels_with_llm,
)
from aop_wiki_cli.analysis.event_content_internal_alignment import (
    REPORT_COLUMNS as EVENT_ALIGNMENT_COLUMNS,
    check_events as check_event_alignment,
    finding_rows as event_alignment_rows,
)
from aop_wiki_cli.collection.collect_associated_aop_wiki_entities import collect_events_from_matched_aops
from aop_wiki_cli.search import (
    search_entity_data,
    run_full_text_search,
    normalize_entity_types,
    resolve_fields,
    describe_fields,
    ENTITY_TYPE_LABELS,
    SEARCHABLE_FIELDS,
    serialize_search_results,
    filter_by_co_occurrence,
    sort_by_priority_field,
    search_events_to_aops,
    find_events_by_title_terms,
    find_kers_containing_events,
)
from aop_wiki_cli.search.within_aops import (
    TEXT_FIELDS as WITHIN_AOP_TEXT_FIELDS,
    parse_term_groups,
    select_aops,
    search_within_aops as search_within_aops_text,
)
from aop_wiki_cli.data_export.within_aop_report import (
    ENTITY_LABELS as WITHIN_AOP_ENTITY_LABELS,
    count_phrase as within_aop_count_phrase,
    tally as within_aop_tally,
    write_within_aop_markdown,
    write_within_aop_matches_csv,
)

from aop_wiki_cli.configs.harmonize_ker_evidence import (
    AOPS_SELECTED_FOR_HARMONIZED_KERS_WORKBOOKS, CONCORDANCE_SEARCH_PARAMS
)
from aop_wiki_cli.harmonization import harmonize_kers_with_cache
from aop_wiki_cli.paths import (
    cache_root,
    curated_input_path,
    ensure_dir,
    outputs_dir,
    seizure_workbook_path,
    set_data_dir,
    ENV_VAR as DATA_DIR_ENV_VAR,
)

app = typer.Typer(pretty_exceptions_enable=False)

# Shared logger for all CLI commands. Handlers are attached in the callback,
# once the data directory (and so the log directory) is known.
logger = logging.getLogger('aop-wiki-cli')

# Today's date
today = date.today()


@app.callback()
def main(
    data_dir: Optional[Path] = typer.Option(
        None,
        "--data-dir",
        help=(
            "Directory to read inputs from and write outputs, caches and logs to. "
            f"Defaults to ${DATA_DIR_ENV_VAR} if set, otherwise the current directory."
        )
    )
):
    """AOP-Wiki CLI - extract and analyze Adverse Outcome Pathway data."""
    if data_dir is not None:
        set_data_dir(data_dir)

    # Configure logging now that the log directory is resolvable
    global logger
    logger = set_up_logger('aop-wiki-cli', level=logging.INFO)


@app.command()
def collect_event_integration_rankings(
    cache_date: Optional[str] = typer.Option(
        None,
        "--date",
        "-d",
        help="Date of cached data to use (YYYY-MM-DD). Defaults to today."
    ),
    force_refresh: bool = typer.Option(
        False,
        "--force-refresh",
        "-f",
        help="Force fresh data collection, ignoring cached files"
    )
):
    """Collect all events from AOP-Wiki and calculate integration ranking scores.
    
    This command fetches fresh XML data, collects all events with AOP associations,
    calculates completion scores, applies integration ranking logic, and exports results.
    Supports caching - reuses existing data files for the same date unless --force-refresh is used.
    """
    # Setup: work_date (as date object), output_dir, and formatted date string
    work_date = datetime.strptime(cache_date, '%m-%d-%Y').date() if cache_date else today
    work_date_str = work_date.strftime('%m-%d-%Y')
    cache_dir = get_dated_cache_dir(cache_root(), work_date)
    output_dir = ensure_dir(outputs_dir('event_rankings'))
    
    # Collect and rank events (handles caching internally)
    event_dict, summary = collect_and_rank_events(work_date, cache_dir, output_dir, logger, force_refresh)
    
    # Display summary to console
    _print_event_summary(summary)
    
    # Write summary and rankings CSVs
    summary_csv = Path(output_dir) / f"event_rankings_{work_date_str}_summary.csv"
    write_summary_stats_csv(summary, summary_csv)
    
    rankings_csv = Path(output_dir) / f"event_rankings_{work_date_str}_rankings.csv"
    write_csv(event_dict, EVENT_FIELDS_MIN, rankings_csv)
    
    typer.echo(f"\n✓ Outputs written:")
    typer.echo(f"  - {output_dir}/event_rankings_{work_date_str}.json")
    typer.echo(f"  - {summary_csv}")
    typer.echo(f"  - {rankings_csv}")


@app.command()
def collect_ker_analytics(
    cache_date: Optional[str] = typer.Option(
        None,
        "--date",
        "-d",
        help="Date of cached data to use (MM-DD-YYYY). Defaults to today."
    ),
    force_refresh: bool = typer.Option(
        False,
        "--force",
        "-f",
        help="Force fresh data collection, ignoring cached files"
    )
):
    """Collect KER data and basic analytics from AOP-Wiki XML exports.
    
    This is a simpler analysis focused on KER metadata, completion scores,
    and basic statistics. Use this before diving into harmonization.
    
    Prints its statistics and writes nothing; the collected KERs are still
    cached under <data-dir>/outputs/cache/<date>/ for later KER commands to reuse.
    """
    # Setup
    work_date = datetime.strptime(cache_date, '%m-%d-%Y').date() if cache_date else today
    work_date_str = work_date.strftime('%m-%d-%Y')
    cache_dir = get_dated_cache_dir(cache_root(), work_date)
    
    # Collect all KERs with automatic caching from centralized cache
    all_kers = collect_entity_with_cache('kers', collect_kers_from_xml, work_date, cache_dir, force_refresh, logger)
    
    # Segregate KERs with and without tables using helper
    kers_with_tables = filter_kers_by_tables(all_kers, has_tables=True)
    kers_without_tables = filter_kers_by_tables(all_kers, has_tables=False)
    
    # Calculate statistics using helper functions
    stats = {
        'collection_date': work_date_str,
        'total_kers': len(all_kers),
        'kers_with_tables': len(kers_with_tables),
        'kers_without_tables': len(kers_without_tables),
        'average_completion_score': get_average_completion_score(all_kers),
        'average_completion_score_kers_with_tables': get_average_completion_score(kers_with_tables),
        'average_completion_score_kers_without_tables': get_average_completion_score(kers_without_tables)
    }
    
    _print_ker_statistics(stats)

@app.command()
def find_kers_for_events(
    ke_ids: Optional[str] = typer.Option(
        None,
        "--ke-ids",
        help="Comma-separated key event IDs, e.g. 1346,55"
    ),
    ke_terms: Optional[str] = typer.Option(
        None,
        "--ke-terms",
        help="Comma-separated terms matched against key event titles, e.g. 'oxidative stress,cell death'"
    ),
    limit: int = typer.Option(
        25,
        "--limit",
        "-l",
        help="Maximum number of KERs to print; all matches are still written to JSON"
    ),
    cache_date: Optional[str] = typer.Option(
        None,
        "--date",
        "-d",
        help="Date of cached data to use (MM-DD-YYYY). Defaults to today."
    ),
    force_refresh: bool = typer.Option(
        False,
        "--force",
        "-f",
        help="Force fresh data collection, ignoring cached files"
    )
):
    """Find the KERs that have a given key event as an upstream or downstream endpoint.

    Takes key events either directly by ID (--ke-ids) or by searching KE titles
    (--ke-terms); exactly one of the two is required. Each matched KER reports
    which side the key event sits on, so the results separate what a KE leads to
    from what leads to it.

    Note that KER collection parses the full XML the first time it runs for a
    given date, which is slow; later runs for that date read the cache.
    """
    if bool(ke_ids) == bool(ke_terms):
        typer.echo("❌ Provide exactly one of --ke-ids or --ke-terms")
        raise typer.Exit(code=1)

    # Setup
    work_date = datetime.strptime(cache_date, '%m-%d-%Y').date() if cache_date else today
    work_date_str = work_date.strftime('%m-%d-%Y')
    cache_dir = get_dated_cache_dir(cache_root(), work_date)
    output_dir = outputs_dir('ker_lookups', work_date_str)

    # Resolve the key events to search for. Term matching reuses the same
    # title search that drives the event_to_aop search mode.
    if ke_terms:
        title_terms = [term.strip() for term in ke_terms.split(',') if term.strip()]
        all_events = collect_entity_with_cache(
            'events', collect_events_from_xml, work_date, cache_dir, force_refresh, logger
        )
        matched_events = find_events_by_title_terms(all_events, title_terms)
        # Coerce to str: event IDs are only summarized and joined for display
        # here, so this command must not depend on the key type of whatever
        # events_dict it was handed
        event_ids = [str(event_id) for event_id in matched_events]
    else:
        title_terms = []
        event_ids = [ke_id.strip() for ke_id in ke_ids.split(',') if ke_id.strip()]
        matched_events = {}

    if not event_ids:
        typer.echo(f"❌ No key events matched terms: {', '.join(title_terms)}")
        raise typer.Exit(code=1)

    # Collect all KERs with automatic caching from centralized cache
    all_kers = collect_entity_with_cache(
        'kers', collect_kers_from_xml, work_date, cache_dir, force_refresh, logger
    )

    matched_kers = find_kers_containing_events(all_kers, event_ids)

    summary = {
        'collection_date': work_date_str,
        'ke_title_terms': title_terms,
        'key_event_ids': event_ids,
        'total_kers_searched': len(all_kers),
        'total_kers_matched': len(matched_kers),
        'kers_by_key_event': _count_kers_by_key_event(matched_kers),
    }

    _print_ker_lookup_summary(summary, matched_kers, limit)

    output_data = {
        'summary': summary,
        'matched_events': matched_events,
        'matched_kers': matched_kers,
    }
    write_dict_to_json(output_data, output_dir, f'ker_lookup_{work_date_str}.json')

@app.command()
def search_within_aops(
    terms: list[str] = typer.Option(
        [],
        "--term",
        "-t",
        help=("A term to search for; repeat for several. Terms may contain commas. "
              "Prefix with cs: to match case-sensitively, which acronyms need: "
              "cs:iPSCs does not match IPSCs (inhibitory postsynaptic currents).")
    ),
    term_groups: list[str] = typer.Option(
        [],
        "--term-group",
        "-g",
        help=("One concept spelled several ways, as name=term|term, e.g. "
              "mea='microelectrode array|micro-electrode array|MEA'. Repeat for several; "
              "every pair of groups is checked for records matching both.")
    ),
    aop_ids: Optional[str] = typer.Option(
        None,
        "--aop-ids",
        help="Comma-separated AOP IDs to search within, e.g. 10,214,215"
    ),
    behl_seizure_aops: bool = typer.Option(
        False,
        "--behl-seizure-aops",
        help="Add the seizure AOPs from the Behl supplementary workbook shipped with the tool"
    ),
    aop_title_terms: Optional[str] = typer.Option(
        None,
        "--aop-title-terms",
        help="Comma-separated terms; AOPs whose title matches any are searched"
    ),
    ke_title_terms: Optional[str] = typer.Option(
        None,
        "--ke-title-terms",
        help="Comma-separated terms; AOPs holding a key event whose title matches any are searched"
    ),
    cache_date: Optional[str] = typer.Option(
        None,
        "--date",
        "-d",
        help="Date of cached data to use (MM-DD-YYYY). Defaults to today."
    ),
    force_refresh: bool = typer.Option(
        False,
        "--force-refresh",
        "-f",
        help="Force fresh data collection, ignoring cached files"
    )
):
    """Search a chosen set of AOPs, and their key events and KERs, for terms.

    AOPs are chosen by ID (--aop-ids), from the Behl seizure workbook
    (--behl-seizure-aops), by title (--aop-title-terms), or by holding a key
    event whose title matches (--ke-title-terms); the selectors are unioned and
    at least one is required. Every free-text field of each AOP, KE and KER is
    searched with the same word-boundary matcher as `search`. KER
    evidence tables are not searched.

    Terms are given singly (--term) or as named groups of spellings
    (--term-group); with two or more groups, every pair is checked for records
    where both groups matched, which is how to ask whether two concepts appear
    together rather than merely both being present.

    Every term is reported, including those with no match. Three files are
    written to <data-dir>/outputs/within_aop_searches/<date>/: a markdown
    summary, a CSV of one row per matching snippet, and the full JSON as the
    provenance record.
    """
    def split(value):
        return [item.strip() for item in (value or '').split(',') if item.strip()]

    try:
        groups = parse_term_groups(term_groups)
    except ValueError as error:
        typer.echo(f"❌ {error}")
        raise typer.Exit(code=1)

    if not (terms or groups):
        typer.echo("❌ Provide at least one --term or --term-group")
        raise typer.Exit(code=1)

    id_list, aop_terms, ke_terms = split(aop_ids), split(aop_title_terms), split(ke_title_terms)
    if behl_seizure_aops:
        logger.info("Reading seizure AOP IDs from the Behl supplementary workbook...")
        behl_ids = read_behl_seizure_aop_ids(seizure_workbook_path())
        typer.echo(f"Behl workbook seizure AOPs: {', '.join(behl_ids)}")
        id_list = list(dict.fromkeys(id_list + behl_ids))
    if not (id_list or aop_terms or ke_terms):
        typer.echo("❌ Provide at least one of --aop-ids, --behl-seizure-aops, "
                   "--aop-title-terms or --ke-title-terms")
        raise typer.Exit(code=1)

    work_date = datetime.strptime(cache_date, '%m-%d-%Y').date() if cache_date else today
    work_date_str = work_date.strftime('%m-%d-%Y')
    cache_dir = get_dated_cache_dir(cache_root(), work_date)
    output_dir = outputs_dir('within_aop_searches', work_date_str)

    all_aops = collect_entity_with_cache('aops', collect_aops_from_xml, work_date, cache_dir, force_refresh, logger)
    all_events = collect_entity_with_cache('events', collect_events_from_xml, work_date, cache_dir, force_refresh, logger)
    all_kers = collect_entity_with_cache('kers', collect_kers_from_xml, work_date, cache_dir, force_refresh, logger)

    selected, missing_ids = select_aops(all_aops, all_events, id_list, aop_terms, ke_terms)
    if missing_ids:
        typer.echo(f"⚠️  AOP IDs not in the {work_date_str} export: {', '.join(missing_ids)}")
    if not selected:
        typer.echo("❌ No AOPs selected")
        raise typer.Exit(code=1)

    result = search_within_aops_text(
        all_aops, all_events, all_kers, list(selected), terms, groups
    )
    output = {
        'summary': {
            'collection_date': work_date_str,
            'terms': terms,
            'term_groups': groups,
            'behl_seizure_aops': behl_seizure_aops,
            'aop_ids_requested': id_list,
            'aop_ids_missing': missing_ids,
            'aop_title_terms': aop_terms,
            'ke_title_terms': ke_terms,
            'fields_searched': WITHIN_AOP_TEXT_FIELDS,
        },
        'selected_aops': dict(sorted(selected.items(), key=lambda item: int(item[0]))),
        **result,
    }

    typer.echo(f"\nSnapshot {work_date_str}: searched {len(result['scope']['aops'])} AOPs, "
               f"{len(result['scope']['events'])} KEs and {len(result['scope']['kers'])} KERs "
               f"for {len(result['findings']) + len(result['terms_not_found'])} terms")
    for entity, missing in result['scope']['missing'].items():
        if missing:
            typer.echo(f"  ⚠️  {entity} referenced by these AOPs but absent from the export: {', '.join(missing)}")

    for pair in result['co_occurrence']:
        first, second = pair['groups']
        typer.echo(f"\nTOGETHER IN ONE RECORD — {first} + {second}: {len(pair['records'])}")
        typer.echo(f"  {first}: {within_aop_count_phrase(result, first)}; "
                   f"{second}: {within_aop_count_phrase(result, second)}")
        for record in pair['records']:
            typer.echo(f"    {WITHIN_AOP_ENTITY_LABELS[record['entity']]} {record['id']} "
                       f"{record['label'][:60]} (AOPs {', '.join(record['aop_ids'])})")

    searched_terms = len(result['findings']) + len(result['terms_not_found'])
    if result['findings']:
        typer.echo(f"\nFOUND — {len(result['findings'])} of {searched_terms} terms:")
        for term, hits in result['findings'].items():
            typer.echo(f"\n  {term!r} — {within_aop_tally(result['term_counts'][term])}")
            for hit in hits:
                label = WITHIN_AOP_ENTITY_LABELS[hit['entity']]
                typer.echo(f"    {label} {hit['id']} {hit['label'][:60]} (AOPs {', '.join(hit['aop_ids'])}): "
                           f"{', '.join(sorted(hit['snippets_by_field']))}")
    else:
        typer.echo("\nFOUND — no term matched any field")

    if result['terms_not_found']:
        typer.echo(f"\nNOT FOUND — {len(result['terms_not_found'])} terms: "
                   f"{', '.join(repr(term) for term in result['terms_not_found'])}")

    markdown_path = write_within_aop_markdown(
        result, output['summary'], output['selected_aops'],
        Path(ensure_dir(output_dir)) / f'within_aop_search_{work_date_str}.md'
    )
    typer.echo(f"\n✓ Summary written to {markdown_path}")
    csv_path = write_within_aop_matches_csv(
        result, Path(output_dir) / f'within_aop_search_matches_{work_date_str}.csv'
    )
    if csv_path:
        typer.echo(f"✓ Matching snippets written to {csv_path}")
    write_dict_to_json(output, output_dir, f'within_aop_search_{work_date_str}.json')

@app.command()
def search_kers_for_concordance_text(
    cache_date: Optional[str] = typer.Option(
        None,
        "--date",
        "-d",
        help="Date of cached data to use (MM-DD-YYYY). Defaults to today."
    ),
    force_refresh: bool = typer.Option(
        False,
        "--force-refresh",
        "-f",
        help="Force fresh data collection, ignoring cached files"
    )
):
    """Search for concordance evidence in KER data.
    
    This command loads cached KER data and searches for concordance evidence.
    Run 'harmonize-ker-evidence' first to generate the cache, or use --force-refresh.
    """
    # Setup
    work_date = datetime.strptime(cache_date, '%m-%d-%Y').date() if cache_date else today
    work_date_str = work_date.strftime('%m-%d-%Y')
    cache_dir = get_dated_cache_dir(cache_root(), work_date)
    output_dir = ensure_dir(outputs_dir('ker_evidence'))
    
    # Collect KER data with automatic caching from centralized cache
    all_kers = collect_entity_with_cache('kers', collect_kers_from_xml, work_date, cache_dir, force_refresh, logger)
    
    # Search for concordance evidence
    logger.info("Searching for concordance terms in KER evidence fields...")
    
    # Prepare search params from config
    search_params = {
        "fields_to_search": list(CONCORDANCE_SEARCH_PARAMS["content_to_drop_by_field"].keys()),
        "terms": CONCORDANCE_SEARCH_PARAMS["terms_to_search"]
    }
    
    summary, kers_describing_concordance = search_entity_data(
        all_kers,
        search_params,
        CONCORDANCE_SEARCH_PARAMS["content_to_drop_by_field"]
    )
    
    # Prepare results for export (enrich + serialize)
    prepare_concordance_results_for_export(kers_describing_concordance, all_kers)
    
    # Display search summary
    _print_search_summary(summary, entity_type="KERs", search_type="concordance")
    
    # Write outputs
    json_filename = f'kers_with_concordance_mentioned_{work_date_str}.json'
    csv_path = os.path.join(output_dir, f'kers_with_concordance_mentioned_{work_date_str}.csv')
    
    write_dict_to_json(kers_describing_concordance, output_dir, json_filename)
    write_concordance_csv(kers_describing_concordance, csv_path)


@app.command()
def harmonize_ker_evidence(
    cache_date: Optional[str] = typer.Option(
        None,
        "--date",
        "-d",
        help="Date of cached data to use (MM-DD-YYYY). Defaults to today."
    ),
    force_refresh: bool = typer.Option(
        False,
        "--force-refresh",
        "-f",
        help="Force fresh data collection, ignoring cached files"
    )
):
    """Harmonize KER evidence table data from AOP-Wiki XML exports.
    
    This command collects KER evidence, harmonizes it, and creates Excel workbooks.
    The all_kers data is automatically cached for use by search-concordance-evidence.
    """
    # Setup: work_date (as date object), output_dir, and formatted date string
    work_date = datetime.strptime(cache_date, '%m-%d-%Y').date() if cache_date else today
    output_dir = ensure_dir(outputs_dir('ker_evidence'))
    cache_dir = get_dated_cache_dir(cache_root(), work_date)

    # Collect all KERs with automatic caching from centralized cache
    all_kers = collect_entity_with_cache('kers', collect_kers_from_xml, work_date, cache_dir, force_refresh, logger)
    kers_with_tables = filter_kers_by_tables(all_kers, has_tables=True)
    
    # Harmonize evidence headers with caching
    harmonized_kers = harmonize_kers_with_cache(kers_with_tables, work_date, output_dir, force_refresh, logger)
    
    # Create Excel workbooks
    initiate_workbook_creation_for_harmonized_kers(
        harmonized_kers, work_date, output_dir, 
        AOPS_SELECTED_FOR_HARMONIZED_KERS_WORKBOOKS, logger, cache_dir
    )

    typer.echo(f"✓ Harmonization complete. Outputs in {output_dir}")


@app.command()
def search(
    term: Optional[str] = typer.Argument(
        None,
        help="Search term or phrase, e.g. \"apoptosis\" or \"oxidative stress\". Omit when using --config."
    ),
    config: Optional[str] = typer.Option(
        None,
        "--config",
        help=(
            "Run a saved search config from aop_wiki_cli.configs instead of an ad-hoc term "
            "(e.g. 'lung_and_immune_aops', 'regulatory_relevance', 'methods_nams')."
        )
    ),
    entity_type: Optional[str] = typer.Option(
        None,
        "--entity-type",
        "-e",
        help="Entity type(s) to search: aop, event, ker (comma-separated). Defaults to all, or to the config's own entities."
    ),
    fields: Optional[str] = typer.Option(
        None,
        "--fields",
        help="Comma-separated field names to search. Defaults to every text field, or to the config's own fields."
    ),
    substring: bool = typer.Option(
        False,
        "--substring",
        help="Match inside words, so 'apopto' also finds 'apoptosis' and 'apoptotic'."
    ),
    output_format: str = typer.Option(
        "both",
        "--format",
        help="Output format for an ad-hoc term search: both, csv or json."
    ),
    co_occurrence_only: bool = typer.Option(
        False,
        "--co-occurrence-only",
        "-c",
        help="Config searches only: return just the entities with co-occurrence matches."
    ),
    cache_date: Optional[str] = typer.Option(
        None,
        "--date",
        "-d",
        help="Date of cached data to use (MM-DD-YYYY). Defaults to today."
    ),
    force_refresh: bool = typer.Option(
        False,
        "--force-refresh",
        "-f",
        help="Force fresh data collection, ignoring cached files"
    ),
    list_fields: bool = typer.Option(
        False,
        "--list-fields",
        help="List the searchable fields for each entity type and exit."
    )
):
    """Search AOP-Wiki entities for text, ad hoc or from a saved config.

    Give a TERM to search it directly, or --config to run a saved set of search
    parameters. Matches are whole-word and case-insensitive, with HTML stripped
    before matching; --substring relaxes the word boundaries.

    An ad-hoc term searches AOPs, Events and KERs by default, writing one
    CSV/JSON pair per entity type plus a combined pair, under
    <data-dir>/outputs/full_text_search/. A config search writes to the output
    directory the config names, and --entity-type / --fields / --substring
    narrow or redirect the config's own parameters.

    Examples:
        aop-wiki-cli search "apoptosis"
        aop-wiki-cli search "apoptosis" --entity-type aop
        aop-wiki-cli search "oxidative stress" --entity-type ker --fields empirical_support,description
        aop-wiki-cli search "apopto" --substring
        aop-wiki-cli search --config regulatory_relevance
        aop-wiki-cli search --config regulatory_relevance --entity-type ker
        aop-wiki-cli search --list-fields
    """
    if term and config:
        typer.echo("❌ Give either a search term or --config, not both.")
        raise typer.Exit(code=1)

    try:
        entity_types = normalize_entity_types(entity_type)
    except ValueError as e:
        typer.echo(f"❌ {e}")
        raise typer.Exit(code=1)

    if list_fields:
        _print_searchable_fields(describe_fields(entity_types))
        return

    if not term and not config:
        typer.echo(
            "❌ A search term or --config is required "
            "(or use --list-fields to see what can be searched)."
        )
        typer.echo(f"   Available configs: {', '.join(_available_search_configs())}")
        raise typer.Exit(code=1)

    # Each path ignores the other's options; say so rather than drop them quietly
    if config and output_format.lower() != "both":
        typer.echo("❌ --format applies to term searches only; a config writes both CSV and JSON.")
        raise typer.Exit(code=1)
    if term and co_occurrence_only:
        typer.echo("❌ --co-occurrence-only applies to --config searches only.")
        raise typer.Exit(code=1)

    # Setup shared by both paths
    work_date = datetime.strptime(cache_date, '%m-%d-%Y').date() if cache_date else today
    work_date_str = work_date.strftime('%m-%d-%Y')
    cache_dir = get_dated_cache_dir(cache_root(), work_date)

    if config:
        _run_config_search(
            config=config,
            work_date=work_date,
            work_date_str=work_date_str,
            cache_dir=cache_dir,
            force_refresh=force_refresh,
            co_occurrence_only=co_occurrence_only,
            entity_type_override=entity_type,
            fields_override=fields,
            substring=substring,
        )
        return

    _run_adhoc_text_search(
        term=term,
        entity_types=entity_types,
        fields=fields,
        substring=substring,
        output_format=output_format,
        work_date=work_date,
        work_date_str=work_date_str,
        cache_dir=cache_dir,
        force_refresh=force_refresh,
    )


def _run_adhoc_text_search(term, entity_types, fields, substring, output_format,
                           work_date, work_date_str, cache_dir, force_refresh):
    """Search a single ad-hoc term across the given entity types."""
    output_format = output_format.lower()
    if output_format not in ("both", "csv", "json"):
        typer.echo(f"❌ Unknown --format '{output_format}'. Choose from: both, csv, json")
        raise typer.Exit(code=1)

    try:
        fields_by_entity, skipped = resolve_fields(entity_types, fields)
    except ValueError as e:
        typer.echo(f"❌ {e}")
        raise typer.Exit(code=1)

    for skipped_entity, skipped_fields in skipped.items():
        remaining = fields_by_entity[skipped_entity]
        if remaining:
            typer.echo(
                f"⚠️  {ENTITY_TYPE_LABELS[skipped_entity]} has no field(s) "
                f"{', '.join(skipped_fields)}; searching {', '.join(remaining)} instead"
            )
        else:
            typer.echo(
                f"⚠️  {ENTITY_TYPE_LABELS[skipped_entity]} has none of the requested "
                f"fields; skipping it"
            )

    # An entity type left with no fields is dropped rather than searched: an
    # empty field list would otherwise fall back to every field it has.
    entity_types = [e for e in entity_types if fields_by_entity[e]]
    fields_by_entity = {e: fields_by_entity[e] for e in entity_types}

    search_output = run_full_text_search(
        term=term,
        entity_types=entity_types,
        fields_by_entity=fields_by_entity,
        work_date=work_date,
        cache_dir=cache_dir,
        force_refresh=force_refresh,
        logger=logger,
        substring=substring,
    )

    _print_full_text_summary(search_output['summary'])

    if not search_output['combined_rows']:
        typer.echo(f"\nNo matches for '{term}'. Nothing written.")
        return

    # Resolved only now: a search with no hits should not leave an empty directory
    output_dir = outputs_dir('full_text_search')
    written = export_full_text_search_results(
        search_output, output_dir, work_date_str, output_format
    )

    typer.echo(f"\n✓ Search complete. {len(written)} file(s) in {output_dir}")


def _apply_config_overrides(search_params, entity_type_override, fields_override, substring):
    """
    Narrow a config's search parameters with CLI options.

    Returns the parameters to use, or raises typer.Exit with an explanation when
    an override cannot be honoured.
    """
    search_params = dict(search_params)

    if entity_type_override:
        try:
            search_params["entity"] = normalize_entity_types(entity_type_override)
        except ValueError as e:
            typer.echo(f"❌ {e}")
            raise typer.Exit(code=1)

    if fields_override:
        requested = [f.strip() for f in fields_override.split(',') if f.strip()]
        # A misspelt field would otherwise run as a silent zero-match search
        try:
            resolve_fields(search_params.get("entity", ["events"]), fields_override)
        except ValueError as e:
            typer.echo(f"❌ {e}")
            raise typer.Exit(code=1)
        search_params["fields_to_search"] = requested
        # priority_field only makes sense while the field it names is searched
        if search_params.get("priority_field") not in requested:
            search_params.pop("priority_field", None)

    if substring:
        search_params["substring"] = True

    # Redirecting a config at another entity type can leave it searching fields
    # that entity does not have, which reads as "0 matches" rather than as the
    # mistake it is. Catch that here instead of writing an empty result set.
    if entity_type_override and not fields_override:
        config_fields = search_params.get("fields_to_search", [])
        for entity_key in search_params["entity"]:
            available = SEARCHABLE_FIELDS.get(entity_key, [])
            usable = [f for f in config_fields if f in available]
            if config_fields and not usable:
                typer.echo(
                    f"❌ This config searches {', '.join(config_fields)}, which "
                    f"{ENTITY_TYPE_LABELS[entity_key]} does not have. "
                    f"Add --fields to say what to search on "
                    f"{ENTITY_TYPE_LABELS[entity_key]} instead."
                )
                raise typer.Exit(code=1)
            missing = [f for f in config_fields if f not in available]
            if missing:
                typer.echo(
                    f"⚠️  {ENTITY_TYPE_LABELS[entity_key]} has no field(s) "
                    f"{', '.join(missing)}; searching {', '.join(usable)} instead"
                )

    return search_params


def _config_results_stem(config, entity_type, multiple_entity_types,
                         entity_type_override=None, fields_override=None, substring=False):
    """
    Filename stem for one entity type's results from a config search.

    A plain config run keeps its historical filename. Anything narrowed by CLI
    overrides, or split across entity types, gets its own name so it cannot
    overwrite the config's own results.
    """
    name_stem = config
    if multiple_entity_types or entity_type_override:
        name_stem = f"{name_stem}_{entity_type}"
    if fields_override:
        name_stem = f"{name_stem}_custom_fields"
    if substring:
        name_stem = f"{name_stem}_substring"
    return name_stem


def _run_config_search(config, work_date, work_date_str, cache_dir, force_refresh,
                       co_occurrence_only=False, entity_type_override=None,
                       fields_override=None, substring=False):
    """Run a saved search config, in whichever mode the config declares."""
    try:
        config_module = importlib.import_module(f'aop_wiki_cli.configs.{config}')
        search_params = config_module.SEARCH_PARAMS
        output_config = config_module.OUTPUT_CONFIG
    except (ImportError, AttributeError) as e:
        typer.echo(f"❌ Error loading config '{config}': {e}")
        typer.echo(f"Available configs: {', '.join(_available_search_configs())}")
        raise typer.Exit(code=1)

    overrides_requested = bool(entity_type_override or fields_override or substring)
    search_mode = search_params.get("search_mode")

    # The iterative and cross-comparison modes build their own entity/field plans,
    # so an override would be silently ignored rather than applied
    if overrides_requested and (search_mode == "event_to_aop" or "entities_and_fields" in search_params):
        mode_name = "event_to_aop" if search_mode == "event_to_aop" else "entities_and_fields"
        typer.echo(
            f"❌ --entity-type / --fields / --substring cannot be applied to '{config}': "
            f"it runs in {mode_name} mode, which defines its own entities and fields."
        )
        raise typer.Exit(code=1)

    if search_mode == "event_to_aop":
        _run_event_to_aop_search(config, search_params, output_config, work_date,
                                 work_date_str, cache_dir, force_refresh)
        return

    if "entities_and_fields" in search_params:
        _run_entities_and_fields_search(config, search_params, output_config, work_date,
                                        work_date_str, cache_dir, force_refresh)
        return

    search_params = _apply_config_overrides(
        search_params, entity_type_override, fields_override, substring
    )

    entity_types = search_params.get("entity", ["events"])

    collection_functions = {
        "events": collect_events_from_xml,
        "kers": collect_kers_from_xml,
        "aops": collect_aops_from_xml
    }

    for entity_type in entity_types:
        if entity_type not in collection_functions:
            typer.echo(f"❌ Unknown entity type: {entity_type}")
            raise typer.Exit(code=1)

    output_dir = ensure_dir(outputs_dir(output_config["directory"]))

    # Each declared entity type gets its own search and its own output files;
    # previously only the last entry in the list was ever searched
    for entity_type in entity_types:
        logger.info(f"Collecting {entity_type} data...")
        entities = collect_entity_with_cache(
            entity_type,
            collection_functions[entity_type],
            work_date,
            cache_dir,
            force_refresh,
            logger
        )

        logger.info(f"Searching {entity_type} with config '{config}'...")
        summary, results = search_entity_data(entities, search_params)

        # Serialize for export (JSON/CSV)
        results = serialize_search_results(results)

        # Filter and sort if co-occurrence-only flag is set
        priority_count = 0
        if co_occurrence_only:
            results = filter_by_co_occurrence(results, entity_type, logger)

        priority_field = search_params.get("priority_field")
        if priority_field:
            results, priority_count = sort_by_priority_field(results, priority_field, entity_type, logger)

        # Display search summary
        _print_search_summary(summary, entity_type=entity_type, search_type=config.replace('_', ' ').upper())

        # Display filtering and co-occurrence details
        if co_occurrence_only:
            typer.echo(f"\n⚠️  Filtered to co-occurrence matches only: {len(results)}/{summary['total_entities_with_matches']} {entity_type}")

            if priority_count > 0:
                typer.echo(f"   ⭐ {priority_count} have co-occurrences in priority field (listed first)")

        # Display co-occurrence summary if present
        if "co_occurrence_matches" in summary and summary["co_occurrence_matches"]:
            typer.echo(f"\nCo-occurrence matches:")
            for pair, counts in summary["co_occurrence_matches"].items():
                if counts["unique_entities"] > 0:
                    typer.echo(f"  - {pair}: {counts['unique_entities']} unique {entity_type} ({counts['total_instances']} total instances)")

        name_stem = _config_results_stem(
            config, entity_type, len(entity_types) > 1,
            entity_type_override, fields_override, substring,
        )
        csv_filename = generate_search_results_filename(
            name_stem, work_date_str, co_occurrence_only, search_params, extension="csv"
        )
        json_filename = generate_search_results_filename(
            name_stem, work_date_str, co_occurrence_only, search_params, extension="json"
        )

        json_path = os.path.join(output_dir, json_filename)
        csv_path = os.path.join(output_dir, csv_filename)

        export_search_results_to_json(results, summary, json_path, config, work_date_str, co_occurrence_only)
        write_search_results_csv(results, csv_path, entity_type, entities)

    typer.echo(f"✓ Search complete. Results in {output_dir}")


@app.command()
def pair_mies_and_aos(
    config: str = typer.Argument(
        ...,
        help="Config module name from aop_wiki_cli.configs that uses the event_to_aop search mode (e.g., 'dili_aops')"
    ),
    cache_date: Optional[str] = typer.Option(
        None,
        "--date",
        "-d",
        help="Date of cached data to use (MM-DD-YYYY). Defaults to today."
    ),
    force_refresh: bool = typer.Option(
        False,
        "--force-refresh",
        "-f",
        help="Force fresh data collection, ignoring cached files"
    ),
    limit: int = typer.Option(
        25,
        "--limit",
        "-l",
        help="Maximum number of pair rows to print; all rows are still written to file"
    )
):
    """Collect the AOPs, key events and KERs for a term set, then pair MIEs with AOs.

    Runs the same event-first search as `search --config` for a config in
    event_to_aop mode, then adds the two things that search does not produce:
    the KERs belonging to the matched AOPs, and a table pairing each AOP's
    molecular initiating events with its adverse outcomes.

    Outputs land in `<data-dir>/outputs/<config directory>/`:

    \b
      <config>_entities_<date>.json      AOPs, key events and KERs collected
      <config>_mie_ao_pairs_<date>.csv   one row per AOP/MIE/AO combination
      <config>_mie_ao_pairs_<date>.md    the same table in markdown

    Note that KER collection parses the full XML the first time it runs for a
    given date, which is slow; later runs for that date read the cache.
    """
    try:
        config_module = importlib.import_module(f'aop_wiki_cli.configs.{config}')
        search_params = config_module.SEARCH_PARAMS
        output_config = config_module.OUTPUT_CONFIG
    except (ImportError, AttributeError) as e:
        typer.echo(f"❌ Error loading config '{config}': {e}")
        typer.echo(f"Available configs: {', '.join(_available_search_configs())}")
        raise typer.Exit(code=1)

    if search_params.get("search_mode") != "event_to_aop":
        typer.echo(f"❌ Config '{config}' does not use the event_to_aop search mode")
        typer.echo("   MIE/AO pairing needs the AOP set that an event-first search produces.")
        raise typer.Exit(code=1)

    work_date = datetime.strptime(cache_date, '%m-%d-%Y').date() if cache_date else today
    work_date_str = work_date.strftime('%m-%d-%Y')
    cache_dir = get_dated_cache_dir(cache_root(), work_date)
    output_dir = ensure_dir(outputs_dir(output_config["directory"]))

    # Step 1-3: key events matching the term list, the AOPs holding them, and
    # every other key event in those AOPs.
    search_results = search_events_to_aops(
        search_params,
        work_date=work_date,
        cache_dir=cache_dir,
        force_refresh=force_refresh,
        logger=logger
    )
    summary = search_results["summary"]
    matched_events = search_results["matched_events"]
    matched_aops = search_results["matched_aops"]
    events_dict = search_results["events_dict"]

    aop_events = collect_events_from_matched_aops(matched_aops, events_dict)
    summary["total_aop_events"] = len(aop_events)

    _print_event_to_aop_summary(summary, len(aop_events))

    # Step 4: the KERs of the matched AOPs. KER records name the AOPs they
    # belong to, so membership is read off the KER rather than inferred from
    # its endpoints.
    all_kers = collect_entity_with_cache(
        'kers', collect_kers_from_xml, work_date, cache_dir, force_refresh, logger
    )
    aop_kers = filter_kers_by_aop_ids(all_kers, matched_aops.keys())
    summary["total_kers_searched"] = len(all_kers)
    summary["total_kers_in_matched_aops"] = len(aop_kers)

    # Step 5: pair each AOP's MIEs with its AOs.
    aop_records = {aop_id: data["aop_info"] for aop_id, data in matched_aops.items()}
    pair_rows = build_mie_ao_pairs(aop_records, events_dict, matched_event_ids=matched_events.keys())
    pair_summary = summarize_mie_ao_pairs(pair_rows)
    summary["mie_ao_pairs"] = pair_summary

    _print_mie_ao_summary(pair_summary, pair_rows, limit)

    # Export: entities as JSON, pair table as CSV and markdown
    entities_filename = f"{config}_entities_{work_date_str}.json"
    write_dict_to_json(
        {
            "search_config": config,
            "search_date": work_date_str,
            "summary": summary,
            "matched_events": matched_events,
            "matched_aops": matched_aops,
            "aop_events": aop_events,
            "aop_kers": aop_kers,
            "mie_ao_pairs": pair_rows,
        },
        output_dir,
        entities_filename
    )

    csv_path = os.path.join(output_dir, f"{config}_mie_ao_pairs_{work_date_str}.csv")
    md_path = os.path.join(output_dir, f"{config}_mie_ao_pairs_{work_date_str}.md")

    fieldnames = list(pair_rows[0].keys()) if pair_rows else ["aop_id", "mie_id", "ao_id"]
    with open(csv_path, 'w', newline='', encoding='utf-8') as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(pair_rows)

    with open(md_path, 'w', encoding='utf-8') as md_file:
        md_file.write(f"# MIE/AO pairs for `{config}` ({work_date_str})\n\n")
        md_file.write(
            f"{pair_summary['total_pairs']} pairs across {pair_summary['total_aops']} AOPs: "
            f"{pair_summary['unique_mies']} distinct MIEs, {pair_summary['unique_aos']} distinct AOs.\n\n"
        )
        md_file.write(render_mie_ao_markdown_table(pair_rows))
        md_file.write("\n")

    typer.echo(f"\n✓ Collection complete. Results in {output_dir}")
    typer.echo(f"  - {entities_filename}")
    typer.echo(f"  - {os.path.basename(csv_path)}")
    typer.echo(f"  - {os.path.basename(md_path)}")


# TODO: Add search reference functionality
# - Command to search for specific references in AOP-Wiki XML
# - Use aop_wiki_xml_ref_search.py and search_references.py
# - Export results to CSV/JSON



@app.command()
def event_content_internal_alignment(
    cache_date: Optional[str] = typer.Option(
        None,
        "--date",
        "-d",
        help="Date of cached data to use (MM-DD-YYYY). Defaults to today."
    ),
    ke_ids: Optional[str] = typer.Option(
        None,
        "--ke-ids",
        help="Comma-separated Key Event IDs to check. Defaults to every Event."
    ),
    force_refresh: bool = typer.Option(
        False,
        "--force-refresh",
        "-f",
        help="Force fresh data collection, ignoring cached files"
    ),
):
    """Screen Events for structured properties their own text contradicts.

    Prototype scope: the level of biological organization against the Event's
    description. Both the permitted levels and the words the check searches for
    come from the AOP-Wiki EMOD LinkML schema's definition of each level. Checks
    for taxa, sex and life stage are written but commented out, pending
    definitions for those enum values.

    Findings are a screening report for a person to read, not a verdict: a flag
    means the level and the description look inconsistent, a note is weaker.
    """
    work_date = datetime.strptime(cache_date, '%m-%d-%Y').date() if cache_date else today
    work_date_str = work_date.strftime('%m-%d-%Y')
    cache_dir = get_dated_cache_dir(cache_root(), work_date)
    output_dir = ensure_dir(outputs_dir('event_alignment', work_date_str))

    events = collect_entity_with_cache(
        entity_type='events',
        collection_function=collect_events_from_xml,
        work_date=work_date,
        output_dir=cache_dir,
        force_refresh=force_refresh,
        logger=logger,
    )
    ids = [k.strip() for k in ke_ids.split(',') if k.strip()] if ke_ids else None
    result = check_event_alignment(events, ids)

    # A run over a subset gets its own filenames, so screening one Event cannot
    # overwrite the whole-snapshot report.
    suffix = f"_subset_{datetime.now().strftime('%H%M%S')}" if ids else ""
    json_path = Path(output_dir) / f"event_alignment_{work_date_str}{suffix}.json"
    with open(json_path, 'w', encoding='utf-8') as fh:
        json.dump(result, fh, indent=2, ensure_ascii=False)

    csv_path = Path(output_dir) / f"event_alignment_{work_date_str}{suffix}.csv"
    with open(csv_path, 'w', newline='', encoding='utf-8') as fh:
        writer = csv.DictWriter(fh, fieldnames=list(EVENT_ALIGNMENT_COLUMNS), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(event_alignment_rows(result["findings"], events))

    summary = result["summary"]
    read = summary['events_read']
    unchecked = summary['events_unchecked']
    typer.echo(f"\nEvents read: {read}")
    typer.echo(f"Events no check could read (empty text): {unchecked}")
    typer.echo(f"Events with at least one flag: {summary['events_with_flags']}")
    for check, counts in summary["findings_by_check"].items():
        typer.echo(f"  {check}: {counts['flag']} flag(s), {counts['note']} note(s), "
                   f"{counts['unchecked']} unchecked")
    if summary["events_not_found"]:
        typer.echo(f"Not found in the snapshot: {', '.join(summary['events_not_found'])}")
    typer.echo(f"\n✓ Outputs written:\n  - {json_path}\n  - {csv_path}")


@app.command()
def event_level_llm_review(
    cache_date: Optional[str] = typer.Option(
        None,
        "--date",
        "-d",
        help="Date of cached data to use (MM-DD-YYYY). Defaults to today."
    ),
    ke_ids: Optional[str] = typer.Option(
        None,
        "--ke-ids",
        help="Comma-separated Key Event IDs to review. Required unless --limit is given."
    ),
    limit: Optional[int] = typer.Option(
        None,
        "--limit",
        min=1,
        help="Review at most this many Events, in snapshot order. Use with care: one API request each."
    ),
    model: str = typer.Option(
        EVENT_LEVEL_REVIEW_MODEL,
        "--model",
        help="Model to review with."
    ),
    force_refresh: bool = typer.Option(
        False,
        "--force-refresh",
        "-f",
        help="Force fresh data collection, ignoring cached files"
    ),
):
    """Ask a model whether an Event's description fits its assigned level.

    A second opinion on the level check in `event-content-internal-alignment`,
    which searches the description for words drawn from the schema's definitions
    and so misses alignment it has no words for. This sends the definitions and
    the description to the model and records where the two disagree.

    Costs one API request per Event reviewed and needs Anthropic credentials
    (ANTHROPIC_API_KEY, or a profile from `ant auth login`). Events with no
    description are skipped without a request. Either --ke-ids or --limit is
    required, so a whole-snapshot run is never accidental.
    """
    if not ke_ids and limit is None:
        raise typer.BadParameter(
            "Pass --ke-ids to review named Events, or --limit N to review the first N. "
            "Reviewing every Event costs one API request each."
        )
    named = [k.strip() for k in ke_ids.split(',') if k.strip()] if ke_ids else None
    if named == []:
        raise typer.BadParameter(f"--ke-ids {ke_ids!r} names no Key Event IDs.")

    work_date = datetime.strptime(cache_date, '%m-%d-%Y').date() if cache_date else today
    work_date_str = work_date.strftime('%m-%d-%Y')
    cache_dir = get_dated_cache_dir(cache_root(), work_date)
    output_dir = ensure_dir(outputs_dir('event_level_llm_review', work_date_str))

    events = collect_entity_with_cache(
        entity_type='events',
        collection_function=collect_events_from_xml,
        work_date=work_date,
        output_dir=cache_dir,
        force_refresh=force_refresh,
        logger=logger,
    )
    ids = (named if named is not None else list(events))[:limit]

    typer.echo(f"Reviewing {len(ids)} Event(s) with {model}; one request each.")
    result = review_event_levels_with_llm(events, ids, model=model)

    stamp = datetime.now().strftime('%H%M%S')
    json_path = Path(output_dir) / f"event_level_llm_review_{work_date_str}_{stamp}.json"
    with open(json_path, 'w', encoding='utf-8') as fh:
        json.dump(result, fh, indent=2, ensure_ascii=False)

    csv_path = Path(output_dir) / f"event_level_llm_review_{work_date_str}_{stamp}.csv"
    fields = ["ke_id", "severity", "assigned_level", "best_fit_level", "confidence",
              "message", "reasoning", "evidence", "model", "definitions_digest", "reviewed_at"]
    with open(csv_path, 'w', newline='', encoding='utf-8') as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for f in result["findings"]:
            writer.writerow({**f, "evidence": "; ".join(f.get("evidence") or [])})

    summary = result["summary"]
    typer.echo(f"\nEvents read: {summary['events_read']}")
    typer.echo(f"Model agreed with the assigned level: {summary['events_model_agreed']}")
    typer.echo(f"Events with at least one flag: {summary['events_with_flags']}")
    for severity, count in summary["findings_by_severity"].items():
        typer.echo(f"  {severity}: {count}")
    if summary["request_errors"]:
        typer.echo(f"Failed requests: {summary['request_errors']}")
    if summary["events_not_found"]:
        typer.echo(f"Not found in the snapshot: {', '.join(summary['events_not_found'])}")
    typer.echo(f"\n✓ Outputs written:\n  - {json_path}\n  - {csv_path}")


def _available_search_configs():
    """Names of packaged config modules usable with `search --config`.

    A config qualifies by defining both SEARCH_PARAMS and OUTPUT_CONFIG, which
    is what this command reads; the other modules under configs/ hold settings
    for other workflows.
    """
    import pkgutil
    from aop_wiki_cli import configs as configs_package

    usable = []
    for module_info in pkgutil.iter_modules(configs_package.__path__):
        try:
            module = importlib.import_module(f'aop_wiki_cli.configs.{module_info.name}')
        except ImportError:
            continue
        if hasattr(module, 'SEARCH_PARAMS') and hasattr(module, 'OUTPUT_CONFIG'):
            usable.append(module_info.name)
    return sorted(usable)


def _run_entities_and_fields_search(config, search_params, output_config, work_date, work_date_str, cache_dir, force_refresh):
    """
    Run multi-entity search with cross-comparison between events and AOPs.

    This search mode:
    1. Searches events using event-specific fields → directly matched events
    2. Searches AOPs using AOP-specific fields → matched AOPs
    3. Collects all event_ids from matched AOPs → AOP-linked events
    4. Compares sets: events found in both, only via text search, or only via AOP membership
    """
    entities_and_fields = search_params["entities_and_fields"]
    output_dir = ensure_dir(outputs_dir(output_config["directory"]))

    # --- Step 1: Search events ---
    events_dict = collect_entity_with_cache(
        "events", collect_events_from_xml, work_date, cache_dir, force_refresh, logger
    )
    event_search_params = {**search_params, "fields_to_search": entities_and_fields.get("events", [])}
    event_summary, event_results_raw = search_entity_data(events_dict, event_search_params)
    event_results = serialize_search_results(event_results_raw)
    # collect_events_from_matched_aops stringifies its keys, so normalize this
    # side too rather than relying on both dicts happening to agree on key type
    matched_event_ids = {str(event_id) for event_id in event_results}

    # --- Step 2: Search AOPs ---
    aops_dict = collect_entity_with_cache(
        "aops", collect_aops_from_xml, work_date, cache_dir, force_refresh, logger
    )
    aop_search_params = {**search_params, "fields_to_search": entities_and_fields.get("aops", [])}
    aop_summary, aop_results_raw = search_entity_data(aops_dict, aop_search_params)
    aop_results = serialize_search_results(aop_results_raw)

    # --- Step 3: Collect all events from matched AOPs ---
    aop_events = collect_events_from_matched_aops(aop_results, events_dict, aops_dict=aops_dict)
    aop_event_ids = {str(event_id) for event_id in aop_events}

    # --- Step 4: Compare ---
    events_in_both = matched_event_ids & aop_event_ids
    events_text_only = matched_event_ids - aop_event_ids
    events_aop_only = aop_event_ids - matched_event_ids

    # Print summary
    typer.echo(f"\n{'='*60}")
    typer.echo(f"  {config.replace('_', ' ').upper()} — ENTITIES AND FIELDS SEARCH")
    typer.echo(f"{'='*60}")
    typer.echo(f"  Events matched by text search:        {len(matched_event_ids)}")
    typer.echo(f"  AOPs matched by text search:          {len(aop_results)}")
    typer.echo(f"  Unique events in matched AOPs:        {len(aop_event_ids)}")
    typer.echo(f"  Events found by both routes:          {len(events_in_both)}")
    typer.echo(f"  Events matched by text only:          {len(events_text_only)}")
    typer.echo(f"  Events in matched AOPs only:          {len(events_aop_only)}")
    typer.echo(f"{'='*60}\n")

    # Export JSON
    output_data = {
        "search_config": config,
        "search_date": work_date_str,
        "summary": {
            "event_search": event_summary,
            "aop_search": aop_summary,
            "matched_event_count": len(matched_event_ids),
            "matched_aop_count": len(aop_results),
            "aop_linked_event_count": len(aop_event_ids),
            "events_in_both_count": len(events_in_both),
            "events_text_only_count": len(events_text_only),
            "events_aop_only_count": len(events_aop_only),
        },
        "matched_events": event_results,
        "matched_aops": aop_results,
        "comparison": {
            "events_in_both": sorted(events_in_both),
            "events_text_only": sorted(events_text_only),
            "events_aop_only": sorted(events_aop_only),
        },
    }
    json_filename = f"{config}_{work_date_str}.json"
    json_path = os.path.join(output_dir, json_filename)
    write_dict_to_json(output_data, output_dir, json_filename)
    typer.echo(f"✓ JSON written to {json_path}")

    # Export CSVs
    events_csv_path = os.path.join(output_dir, f"{config}_events_{work_date_str}.csv")
    write_combined_search_events_csv(event_results, aop_events, events_dict, events_csv_path)

    aops_csv_path = os.path.join(output_dir, f"{config}_aops_{work_date_str}.csv")
    write_search_results_csv(aop_results, aops_csv_path, "aops", aops_dict)

    typer.echo(f"✓ Search complete. Results in {output_dir}")


def _run_event_to_aop_search(config, search_params, output_config, work_date, work_date_str, cache_dir, force_refresh):
    """
    Run iterative event-to-AOP search and export results.
    
    This search mode:
    1. Finds events matching title terms
    2. Finds AOPs containing those events
    3. Collects all events associated with matched AOPs
    4. Exports event and AOP results
    """
    output_dir = ensure_dir(outputs_dir(output_config["directory"]))
    
    # Run the iterative search
    results = search_events_to_aops(
        search_params, 
        work_date=work_date, 
        cache_dir=cache_dir,
        force_refresh=force_refresh,
        logger=logger
    )
    
    summary = results["summary"]
    matched_events = results["matched_events"]
    matched_aops = results["matched_aops"]
    events_dict = results["events_dict"]
    
    # Collect all events from matched AOPs
    aop_events = collect_events_from_matched_aops(matched_aops, events_dict)
    
    # Add aop_events count to summary
    summary["total_aop_events"] = len(aop_events)
    
    # Print summary
    _print_event_to_aop_summary(summary, len(aop_events))
    
    # Export results
    output_data = {
        "search_config": config,
        "search_date": work_date_str,
        "summary": summary,
        "matched_events": matched_events,
        "matched_aops": matched_aops,
        "aop_events": aop_events,
    }
    
    json_filename = f"{config}_{work_date_str}.json"
    json_path = os.path.join(output_dir, json_filename)
    print(f"Exporting results to {json_path}...")
    write_dict_to_json(output_data, output_dir, json_filename)
    
    logger.info(f"✓ Results written to {json_path}")
    
    # Print matched events info
    if matched_events:
        typer.echo(f"\nMatched Events ({len(matched_events)}):")
        for event_id, event_data in list(matched_events.items())[:10]:
            typer.echo(f"  - KE{event_id}: {event_data['title'][:60]}...")
        if len(matched_events) > 10:
            typer.echo(f"  ... and {len(matched_events) - 10} more")
    
    # Print matched AOPs info
    if matched_aops:
        typer.echo(f"\nMatched AOPs ({len(matched_aops)}):")
        for aop_id, aop_data in list(matched_aops.items())[:10]:
            typer.echo(f"  - AOP{aop_id}: {aop_data['title'][:60]}... (via {len(aop_data['source_events'])} events)")
        if len(matched_aops) > 10:
            typer.echo(f"  ... and {len(matched_aops) - 10} more")
    
    # Print all AOP events info
    if aop_events:
        typer.echo(f"\nAll Events from Matched AOPs ({len(aop_events)}):")
        for event_id, event_data in list(aop_events.items())[:10]:
            title = event_data['title'][:55] if event_data['title'] else 'Unknown'
            num_aops = len(event_data['found_in_aops'])
            typer.echo(f"  - KE{event_id}: {title}... (in {num_aops} AOP{'s' if num_aops > 1 else ''})")
        if len(aop_events) > 10:
            typer.echo(f"  ... and {len(aop_events) - 10} more")
    
    typer.echo(f"\n✓ Search complete. Results in {output_dir}")



# ============================================================================
# Console Output Helpers
# ============================================================================

def _print_event_to_aop_summary(summary, total_aop_events=0):
    """Print formatted event-to-AOP search summary to console."""
    typer.echo(f"\n{'='*60}")
    typer.echo(f"EVENT-TO-AOP ITERATIVE SEARCH SUMMARY")
    typer.echo(f"{'='*60}")
    typer.echo(f"Search terms: {', '.join(summary['ke_title_terms'])}")
    typer.echo(f"Total events searched: {summary['total_events_searched']}")
    typer.echo(f"Total AOPs searched: {summary['total_aops_searched']}")
    typer.echo(f"Total Events matched: {summary['total_events_matched']}")
    typer.echo(f"Total AOPs matched: {summary['total_aops_matched']}")
    typer.echo(f"Total Events in matched AOPs: {total_aop_events}")
    
    if summary.get('event_totals_by_term'):
        typer.echo(f"\nEvents by search term:")
        for term, count in summary['event_totals_by_term'].items():
            typer.echo(f"  - '{term}': {count} events")
    typer.echo(f"{'='*60}\n")


def _print_mie_ao_summary(pair_summary, pair_rows, limit):
    """Print the MIE/AO pairing summary and a sample of the pair rows."""
    typer.echo(f"\n{'='*60}")
    typer.echo("MIE / AO PAIRING SUMMARY")
    typer.echo(f"{'='*60}")
    typer.echo(f"Total MIE/AO pairs: {pair_summary['total_pairs']}")
    typer.echo(f"AOPs covered: {pair_summary['total_aops']}")
    typer.echo(f"Distinct MIEs: {pair_summary['unique_mies']}")
    typer.echo(f"Distinct AOs: {pair_summary['unique_aos']}")
    typer.echo(f"AOPs with no declared MIE: {pair_summary['aops_without_mie']}")
    typer.echo(f"AOPs with no declared AO: {pair_summary['aops_without_ao']}")
    typer.echo(f"{'='*60}\n")

    if not pair_rows:
        return

    typer.echo(f"MIE → AO pairs (showing {min(limit, len(pair_rows))} of {len(pair_rows)}):")
    for row in pair_rows[:limit]:
        mie = f"KE{row['mie_id']} {row['mie_title']}" if row['mie_id'] else "(no MIE declared)"
        ao = f"KE{row['ao_id']} {row['ao_title']}" if row['ao_id'] else "(no AO declared)"
        typer.echo(f"  AOP{row['aop_id']}: {mie[:50]} → {ao[:50]}")
    if len(pair_rows) > limit:
        typer.echo(f"  ... and {len(pair_rows) - limit} more")


def _count_kers_by_key_event(matched_kers):
    """Count how many KERs each key event was found in, split by endpoint role."""
    counts = {}
    for ker_data in matched_kers.values():
        for event_id, role in ker_data["roles"].items():
            tally = counts.setdefault(event_id, {"upstream": 0, "downstream": 0})
            tally[role] += 1
    return counts


def _print_ker_lookup_summary(summary: dict, matched_kers: dict, limit: int) -> None:
    """Print formatted key-event-to-KER lookup summary to console."""
    typer.echo(f"\n{'='*60}")
    typer.echo(f"KERS CONTAINING KEY EVENTS")
    typer.echo(f"{'='*60}")
    if summary['ke_title_terms']:
        typer.echo(f"KE title terms: {', '.join(summary['ke_title_terms'])}")
    typer.echo(f"Key events: {', '.join(summary['key_event_ids'])}")
    typer.echo(f"Total KERs searched: {summary['total_kers_searched']}")
    typer.echo(f"Total KERs matched: {summary['total_kers_matched']}")

    typer.echo(f"\nKERs by key event:")
    for event_id, tally in summary['kers_by_key_event'].items():
        typer.echo(
            f"  - KE{event_id}: upstream in {tally['upstream']} KERs, "
            f"downstream in {tally['downstream']} KERs"
        )

    if matched_kers:
        typer.echo(f"\nMatched KERs ({len(matched_kers)}):")
        for ker_id, ker_data in list(matched_kers.items())[:limit]:
            roles = ', '.join(f'KE{eid} {role}' for eid, role in ker_data['roles'].items())
            typer.echo(f"  - KER{ker_id}: {ker_data['title'][:70]} ({roles})")
        if len(matched_kers) > limit:
            typer.echo(f"  ... and {len(matched_kers) - limit} more (raise --limit to see them)")
    typer.echo(f"{'='*60}\n")


def _print_searchable_fields(fields_by_label: dict) -> None:
    """Print the searchable fields available for each entity type."""
    typer.echo("\nSearchable fields")
    typer.echo("=" * 60)
    for label, field_names in fields_by_label.items():
        typer.echo(f"\n{label.upper()} ({len(field_names)} fields)")
        for field_name in field_names:
            typer.echo(f"  - {field_name}")
    typer.echo("")


def _print_full_text_summary(summary: dict) -> None:
    """Print a per-entity-type breakdown of a full-text search run."""
    match_style = "substring" if summary["substring"] else "whole word"
    typer.echo("\n" + "=" * 60)
    typer.echo(f"FULL-TEXT SEARCH: '{summary['search_term']}' ({match_style})")
    typer.echo("=" * 60)

    for label, counts in summary["matches_by_entity_type"].items():
        field_count = len(summary["fields_searched"].get(label, []))
        fields_label = "field" if field_count == 1 else "fields"
        typer.echo(
            f"  {label}: {counts['entities_with_matches']} of "
            f"{counts['entities_searched']} matched "
            f"({counts['field_matches']} field matches across "
            f"{field_count} {fields_label} searched)"
        )

    typer.echo(
        f"\n  Total: {summary['total_entities_with_matches']} entities, "
        f"{summary['total_field_matches']} field matches"
    )


def _print_search_summary(summary: dict, entity_type: str = "entities", search_type: str = "SEARCH") -> None:
    """
    Print formatted search summary to console.
    
    Args:
        summary: Dictionary with 'terms_searched', 'fields_searched', 'total_entities_with_matches'
        entity_type: Type of entities searched (e.g., "KERs", "events", "AOPs")
        search_type: Description of search type (e.g., "CONCORDANCE", "APOPTOSIS")
    """
    typer.echo(f"\n{'='*60}")
    typer.echo(f"{search_type.upper()} SEARCH SUMMARY")
    typer.echo(f"{'='*60}")
    typer.echo(f"Fields searched: {', '.join(summary['fields_searched'])}")
    typer.echo(f"Terms searched: {', '.join(summary['terms_searched'].keys())}")
    for term, count in summary['terms_searched'].items():
        typer.echo(f"  - '{term}': found in {count} {entity_type}")
    typer.echo(f"Total {entity_type} with matches: {summary['total_entities_with_matches']}")
    typer.echo(f"{'='*60}\n")

def _print_event_summary(summary: dict) -> None:
    """Print formatted event collection summary to console."""
    typer.echo(f"\n{'='*60}")
    typer.echo(f"EVENT INTEGRATION RANKING SUMMARY")
    typer.echo(f"{'='*60}")
    typer.echo(f"Total events: {summary['total_events']}")
    typer.echo(f"Average completion: {summary['average_completion_percent']}%")
    typer.echo(f"Average integration score: {summary['average_integration_score']}")
    typer.echo(f"Events with methods: {summary['events_with_methods']}")
    typer.echo(f"Events only open for adoption: {summary['events_only_open_for_adoption']}")
    typer.echo(f"Events in OECD AOP program: {summary['events_in_oecd_program']}")
    typer.echo(f"OECD endorsed events: {summary['events_oecd_endorsed']}")
    typer.echo(f"Events (non-OECD, non-open-adoption): {summary['events_non_oecd_non_adoption']}")
    typer.echo(f"{'='*60}\n")

def _print_ker_statistics(stats: dict) -> None:
    """Print formatted KER statistics summary to console."""
    typer.echo(f"\n{'='*60}")
    typer.echo(f"KER ANALYTICS SUMMARY")
    typer.echo(f"{'='*60}")
    typer.echo(f"Total KERs: {stats['total_kers']}")
    typer.echo(f"KERs with tables: {stats['kers_with_tables']}")
    typer.echo(f"KERs without tables: {stats['kers_without_tables']}")
    typer.echo(f"Average completion score (all KERs): {stats['average_completion_score']}%")
    typer.echo(f"Average completion score (KERs with tables): {stats['average_completion_score_kers_with_tables']}%")
    typer.echo(f"Average completion score (KERs without tables): {stats['average_completion_score_kers_without_tables']}%")
    typer.echo(f"{'='*60}\n")

def _print_match_metrics(metrics: dict) -> None:
    """Print formatted KE description to harmonized KE matching report."""
    typer.echo(f"\n{'='*60}")
    typer.echo(f"KE DESCRIPTION TO HARMONIZED KE MATCHING REPORT")
    typer.echo(f"{'='*60}")
    typer.echo(f"Total KE descriptions: {metrics['total_ke_descriptions']}")
    typer.echo(f"Fuzzy matches: {metrics['fuzzy_matches']}")
    print(f"No matches: {metrics['no_matches']}")
    print(f"Match rate: {metrics['match_rate']:.1%}")
    if metrics['fuzzy_matches'] > 0:
        print(f"Average match score: {metrics['average_match_score']:.2f}")
    if metrics['unmatched_descriptions']:
        print(f"\nUnmatched KE descriptions:")
        for desc in metrics['unmatched_descriptions']:
            print(f"  - {desc}")
    print("="*60 + "\n")

if __name__ == "__main__":
    app()
