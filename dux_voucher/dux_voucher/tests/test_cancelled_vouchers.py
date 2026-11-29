"""A cancelled voucher is left out of every report by its document's state.

While ERPNext's immutable ledger is on, cancelling a voucher flags none of
its GL rows: the original rows stay and a reversal is posted on the day of
the cancel, both ``is_cancelled = 0``. The Trial Balance read by that flag
alone, so it carried both halves — the voucher's amount in Debit and in
Credit, and the voucher itself in any balance struck between the two dates —
while the ledger pages, which left out cancelled Payment and Journal Entries,
showed nothing. A row on the Trial Balance opened an empty ledger.

The first classes mock the database and cover the rule's text and where it
is applied. ``TestAgainstTheLedger`` writes real GL rows (rolled back) and
runs the queries themselves.
"""

import unittest
from unittest import mock

import frappe

from dux_voucher.dux_voucher.api import cancelled_vouchers as cv
from dux_voucher.dux_voucher.api import reports_api, tb_aggregate
from dux_voucher.dux_voucher.api import trial_balance as tb_api
from dux_voucher.dux_voucher.report.dux_trial_balance import dux_trial_balance as tb

TYPES = ["Journal Entry", "Purchase Invoice"]


def _meta(submittable=1, single=0, virtual=0):
    return frappe._dict(is_submittable=submittable, issingle=single, is_virtual=virtual)


class TestVoucherTypes(unittest.TestCase):
    """Which doctypes the rule is written for."""

    def _types(self, in_ledger, metas, missing=()):
        with mock.patch.object(frappe.db, "sql_list", return_value=in_ledger), \
                mock.patch.object(frappe.db, "exists", side_effect=lambda dt, n: n not in missing), \
                mock.patch.object(frappe, "get_meta", side_effect=lambda dt: metas[dt]):
            return cv.voucher_types.__wrapped__()      # past the per-request cache

    def test_every_submittable_type_in_the_ledger_sorted(self):
        got = self._types(["Purchase Invoice", "Journal Entry", "Stock Reconciliation"],
                          {"Purchase Invoice": _meta(), "Journal Entry": _meta(),
                           "Stock Reconciliation": _meta()})
        self.assertEqual(got, ["Journal Entry", "Purchase Invoice", "Stock Reconciliation"])

    def test_a_type_that_cannot_be_cancelled_is_left_alone(self):
        got = self._types(["Journal Entry", "Opening Note", "Settings Doc", "Virtual Doc"],
                          {"Journal Entry": _meta(), "Opening Note": _meta(submittable=0),
                           "Settings Doc": _meta(single=1), "Virtual Doc": _meta(virtual=1)})
        self.assertEqual(got, ["Journal Entry"])

    def test_a_voucher_type_with_no_doctype_behind_it_is_skipped(self):
        got = self._types(["Journal Entry", "Old Voucher"], {"Journal Entry": _meta()},
                          missing=("Old Voucher",))
        self.assertEqual(got, ["Journal Entry"])

    def test_a_blank_or_odd_name_never_reaches_the_query(self):
        # The name becomes a table name; only plain ones are taken.
        got = self._types([None, "", "Bad`Name", "x'; DROP", "Journal Entry"],
                          {"Journal Entry": _meta()})
        self.assertEqual(got, ["Journal Entry"])


class TestTheCondition(unittest.TestCase):

    def _sql(self, types, alias="gle"):
        with mock.patch.object(cv, "voucher_types", return_value=types):
            return cv.live_only(alias)

    def test_one_clause_per_voucher_type_on_the_callers_alias(self):
        sql = self._sql(TYPES, "g")
        for vt in TYPES:
            self.assertIn(f"g.voucher_type = '{vt}'", sql)
            self.assertIn(f"FROM `tab{vt}` cv WHERE cv.name = g.voucher_no AND cv.docstatus = 2", sql)
        self.assertEqual(sql.count("NOT ("), 2)
        self.assertTrue(sql.startswith("(") and sql.endswith(")"))

    def test_it_can_sit_in_a_query_that_takes_parameters_or_is_formatted(self):
        sql = self._sql(TYPES)
        for ch in "%{}":
            self.assertNotIn(ch, sql)

    def test_a_ledger_with_no_cancellable_type_is_not_narrowed(self):
        self.assertEqual(self._sql([]), "(1 = 1)")


