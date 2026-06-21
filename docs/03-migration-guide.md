# 3. Migrate master data from your old Odoo

By this point you have a running Odoo 18 with the modules you need
installed. Now move your master data over from the old version.

Full script-by-script reference is in
[`migration/README.md`](../migration/README.md). This page covers the
*process* and the judgment calls that made this safe to run against a real
production-adjacent database.

## Scope discipline: decide what "master data" means for you, in writing, first

Before running anything, write down what's in scope and what isn't. For
this toolkit's original use case that was:

- **In scope**: users, contacts, product/POS categories, products, POS
  configuration.
- **Explicitly out of scope**: accounting entries, journals, stock
  moves/quantities, sales orders, purchase orders, POS sessions/orders,
  invoices.

Having this written down *before* you start means you (or an AI assistant
helping you) have a clear line to check every action against, instead of
making scope-creep judgment calls in the moment. If you're using an AI
coding assistant for this, give it this scope list explicitly and tell it
to stop and ask before doing anything that isn't unambiguously in it --
that single instruction caught real mistakes during this toolkit's
development (see "things that went wrong" below).

## The source is read-only. Treat it that way mechanically, not just by intention.

Connect to your old Odoo with a read-only-capable account if your version
supports restricting it; at minimum, never point any of these scripts'
write operations at the source. The scripts here only ever call
`search`/`search_read`/`fields_get` against the source connection -- never
`create`/`write`/`unlink`. Keep it that way if you extend them.

## Always dry-run first

Every script defaults to printing a summary (record counts, a few samples,
anything it couldn't map) without writing anything. **Read the summary.**
It'll surface things like:
- Collisions with data the target already has (e.g. a default "Cash"
  payment method).
- Source records with no matching reference data on the target side (e.g.
  a country/UoM/currency that doesn't exist or isn't active yet).
- Unexpected counts (more/fewer records than you expected -- often a sign
  of an inactive-record filtering bug, see below).

Only proceed with `--commit` once the dry-run summary makes sense to you.

## Idempotency: external IDs, not "did I already run this"

Every record these scripts create or update on the target gets tagged with
an external ID (an `ir.model.data` row) that encodes which source record it
came from. Re-running a script:
- Finds records it already migrated (via that external ID) and updates
  them in place.
- Leaves alone anything on the target that *isn't* tracked this way (so it
  won't clobber data you've since edited by hand in the target, unless
  that data happens to collide with an incoming source record by name/key
  -- see the next section).

This is why you can safely re-run any script after fixing a source data
issue, instead of having to track manually what's already been migrated.

## Verify when you're done

Compare record counts on both sides, model by model, and reconcile every
difference -- don't just eyeball "looks about right." In practice every
discrepancy had a real, checkable explanation (the target's own
auto-created technical users/partners, a module's built-in demo product,
etc.) -- if you find one you can't explain, that's a bug, not a rounding
error.

Then explicitly check that nothing landed in any of the excluded
transactional models:

```python
for model in ['account.move', 'stock.move', 'stock.picking', 'pos.order', 'pos.session', ...]:
    print(model, conn.execute_kw(model, 'search_count', [[]]))
```

All of these should be `0` (or the model shouldn't exist at all, if you
haven't installed the corresponding app).

## Things that went wrong during this toolkit's development (so you can watch for them too)

- **Inactive-record filtering**: Odoo's default search behavior excludes
  `active=False` records unless you explicitly add
  `['active', 'in', [True, False]]` to the domain. Forgetting this in *one*
  place in a batch-fetch loop (while having it correctly elsewhere)
  silently dropped ~170 records from one run with no error -- just a
  quietly-wrong count. Always be deliberate about active-record handling,
  and verify counts against the source rather than assuming a script ran
  fully just because it exited 0.
- **A genuine bug in "adopt this existing record" logic**: matching an
  existing target record by natural key (e.g. name) and then calling a
  generic "create-or-update by external ID" helper with a *new* external
  ID took the create path instead of linking to the record just found --
  producing duplicate categories and miscategorizing hundreds of products
  under them. The fix was a dedicated "link to an already-known record"
  helper, distinct from "create or update." If you write similar
  adopt-by-natural-key logic, make sure linking and creating are separate
  code paths.
- **Source flakiness that looked like a bug but wasn't**: the old server
  occasionally and unpredictably failed to resolve a model over XML-RPC for
  anywhere from a few seconds to several minutes, then recovered on its
  own, across different models, with no pattern found. The fix was a
  generous retry budget on read-only calls specifically (never on
  create/write -- retrying a write blindly risks double-writes if the
  first one actually succeeded but the response was lost).
- **A retry budget that became a liability**: the same retry logic, applied
  blindly to *all* faults, turned one permanent error (an invalid search
  domain for a model that doesn't have an `active` field) into a 5-minute
  hang, retried 60 times for nothing. Only retry errors you've confirmed
  are actually transient; check the actual error before deciding it's
  worth retrying.
- **Model redesigns across version jumps**: don't assume a field that
  exists in both versions means the same thing in both. `res.partner`'s
  `customer`/`supplier` booleans became `customer_rank`/`supplier_rank`
  integers; `product.template.type` lost its "stockable" value entirely in
  favor of a separate `is_storable` boolean; POS payment methods moved from
  plain `account.journal` flags to a dedicated model. Read the actual
  target schema (`fields_get`) before writing any field mapping, for every
  model, even ones that feel simple.
