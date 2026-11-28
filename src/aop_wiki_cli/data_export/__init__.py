"""
Unified Data Export Module for AOP-Wiki CLI.

Provides a DRY (Don't Repeat Yourself) approach to CSV and Excel generation.
Uses configurable field definitions and transformers to produce consistent,
maintainable outputs.

Usage:
    from aop_wiki_cli.data_export import write_csv, AOP_FIELDS_MIN
    
    write_csv(
        data=aop_dict,
        field_config=AOP_FIELDS_MIN,
        output_path=outputs_dir() / 'aops.csv',
        sort_key='completion_score.percent'
    )
"""

from .field_definitions import (
    FieldConfig,
    FieldConfigSet,
    AOP_FIELDS_MIN,
    AOP_DETAIL_FIELDS,
    EVENT_FIELDS_MIN,
    EVENT_DETAIL_FIELDS,
    CONCORDANCE_KER_FIELDS,
    SEARCH_RESULTS_AOP_FIELDS,
    SEARCH_RESULTS_EVENT_FIELDS,
    SEARCH_RESULTS_KER_FIELDS,
    SEARCH_RESULTS_EVENT_WITH_FLAGS_FIELDS,
    SEIZURE_AOP_EVENT_FIELDS,
    HARMONIZED_SEIZURE_AOP_EVENT_FIELDS,
    HARMONIZED_SEIZURE_AOP_SUMMARY_FIELDS,
    SEIZURE_ASSAY_FIELDS,
    SEIZURE_TARGET_FAMILIES_SUMMARY_FIELDS,
    SEIZURE_TF_TO_EVENTS_ASSAYS_FIELDS,
    SEIZURE_AOP_ID_MAPPING_FIELDS,
    SEIZURE_KE_DESC_MAPPING_FIELDS,
    SEIZURE_TF_ASSAYS_KE_MAPPING_FIELDS,
    SEIZURE_KE_DESC_TO_HARMONIZED_FIELDS,
    FULL_TEXT_SEARCH_COMBINED_FIELDS,
    FULL_TEXT_SEARCH_AOP_FIELDS,
    FULL_TEXT_SEARCH_EVENT_FIELDS,
    FULL_TEXT_SEARCH_KER_FIELDS,
    FULL_TEXT_SEARCH_FIELDS_BY_ENTITY,
)

from .csv_writer import (
    write_csv,
    write_concordance_csv,
    write_seizure_aop_csv,
    write_harmonized_seizure_aop_csv,
    write_summary_harmonized_seizure_aop_csv,
    write_ke_description_to_harmonized_mapping_csv,
    write_summary_stats_csv,
    get_nested_value,
)

from .within_aop_report import (
    write_within_aop_markdown,
    write_within_aop_matches_csv,
)

from .transformers import (
    clean_text,
    round_2,
    yes_no,
    join_list,
    format_term_with_source,
    extract_ec_objects,
    extract_ec_actions,
    extract_ec_processes,
    flatten_ordered_events,
    get_transformer,
    prepare_concordance_results_for_export,
    build_aop_to_ker_mapping,
    build_submitted_title_by_event_id,
)

from .search_export import (
    export_search_results_to_json,
    write_search_results_csv,
    write_combined_search_events_csv,
    generate_search_results_filename,
)

from .full_text_search_export import (
    export_full_text_search_results,
    write_full_text_search_csv,
    export_full_text_results_to_json,
    full_text_results_filename,
    slugify_term,
)

from .excel_workbook_initiator import (
    initiate_workbook_creation_for_harmonized_kers,
    create_aop_specific_harmonized_ker_workbook,
)

from .excel_writer import (
    write_excel_workbook,
    write_excel_sheet,
    auto_size_columns,
)

# Reference search result exports
from aop_wiki_cli.data_export.export_reference_search_results import (
    export_search_results_to_csv,
    export_structured_json,
    export_summary,
)

__all__ = [
    # Core classes
    'FieldConfig',
    'FieldConfigSet',
    
    # Field configurations
    'AOP_FIELDS_MIN',
    'AOP_DETAIL_FIELDS',
    'EVENT_FIELDS_MIN',
    'EVENT_DETAIL_FIELDS',
    'CONCORDANCE_KER_FIELDS',
    'SEIZURE_AOP_EVENT_FIELDS',
    'HARMONIZED_SEIZURE_AOP_EVENT_FIELDS',
    'HARMONIZED_SEIZURE_AOP_SUMMARY_FIELDS',
    'SEIZURE_ASSAY_FIELDS',
    'SEIZURE_TARGET_FAMILIES_SUMMARY_FIELDS',
    'SEIZURE_TF_TO_EVENTS_ASSAYS_FIELDS',
    'SEIZURE_AOP_ID_MAPPING_FIELDS',
    'SEIZURE_KE_DESC_MAPPING_FIELDS',
    'SEIZURE_TF_ASSAYS_KE_MAPPING_FIELDS',
    'SEIZURE_KE_DESC_TO_HARMONIZED_FIELDS',
    'FULL_TEXT_SEARCH_COMBINED_FIELDS',
    'FULL_TEXT_SEARCH_AOP_FIELDS',
    'FULL_TEXT_SEARCH_EVENT_FIELDS',
    'FULL_TEXT_SEARCH_KER_FIELDS',
    'FULL_TEXT_SEARCH_FIELDS_BY_ENTITY',
    
    # CSV Writer
    'write_csv',
    'write_concordance_csv',
    'write_seizure_aop_csv',
    'write_harmonized_seizure_aop_csv',
    'write_summary_harmonized_seizure_aop_csv',
    'write_ke_description_to_harmonized_mapping_csv',
    'write_summary_stats_csv',
    'get_nested_value',

    # Within-AOP search report
    'write_within_aop_markdown',
    'write_within_aop_matches_csv',

    # Transformers
    'clean_text',
    'round_2',
    'yes_no',
    'join_list',
    'format_term_with_source',
    'extract_ec_objects',
    'extract_ec_actions',
    'extract_ec_processes',
    'flatten_ordered_events',
    'get_transformer',
    'prepare_concordance_results_for_export',
    'build_aop_to_ker_mapping',
    'build_submitted_title_by_event_id',
    
    # Excel Workbooks
    'initiate_workbook_creation_for_harmonized_kers',
    'create_aop_specific_harmonized_ker_workbook',
    'write_excel_workbook',
    'write_excel_sheet',
    'auto_size_columns',

    # Search result exports
    'export_search_results_to_json',
    'write_search_results_csv',
    'write_combined_search_events_csv',
    'generate_search_results_filename',

    # Full-text search export
    'export_full_text_search_results',
    'write_full_text_search_csv',
    'export_full_text_results_to_json',
    'full_text_results_filename',
    'slugify_term',
    'SEARCH_RESULTS_AOP_FIELDS',
    'SEARCH_RESULTS_EVENT_FIELDS',
    'SEARCH_RESULTS_KER_FIELDS',
    'SEARCH_RESULTS_EVENT_WITH_FLAGS_FIELDS',

    # Reference search exports
    'export_search_results_to_csv',
    'export_structured_json',
    'export_summary',
]
