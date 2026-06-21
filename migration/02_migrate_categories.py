#!/usr/bin/env python3
"""Migrate product.category (name + parent hierarchy only) from v11 to v18.

Hierarchical, so categories are processed parent-before-child (BFS from
roots). For each v11 category we either:
  - update a record we migrated in a previous run (tracked via external ID), or
  - adopt a pre-existing v18 category with the same name+parent (e.g. the
    default "All / Saleable" seed data Odoo ships), linking our external ID
    to it instead of creating a duplicate, or
  - create a new category.

Usage:
    python3 02_migrate_categories.py              # dry run
    python3 02_migrate_categories.py --commit      # write to v18
"""
import argparse
import sys

from lib.xmlrpc_client import OdooConnection, get_managed_xmlids, get_or_create_by_xmlid, link_xmlid

MODULE = "migration_v11"
MODEL = "product.category"


def xmlid_for(v11_id):
    return f"product_category_{v11_id}"


def bfs_order(records):
    by_id = {r["id"]: r for r in records}
    children = {}
    roots = []
    for r in records:
        pid = r["parent_id"][0] if r["parent_id"] else None
        if pid is None:
            roots.append(r["id"])
        else:
            children.setdefault(pid, []).append(r["id"])
    order, queue = [], list(roots)
    while queue:
        cur = queue.pop(0)
        order.append(cur)
        queue.extend(children.get(cur, []))
    return by_id, order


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
    missing = [f for f in ("name", "parent_id") if f not in v18_fields]
    if missing:
        print(f"ERROR: v18 {MODEL} is missing expected fields: {missing}", file=sys.stderr)
        sys.exit(1)

    v11_cats = src.search_read(MODEL, [], ["id", "name", "parent_id"], order="id asc")
    print(f"\nFound {len(v11_cats)} categories in v11.")
    by_id, order = bfs_order(v11_cats)

    managed = get_managed_xmlids(dst, MODULE)  # xmlid -> v18 res_id (migrated in a prior run)
    v11_to_v18 = {}  # v11 id -> v18 id (real once committed, placeholder (negative) in dry-run)
    next_placeholder = [-1]

    created, updated, adopted = [], [], []

    for v11_id in order:
        cat = by_id[v11_id]
        xmlid = xmlid_for(v11_id)
        v11_parent_id = cat["parent_id"][0] if cat["parent_id"] else None
        v18_parent_id = v11_to_v18.get(v11_parent_id) if v11_parent_id else False

        if xmlid in managed:
            v18_id = managed[xmlid]
            v11_to_v18[v11_id] = v18_id
            updated.append((cat, v18_id, v18_parent_id))
            if args.commit:
                dst.execute_kw(MODEL, "write", [[v18_id], {"name": cat["name"], "parent_id": v18_parent_id}])
            continue

        # Only look for a pre-existing v18 match if the parent is real (not a
        # not-yet-created placeholder) -- nothing can already exist under a
        # category that doesn't exist yet.
        parent_is_real = v18_parent_id is False or v18_parent_id > 0
        existing_id = None
        if parent_is_real:
            domain = [["name", "=", cat["name"]], ["parent_id", "=", v18_parent_id]]
            found = dst.search_read(MODEL, domain, ["id"], limit=1)
            if found:
                existing_id = found[0]["id"]

        if existing_id:
            v11_to_v18[v11_id] = existing_id
            adopted.append((cat, existing_id, v18_parent_id))
            if args.commit:
                link_xmlid(dst, MODEL, MODULE, xmlid, existing_id)
            continue

        if args.commit:
            vals = {"name": cat["name"]}
            if v18_parent_id:
                vals["parent_id"] = v18_parent_id
            v18_id, _ = get_or_create_by_xmlid(dst, MODEL, MODULE, xmlid, vals)
            v11_to_v18[v11_id] = v18_id
        else:
            v18_id = next_placeholder[0]
            next_placeholder[0] -= 1
            v11_to_v18[v11_id] = v18_id
        created.append((cat, v18_id, v18_parent_id))

    print("\n=== DRY-RUN SUMMARY ===" if not args.commit else "\n=== COMMIT RUN ===")
    print(f"  To create: {len(created)}")
    print(f"  To adopt (matches existing v18 default data): {len(adopted)}")
    print(f"  To update (migrated in a previous run): {len(updated)}")

    print("\n  Sample of categories to create:")
    for cat, _, _ in created[:8]:
        print(f"    id={cat['id']:<6} name={cat['name']}")
    if len(created) > 8:
        print(f"    ... and {len(created) - 8} more")

    if adopted:
        print("\n  Adopted (existing v18 category, no duplicate created):")
        for cat, v18_id, _ in adopted[:8]:
            print(f"    v11 id={cat['id']:<6} name={cat['name']:<30} -> v18 id={v18_id}")

    if not args.commit:
        print("\nDry run only -- no changes written. Re-run with --commit to apply.")
        return

    print(f"\nDone. Created {len(created)}, adopted {len(adopted)}, updated {len(updated)}.")


if __name__ == "__main__":
    main()
