#!/usr/bin/env python3
"""Migrate res.users (logins + names only) from the v11 source to the v18 target.

Scope: login, name, active. Passwords and group/permission assignments do NOT
carry over by design -- they must be reset/reassigned manually in v18.

Usage:
    python3 01_migrate_users.py              # dry run: prints summary only
    python3 01_migrate_users.py --commit      # actually writes to v18

Idempotent: each migrated user is linked to an external ID
(module="migration_v11", name="res_users_<v11_id>") so re-running this
script updates existing records instead of duplicating them.
"""
import argparse
import sys

from lib.xmlrpc_client import OdooConnection, get_managed_xmlids, get_or_create_by_xmlid

MODULE = "migration_v11"
V11_FIELDS = ["id", "login", "name", "active"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--commit", action="store_true", help="Actually write to v18 (default: dry run)")
    args = parser.parse_args()

    print("Connecting to v11 source...")
    src = OdooConnection("v11_source")
    print(f"  OK - {src.url} db={src.db} uid={src.uid}")

    print("Connecting to v18 target...")
    dst = OdooConnection("v18_target")
    print(f"  OK - {dst.url} db={dst.db} uid={dst.uid}")

    # Read the ACTUAL v18 schema rather than assuming v11 field names still apply.
    v18_fields = dst.fields_get("res.users", attributes=["string", "type", "required"])
    missing = [f for f in ("login", "name", "active") if f not in v18_fields]
    if missing:
        print(f"ERROR: v18 res.users is missing expected fields: {missing}", file=sys.stderr)
        sys.exit(1)

    v11_users = src.search_read("res.users", [], V11_FIELDS, order="id asc")
    print(f"\nFound {len(v11_users)} users in v11.")

    existing_v18 = dst.search_read("res.users", [], ["id", "login"])
    existing_logins = {u["login"]: u["id"] for u in existing_v18}
    managed = get_managed_xmlids(dst, MODULE)  # xmlid name -> res_id, for users we migrated before

    to_create, to_update, collisions = [], [], []
    for u in v11_users:
        xmlid = f"res_users_{u['id']}"
        if xmlid in managed:
            to_update.append(u)
        elif u["login"] in existing_logins:
            collisions.append(u)
        else:
            to_create.append(u)

    print("\n=== DRY-RUN SUMMARY ===" if not args.commit else "\n=== COMMIT RUN ===")
    print(f"  To create in v18: {len(to_create)}")
    print(f"  To update in v18 (already migrated before): {len(to_update)}")
    print(f"  Skipped (login belongs to an unrelated pre-existing v18 user): {len(collisions)}")
    if collisions:
        print("  Colliding logins:", ", ".join(c["login"] for c in collisions[:10]),
              "..." if len(collisions) > 10 else "")

    print("\n  Sample of users to create/update:")
    for u in (to_create + to_update)[:5]:
        print(f"    id={u['id']:<6} login={u['login']:<30} name={u['name']:<30} active={u['active']}")
    if len(to_create) + len(to_update) > 5:
        print(f"    ... and {len(to_create) + len(to_update) - 5} more")

    if not args.commit:
        print("\nDry run only -- no changes written. Re-run with --commit to apply.")
        return

    print("\nWriting to v18...")
    created, updated = 0, 0
    for u in to_create + to_update:
        xmlid = f"res_users_{u['id']}"
        vals = {"login": u["login"], "name": u["name"], "active": u["active"]}
        res_id, was_created = get_or_create_by_xmlid(dst, "res.users", MODULE, xmlid, vals)
        if was_created:
            created += 1
        else:
            updated += 1
    print(f"Done. Created {created}, updated {updated}, skipped {len(collisions)} (unrelated pre-existing login).")


if __name__ == "__main__":
    main()
