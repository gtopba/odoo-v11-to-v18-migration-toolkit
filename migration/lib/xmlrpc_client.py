import configparser
import os
import socket
import time
import xmlrpc.client

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "config.ini")

REQUIRED_KEYS = ("url", "db", "username", "password")

# The v11 source has been observed to intermittently fault with
# "Object <model> doesn't exist" on an otherwise-valid, otherwise-working
# call -- not specific to any one model, comes in bursts that can outlast
# a minute of retrying, then clears up on its own. Cause is opaque from
# here (v11 is strictly read-only / no host access) and is a known/accepted
# quirk of this clone, so absorb it with a long retry budget (up to ~5
# minutes worst case) rather than treating it as a hard failure.
RETRY_ATTEMPTS = 60
RETRY_DELAY_SECONDS = 5

# Only retry read-only/idempotent methods. Never auto-retry create/write/
# unlink: if a write actually succeeded server-side but the response was
# lost, retrying it blind could double-write. Those errors should surface
# immediately instead.
RETRYABLE_METHODS = {"fields_get", "search", "search_read", "search_count", "read", "default_get"}


class OdooConnection:
    """Thin wrapper around Odoo's XML-RPC API, configured from config.ini."""

    def __init__(self, section):
        if not os.path.exists(CONFIG_PATH):
            raise RuntimeError(
                f"Missing {CONFIG_PATH}. Copy config.ini.example to config.ini "
                "and fill in real credentials before running migration scripts."
            )
        parser = configparser.ConfigParser()
        parser.read(CONFIG_PATH)
        if section not in parser:
            raise RuntimeError(f"config.ini has no [{section}] section")
        cfg = parser[section]
        missing = [k for k in REQUIRED_KEYS if not cfg.get(k)]
        if missing:
            raise RuntimeError(f"config.ini [{section}] is missing: {', '.join(missing)}")

        self.section = section
        self.url = cfg["url"]
        self.db = cfg["db"]
        self.username = cfg["username"]
        self.password = cfg["password"]

        common = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/common")
        self.uid = common.authenticate(self.db, self.username, self.password, {})
        if not self.uid:
            raise RuntimeError(
                f"Authentication failed for [{section}] against {self.url} db={self.db}"
            )
        self.models = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/object")

    def execute_kw(self, model, method, args, kwargs=None):
        attempts = RETRY_ATTEMPTS if method in RETRYABLE_METHODS else 1
        last_error = None
        for attempt in range(1, attempts + 1):
            try:
                return self.models.execute_kw(
                    self.db, self.uid, self.password, model, method, args, kwargs or {}
                )
            except xmlrpc.client.Fault as exc:
                # Only retry the specific transient "model temporarily
                # unresolvable" fault observed on the v11 source. Any other
                # fault (bad domain, validation error, etc.) is permanent --
                # retrying it 60 times would just waste minutes for nothing.
                if "doesn't exist" not in str(exc.faultString):
                    raise
                last_error = exc
            except (socket.error, OSError) as exc:
                last_error = exc
                if attempt < attempts:
                    time.sleep(RETRY_DELAY_SECONDS)
        raise last_error

    def fields_get(self, model, attributes=None):
        return self.execute_kw(
            model,
            "fields_get",
            [],
            {"attributes": attributes or ["string", "type", "required", "relation"]},
        )

    def search_read(self, model, domain, fields, **kwargs):
        return self.execute_kw(model, "search_read", [domain, fields], kwargs)


def get_managed_xmlids(conn, module):
    """Map of xmlid name -> res_id for every external ID this migration has
    already created under `module`. Used to tell "we migrated this before"
    apart from "this login/code collides with an unrelated pre-existing
    record", so re-runs update their own records instead of treating them
    as foreign collisions forever.
    """
    rows = conn.execute_kw(
        "ir.model.data",
        "search_read",
        [[["module", "=", module]]],
        {"fields": ["name", "res_id"]},
    )
    return {row["name"]: row["res_id"] for row in rows}


def link_xmlid(conn, model, module, xmlid_name, res_id):
    """Register an external ID pointing at an ALREADY-KNOWN existing res_id
    (e.g. a record matched by natural key, like default seed data). Unlike
    get_or_create_by_xmlid, this never creates a new record -- use it for
    "adopt this existing record" cases, where calling get_or_create_by_xmlid
    with a not-yet-registered xmlid would incorrectly take its create path
    and produce a duplicate instead of linking to the record you found.
    """
    existing = conn.execute_kw(
        "ir.model.data",
        "search_read",
        [[["module", "=", module], ["name", "=", xmlid_name]]],
        {"fields": ["res_id"], "limit": 1},
    )
    if existing:
        return existing[0]["res_id"]
    conn.execute_kw(
        "ir.model.data",
        "create",
        [{"module": module, "name": xmlid_name, "model": model, "res_id": res_id, "noupdate": False}],
    )
    return res_id


def get_or_create_by_xmlid(conn, model, module, xmlid_name, vals):
    """Create-or-update a record keyed by an external ID (ir.model.data),
    so re-running a migration script never creates duplicates.

    Returns (res_id, created).
    """
    existing = conn.execute_kw(
        "ir.model.data",
        "search_read",
        [[["module", "=", module], ["name", "=", xmlid_name]]],
        {"fields": ["res_id"], "limit": 1},
    )
    if existing:
        res_id = existing[0]["res_id"]
        conn.execute_kw(model, "write", [[res_id], vals])
        return res_id, False

    res_id = conn.execute_kw(model, "create", [vals])
    conn.execute_kw(
        "ir.model.data",
        "create",
        [{"module": module, "name": xmlid_name, "model": model, "res_id": res_id, "noupdate": False}],
    )
    return res_id, True
