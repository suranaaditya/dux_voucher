"""Ledger rows that belong to a cancelled voucher.

``is_cancelled = 0`` is not the same thing as "the voucher is live".

With ERPNext's *immutable ledger* setting off, cancelling a voucher flags its
GL rows ``is_cancelled = 1`` and that filter is enough. With the setting on,
a cancel flags nothing: the original rows stay as they are and a second,
reversed set is posted on the day of the cancel, also unflagged. Both sets
are then "live" for good, even after the setting is switched back off.

Counting such a pair changes nothing once both dates are behind you, because
the two net to nil. It is wrong in every other way: the voucher's amount is
added to Debit and to Credit, and a balance struck between the voucher's
date and the day it was cancelled still carries a voucher that no longer
exists. A site that re-did its opening entries while the setting was on has
the whole of the discarded opening sitting in that gap.

So the rule used by every report in this app is the document's own state: a
GL row is left out when the voucher it belongs to has ``docstatus = 2``.
This module is the one place that rule is written.
"""

import re

import frappe
from frappe.utils.caching import request_cache

# A doctype name goes into SQL as a table name, so only plain ones are taken.
_PLAIN_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _\-]*$")


@request_cache
def voucher_types():
    """The submittable doctypes that have posted to the ledger, sorted.

    Read from the ledger itself rather than listed here: a voucher type this
    app has never heard of (a Sales Invoice on a site that starts selling, a
    custom voucher) is covered the day it first posts. One query per request;
    it walks the (voucher_type, voucher_no) index and reads no rows."""
    out = []
    for vt in frappe.db.sql_list("SELECT DISTINCT voucher_type FROM `tabGL Entry`"):
        if not vt or not _PLAIN_NAME.match(vt) or not frappe.db.exists("DocType", vt):
            continue
        meta = frappe.get_meta(vt)
        if meta.is_submittable and not meta.issingle and not getattr(meta, "is_virtual", 0):
            out.append(vt)
    return sorted(out)


def live_only(alias="gle"):
    """A SQL condition that is true for a GL row whose voucher is not
    cancelled. ``alias`` is the GL Entry table's alias in the caller's query.

    Written per voucher type as ``NOT (type matches AND the document is
    cancelled)``, so a row whose voucher document no longer exists is kept,
    exactly as before. The text holds no ``%`` and no braces: callers put it
    into queries that are later given parameters or formatted."""
    parts = [
        f"NOT ({alias}.voucher_type = {frappe.db.escape(vt)} AND EXISTS ("
        f"SELECT 1 FROM `tab{vt}` cv WHERE cv.name = {alias}.voucher_no AND cv.docstatus = 2))"
        for vt in voucher_types()
    ]
    return "(" + " AND ".join(parts) + ")" if parts else "(1 = 1)"
