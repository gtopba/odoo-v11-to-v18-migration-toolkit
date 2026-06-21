#!/usr/bin/env python3
"""Migrate pos.config and POS payment methods from v11 to v18.

Architecture change (the same kind of field-drift CLAUDE.md called out for
products): v11 attached payment methods to a pos.config via `journal_ids`
(plain account.journal records flagged for POS). v18 replaced that with a
dedicated `pos.payment.method` model (`payment_method_ids` on pos.config).
Each v11 journal linked to a pos.config becomes a pos.payment.method here:
    journal.type == 'cash' -> is_cash_count=True, payment_method_type='none'
    journal.type == 'bank' -> is_cash_count=False, payment_method_type='none'
(payment_method_type='terminal'/'qr_code' need a terminal/QR provider
configured -- not present in v11's data, so not used here.)

CLAUDE.md explicitly excludes "journals" from migration scope, so no new
account.journal is created. Odoo also enforces "you cannot use the same
journal on multiple cash payment methods" -- so only ONE cash payment
method can be backed by v18's existing default Cash journal. The first
v11 cash journal encountered gets that payment method; any additional
cash journal is intentionally left unmigrated and reported in the summary
(it needs a second cash journal, which is your call to create, not mine).

pos.config requires picking_type_id/company_id in v18 with no v11
equivalent scope -- both configs use the default company and the
point_of_sale module's default "PoS Orders" picking type (the only
sensible choice with a single company/warehouse).

Usage:
    python3 06_migrate_pos_config.py              # dry run
    python3 06_migrate_pos_config.py --commit      # write to v18
"""
import argparse
import sys

from lib.xmlrpc_client import OdooConnection, get_managed_xmlids, get_or_create_by_xmlid

MODULE = "migration_v11"
CONFIG_MODEL = "pos.config"
PAYMENT_MODEL = "pos.payment.method"


def config_xmlid(v11_id):
    return f"pos_config_{v11_id}"


