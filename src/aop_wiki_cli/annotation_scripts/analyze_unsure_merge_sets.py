"""Deterministic segmentation of unsure merge-set curations.

Imported by extract_merge_group_curations as the unsure stage of the one
extraction workflow: after the yes / partial / no verdicts are recorded,
the unsure sets are collapsed into FAMILIES (connected components over
shared member events) and each family is enriched with every deterministic
signal available before any LLM work:

  core / marginals      — events in every candidate set of the family vs.
                          events only some sets admit (each marginal is one
                          admission question)
  co-occurring pairs    — member pairs that appear together in a non-OFA
                          AOP: distinct nodes of one pathway, so that pair
                          must not merge (the curator's own rule in several
                          'no' verdicts)
  inherited verdicts    — non-unsure curations touching the family's events
  cross-run group types — how each replicate run grouped these events (a
                          family typed SEDC in one run is not a clean merge)
  needs                 — content_compare and/or aop_context, from cue words
                          in the curator comments (no comment defaults to
                          content_compare)

All of it is reproducible from the curations, the event/AOP caches, and the
committed run snapshots; nothing here calls an LLM.
"""

from itertools import combinations

from aop_wiki_cli.annotation_scripts.compare_grouping_runs import TYPE_KEYS, _member_ids

# Comment cue words steering what a family needs next.
_AOP_CUES = ("aop", "author")
_CONTENT_CUES = ("content", "evaluate", "synonym", "analysis", "confirmation",
                 "defined", "detail")


def _sorted_ids(ids) -> list[str]:
    return sorted(ids, key=lambda x: (int(x) if x.isdigit() else float("inf"), x))


def build_families(unsure_records: list[dict]) -> list[list[dict]]:
    """Group unsure records into families: connected components over shared
    member events. Subset/superset variants land in one family; unrelated
    sets stay alone. Families are ordered by their smallest member id."""
    records = list(unsure_records)
    families: list[tuple[set, list[dict]]] = []
    for rec in records:
        members = set(rec["member_ids"])
        touching = [f for f in families if f[0] & members]
        merged_events = members.union(*(f[0] for f in touching)) if touching else members
        merged_records = [rec] + [r for f in touching for r in f[1]]
        families = [f for f in families if f not in touching]
        families.append((merged_events, merged_records))
    families.sort(key=lambda f: int(_sorted_ids(f[0])[0]))
    return [sorted(recs, key=lambda r: r["set_id"]) for _, recs in families]


def core_and_marginals(family: list[dict]) -> tuple[list[str], list[str]]:
    """Core = events every candidate set of the family contains; marginals =
    the rest of the family's event pool."""
    sets = [set(r["member_ids"]) for r in family]
    core = set.intersection(*sets)
    pool = set.union(*sets)
    return _sorted_ids(core), _sorted_ids(pool - core)


def co_occurring_pairs(event_ids: list[str], event_aop_ids: dict[str, set],
                       ofa_aop_ids: set[str]) -> list[dict]:
    """Pairs of events sharing at least one non-OFA AOP: distinct pathway
    nodes, so the pair must not merge."""
    pairs = []
    for a, b in combinations(_sorted_ids(event_ids), 2):
        shared = set(event_aop_ids.get(a, ())) & set(event_aop_ids.get(b, ()))
        non_ofa = _sorted_ids(shared - ofa_aop_ids)
        if non_ofa:
            pairs.append({"pair": [a, b], "non_ofa_aop_ids": non_ofa})
    return pairs


def inherited_verdicts(family_events: list[str], curations: list[dict]) -> list[dict]:
    """Non-unsure curations sharing any event with the family."""
    pool = set(family_events)
    out = []
    for rec in curations:
        if rec["verdict"] in (None, "unsure"):
            continue
        if pool & set(rec["member_ids"]):
            out.append({"set_id": rec["set_id"], "verdict": rec["verdict"],
                        "original_set_id": rec.get("original_set_id")})
    return out


