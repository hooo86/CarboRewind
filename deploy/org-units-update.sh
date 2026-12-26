#!/usr/bin/env bash
# CarboRewind — update the structures (menu Structures) from a spreadsheet.
#
#   sudo ./deploy/org-units-update.sh structures.xlsx            # dry run: shows the changes
#   sudo ./deploy/org-units-update.sh structures.xlsx --apply    # saves them
#
# Columns: Code, Nom, ID, Parent Unité / Parent DR / Parent DG (or Parent), DR?/Unité?/
# Antenne? (or Type), Téléphone, Fax, Adresse, Wilaya, Site web. Structures are matched by
# Code (else by ID); names, types, parents, external IDs and contact details are updated;
# a blank cell keeps the stored value. --keep-tree leaves the parents as they are; unknown
# codes are only listed (add --create to create them); --ignore LNHC leaves a structure
# out (its line is skipped, and the structures under it stay at the top).
# The file is sent to the API container on its standard input: nothing is copied.
set -euo pipefail

INSTALL_DIR="${CARBOREWIND_DIR:-/opt/carborewind}"
[ $# -ge 1 ] || { sed -n '3,13p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
FILE="$1"; shift
expect_value=""
for arg in "$@"; do
    if [ -n "$expect_value" ]; then expect_value=""; continue; fi
    case "$arg" in
        --apply|--create|--keep-tree) ;;
        --ignore) expect_value=1 ;;
        --ignore=*) ;;
        *) echo "unknown option: $arg (expected --apply, --create, --keep-tree, --ignore X)" >&2
           exit 2 ;;
    esac
done
[ -z "$expect_value" ] || { echo "--ignore needs a code or a name" >&2; exit 2; }
[ -f "$FILE" ] && [ -r "$FILE" ] || { echo "cannot read $FILE" >&2; exit 1; }
cd "$INSTALL_DIR/deploy"
exec docker compose -f docker-compose.prod.yml run --rm -T api \
    carborewind-api org-units-update - "$@" < "$FILE"