def payment_method_xmlid(v11_journal_id):
    return f"pos_payment_method_{v11_journal_id}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--commit", action="store_true", help="Actually write to v18 (default: dry run)")
    args = parser.parse_args()

    print("Connecting to v11 source / v18 target...")
    src = OdooConnection("v11_source")
    dst = OdooConnection("v18_target")
    print(f"  v11: {src.url} db={src.db} uid={src.uid}")
    print(f"  v18: {dst.url} db={dst.db} uid={dst.uid}")

    company = dst.search_read("res.company", [], ["id"], limit=1)[0]
    company_id = company["id"]
    picking_type = dst.search_read("stock.picking.type",
                                    [["code", "=", "outgoing"], ["company_id", "=", company_id]],
                                    ["id", "name"])
    pos_picking_type = next((p for p in picking_type if "PoS" in p["name"]), picking_type[0] if picking_type else None)
    if not pos_picking_type:
        print("ERROR: no outgoing stock.picking.type found in v18 -- is point_of_sale/stock set up?", file=sys.stderr)
        sys.exit(1)
    picking_type_id = pos_picking_type["id"]

    cash_journal = dst.search_read("account.journal", [["type", "=", "cash"], ["company_id", "=", company_id]], ["id", "name"], limit=1)
    if not cash_journal:
        print("ERROR: no default cash account.journal found in v18", file=sys.stderr)
        sys.exit(1)
    cash_journal_id = cash_journal[0]["id"]
    print(f"  Using company_id={company_id}, picking_type_id={picking_type_id} ({pos_picking_type['name']}), cash journal_id={cash_journal_id} ({cash_journal[0]['name']})")

    configs = src.search_read(CONFIG_MODEL, [], ["id", "name", "journal_ids", "iface_tax_included"], order="id asc")
    print(f"\nFound {len(configs)} POS configs in v11.")
    all_journal_ids = {jid for c in configs for jid in c["journal_ids"]}
    journals = {j["id"]: j for j in src.search_read("account.journal", [["id", "in", list(all_journal_ids)]], ["id", "name", "type"])}

    managed = get_managed_xmlids(dst, MODULE)
    pm_created, pm_updated = [], []
    cfg_created, cfg_updated = [], []
    blocked = []  # (config, journal) pairs that need a 2nd cash journal we're not allowed to create

    # A cash journal can only be ASSIGNED (via payment_method_ids) to one
    # config at a time -- detect whether it's already claimed by a config
    # from a previous run, so reruns stay consistent rather than re-deciding
    # which branch "wins" the shared journal.
    existing_claim = dst.search_read(
        CONFIG_MODEL, [["payment_method_ids.journal_id", "=", cash_journal_id]], ["id"]
    )
    claimed_by_v18_config_id = existing_claim[0]["id"] if existing_claim else None

    # Pass 1: decide which (config, journal) pairs conflict, and archive any
    # already-existing conflicting payment method BEFORE touching any
    # pos.config. Odoo enforces at most one cash payment method per journal
    # GLOBALLY (point_of_sale/models/pos_config.py
    # _check_payment_method_ids_journal: any journal with >1 linked
    # pos.payment.method fails, even if the extra one isn't assigned to a
    # config) -- so the archive has to happen first, or saving the config
    # that legitimately owns the journal trips the same constraint.
    conflict_pairs = set()
    for c in configs:
        cfg_xmlid = config_xmlid(c["id"])
        this_v18_config_id = managed.get(cfg_xmlid)
        for jid in c["journal_ids"]:
            j = journals.get(jid)
            if not j or j["type"] != "cash":
                continue
            if claimed_by_v18_config_id is not None and claimed_by_v18_config_id != this_v18_config_id:
                conflict_pairs.add((c["id"], jid))
                blocked.append((c, j))
                pm_xmlid = payment_method_xmlid(jid)
                if pm_xmlid in managed and args.commit:
                    dst.execute_kw(PAYMENT_MODEL, "write", [[managed[pm_xmlid]], {"active": False}])

    for c in configs:
        payment_method_ids = []
        cfg_xmlid = config_xmlid(c["id"])
        this_v18_config_id = managed.get(cfg_xmlid)  # None if not yet created

        for jid in c["journal_ids"]:
            j = journals.get(jid)
            if not j:
                continue
            is_cash = j["type"] == "cash"
            pm_xmlid = payment_method_xmlid(jid)

            if (c["id"], jid) in conflict_pairs:
                continue

            pm_vals = {
                "name": j["name"],
                "payment_method_type": "none",
                "is_cash_count": is_cash,
                "journal_id": cash_journal_id,
                "company_id": company_id,
                "active": True,
            }
            if pm_xmlid in managed:
                pm_updated.append(j)
                v18_pm_id = managed[pm_xmlid]
                if args.commit:
                    dst.execute_kw(PAYMENT_MODEL, "write", [[v18_pm_id], pm_vals])
            else:
                pm_created.append(j)
                if args.commit:
                    v18_pm_id, _ = get_or_create_by_xmlid(dst, PAYMENT_MODEL, MODULE, pm_xmlid, pm_vals)
                else:
                    v18_pm_id = None

            if v18_pm_id:
                payment_method_ids.append(v18_pm_id)
                if is_cash and claimed_by_v18_config_id is None:
                    claimed_by_v18_config_id = this_v18_config_id

        cfg_xmlid = config_xmlid(c["id"])
        cfg_vals = {
            "name": c["name"].strip() or f"POS {c['id']}",
            "company_id": company_id,
            "picking_type_id": picking_type_id,
            "iface_tax_included": c["iface_tax_included"] or "subtotal",
            "picking_policy": "direct",
        }
        # Explicit (6, 0, [...]) even when empty -- omitting the key lets
        # Odoo's own pos.config default fill in a starter Cash/Card/Customer
        # Account set, which silently creates a brand new account.journal
        # behind the scenes. That's still a new journal coming into being
        # because of this script, so it must be ruled out explicitly rather
        # than by omission.
        cfg_vals["payment_method_ids"] = [(6, 0, payment_method_ids)]

        if cfg_xmlid in managed:
            cfg_updated.append(c)
            if args.commit:
                dst.execute_kw(CONFIG_MODEL, "write", [[managed[cfg_xmlid]], cfg_vals])
        else:
            cfg_created.append(c)
            if args.commit:
                get_or_create_by_xmlid(dst, CONFIG_MODEL, MODULE, cfg_xmlid, cfg_vals)

    print("\n=== DRY-RUN SUMMARY ===" if not args.commit else "\n=== COMMIT RUN ===")
    print(f"  Payment methods to create: {len(pm_created)}, update: {len(pm_updated)}")
    print(f"  POS configs to create: {len(cfg_created)}, update: {len(cfg_updated)}")
    if blocked:
        print(f"  BLOCKED (needs a 2nd cash journal -- out of scope, your call):")
        for c, j in blocked:
            print(f"    config '{c['name'].strip()}' / journal '{j['name']}' -- left without a cash payment method")
    for c in configs:
        print(f"    config '{c['name'].strip()}' <- journals {[journals[j]['name'] for j in c['journal_ids'] if j in journals]}")

    if not args.commit:
        print("\nDry run only -- no changes written. Re-run with --commit to apply.")
        return

    print(f"\nDone. Payment methods created {len(pm_created)}/updated {len(pm_updated)}; configs created {len(cfg_created)}/updated {len(cfg_updated)}.")


if __name__ == "__main__":
    main()
