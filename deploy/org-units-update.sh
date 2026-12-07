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
# codes are only listed (add --create to create them).
# The file is sent to the API container on its standard input: nothing is copied.
set -euo pipefail

INSTALL_DIR="${CARBOREWIND_DIR:-/opt/carborewind}"
[ $# -ge 1 ] || { sed -n '3,12p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
FILE="$1"; shift
for arg in "$@"; do
    case "$arg" in
        --apply|--create|--keep-tree) ;;
        *) echo "unknown option: $arg (expected --apply, --create, --keep-tree)" >&2; exit 2 ;;
    esac
done
[ -f "$FILE" ] && [ -r "$FILE" ] || { echo "cannot read $FILE" >&2; exit 1; }
cd "$INSTALL_DIR/deploy"
exec docker compose -f docker-compose.prod.yml run --rm -T api \
    carborewind-api org-units-update - "$@" < "$FILE"
