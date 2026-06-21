# Odoo v11 → v18 Migration Toolkit

End-to-end tooling for standing up a fresh Odoo 18 instance on Proxmox VE
and migrating **master data only** (users, contacts, products, categories,
POS configuration, images) from an old Odoo 11 source -- without touching
accounting entries, stock, orders, or invoices.

Built and tested against a real, messy production database doing exactly
this migration, with the help of an AI coding assistant (Claude Code)
driving the process end-to-end: provisioning, installing, writing the
migration scripts, and debugging the inevitable real-world data issues.
The docs and code comments call out the actual bugs and gotchas hit along
the way, not just the happy path.

## What's here

```
proxmox/    Script to create the Ubuntu LXC container + SSH key access
install/    Scripts to install Odoo, PostgreSQL, wkhtmltopdf, and OCA addons
migration/  Python/XML-RPC scripts that do the actual data migration
docs/       Step-by-step guide, in order
```

## Quick start

Follow the docs in order:

1. [**Create the LXC container**](docs/01-proxmox-lxc-setup.md) -- on your
   Proxmox host.
2. [**Install Odoo**](docs/02-odoo-install.md) -- PostgreSQL, Odoo itself,
   patched wkhtmltopdf, OCA addons, your database.
3. [**Migrate your data**](docs/03-migration-guide.md) -- the process,
   safety practices, and what to watch for. Script-by-script reference is
   in [`migration/README.md`](migration/README.md).
4. [**Set up VS Code + Claude Code against the server**](docs/04-vscode-remote-setup.md)
   -- optional, but this is the workflow the toolkit itself was built with:
   edit and run everything directly on the server over SSH, rather than
   locally.

## Scope, on purpose

**Migrated**: `res.users` (login/name only), `res.partner`,
`product.category`, `pos.category`, `product.template`/`product.product`,
`pos.config` + POS payment methods, product/contact images.

**Never migrated, by design**: passwords, security group assignments,
accounting entries/journals, stock moves/quantities, sales orders,
purchase orders, POS sessions/orders, invoices. This is a master-data
migration tool. If you need a full historical migration including
transactions, look at Odoo's official OpenUpgrade project instead.

## Credentials

Nothing in this repo contains real credentials, IPs, or business data --
everything connection-specific lives in `migration/config.ini`, which is
gitignored. Copy `migration/config.ini.example` and fill in your own
values locally; never commit the real file. See the credential hygiene
checklist in [`docs/04-vscode-remote-setup.md`](docs/04-vscode-remote-setup.md#46-credential-hygiene-checklist).

## License

AGPL-3.0 (see [`LICENSE`](LICENSE)) -- matches the license of the OCA
modules this toolkit installs alongside Odoo.
