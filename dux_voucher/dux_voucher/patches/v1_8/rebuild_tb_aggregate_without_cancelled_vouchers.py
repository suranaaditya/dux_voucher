"""Rebuild the Trial Balance monthly aggregate under the cancelled-voucher rule.

The aggregate was built from every GL row flagged ``is_cancelled = 0``. That
included vouchers cancelled while ERPNext's immutable ledger was on, whose
rows are never flagged (api/cancelled_vouchers.py). The build query now
leaves them out, but the months already stored were written the old way and
the nightly job only refreshes the last two — so without this, a wide Trial
Balance over an earlier month would keep the old figures while a narrow,
live one showed the new.

Rebuilds exactly the companies the aggregate already holds, over their full
span. Idempotent: a re-run writes the same rows. A site with no aggregate
does nothing.
"""

import frappe

from dux_voucher.dux_voucher.api import tb_aggregate


def execute():
    if not frappe.db.table_exists(tb_aggregate.AGG_DOCTYPE):
        return
    companies = frappe.db.sql_list(
        f"SELECT DISTINCT company FROM `tab{tb_aggregate.AGG_DOCTYPE}`")
    if not companies:
        print("[dux_voucher] rebuild_tb_aggregate_without_cancelled_vouchers: "
              "no aggregate on this site, no-op")
        return

    done = tb_aggregate._rebuild(companies)
    print(f"[dux_voucher] rebuild_tb_aggregate_without_cancelled_vouchers: "
          f"{done['companies']} companies, {done['rows']} rows, {done['seconds']}s")