class TestWhereItIsApplied(unittest.TestCase):
    """Every query a Trial Balance or ledger page is built from carries it."""

    def setUp(self):
        patcher = mock.patch.object(cv, "voucher_types", return_value=TYPES)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.rule = cv.live_only("gle")

    def _filters(self, **kw):
        f = frappe._dict(from_date="2026-04-01", to_date="2026-04-30")
        f.update(kw)
        return f

    def test_the_live_slice_opening_and_period(self):
        for opening in (True, False):
            with mock.patch.object(frappe.db, "sql", return_value=[]) as sql:
                tb._gl_aggregate_one("A", ["account"], self._filters(), opening)
            self.assertIn(self.rule, sql.call_args[0][0])
            self.assertIn("gle.is_cancelled = 0", sql.call_args[0][0])

    def test_the_prior_year_carry_forward(self):
        f = self._filters(_pl_reset_date="2026-04-01")
        with mock.patch.object(tb, "_touched_companies", side_effect=lambda cos, _f: list(cos)), \
                mock.patch.object(frappe.db, "sql",
                                  return_value=[frappe._dict(debit=0.0, credit=0.0)]) as sql:
            tb._unclosed_pl_net(["A"], f)
        self.assertIn(self.rule, sql.call_args[0][0])

    def test_the_monthly_aggregate_is_built_from_the_same_rows(self):
        with mock.patch.object(frappe, "get_all", return_value=[]), \
                mock.patch.object(frappe.db, "sql", return_value=[]) as sql, \
                mock.patch.object(frappe.db, "bulk_insert"):
            tb_aggregate._rebuild(["A"], commit=False, stamp=False)
        select = next(c.args[0] for c in sql.call_args_list if "FROM `tabGL Entry` gle" in c.args[0])
        self.assertIn(self.rule, select)

    def test_the_account_a_party_row_opens_on(self):
        with mock.patch.object(tb_api, "require_access"), mock.patch.object(tb_api, "_guard"), \
                mock.patch.object(tb_api, "_ledger_companies", side_effect=lambda n: set(n)), \
                mock.patch.object(frappe.db, "sql", return_value=(("Creditors - A",),)) as sql:
            tb_api.get_party_account("A", "Supplier", "S1")
        self.assertIn(self.rule, sql.call_args[0][0])

    def test_the_party_trial_balance(self):
        with mock.patch.object(frappe.db, "sql", return_value=[]) as sql:
            try:
                reports_api.get_party_trial_balance("A", "Supplier", "2026-04-01", "2026-04-30")
            except Exception:
                pass          # what it does with the rows is not this test's business
        queries = [c.args[0] for c in sql.call_args_list if "FROM `tabGL Entry` gle" in c.args[0]]
        self.assertEqual(len(queries), 2)                 # opening, period
        for query in queries:
            self.assertIn(self.rule, query)
            self.assertNotIn("LEFT JOIN", query)          # the old PE / JE-only form

    def test_the_day_book_lists_no_cancelled_voucher(self):
        with mock.patch.object(frappe.db, "sql", return_value=[]) as sql:
            try:
                reports_api.get_day_book("A", "2026-04-01", "2026-04-30")
            except Exception:
                pass
        first = sql.call_args_list[0].args[0]
        self.assertIn("GROUP BY gle.posting_date, gle.voucher_type, gle.voucher_no", first)
        self.assertIn(self.rule, first)


