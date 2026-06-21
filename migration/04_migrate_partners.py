#!/usr/bin/env python3
"""Migrate res.partner (contacts/companies, master data only) from v11 to v18.

Scope and field-drift handling:
  - Excludes partners linked to any v11 res.users (technical/template users
    and migrated business users alike) -- those already get their own
    auto-created partner in v18 via 01_migrate_users.py; re-importing them
    here would create confusing duplicates.
  - v11's `customer`/`supplier` booleans became `customer_rank`/`supplier_rank`
    integers in v18 -- mapped to 1/0.
  - v18 dropped the `private` address type option -- mapped to `other`.
  - country_id/state_id are mapped by ISO code, not raw id (ids differ
    between databases even for standard reference data).
  - No accounting (property_account_*), CRM/sales, or tag (category_id)
    fields are migrated -- out of master-data scope.
  - parent_id (company hierarchy) is resolved in parent-before-child order,
    same approach as the category scripts.

Usage:
    python3 04_migrate_partners.py              # dry run
    python3 04_migrate_partners.py --commit      # write to v18
"""
import argparse
import sys

from lib.xmlrpc_client import OdooConnection, get_managed_xmlids, get_or_create_by_xmlid

MODULE = "migration_v11"
MODEL = "res.partner"

FIELDS = [
    "id", "name", "is_company", "type", "active", "parent_id",
    "street", "street2", "city", "zip", "country_id", "state_id",
    "phone", "mobile", "email", "website", "vat", "ref", "barcode",
    "lang", "function", "customer", "supplier",
]

TYPE_MAP = {"private": "other"}  # v18 dropped 'private'; everything else passes through


def xmlid_for(v11_id):
    return f"res_partner_{v11_id}"


def bfs_order(records):
    ids_present = {r["id"] for r in records}
    by_id = {r["id"]: r for r in records}
    children = {}
    roots = []
    for r in records:
        pid = r["parent_id"][0] if r["parent_id"] else None
        if pid is None or pid not in ids_present:
            roots.append(r["id"])
        else:
            children.setdefault(pid, []).append(r["id"])
    order, queue, seen = [], list(roots), set()
    while queue:
        cur = queue.pop(0)
        if cur in seen:  # guard against any data cycle
            continue
        seen.add(cur)
        order.append(cur)
        queue.extend(children.get(cur, []))
    return by_id, order


def build_country_map(src, dst):
    """v11 id -> v18 id, by ISO code first, falling back to name match
    (checked under en_US and th_TH) for v11 records with no code at all --
    e.g. a duplicate "ไทย" (Thai-language "Thailand") record with code=False
    that several hundred v11 partners actually reference.
    """
    v11_countries = src.search_read("res.country", [], ["id", "code", "name"])
    v18_by_code = {c["code"]: c["id"] for c in dst.search_read("res.country", [], ["id", "code"]) if c["code"]}
    v18_by_name = {}
    for lang in ("en_US", "th_TH"):
        for c in dst.search_read("res.country", [], ["id", "name"], context={"lang": lang}):
            v18_by_name[c["name"]] = c["id"]

    v11_id_to_v18_id = {}
    for c in v11_countries:
        v18_id = v18_by_code.get(c["code"]) or v18_by_name.get(c["name"])
        if v18_id:
            v11_id_to_v18_id[c["id"]] = v18_id
    return v11_id_to_v18_id


