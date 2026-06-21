#!/bin/bash
# Run this INSIDE the target container, after 02-install-oca-addons.sh.
#
# Creates (if needed) an Odoo database and installs the given modules into
# it. Safe to re-run -- installing already-installed modules is a no-op.
#
# Usage:
#   ./03-install-modules-into-db.sh <dbname> <module1,module2,...>
#
# Example:
#   ./03-install-modules-into-db.sh mycompany base,point_of_sale,account_financial_report,mis_builder

set -euo pipefail

ODOO_CONF="${ODOO_CONF:-/etc/odoo/odoo.conf}"
DBNAME="${1:?Usage: $0 <dbname> <module1,module2,...>}"
MODULES="${2:?Usage: $0 <dbname> <module1,module2,...>}"

echo "== Installing [$MODULES] into database '$DBNAME' =="
sudo -u odoo /usr/bin/odoo --config "$ODOO_CONF" -d "$DBNAME" \
    --without-demo=all -i "$MODULES" --stop-after-init

echo "== Restarting Odoo so the live service picks up the new modules =="
systemctl restart odoo
sleep 3
systemctl is-active odoo

echo
echo "Done. Set the admin password for '$DBNAME' from the web UI"
echo "(http://<server-ip>:8069/web/login -> Database Manager), or via odoo shell:"
echo "  sudo -u odoo /usr/bin/odoo shell --config $ODOO_CONF -d $DBNAME --no-http"
echo "  >>> env.ref('base.user_admin').write({'password': 'your-new-password'})"
echo "  >>> env.cr.commit()"
