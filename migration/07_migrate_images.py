#!/usr/bin/env python3
"""Migrate product and contact images from v11 to v18.

v11's `image` field (the original/largest size) is copied to v18's
`image_1920` field; v18 computes the smaller variants (image_1024/512/...)
automatically. Only records with a non-empty v11 image are touched, and
only ones already migrated by 02-06 (resolved via their migration_v11
external ID) -- there's nothing to attach a photo to otherwise.

Usage:
    python3 07_migrate_images.py              # dry run (counts only)
    python3 07_migrate_images.py --commit      # write to v18
"""
import argparse

from lib.xmlrpc_client import OdooConnection, get_managed_xmlids

MODULE = "migration_v11"
BATCH_SIZE = 200

JOBS = [
    ("product.template", "product_template_"),
    ("res.partner", "res_partner_"),
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--commit", action="store_true", help="Actually write to v18 (default: dry run)")
    args = parser.parse_args()

    print("Connecting to v11 source / v18 target...")
    src = OdooConnection("v11_source")
    dst = OdooConnection("v18_target")
    print(f"  v11: {src.url} db={src.db} uid={src.uid}")
    print(f"  v18: {dst.url} db={dst.db} uid={dst.uid}")

    managed = get_managed_xmlids(dst, MODULE)

    for model, prefix in JOBS:
        print(f"\n=== {model} ===")
        v11_ids = src.execute_kw(model, "search", [[["active", "in", [True, False]], ["image", "!=", False]]])
        print(f"  {len(v11_ids)} records in v11 have an image.")

        written, skipped_no_mapping = 0, 0
        for i in range(0, len(v11_ids), BATCH_SIZE):
            chunk = v11_ids[i:i + BATCH_SIZE]
            records = src.search_read(model, [["id", "in", chunk], ["active", "in", [True, False]]], ["id", "image"])
            for r in records:
                xmlid = f"{prefix}{r['id']}"
                v18_id = managed.get(xmlid)
                if not v18_id:
                    skipped_no_mapping += 1
                    continue
                if args.commit:
                    dst.execute_kw(model, "write", [[v18_id], {"image_1920": r["image"]}])
                written += 1
            print(f"  ... {min(i + BATCH_SIZE, len(v11_ids))}/{len(v11_ids)} processed")

        verb = "Wrote" if args.commit else "Would write"
        print(f"  {verb} images for {written} records. Skipped (no migrated record found): {skipped_no_mapping}.")

    if not args.commit:
        print("\nDry run only -- no changes written. Re-run with --commit to apply.")


if __name__ == "__main__":
    main()
