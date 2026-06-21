#!/usr/bin/env python3
"""Migrate product.template (master data only) from v11 to v18.

Field-drift handling (this is the 7-version jump CLAUDE.md called out):
  - v11 `type` was consu/service/product (Consumable/Service/Stockable).
    v18 collapsed storability out of `type` entirely: `type` is now just
    consu/service/combo ("Goods"/"Service"/"Combo"), and a separate
    `is_storable` boolean controls stock tracking. Mapped as:
        v11 'product' (stockable) -> v18 type='consu', is_storable=True
        v11 'consu'    (consumable) -> v18 type='consu', is_storable=False
        v11 'service'              -> v18 type='service'
  - UoM moved from model `product.uom` (v11) to `uom.uom` (v18, own
    module). Names/categories don't always match verbatim (e.g. v11
    "Unit(s)" vs v18 "Units") -- matched via an alias table, falling back
    to creating a new uom.uom/uom.category (idempotent via external ID)
    for the ~35 custom Thai unit names that don't exist in v18 at all.
  - pos_categ_id (v11, many2one) -> pos_categ_ids (v18, many2many).
  - categ_id / pos_categ_ids are resolved through the external IDs created
    by 02_migrate_categories.py / 03_migrate_pos_categories.py.
  - service_tracking (new required field in v18, no v11 equivalent) is set
    to 'no' for everything -- the other options need apps (project/event)
    that aren't part of this migration's scope.

Explicitly NOT migrated (out of master-data scope): images, accounting
property fields (property_account_*, property_valuation, ...), CRM/sales
warning fields, and product.attribute-based variants. Only 2 of 6483 v11
templates have real attribute_line_ids; the other 812 templates with
multiple product.product rows appear to be a data anomaly (extra variants
with no attribute structure behind them), not real variant combinations --
each v18 template gets Odoo's normal single auto-created default variant
instead of attempting to reconstruct that.

Usage:
    python3 05_migrate_products.py              # dry run
    python3 05_migrate_products.py --commit      # write to v18
"""
import argparse
import sys

from lib.xmlrpc_client import OdooConnection, get_managed_xmlids, get_or_create_by_xmlid

MODULE = "migration_v11"
MODEL = "product.template"

TYPE_MAP = {"product": "consu", "consu": "consu", "service": "service"}

UOM_NAME_ALIASES = {
    "Unit(s)": "Units", "Dozen(s)": "Dozens", "Hour(s)": "Hours", "Day(s)": "Days",
    "Liter(s)": "L", "lb(s)": "lb", "oz(s)": "oz", "inch(es)": "in", "foot(ft)": "ft",
    "mile(s)": "mi", "fl oz": "fl oz (US)", "qt": "qt (US)", "gal(s)": "gal (US)",
}


def tmpl_xmlid(v11_id):
    return f"product_template_{v11_id}"


def categ_xmlid(v11_id):
    return f"product_category_{v11_id}"


def pos_categ_xmlid(v11_id):
    return f"pos_category_{v11_id}"


def uom_categ_xmlid(v11_id):
    return f"uom_category_{v11_id}"


def uom_xmlid(v11_id):
    return f"uom_uom_{v11_id}"


def build_uom_category_map(src, dst, commit):
    v11_categs = src.search_read("product.uom.categ", [], ["id", "name"])
    v18_by_name = {c["name"]: c["id"] for c in dst.search_read("uom.category", [], ["id", "name"])}
    managed = get_managed_xmlids(dst, MODULE)

    v11_to_v18 = {}
    for c in v11_categs:
        xmlid = uom_categ_xmlid(c["id"])
        if xmlid in managed:
            v11_to_v18[c["id"]] = managed[xmlid]
        elif c["name"] in v18_by_name:
            v11_to_v18[c["id"]] = v18_by_name[c["name"]]
        elif commit:
            v18_id, _ = get_or_create_by_xmlid(dst, "uom.category", MODULE, xmlid, {"name": c["name"]})
            v11_to_v18[c["id"]] = v18_id
        # dry run, unresolvable: leave unmapped, handled by caller as a miss
    return v11_to_v18


