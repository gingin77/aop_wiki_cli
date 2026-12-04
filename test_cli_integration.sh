#!/bin/bash

# Integration test script for CLI commands
# Tests each CLI command with actual execution

set -e  # Exit on first error

echo "=================================="
echo "CLI Integration Tests"
echo "=================================="
echo ""

# Colors for output
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Test date - dynamically set to today
TEST_DATE=$(date +%m-%d-%Y)

# The CLI under test. Override to exercise an installed copy, e.g.
#   CLI="aop-wiki-cli" bash test_cli_integration.sh
CLI="${CLI:-uv run aop-wiki-cli}"

# Where the CLI reads and writes; must match what the CLI itself resolves
DATA_DIR="${AOP_WIKI_CLI_DATA_DIR:-$(pwd)}"

# Counter for passed/failed tests
PASSED=0
FAILED=0

# Helper function to run a test
run_test() {
    local test_name="$1"
    local command="$2"
    
    echo -e "${YELLOW}Testing: ${test_name}${NC}"
    echo "Command: $command"
    
    if eval "$command"; then
        echo -e "${GREEN}✓ PASSED${NC}"
        ((PASSED++))
        echo ""
        return 0
    else
        echo -e "${RED}✗ FAILED (exit code: $?)${NC}"
        ((FAILED++))
        echo ""
        return 1
    fi
}

# Test 1: Help command (should always work)
run_test "CLI Help" \
    "$CLI --help"

# Test 2: Collect event integration rankings
run_test "Collect Event Integration Rankings" \
    "$CLI collect-event-integration-rankings --date $TEST_DATE"

# Test 3: Collect event rankings with force refresh
run_test "Event Rankings (Force Refresh)" \
    "$CLI collect-event-integration-rankings --date $TEST_DATE --force-refresh"

# Test 4: Collect KER analytics
run_test "Collect KER Analytics" \
    "$CLI collect-ker-analytics --date $TEST_DATE"

# Test 5: Search KERs for concordance text
run_test "Search KERs for Concordance" \
    "$CLI search-kers-for-concordance-text --date $TEST_DATE"

# Test 6: Harmonize KER evidence
run_test "Harmonize KER Evidence" \
    "$CLI harmonize-ker-evidence --date $TEST_DATE"

# Test 7: Search with config (regulatory_relevance)
run_test "Search with Config: Regulatory Relevance" \
    "$CLI search --config regulatory_relevance --date $TEST_DATE"

# Test 8: Search with config (methods_nams)
run_test "Search with Config: Methods NAMS" \
    "$CLI search --config methods_nams --date $TEST_DATE"

# Test 9: Search with config (lung_and_immune_aops)
run_test "Search with Config: Lung and Immune AOPs" \
    "$CLI search --config lung_and_immune_aops --date $TEST_DATE"

# Test 10: Search with config and --co-occurrence-only flag
run_test "Search with Co-occurrence Only Flag" \
    "$CLI search --config lung_and_immune_aops --co-occurrence-only --date $TEST_DATE"

# Test 11: Search with config and force refresh
run_test "Search with Config (Force Refresh)" \
    "$CLI search --config regulatory_relevance --force-refresh --date $TEST_DATE"

# Test 12: Ad-hoc search across all entity types
run_test "Search (ad-hoc term, all entity types)" \
    "$CLI search 'oxidative stress' --date $TEST_DATE"

# Test 13: Ad-hoc search scoped to one entity type and specific fields
run_test "Search (scoped entity and fields)" \
    "$CLI search 'thyroid' --entity-type ker --fields description,empirical_support --date $TEST_DATE"

# Test 14: Ad-hoc search with substring matching, JSON only
run_test "Search (substring, json only)" \
    "$CLI search 'apopto' --entity-type event --substring --format json --date $TEST_DATE"

# Test 15: Listing the searchable fields
run_test "Search (--list-fields)" \
    "$CLI search --list-fields"

# Test 16: The same command driven by a saved config
run_test "Search (--config)" \
    "$CLI search --config regulatory_relevance --date $TEST_DATE"

# Test 17: A config redirected at another entity type needs explicit fields
run_test "Search (--config with entity and field overrides)" \
    "$CLI search --config regulatory_relevance --entity-type ker --fields description --date $TEST_DATE"

# Test 18: Redirecting a config without usable fields must be refused
echo -e "${YELLOW}Testing: Search (config override with no usable fields is refused)${NC}"
if $CLI search --config regulatory_relevance --entity-type ker --date "$TEST_DATE" > /dev/null 2>&1; then
    echo -e "  ${RED}\u2717${NC} expected a non-zero exit, got success"
    ((FAILED++))
else
    echo -e "  ${GREEN}\u2713${NC} refused, as expected"
    ((PASSED++))
