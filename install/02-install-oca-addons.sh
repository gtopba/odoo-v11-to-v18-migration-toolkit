#!/bin/bash
# Run this INSIDE the target container, after 01-install-odoo.sh.
#
# Clones a set of OCA addon repos into /opt/odoo/oca and wires each one
# into Odoo's addons_path. Odoo only scans ONE level deep for modules, so
# each cloned repo directory must be listed individually in addons_path --
# listing just the parent /opt/odoo/oca will silently find nothing.
#
# Usage: ODOO_VERSION=18.0 ./02-install-oca-addons.sh

set -euo pipefail

ODOO_VERSION="${ODOO_VERSION:-18.0}"
OCA_DIR="${OCA_DIR:-/opt/odoo/oca}"
ODOO_CONF="${ODOO_CONF:-/etc/odoo/odoo.conf}"

# Core accounting/reporting set -- broadly useful, no heavy extra apps pulled in.
CORE_REPOS=(
    account-financial-reporting   # account_financial_report
    mis-builder                   # mis_builder
    account-reconcile             # account_reconcile_oca
    server-ux                     # date_range (dependency of the above)
    reporting-engine               # report_xlsx (dependency of the above)
)

# Thai localization (l10n_th_*). Uncomment if you need it -- the deeper
# modules (tax_expense, tax_multi, asset_management, tier_department) pull
# in entire extra app verticals: HR Expense, Purchase Request multi-tier
# approval, and Asset Management. Only enable what you'll actually use.
THAI_REPOS=(
    l10n-thailand
    # currency                     # currency_rate_update_TH_BOT
    # partner-contact-management   # l10n_th_partner
    # account-financial-tools      # l10n_th_account_asset_management
    # hr-expense                   # l10n_th_account_tax_expense / tier validation
    # account-payment              # l10n_th_account_tax_multi
    # purchase-workflow            # l10n_th_tier_department(_demo)
)

REPOS=("${CORE_REPOS[@]}" "${THAI_REPOS[@]}")

mkdir -p "$OCA_DIR"
chown odoo:odoo "$OCA_DIR"

ADDONS_PATHS=()
for repo in "${REPOS[@]}"; do
    if [ -d "$OCA_DIR/$repo" ]; then
        echo "== $repo already cloned, skipping =="
    else
        echo "== Cloning $repo ($ODOO_VERSION) =="
        git clone --branch "$ODOO_VERSION" --single-branch --depth 1 \
            "https://github.com/OCA/$repo.git" "$OCA_DIR/$repo"
    fi
    ADDONS_PATHS+=("$OCA_DIR/$repo")
done

chown -R odoo:odoo "$OCA_DIR"

echo "== Updating addons_path in $ODOO_CONF =="
CORE_ADDONS_PATH=$(grep -oP '(?<=^addons_path = ).*' "$ODOO_CONF" 2>/dev/null | cut -d, -f1)
CORE_ADDONS_PATH="${CORE_ADDONS_PATH:-/usr/lib/python3/dist-packages/odoo/addons}"
NEW_PATH="$CORE_ADDONS_PATH,$(IFS=,; echo "${ADDONS_PATHS[*]}")"

if grep -q '^addons_path' "$ODOO_CONF"; then
    sed -i "s|^addons_path.*|addons_path = $NEW_PATH|" "$ODOO_CONF"
else
    echo "addons_path = $NEW_PATH" >> "$ODOO_CONF"
fi
chown odoo:odoo "$ODOO_CONF"

echo "== Restarting Odoo =="
systemctl restart odoo
sleep 3
systemctl is-active odoo

echo
echo "Done. addons_path is now:"
grep '^addons_path' "$ODOO_CONF"
echo
echo "Next: create your database and install the modules you need, e.g.:"
echo "  ./03-install-modules-into-db.sh mydb account_financial_report,mis_builder"
