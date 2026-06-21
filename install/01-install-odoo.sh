#!/bin/bash
# Run this INSIDE the target Ubuntu container/VM as root.
#
# Installs PostgreSQL, Odoo (from the official apt repo), and a properly
# patched wkhtmltopdf build (the Ubuntu repo version is NOT patched and
# produces broken PDF headers/footers/page numbers).
#
# Usage: ODOO_VERSION=18.0 ./01-install-odoo.sh

set -euo pipefail

ODOO_VERSION="${ODOO_VERSION:-18.0}"
WKHTMLTOPDF_VERSION="${WKHTMLTOPDF_VERSION:-0.12.6.1-3}"
# wkhtmltopdf's project only ships jammy/focal/bookworm/bullseye/bionic
# builds. The jammy amd64 build's only real dependency is libssl3, which
# is satisfied by Ubuntu 24.04 (noble)'s libssl3t64 (it Provides: libssl3),
# so it installs and runs fine even on a newer host than it was built for.
# Verify with `apt-get install -s ./wkhtmltox_*.deb` before relying on this
# on a different base OS.
WKHTMLTOPDF_DISTRO="${WKHTMLTOPDF_DISTRO:-jammy}"

echo "== Installing prerequisites (gnupg, wget, git) =="
apt-get update -qq
apt-get install -y -qq gnupg wget git

echo "== Adding the official Odoo $ODOO_VERSION apt repo =="
if [ ! -f /usr/share/keyrings/odoo-archive-keyring.gpg ]; then
    wget -qO- https://nightly.odoo.com/odoo.key | gpg --dearmor | tee /usr/share/keyrings/odoo-archive-keyring.gpg > /dev/null
fi
echo "deb [signed-by=/usr/share/keyrings/odoo-archive-keyring.gpg] https://nightly.odoo.com/$ODOO_VERSION/nightly/deb/ ./" \
    | tee /etc/apt/sources.list.d/odoo.list
apt-get update -qq

echo "== Installing PostgreSQL =="
apt-get install -y -qq postgresql

echo "== Installing Odoo $ODOO_VERSION =="
apt-get install -y -qq odoo

echo "== Installing patched wkhtmltopdf $WKHTMLTOPDF_VERSION ($WKHTMLTOPDF_DISTRO build) =="
WKHTML_DEB="wkhtmltox_${WKHTMLTOPDF_VERSION}.${WKHTMLTOPDF_DISTRO}_amd64.deb"
WKHTML_URL="https://github.com/wkhtmltopdf/packaging/releases/download/${WKHTMLTOPDF_VERSION}/${WKHTML_DEB}"
TMP_DEB="/tmp/$WKHTML_DEB"
wget -q "$WKHTML_URL" -O "$TMP_DEB"
apt-get install -y -qq "$TMP_DEB"
rm -f "$TMP_DEB"

echo "== Pinning the odoo package (prevents apt upgrade from drifting away from tested OCA modules) =="
apt-mark hold odoo

echo
echo "== Verifying =="
systemctl is-active postgresql
systemctl is-active odoo
wkhtmltopdf --version

echo
echo "Done. Odoo is running on port 8069."
echo "Next: run 02-install-oca-addons.sh to add OCA addons."
