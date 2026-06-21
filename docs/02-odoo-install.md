# 2. Install Odoo inside the container

Run this **inside the container** you created in step 1 (`ssh root@<container-ip>`).

## Copy the install scripts over

From your local machine (or wherever you cloned the repo):

```bash
scp -r install root@<container-ip>:/root/
ssh root@<container-ip>
cd /root/install
```

## Step 2a: Odoo, PostgreSQL, wkhtmltopdf

```bash
ODOO_VERSION=18.0 ./01-install-odoo.sh
```

This installs, in order:
1. PostgreSQL.
2. Odoo, from the **official** apt repo (`nightly.odoo.com/<version>/nightly/deb/`
   -- despite the name, this is the standard documented way to install Odoo
   via apt, not an unofficial nightly build channel).
3. A **patched** wkhtmltopdf build from the wkhtmltopdf project's own GitHub
   releases. This matters: the version in Ubuntu's own repos is unpatched
   and produces broken page numbers/headers/footers in PDF reports.
4. `apt-mark hold odoo`, so a routine `apt upgrade` won't silently move
   Odoo to a version that drifts out of sync with whatever OCA modules you
   install next.

Verify:
```bash
systemctl status odoo postgresql
wkhtmltopdf --version   # should say "with patched qt"
```

Odoo is now reachable at `http://<container-ip>:8069`.

## Step 2b: OCA addons

```bash
ODOO_VERSION=18.0 ./02-install-oca-addons.sh
```

This clones a curated set of OCA repos into `/opt/odoo/oca` and updates
Odoo's `addons_path`. Open the script first and adjust the `CORE_REPOS` /
`THAI_REPOS` arrays to match what you actually need -- don't install addon
repos you don't intend to use modules from.

**Important Odoo quirk this script works around**: `addons_path` entries
are scanned exactly one level deep. If you clone a repo to
`/opt/odoo/oca/some-repo/`, you must list `/opt/odoo/oca/some-repo` itself
in `addons_path` -- listing the parent `/opt/odoo/oca` will find nothing,
because the actual modules live one level further down
(`/opt/odoo/oca/some-repo/module_name/`).

## Step 2c: create your database and install modules into it

```bash
./03-install-modules-into-db.sh mycompany base,point_of_sale,account_financial_report,mis_builder
```

This creates the database (if it doesn't exist) and installs the given
module list. Check what's actually needed for your modules first --
dependency chains can be deep. A useful way to sanity-check before
committing to a real database:

```bash
# test in a throwaway database first
sudo -u odoo /usr/bin/odoo --config /etc/odoo/odoo.conf -d scratch_test \
    --without-demo=all -i your_module_list --stop-after-init
# if it loads cleanly, drop the scratch db and run for real
sudo -u postgres dropdb scratch_test
```

Set the admin password (the CLI bootstrap process doesn't set one
meaningfully):

```bash
sudo -u odoo /usr/bin/odoo shell --config /etc/odoo/odoo.conf -d mycompany --no-http
>>> env.ref('base.user_admin').write({'password': 'choose-a-real-password-here'})
>>> env.cr.commit()
```

Don't type your real password where it might end up in shell history or
logs you don't control -- type it directly into the interactive `odoo
shell` prompt as shown above, not as a command-line argument.

Continue to [`03-migration-guide.md`](03-migration-guide.md) once your
database is up and the modules you need are installed.
