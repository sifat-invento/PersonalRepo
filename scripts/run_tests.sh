#!/usr/bin/env bash
# BestinBrands (bibdev) automated tests on a FRESH database (never on bib_new or production data).
#
#   scripts/run_tests.sh                 # all tests: unit + E2E + regression + smoke
#   scripts/run_tests.sh bib_regression  # one layer: bib_unit | bib_e2e | bib_regression | bib_smoke
#   KEEP_DB=1 scripts/run_tests.sh       # reuse the existing test database (faster, no fresh install)
#
# A fresh install of the 4 modules is itself the install smoke test.
set -euo pipefail

ODOO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
CONF="${CONF:-$ODOO_ROOT/configs/bibnew.conf}"
DB="${TEST_DB:-bib_test}"
MODULES="isl_bib_contacts,isl_bib_inventory,isl_bib_purchase,isl_bib_sales,isl_bib_inventory_report,isl_invoice_sync_source"
LAYER="${1:-}"
if [ -n "$LAYER" ]; then
    TAGS="$LAYER"
else
    TAGS="/isl_bib_contacts,/isl_bib_inventory,/isl_bib_purchase,/isl_bib_sales,/isl_bib_inventory_report,/isl_invoice_sync_source"
fi
ODOO=(env -u XDG_DATA_HOME "$ODOO_ROOT/odoo19-venv/bin/python" "$ODOO_ROOT/odoo-bin" -c "$CONF"
      -D "$HOME/.local/share/Odoo" --http-port=8099 --stop-after-init)
LOG="${LOG:-/tmp/bib_tests_$(date +%Y%m%d_%H%M%S).log}"

if [ -z "${KEEP_DB:-}" ]; then
    echo "Fresh database $DB ..."
    dropdb --if-exists "$DB"
    "${ODOO[@]}" -d "$DB" -i "$MODULES" --without-demo=True --log-level=warn
fi

echo "Running tests ($TAGS) -> $LOG"
"${ODOO[@]}" -d "$DB" -u "$MODULES" --test-tags "$TAGS" --log-level=test > "$LOG" 2>&1 || true

grep -E " (ERROR|FAIL): " "$LOG" | sed 's/.* \(ERROR\|FAIL\): /\1: /' || true
grep -E "of [0-9]+ tests" "$LOG" | tail -1
grep -qE " 0 failed, 0 error\(s\)" "$LOG"
