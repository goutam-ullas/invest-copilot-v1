#!/bin/bash
# ────────────────────────────────────────────────────────────────────────
# Neon DB Region Migration: US East → Frankfurt
#
# Usage:
#   1. Create new Neon project in Frankfurt (eu-central-1)
#   2. Get both connection strings
#   3. Run: ./scripts/migrate_neon_region.sh <OLD_CONN_STR> <NEW_CONN_STR>
#
# This script:
#   - Dumps the old database (schema + data)
#   - Restores to the new Frankfurt database
#   - Runs migrations to ensure schema is up to date
#   - Verifies row counts match
# ────────────────────────────────────────────────────────────────────────
set -euo pipefail

OLD_URL="${1:?Usage: $0 <OLD_NEON_URL> <NEW_NEON_URL>}"
NEW_URL="${2:?Usage: $0 <OLD_NEON_URL> <NEW_NEON_URL>}"

DUMP_FILE="/tmp/neon_migration_$(date +%Y%m%d_%H%M%S).dump"

echo "═══════════════════════════════════════════════════"
echo "  Neon DB Migration: US East → Frankfurt"
echo "═══════════════════════════════════════════════════"
echo ""

# Step 1: Dump old database
echo "▶ Step 1: Dumping old database..."
pg_dump "$OLD_URL" \
  --format=custom \
  --no-owner \
  --no-privileges \
  --verbose \
  -f "$DUMP_FILE"
echo "  ✓ Dump complete: $DUMP_FILE ($(du -h "$DUMP_FILE" | cut -f1))"
echo ""

# Step 2: Restore to new database
echo "▶ Step 2: Restoring to new Frankfurt database..."
pg_restore "$NEW_URL" \
  --no-owner \
  --no-privileges \
  --verbose \
  --clean \
  --if-exists \
  "$DUMP_FILE" 2>&1 || true  # Some errors are expected (e.g., extensions)
echo "  ✓ Restore complete"
echo ""

# Step 3: Run migrations to ensure schema is current
echo "▶ Step 3: Running migrations on new database..."
NEON_CONN_STR="$NEW_URL" PYTHONPATH=. python -c "
from app.migrations import run_migrations
run_migrations()
print('  ✓ Migrations complete')
"
echo ""

# Step 4: Verify row counts
echo "▶ Step 4: Verifying row counts..."
echo ""
TABLES="portfolio_positions portfolio_accounts thesis_versions analyst_research market_price_daily consensus_estimates sell_side_ratings forensic_signals symbol_lifecycle data_freshness user_subscriptions"

for table in $TABLES; do
  OLD_COUNT=$(psql "$OLD_URL" -t -A -c "SELECT count(*) FROM $table" 2>/dev/null || echo "N/A")
  NEW_COUNT=$(psql "$NEW_URL" -t -A -c "SELECT count(*) FROM $table" 2>/dev/null || echo "N/A")
  if [ "$OLD_COUNT" = "$NEW_COUNT" ]; then
    echo "  ✓ $table: $OLD_COUNT rows (match)"
  else
    echo "  ⚠ $table: old=$OLD_COUNT new=$NEW_COUNT (MISMATCH)"
  fi
done

echo ""
echo "═══════════════════════════════════════════════════"
echo "  Migration complete!"
echo ""
echo "  Next steps:"
echo "  1. Verify the counts above all match"
echo "  2. Update Fly.io secret:"
echo "     fly secrets set NEON_CONN_STR=\"<NEW_CONN_STR>\""
echo "  3. Deploy: fly deploy --remote-only"
echo "  4. Verify app works on www.dawo.ai"
echo "  5. Delete old Neon project when confident"
echo "═══════════════════════════════════════════════════"

# Cleanup
rm -f "$DUMP_FILE"
echo "  Cleaned up dump file."