def build_state_map(src, dst):
    v11_states = {s["id"]: s for s in src.search_read("res.country.state", [], ["id", "code", "country_id"])}
    v18_states = dst.search_read("res.country.state", [], ["id", "code", "country_id"])
    v18_by_key = {}
    for s in v18_states:
        if s["country_id"]:
            v18_by_key[(s["country_id"][0], s["code"])] = s["id"]
    return v11_states, v18_by_key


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
    missing = [f for f in ("name", "customer_rank", "supplier_rank") if f not in v18_fields]
    if missing:
        print(f"ERROR: v18 {MODEL} is missing expected fields: {missing}", file=sys.stderr)
        sys.exit(1)

    user_partner_ids = {
        u["partner_id"][0]
        for u in src.search_read("res.users", [["active", "in", [True, False]]], ["partner_id"])
        if u["partner_id"]
    }
    print(f"\nExcluding {len(user_partner_ids)} partner(s) linked to v11 users (already covered by res.users migration).")

    v11_country_to_v18 = build_country_map(src, dst)
    v11_states, v18_state_by_key = build_state_map(src, dst)

    all_partners = src.search_read(MODEL, [["active", "in", [True, False]]], FIELDS, order="id asc")
    partners = [p for p in all_partners if p["id"] not in user_partner_ids]
    print(f"Found {len(all_partners)} partners in v11, {len(partners)} in scope after exclusions.")

    by_id, order = bfs_order(partners)

    managed = get_managed_xmlids(dst, MODULE)
    v11_to_v18 = {}
    next_placeholder = [-1]
    created, updated = [], []
    country_misses, state_misses = set(), set()

    for v11_id in order:
        p = by_id[v11_id]
        xmlid = xmlid_for(v11_id)

        v11_parent_id = p["parent_id"][0] if p["parent_id"] else None
        v18_parent_id = v11_to_v18.get(v11_parent_id) if v11_parent_id else False
        if v18_parent_id is not False and v18_parent_id < 0:
            v18_parent_id = False  # parent not yet created (dry run placeholder) -- link omitted in preview

        v18_country_id = False
        if p["country_id"]:
            v18_country_id = v11_country_to_v18.get(p["country_id"][0], False)
            if not v18_country_id:
                country_misses.add(p["country_id"][1])

        v18_state_id = False
        if p["state_id"] and v18_country_id:
            state = v11_states.get(p["state_id"][0])
            if state:
                v18_state_id = v18_state_by_key.get((v18_country_id, state["code"]), False)
                if not v18_state_id:
                    state_misses.add(p["state_id"][1])

        vals = {
            "name": p["name"],
            "is_company": p["is_company"],
            "type": TYPE_MAP.get(p["type"], p["type"]),
            "active": p["active"],
            "street": p["street"] or False,
            "street2": p["street2"] or False,
            "city": p["city"] or False,
            "zip": p["zip"] or False,
            "country_id": v18_country_id,
            "state_id": v18_state_id,
            "phone": p["phone"] or False,
            "mobile": p["mobile"] or False,
            "email": p["email"] or False,
            "website": p["website"] or False,
            "vat": p["vat"] or False,
            "ref": p["ref"] or False,
            "barcode": p["barcode"] or False,
            "lang": p["lang"] or False,
            "function": p["function"] or False,
            "customer_rank": 1 if p["customer"] else 0,
            "supplier_rank": 1 if p["supplier"] else 0,
        }
        if v18_parent_id:
            vals["parent_id"] = v18_parent_id

        if xmlid in managed:
            v18_id = managed[xmlid]
            v11_to_v18[v11_id] = v18_id
            updated.append(p)
            if args.commit:
                dst.execute_kw(MODEL, "write", [[v18_id], vals])
            continue

        if args.commit:
            v18_id, _ = get_or_create_by_xmlid(dst, MODEL, MODULE, xmlid, vals)
            v11_to_v18[v11_id] = v18_id
        else:
            v18_id = next_placeholder[0]
            next_placeholder[0] -= 1
            v11_to_v18[v11_id] = v18_id
        created.append(p)

    print("\n=== DRY-RUN SUMMARY ===" if not args.commit else "\n=== COMMIT RUN ===")
    print(f"  To create: {len(created)}")
    print(f"  To update (migrated in a previous run): {len(updated)}")
    if country_misses:
        print(f"  Country codes with no v18 match (left blank): {sorted(country_misses)[:10]}")
    if state_misses:
        print(f"  State names with no v18 match (left blank): {len(state_misses)} e.g. {sorted(state_misses)[:5]}")

    print("\n  Sample of partners to create:")
    for p in created[:8]:
        print(f"    id={p['id']:<6} name={p['name']:<35} company={p['is_company']} cust={p['customer']} sup={p['supplier']}")
    if len(created) > 8:
        print(f"    ... and {len(created) - 8} more")

    if not args.commit:
        print("\nDry run only -- no changes written. Re-run with --commit to apply.")
        return

    print(f"\nDone. Created {len(created)}, updated {len(updated)}.")


if __name__ == "__main__":
    main()