fi
echo ""

# Test 19: Giving both a term and a config must be refused
echo -e "${YELLOW}Testing: Search (term and --config together is refused)${NC}"
if $CLI search 'apoptosis' --config regulatory_relevance --date "$TEST_DATE" > /dev/null 2>&1; then
    echo -e "  ${RED}\u2717${NC} expected a non-zero exit, got success"
    ((FAILED++))
else
    echo -e "  ${GREEN}\u2713${NC} refused, as expected"
    ((PASSED++))
fi
echo ""

# Test 20: Check help for each command
echo -e "${YELLOW}Testing: Command Help Pages${NC}"
COMMANDS=("collect-event-integration-rankings" "collect-ker-analytics" "find-kers-for-events" "search-kers-for-concordance-text" "harmonize-ker-evidence" "search")

for cmd in "${COMMANDS[@]}"; do
    echo "  Checking: $cmd --help"
    if $CLI "$cmd" --help > /dev/null 2>&1; then
        echo -e "  ${GREEN}✓${NC} $cmd help works"
        ((PASSED++))
    else
        echo -e "  ${RED}✗${NC} $cmd help failed"
        ((FAILED++))
    fi
done
echo ""

# Test 21: Verify JSON output structure for the entities_and_fields search mode
#
# lung_and_immune_aops runs in "entities_and_fields" mode, so `search --config`
# routes it through _run_entities_and_fields_search. That writes a different
# document from the classic search: matched_events / matched_aops keyed by
# entity ID, plus a comparison block reconciling the two. The per-entity
# co-occurrence fields still ride along inside those two sections.
echo -e "${YELLOW}Testing: JSON Output Verification${NC}"
# Named exactly, so this cannot pick up a neighbouring file by directory order
LUNG_IMMUNE_JSON="$DATA_DIR/outputs/lung_and_immune/lung_and_immune_aops_${TEST_DATE}.json"
if [ -f "$LUNG_IMMUNE_JSON" ]; then
    echo "  Checking JSON structure in: $LUNG_IMMUNE_JSON"

    # Check the document carries the entities_and_fields sections
    if python3 -c "import json; data = json.load(open('$LUNG_IMMUNE_JSON')); missing = {'search_config', 'search_date', 'summary', 'matched_events', 'matched_aops', 'comparison'} - set(data); assert not missing, missing; assert data['search_config'] == 'lung_and_immune_aops', data['search_config']" 2>/dev/null; then
        echo -e "  ${GREEN}✓${NC} entities_and_fields sections present"
        ((PASSED++))
    else
        echo -e "  ${RED}✗${NC} entities_and_fields sections missing or mislabelled"
        ((FAILED++))
    fi

    # Check for has_priority_co_occurrence on the matched AOPs
    if python3 -c "import json; data = json.load(open('$LUNG_IMMUNE_JSON')); aops = data.get('matched_aops', {}); assert aops, 'no matched_aops'; assert any('has_priority_co_occurrence' in r for r in aops.values()), 'has_priority_co_occurrence should be in matched_aops'" 2>/dev/null; then
        echo -e "  ${GREEN}✓${NC} has_priority_co_occurrence field present in matched_aops"
        ((PASSED++))
    else
        echo -e "  ${RED}✗${NC} has_priority_co_occurrence field missing"
        ((FAILED++))
    fi

    # Check for total_entities_with_co_occurrence_matches in both per-search summaries
    if python3 -c "import json; data = json.load(open('$LUNG_IMMUNE_JSON')); summary = data.get('summary', {}); assert all('total_entities_with_co_occurrence_matches' in summary.get(k, {}) for k in ('event_search', 'aop_search')), summary.keys()" 2>/dev/null; then
        echo -e "  ${GREEN}✓${NC} total_entities_with_co_occurrence_matches in event and AOP summaries"
        ((PASSED++))
    else
        echo -e "  ${RED}✗${NC} total_entities_with_co_occurrence_matches missing from summaries"
        ((FAILED++))
    fi

    # Check for co_occurrence_fields on the matched entities
    if python3 -c "import json; data = json.load(open('$LUNG_IMMUNE_JSON')); entities = list(data.get('matched_events', {}).values()) + list(data.get('matched_aops', {}).values()); assert entities, 'no matched entities'; assert any('co_occurrence_fields' in r for r in entities), 'co_occurrence_fields should be in matched entities'" 2>/dev/null; then
        echo -e "  ${GREEN}✓${NC} co_occurrence_fields field present in matched entities"
        ((PASSED++))
    else
        echo -e "  ${RED}✗${NC} co_occurrence_fields field missing"
        ((FAILED++))
    fi

    # Check the comparison block reconciles with the matched-event count
    if python3 -c "import json; data = json.load(open('$LUNG_IMMUNE_JSON')); c = data['comparison']; s = data['summary']; missing = {'events_in_both', 'events_text_only', 'events_aop_only'} - set(c); assert not missing, missing; assert len(c['events_in_both']) + len(c['events_text_only']) == s['matched_event_count'], (len(c['events_in_both']), len(c['events_text_only']), s['matched_event_count'])" 2>/dev/null; then
        echo -e "  ${GREEN}✓${NC} comparison buckets reconcile with matched_event_count"
        ((PASSED++))
    else
        echo -e "  ${RED}✗${NC} comparison buckets missing or inconsistent"
        ((FAILED++))
    fi