def build_uom_map(src, dst, categ_map, commit):
    v11_uoms = src.search_read("product.uom", [], ["id", "name", "category_id"])
    v18_uoms = dst.search_read("uom.uom", [], ["id", "name", "category_id"])
    v18_by_name = {u["name"]: u for u in v18_uoms}
    managed = get_managed_xmlids(dst, MODULE)
    # Track which v18 categories already have a reference unit (existing data
    # plus whatever we create in this run), so newly-created custom units in
    # a brand new category get type=reference first, then type=smaller.
    has_reference = {u["category_id"][0] for u in v18_uoms if u.get("category_id")}

    v11_to_v18 = {}
    for u in v11_uoms:
        xmlid = uom_xmlid(u["id"])
        if xmlid in managed:
            v11_to_v18[u["id"]] = managed[xmlid]
            continue

        alias = UOM_NAME_ALIASES.get(u["name"], u["name"])
        existing = v18_by_name.get(alias)
        if existing:
            v11_to_v18[u["id"]] = existing["id"]
            continue

        v11_categ_id = u["category_id"][0] if u["category_id"] else None
        v18_categ_id = categ_map.get(v11_categ_id)
        if not v18_categ_id or not commit:
            continue  # unresolvable in dry run / no category mapped -- reported as a miss

        uom_type = "reference" if v18_categ_id not in has_reference else "smaller"
        has_reference.add(v18_categ_id)
        v18_id, _ = get_or_create_by_xmlid(dst, "uom.uom", MODULE, xmlid, {
            "name": u["name"], "category_id": v18_categ_id, "uom_type": uom_type, "factor": 1.0,
        })
        v11_to_v18[u["id"]] = v18_id
    return v11_to_v18


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--commit", action="store_true", help="Actually write to v18 (default: dry run)")
    args = parser.parse_args()

    print("Connecting to v11 source / v18 target...")
    src = OdooConnection("v11_source")
    dst = OdooConnection("v18_target")
    print(f"  v11: {src.url} db={src.db} uid={src.uid}")
    print(f"  v18: {dst.url} db={dst.db} uid={dst.uid}")

    v18_fields = dst.fields_get(MODEL, attributes=["string", "type", "required"])
    required_present = [f for f in ("name", "type", "is_storable", "uom_id", "uom_po_id", "categ_id", "tracking", "service_tracking") if f in v18_fields]
    print(f"\nv18 {MODEL} has expected fields: {required_present}")

    print("Resolving UoM categories/units (v11 product.uom -> v18 uom.uom)...")
    uom_categ_map = build_uom_category_map(src, dst, args.commit)
    uom_map = build_uom_map(src, dst, uom_categ_map, args.commit)
    print(f"  {len(uom_map)} of v11's UoMs resolved.")

    categ_managed = get_managed_xmlids(dst, MODULE)  # shared dict, has product_category_*, pos_category_*, uom_uom_* etc all prefixed distinctly

    FIELDS = [
        "id", "name", "type", "categ_id", "pos_categ_id", "uom_id", "uom_po_id",
        "default_code", "barcode", "list_price", "standard_price", "sale_ok",
        "purchase_ok", "active", "description", "description_sale", "tracking",
    ]
    all_tmpl = src.search_read(MODEL, [["active", "in", [True, False]]], FIELDS, order="id asc")
    print(f"\nFound {len(all_tmpl)} product templates in v11.")

    managed = get_managed_xmlids(dst, MODULE)
    created, updated, uom_misses, categ_misses = [], [], set(), set()

    for t in all_tmpl:
        xmlid = tmpl_xmlid(t["id"])

        v18_categ_id = categ_managed.get(categ_xmlid(t["categ_id"][0])) if t["categ_id"] else False
        if t["categ_id"] and not v18_categ_id:
            categ_misses.add(t["categ_id"][1])

        v18_pos_categ_id = categ_managed.get(pos_categ_xmlid(t["pos_categ_id"][0])) if t["pos_categ_id"] else False

        v18_uom_id = uom_map.get(t["uom_id"][0]) if t["uom_id"] else False
        v18_uom_po_id = uom_map.get(t["uom_po_id"][0]) if t["uom_po_id"] else False
        if t["uom_id"] and not v18_uom_id:
            uom_misses.add(t["uom_id"][1])
        if t["uom_po_id"] and not v18_uom_po_id:
            uom_misses.add(t["uom_po_id"][1])

        vals = {
            "name": t["name"],
            "type": TYPE_MAP.get(t["type"], "consu"),
            "is_storable": t["type"] == "product",
            "default_code": t["default_code"] or False,
            "barcode": t["barcode"] or False,
            "list_price": t["list_price"] or 0.0,
            "standard_price": t["standard_price"] or 0.0,
            "sale_ok": t["sale_ok"],
            "purchase_ok": t["purchase_ok"],
            "active": t["active"],
            "description": t["description"] or False,
            "description_sale": t["description_sale"] or False,
            "tracking": t["tracking"] or "none",
            "service_tracking": "no",
        }
        if v18_categ_id:
            vals["categ_id"] = v18_categ_id
        if v18_uom_id:
            vals["uom_id"] = v18_uom_id
        if v18_uom_po_id:
            vals["uom_po_id"] = v18_uom_po_id
        if v18_pos_categ_id:
            vals["pos_categ_ids"] = [(6, 0, [v18_pos_categ_id])]

        if xmlid in managed:
            updated.append(t)
            if args.commit:
                dst.execute_kw(MODEL, "write", [[managed[xmlid]], vals])
            continue

        created.append(t)
        if args.commit:
            get_or_create_by_xmlid(dst, MODEL, MODULE, xmlid, vals)

    print("\n=== DRY-RUN SUMMARY ===" if not args.commit else "\n=== COMMIT RUN ===")
    print(f"  To create: {len(created)}")
    print(f"  To update (migrated in a previous run): {len(updated)}")
    if categ_misses:
        print(f"  product.category not found for: {sorted(categ_misses)[:10]}")
    if uom_misses:
        print(f"  UoM not resolved for: {sorted(uom_misses)[:10]}")

    print("\n  Sample of templates to create:")
    for t in created[:8]:
        print(f"    id={t['id']:<6} name={t['name'][:40]:<40} type={t['type']:<8} list_price={t['list_price']}")
    if len(created) > 8:
        print(f"    ... and {len(created) - 8} more")

    if not args.commit:
        print("\nDry run only -- no changes written. Re-run with --commit to apply.")
        return

    print(f"\nDone. Created {len(created)}, updated {len(updated)}.")


if __name__ == "__main__":
    main()