def cross_run_groupings(family_events: list[str], run_snapshots: dict[str, dict]) -> dict:
    """How each run grouped the family's events: every group (any type)
    sharing >= 2 events with the family pool, as type:members strings."""
    pool = set(family_events)
    out: dict[str, list[str]] = {}
    for label, data in run_snapshots.items():
        hits = []
        for gtype, top_key in TYPE_KEYS.items():
            for group in data.get(top_key, {}).values():
                members = _member_ids(group, top_key)
                if len(pool & members) >= 2:
                    hits.append(f"{gtype}[{'+'.join(_sorted_ids(members))}]")
        out[label] = sorted(hits)
    return out


def family_needs(family: list[dict]) -> list[str]:
    """What resolving this family requires, from the curator comments."""
    text = " ".join(r["comment"] or "" for r in family).lower()
    needs = set()
    if any(cue in text for cue in _AOP_CUES):
        needs.add("aop_context")
    if any(cue in text for cue in _CONTENT_CUES) or not text.strip():
        needs.add("content_compare")
    return sorted(needs) or ["content_compare"]


def analyze_unsure_sets(curations: list[dict], event_aop_ids: dict[str, set],
                        ofa_aop_ids: set[str], run_snapshots: dict[str, dict]) -> dict:
    """Produce the per-family worklist for every unsure curation record."""
    unsure = [r for r in curations if r["verdict"] == "unsure"]
    families = []
    for family in build_families(unsure):
        core, marginals = core_and_marginals(family)
        pool = _sorted_ids(set(core) | set(marginals))
        pairs = co_occurring_pairs(pool, event_aop_ids, ofa_aop_ids)
        # A single-set family whose members all pairwise co-occur is the
        # curator's own 'distinct nodes of one pathway' rule: recommend no.
        whole_set_conflict = (
            len(family) == 1 and not marginals
            and len(pairs) == len(core) * (len(core) - 1) // 2 and bool(pairs))
        titles = {}
        for rec in family:
            titles.update(rec["events"])
        families.append({
            # The family is identified like every other set in the workflow:
            # by its full member list (the union of its candidate sets).
            "family_id": "+".join(pool),
            "sets": [r["set_id"] for r in family],
            # > 1 means this family combined overlapping workbook sets; for
            # nested sets the family id coincides with the largest one, so
            # the combining is invisible without this count.
            "n_candidate_sets": len(family),
            "core": core,
            "marginal_events": marginals,
            "event_titles": {i: titles.get(i, "") for i in pool},
            "comments": {r["set_id"]: r["comment"] for r in family if r["comment"]},
            "co_occurring_pairs": pairs,
            "inherited_verdicts": inherited_verdicts(pool, curations),
            "cross_run_groupings": cross_run_groupings(pool, run_snapshots),
            "needs": (["none — recommend no (members co-occur in the same AOP)"]
                      if whole_set_conflict else family_needs(family)),
            "status": "recommend_no" if whole_set_conflict else "open",
        })
    # Family order (JSON and the worklist CSV alike), review-first:
    #   1. combined families before one-to-one ones;
    #   2. families carrying co-occurring-pair constraints before those
    #      without (the deterministic evidence rows lead);
    #   3. open before recommend_no (settled rows read last);
    #   4. families needing aop_context after the content-only ones;
    #   5. ascending lowest event id as the tie-break.
    families.sort(key=lambda f: (
        0 if f["n_candidate_sets"] > 1 else 1,
        0 if f["co_occurring_pairs"] else 1,
        1 if f["status"] == "recommend_no" else 0,
        1 if any("aop_context" in n for n in f["needs"]) else 0,
        int(f["family_id"].split("+")[0]),
    ))
    return {
        "unsure_sets": len(unsure),
        "families": families,
        "summary": {
            "families": len(families),
            "recommend_no": sum(f["status"] == "recommend_no" for f in families),
            "with_co_occurrence_constraints": sum(bool(f["co_occurring_pairs"]) for f in families),
            "needing_aop_context": sum("aop_context" in " ".join(f["needs"]) for f in families),
        },
    }