class TestAgainstTheLedger(unittest.TestCase):
    """The queries themselves, over GL rows written for the test.

    One live Journal Entry, and one cancelled the way the immutable ledger
    leaves it: its original rows in April, its reversal in May, the document
    at docstatus 2 and every GL row still ``is_cancelled = 0``."""

    COMPANY = "ZZ Cancelled Voucher Test Co"
    CASH, FEES, ADVANCE = "ZZ-CV Cash", "ZZ-CV Fees", "ZZ-CV Advance"

    @classmethod
    def setUpClass(cls):
        if "Journal Entry" not in cv.voucher_types():
            raise unittest.SkipTest("this site's ledger has no Journal Entry rows to learn the type from")

    def setUp(self):
        self.live = self._journal("ZZ-CV-LIVE", docstatus=1)
        self.dead = self._journal("ZZ-CV-DEAD", docstatus=2)
        # live voucher, April: Dr Cash 1,000 / Cr Fees 1,000
        self._gl(self.live, "2026-04-10", self.CASH, 1000, 0)
        self._gl(self.live, "2026-04-10", self.FEES, 0, 1000)
        # cancelled voucher: April original, May reversal
        self._gl(self.dead, "2026-04-23", self.ADVANCE, 0, 4613)
        self._gl(self.dead, "2026-04-23", self.CASH, 4613, 0)
        self._gl(self.dead, "2026-05-09", self.ADVANCE, 4613, 0)
        self._gl(self.dead, "2026-05-09", self.CASH, 0, 4613)

    def tearDown(self):
        frappe.db.rollback()

    def _journal(self, name, docstatus):
        doc = frappe.get_doc({"doctype": "Journal Entry", "company": self.COMPANY,
                              "posting_date": "2026-04-01", "voucher_type": "Journal Entry"})
        doc.name = name
        doc.docstatus = docstatus
        doc.db_insert()
        return name

    def _gl(self, voucher, date, account, debit, credit, **kw):
        doc = frappe.get_doc({
            "doctype": "GL Entry", "company": self.COMPANY, "posting_date": date,
            "account": account, "debit": debit, "credit": credit,
            "debit_in_account_currency": debit, "credit_in_account_currency": credit,
            "voucher_type": "Journal Entry", "voucher_no": voucher,
            "is_opening": "No", "is_cancelled": 0, **kw})
        doc.name = frappe.generate_hash(length=12)
        doc.docstatus = 1
        doc.db_insert()

    def _period(self, from_date, to_date):
        f = frappe._dict(from_date=from_date, to_date=to_date)
        rows = tb._gl_aggregate_one(self.COMPANY, ["account"], f, opening=False)
        return {r.account: (float(r.debit), float(r.credit)) for r in rows}

    def _opening(self, from_date, to_date):
        f = frappe._dict(from_date=from_date, to_date=to_date)
        rows = tb._gl_aggregate_one(self.COMPANY, ["account"], f, opening=True)
        return {r.account: (float(r.debit), float(r.credit)) for r in rows}

    def test_april_alone_holds_only_the_live_voucher(self):
        # Read by the flag alone, April closed with the advance 4,613 Cr and
        # cash 5,613 Dr: a voucher that no longer exists.
        self.assertEqual(self._period("2026-04-01", "2026-04-30"),
                         {self.CASH: (1000.0, 0.0), self.FEES: (0.0, 1000.0)})

    def test_the_whole_year_does_not_carry_the_pair_in_debit_and_credit(self):
        got = self._period("2026-04-01", "2027-03-31")
        self.assertEqual(got, {self.CASH: (1000.0, 0.0), self.FEES: (0.0, 1000.0)})
        self.assertNotIn(self.ADVANCE, got)       # the row that opened an empty ledger

    def test_mays_opening_is_not_the_cancelled_vouchers_april(self):
        self.assertEqual(self._opening("2026-05-01", "2026-05-31"),
                         {self.CASH: (1000.0, 0.0), self.FEES: (0.0, 1000.0)})

    def test_a_voucher_whose_document_is_gone_is_still_counted(self):
        # Nothing says it was cancelled, so it stays exactly as before.
        self._gl("ZZ-CV-NO-DOCUMENT", "2026-04-15", self.CASH, 50, 0)
        self.assertEqual(self._period("2026-04-01", "2026-04-30")[self.CASH], (1050.0, 0.0))

    def test_rows_flagged_cancelled_stay_out_as_they_always_did(self):
        self._gl(self.live, "2026-04-11", self.CASH, 70, 0, is_cancelled=1)
        self.assertEqual(self._period("2026-04-01", "2026-04-30")[self.CASH], (1000.0, 0.0))

    def test_the_monthly_aggregate_holds_the_same_figures(self):
        tb_aggregate._rebuild([self.COMPANY], commit=False, stamp=False)
        got = tb_aggregate.fetch([self.COMPANY], ["account"], "2026-04-01", "2026-05-31")
        figures = {k[0]: (float(v["debit"]), float(v["credit"])) for k, v in got.items()}
        self.assertEqual(figures, {self.CASH: (1000.0, 0.0), self.FEES: (0.0, 1000.0)})
        months = frappe.db.sql_list(
            f"SELECT DISTINCT period FROM `tab{tb_aggregate.AGG_DOCTYPE}` WHERE company = %s",
            (self.COMPANY,))
        self.assertEqual(months, ["2026-04"])     # nothing of the reversal's May