else
    echo -e "  ${YELLOW}⚠${NC} No lung_and_immune_aops JSON file found for verification"
fi
echo ""

# Test 22: Verify ad-hoc search output structure
echo -e "${YELLOW}Testing: Full-Text Search Output Verification${NC}"
FULL_TEXT_JSON=$(find "$DATA_DIR/outputs/full_text_search" -name "full_text_search_oxidative_stress_[0-9]*.json" -type f 2>/dev/null | head -n 1)
FULL_TEXT_CSV=$(find "$DATA_DIR/outputs/full_text_search" -name "full_text_search_oxidative_stress_[0-9]*.csv" -type f 2>/dev/null | head -n 1)

if [ -f "$FULL_TEXT_JSON" ]; then
    echo "  Checking combined JSON: $FULL_TEXT_JSON"

    # Every searched entity type should appear in the summary
    if python3 -c "import json; d = json.load(open('$FULL_TEXT_JSON')); by_type = d['summary']['matches_by_entity_type']; assert set(by_type) == {'aop', 'event', 'ker'}, by_type" 2>/dev/null; then
        echo -e "  ${GREEN}✓${NC} all three entity types present in summary"
        ((PASSED++))
    else
        echo -e "  ${RED}✗${NC} entity types missing from summary"
        ((FAILED++))
    fi

    # Rows carry the entity + field shape the CSV is built from
    if python3 -c "import json; d = json.load(open('$FULL_TEXT_JSON')); m = d['matches']; assert m, 'no matches'; assert {'entity_type', 'entity_id', 'field', 'snippets'} <= set(m[0])" 2>/dev/null; then
        echo -e "  ${GREEN}✓${NC} match rows have entity_type, entity_id, field and snippets"
        ((PASSED++))
    else
        echo -e "  ${RED}✗${NC} match rows missing expected keys"
        ((FAILED++))
    fi
else
    echo -e "  ${YELLOW}⚠${NC} No combined full_text_search JSON found for verification"
fi

if [ -f "$FULL_TEXT_CSV" ]; then
    # The combined CSV carries only the shared columns.
    # Python's csv module writes CRLF, so strip the CR before anchoring on $.
    if head -n 1 "$FULL_TEXT_CSV" | tr -d '\r' | grep -q "^entity_type,entity_id,title,field,snippet_count,snippets$"; then
        echo -e "  ${GREEN}✓${NC} combined CSV header has the shared columns"
        ((PASSED++))
    else
        echo -e "  ${RED}✗${NC} combined CSV header unexpected"
        ((FAILED++))
    fi
else
    echo -e "  ${YELLOW}⚠${NC} No combined full_text_search CSV found for verification"
fi
echo ""

# Summary
echo "=================================="
echo "Test Summary"
echo "=================================="
echo -e "${GREEN}Passed: $PASSED${NC}"
if [ $FAILED -gt 0 ]; then
    echo -e "${RED}Failed: $FAILED${NC}"
else
    echo -e "${GREEN}Failed: $FAILED${NC}"
fi
echo ""

# Verify output files were created
echo "=================================="
echo "Output File Verification"
echo "=================================="

OUTPUT_DIRS=(
    "$DATA_DIR/outputs/event_rankings"
    "$DATA_DIR/outputs/ker_evidence"
    "$DATA_DIR/outputs/ker_lookups"
    "$DATA_DIR/outputs/lung_and_immune"
    "$DATA_DIR/outputs/nams_methods"
    "$DATA_DIR/outputs/regulatory_relevance_screening"
    "$DATA_DIR/outputs/full_text_search"
)

for dir in "${OUTPUT_DIRS[@]}"; do
    if [ -d "$dir" ]; then
        file_count=$(find "$dir" -type f | wc -l)
        echo -e "${GREEN}✓${NC} $dir exists ($file_count files)"
    else
        echo -e "${YELLOW}⚠${NC} $dir does not exist"
    fi
done

echo ""

# Exit with appropriate code
if [ $FAILED -eq 0 ]; then
    echo -e "${GREEN}All tests passed!${NC}"
    exit 0
else
    echo -e "${RED}Some tests failed.${NC}"
    exit 1
fi
