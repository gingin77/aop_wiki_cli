"""
Field registry for full-text search across AOP-Wiki entity types.

Defines, per entity type, the text-bearing fields that a free-text search should
cover when the user does not name fields explicitly. Structured data (IDs,
counts, completion scores, timestamps, controlled-vocabulary term lists) is
deliberately left out: matching a search term against an ID or a score produces
noise, not evidence.

Field names are the keys produced by the parsers in aop_wiki_cli.parsers, so
they can be handed straight to search_entity_data's "fields_to_search". KER
evidence fields are nested dicts ({free_text, tables, headers}); get_field_text
unwraps those, so they are named here by their top-level key.
"""

# User-facing entity names mapped to the internal (plural) keys the parsers and
# cache use. Both spellings are accepted on the command line.
ENTITY_TYPE_ALIASES = {
    'aop': 'aops',
    'aops': 'aops',
    'event': 'events',
    'events': 'events',
    'key event': 'events',
    'key events': 'events',
    'ke': 'events',
    'kes': 'events',
    'ker': 'kers',
    'kers': 'kers',
}

# Entity types searched when --entity-type is omitted.
# Stressors are not here: the XML carries <stressor> records, but no parser
# collects them into an entity dict yet.
DEFAULT_ENTITY_TYPES = ('aops', 'events', 'kers')

# Singular label used in output rows and messages, keyed by internal name.
ENTITY_TYPE_LABELS = {
    'aops': 'aop',
    'events': 'event',
    'kers': 'ker',
}

SEARCHABLE_FIELDS = {
    'aops': [
        'title',
        'short_name',
        'abstract',
        'authors',
        'background',
        'development_strategy',
        'overall_assessment_description',
        'doa_free_text',
        'ke_essentiality',
        'woe_evidence',
        'quantitative_considerations',
        'known_modulating_factors',
        'potential_applications',
        'references',
    ],
    'events': [
        'title',
        'short_name',
        'description',
        'measurement_method',
        'doa_free_text',
        'level_of_biological_organization',
        'regulatory_relevance',
        'references',
    ],
    'kers': [
        'description',
        'doa_free_text',
        'weight_of_evidence',
        'empirical_support',
        'biological_plausibility',
        'quantitative_understanding',
        'uncertainties',
        'response_relationship',
        'time_scale',
        'known_loops',
        'evidence_collection_strategy',
        'modulating_factors',
        'references',
    ],
}


def normalize_entity_types(raw):
    """
    Resolve a user-supplied entity type string to internal entity keys.

    Args:
        raw: Comma-separated entity names (e.g. "aop,ker"), or None for all.

    Returns:
        List of internal entity keys, in DEFAULT_ENTITY_TYPES order, de-duplicated.

    Raises:
        ValueError: If any name is not a recognized entity type.
    """
    if not raw:
        return list(DEFAULT_ENTITY_TYPES)

    requested = []
    unknown = []
    for name in raw.split(','):
        name = name.strip().lower()
        if not name:
            continue
        resolved = ENTITY_TYPE_ALIASES.get(name)
        if resolved is None:
            unknown.append(name)
        elif resolved not in requested:
            requested.append(resolved)

    if unknown:
        raise ValueError(
            f"Unknown entity type(s): {', '.join(unknown)}. "
            f"Choose from: aop, event, ker (comma-separated for more than one)."
        )
    if not requested:
        return list(DEFAULT_ENTITY_TYPES)

    # Keep a stable order regardless of how the user listed them
    return [entity_type for entity_type in DEFAULT_ENTITY_TYPES if entity_type in requested]


def resolve_fields(entity_types, raw_fields):
    """
    Work out which fields to search for each entity type.

    With no explicit fields, every entity type searches its full curated list.
    With explicit fields, each entity type searches the subset it actually has,
    so a mixed-entity search can still name a field that only one type carries.

    Args:
        entity_types: List of internal entity keys.
        raw_fields: Comma-separated field names, or None for all text fields.

    Returns:
        Tuple of (fields_by_entity, skipped) where fields_by_entity maps entity
        key -> list of field names, and skipped maps entity key -> list of
        requested fields that entity type does not have.

    Raises:
        ValueError: If a requested field belongs to none of the entity types.
    """
    if not raw_fields:
        return {entity_type: list(SEARCHABLE_FIELDS[entity_type]) for entity_type in entity_types}, {}

    requested = []
    for name in raw_fields.split(','):
        name = name.strip()
        if name and name not in requested:
            requested.append(name)

    unmatched = [
        field for field in requested
        if not any(field in SEARCHABLE_FIELDS[entity_type] for entity_type in entity_types)
    ]
    if unmatched:
        valid = {
            ENTITY_TYPE_LABELS[entity_type]: SEARCHABLE_FIELDS[entity_type]
            for entity_type in entity_types
        }
        details = "\n".join(
            f"  {label}: {', '.join(fields)}" for label, fields in valid.items()
        )
        raise ValueError(
            f"Unknown field(s) for the selected entity type(s): {', '.join(unmatched)}\n"
            f"Valid fields:\n{details}"
        )

    fields_by_entity = {}
    skipped = {}
    for entity_type in entity_types:
        available = SEARCHABLE_FIELDS[entity_type]
        fields_by_entity[entity_type] = [f for f in requested if f in available]
        missing = [f for f in requested if f not in available]
        if missing:
            skipped[entity_type] = missing

    return fields_by_entity, skipped


def describe_fields(entity_types=None):
    """Return the curated field lists keyed by the user-facing entity label."""
    entity_types = entity_types or list(DEFAULT_ENTITY_TYPES)
    return {
        ENTITY_TYPE_LABELS[entity_type]: list(SEARCHABLE_FIELDS[entity_type])
        for entity_type in entity_types
    }
