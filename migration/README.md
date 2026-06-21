# Odoo 11 → 18 master-data migration scripts

XML-RPC based export/transform/import scripts for moving **master data only**
from an Odoo 11 (or similar old version) source to an Odoo 18 target:
`res.users`, `product.category`, `pos.category`, `res.partner`,
`product.template`/`product.product`, `pos.config` + POS payment methods,
and images.

**Not included by design**: accounting entries/journals, stock
moves/quantities, sales orders, purchase orders, POS sessions/orders,
invoices. This is a master-data migration tool, not a full database
upgrade tool (use Odoo's official OpenUpgrade project for that).

## Setup

```bash
pip3 install --break-system-packages openupgradelib   # only needed if you migrate mis_builder
cp config.ini.example config.ini
# edit config.ini: fill in [v11_source] and [v18_target] url/db/username/password
chmod 600 config.ini   # it holds real credentials -- never commit it
```

`config.ini` is gitignored. Never paste real credentials into chat with an
AI assistant or commit them anywhere -- this is exactly why the connection
details are split out into a local-only file.

## Running

Every script defaults to a **dry run**: it connects, reads the source data,
and prints a summary (counts + samples) without writing anything. Add
`--commit` to actually write to the target.

Run in this order (later scripts depend on earlier ones' external-ID maps):

```bash
python3 01_migrate_users.py            # dry run
python3 01_migrate_users.py --commit   # apply

python3 02_migrate_categories.py --commit
python3 03_migrate_pos_categories.py --commit
python3 04_migrate_partners.py --commit
python3 05_migrate_products.py --commit
python3 06_migrate_pos_config.py --commit
python3 07_migrate_images.py --commit
```

All scripts are **idempotent**: every migrated record is tagged with an
external ID (`ir.model.data`, module `migration_v11`), so re-running any
script updates existing records instead of duplicating them. Safe to re-run
after fixing a v11 data issue, or after adding new records on the v11 side.

## What each script handles

| Script | Model(s) | Notes |
|---|---|---|
| `01_migrate_users.py` | `res.users` | Login + name + active only. Passwords and security groups never carry over -- reset/reassign manually after migrating. |
| `02_migrate_categories.py` | `product.category` | Hierarchical (parent-before-child). Adopts pre-existing default categories (`All`/`Saleable`/`Expenses`) by name+parent match instead of duplicating them. |
| `03_migrate_pos_categories.py` | `pos.category` | Same hierarchy pattern as above. |
| `04_migrate_partners.py` | `res.partner` | Excludes partners linked to any source user (those get their own auto-created partner via `01_migrate_users.py`). Maps country/state by ISO code, not raw id. `customer`/`supplier` booleans (old) → `customer_rank`/`supplier_rank` integers (new). |
| `05_migrate_products.py` | `product.template` | Handles the `type` field redesign (old `consu`/`service`/`product` → new `consu`/`service`/`combo` + separate `is_storable` boolean) and the UoM model rename (`product.uom` → `uom.uom`), creating any custom units that don't already exist in the target. |
| `06_migrate_pos_config.py` | `pos.config`, `pos.payment.method` | Handles the POS payment architecture redesign (old `journal_ids` on `pos.config` → new dedicated `pos.payment.method` model). Note: Odoo only allows one cash payment method per `account.journal` -- if multiple source POS configs each had their own cash journal, each needs its own journal on the target too. |
| `07_migrate_images.py` | `product.template`, `res.partner` | Copies the original image to the new `image_1920` field; smaller variants are computed automatically by Odoo. |

## A note on field drift

This is written for a 7-version jump (11→18), and Odoo's internal models
change meaningfully across that span -- field renames, type changes, and
whole-model redesigns (POS payment methods, UoM). **Don't assume your own
jump (e.g. 14→18) hits the exact same issues.** Before adapting these
scripts to a different version pair, read the actual target schema:

```python
fields = conn.fields_get('model.name', attributes=['string', 'type', 'required'])
```

and diff it against the source schema rather than assuming field names are
unchanged. `lib/xmlrpc_client.py`'s `OdooConnection.fields_get()` helper is
there for exactly this.

## Known data-quality issues this surfaced (yours may have others)

Real production databases accumulate mess. This toolkit's scripts were
built against a real, messy v11 database, and you should expect (and check
for) similar things in yours:
- Duplicate "default" records with slightly different names/locales (e.g.
  a second country record for the same country with no ISO code set).
- Category/label fields that contain a literal display path
  (`"All / Saleable / Widgets"`) instead of using the real parent
  hierarchy.
- `product.product` variant counts that don't match any real
  `product.attribute` structure (likely leftover/duplicate data, not real
  variants) -- these scripts don't try to guess at reconstructing variant
  structure, they migrate `product.template` faithfully and let the target
  auto-create the default variant.

The scripts print what they found (collisions, unmapped codes, etc.) in
their summaries -- read them, don't just run `--commit` blindly.
