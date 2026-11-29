"""Unit tests for the Ex Student Journal Voucher.

Covers the rules that decide what may post, without posting anything:

* which side the student goes on per purpose, and that the purposes are
  the Student Journal Voucher's own without its two transfers;
* which ledgers may sit opposite the student (:func:`check_head`): the
  root types each purpose takes, and that Ex-Students Receivable itself,
  Temporary Opening, a group, another company's ledger and a real bank
  account are refused while an income head the chart types "Cash" stays
  usable;
* what a student's ledger row says for each head, and the narration;
* the Indian-FY window a run uses to skip students already charged;
* reading an uploaded sheet: worksheet cells as text, what each column
  is, a header naming a ledger with or without its company suffix, a
  header that names two ledgers or none, amounts with Indian grouping,
  blank and zero cells, and a student the sheet names that nobody is;
* the upload as a whole, with the file, the chart, the students and the
  insert replaced by stand-ins: what becomes a draft, what is skipped and
  why, and that a bad header creates nothing;
* the rule that keeps a written-off student out of credit.

The full post -> cancel-cascade -> amend -> bulk -> upload flow posts real
Journal Entries and needs a set-up chart of accounts; it is exercised by
the scenario run on the dev site (same policy as
``test_student_journal_voucher.py``).
"""

import unittest
from unittest.mock import patch

import frappe

from dux_voucher.dux_voucher.api.ex_student_api import (
    OPENING_VOUCHER_TYPES,
    _match_student,
    _records,
    _student_index,
)
from dux_voucher.dux_voucher.doctype.ex_student_journal_voucher import (
    ex_student_journal_voucher as esj,
)
from dux_voucher.dux_voucher.doctype.ex_student_journal_voucher.ex_student_journal_voucher import (
    DOCTYPE,
    PURPOSES,
    ExStudentJournalVoucher,
    check_head,
    head_problem,
    ledger_label,
    ledger_row_remarks,
)
from dux_voucher.dux_voucher.doctype.ex_student_ledger_entry.ex_student_ledger_entry import (
    POSTING_VOUCHERS,
)
from dux_voucher.dux_voucher.doctype.ex_student_opening_adjustment.ex_student_opening_adjustment import (
    written_off_advance,
)
from dux_voucher.dux_voucher.doctype.student_journal_voucher import (
    student_journal_voucher as sjv,
)


COMPANY = "Test College"
RECEIVABLE = "Ex-Students Receivable - TC"
OPENING = "Temporary Opening - TC"


def _meta(**kw):
    base = {"name": "Hostel Fee A/c - TC", "account_name": "Hostel Fee A/c", "company": COMPANY,
            "is_group": 0, "disabled": 0, "account_type": "", "root_type": "Income"}
    base.update(kw)
    return frappe._dict(base)


def _check(purpose="Fee Charged", **kw):
    check_head(_meta(**kw), COMPANY, purpose, RECEIVABLE, OPENING, "Row 1")


# =====================================================================
# Purposes
# =====================================================================

class TestPurposes(unittest.TestCase):

    def test_student_side(self):
        sides = {"Fee Charged": "Dr", "Fine / Penalty": "Dr", "Other Debit to Student": "Dr",
                 "Concession": "Cr", "Other Credit to Student": "Cr"}
        self.assertEqual(set(PURPOSES), set(sides))
        for purpose, side in sides.items():
            doc = ExStudentJournalVoucher({"doctype": DOCTYPE, "purpose": purpose})
            self.assertEqual(doc.student_side, side, purpose)

    def test_the_student_journal_vouchers_purposes_without_transfers(self):
        self.assertEqual(PURPOSES, tuple(p for p in sjv.PURPOSES if p not in sjv.TRANSFER_PURPOSES))

    def test_posts_ledger_rows_but_is_never_an_opening(self):
        self.assertIn(DOCTYPE, POSTING_VOUCHERS)
        self.assertNotIn(DOCTYPE, OPENING_VOUCHER_TYPES)


# =====================================================================
# Ledgers on the other side
# =====================================================================

class TestHeadLedgers(unittest.TestCase):

    def test_root_types_each_purpose_takes(self):
        _check("Fee Charged", root_type="Income")
        _check("Fee Charged", root_type="Liability")       # caution money
        _check("Fine / Penalty", root_type="Income")
        _check("Concession", root_type="Income")
        _check("Concession", root_type="Expense")
        for root in ("Asset", "Liability", "Equity", "Income", "Expense"):
            _check("Other Debit to Student", root_type=root)
            _check("Other Credit to Student", root_type=root)

    def test_root_types_each_purpose_refuses(self):
        for purpose, root in (("Fee Charged", "Expense"), ("Fee Charged", "Asset"),
                              ("Fine / Penalty", "Liability"), ("Fine / Penalty", "Expense"),
                              ("Concession", "Liability"), ("Concession", "Asset")):
            with self.assertRaises(frappe.ValidationError, msg=f"{purpose} / {root}"):
                _check(purpose, root_type=root)

    def test_income_head_typed_cash_allowed(self):
        # "Student ID Card Fine" on production: Income, account_type Cash.
        _check("Fine / Penalty", account_type="Cash", root_type="Income")

    def test_real_bank_and_cash_refused(self):
        for account_type in ("Bank", "Cash"):
            with self.assertRaises(frappe.ValidationError) as ctx:
                _check("Other Debit to Student", account_type=account_type, root_type="Asset")
            # and the user is sent to the ex-students' own money vouchers
            self.assertIn("Ex Student Receipt / Refund", str(ctx.exception))

    def test_party_ledgers_refused(self):
        for account_type in ("Receivable", "Payable"):
            with self.assertRaises(frappe.ValidationError):
                _check("Other Debit to Student", account_type=account_type, root_type="Asset")

    def test_the_receivable_itself_refused(self):
        # Not typed Receivable (it takes no party), so only its name stops it.
        with self.assertRaises(frappe.ValidationError) as ctx:
            _check("Other Debit to Student", name=RECEIVABLE, root_type="Asset")
        self.assertIn(RECEIVABLE, str(ctx.exception))

    def test_temporary_opening_refused_and_points_to_the_adjustment(self):
        for purpose in ("Other Debit to Student", "Other Credit to Student"):
            with self.assertRaises(frappe.ValidationError) as ctx:
                _check(purpose, name=OPENING, root_type="Asset")
            self.assertIn("Opening Adjustment", str(ctx.exception))

    def test_group_and_disabled_refused(self):
        with self.assertRaises(frappe.ValidationError):
            _check(is_group=1)
        with self.assertRaises(frappe.ValidationError):
            _check(disabled=1)

    def test_another_companys_ledger_refused(self):
        with self.assertRaises(frappe.ValidationError) as ctx:
            _check(company="Other College")
        self.assertIn("Other College", str(ctx.exception))

    def test_head_problem_gives_the_reason_as_text(self):
        self.assertIsNone(head_problem(_meta(), COMPANY, "Fee Charged", RECEIVABLE, OPENING))
        reason = head_problem(_meta(is_group=1), COMPANY, "Fee Charged", RECEIVABLE, OPENING)
        self.assertIn("is a group", reason)
        self.assertFalse(reason.startswith("Ledger: "))
        reason = head_problem(_meta(name="Caution Money - TC", root_type="Liability"),
                              COMPANY, "Fine / Penalty", RECEIVABLE, OPENING)
        self.assertIn("Liability", reason)

    def test_new_students_ledger_refused_when_it_is_known(self):
        # Every line on that ledger must name a Student, and an ex-student is
        # not one: the journal would be refused at submit, so the draft says so.
        ledger = "Admission/Registration Fee (Provisional) - TC"
        meta = _meta(name=ledger, root_type="Liability")
        with self.assertRaises(frappe.ValidationError) as ctx:
            check_head(meta, COMPANY, "Fee Charged", RECEIVABLE, OPENING, "Row 1", ledger)
        self.assertIn("Student Journal Voucher", str(ctx.exception))
        self.assertIn("new students", head_problem(meta, COMPANY, "Other Credit to Student",
                                                   RECEIVABLE, OPENING, ledger))
        # a company with no such ledger, or another ledger: nothing to refuse
        check_head(meta, COMPANY, "Fee Charged", RECEIVABLE, OPENING, "Row 1")
        check_head(_meta(), COMPANY, "Fee Charged", RECEIVABLE, OPENING, "Row 1", ledger)


# =====================================================================
# What is written on the student's ledger and the journal
# =====================================================================

class TestRemarks(unittest.TestCase):

    def test_each_journal_line_names_the_student(self):
        who = "Asha Rao (EX-STU-0001)"
        self.assertEqual(esj.head_line_remark(who), who)
        self.assertEqual(esj.head_line_remark(who, "  "), who)
        self.assertEqual(esj.head_line_remark(who, " first term "), who + " — first term")

    def test_ledger_label_drops_the_company_suffix(self):
        self.assertEqual(ledger_label("Hostel Fee A/c - TC"), "Hostel Fee A/c")
        self.assertEqual(ledger_label("4101 - Tuition Fees - TC"), "4101 - Tuition Fees")
        self.assertEqual(ledger_label(None), "")

    def test_ledger_row_remarks(self):
        self.assertEqual(ledger_row_remarks("Fee Charged", "Hostel Fee A/c - TC"),
                         "Fee Charged: Hostel Fee A/c")
        self.assertEqual(ledger_row_remarks("Concession", "Fee Concession - TC", "  merit list  "),
                         "Concession: Fee Concession — merit list")
        self.assertEqual(ledger_row_remarks("Fine / Penalty", "Library Fine - TC", "   "),
                         "Fine / Penalty: Library Fine")

    def test_narration(self):
        doc = ExStudentJournalVoucher({
            "doctype": DOCTYPE, "purpose": "Fee Charged", "ex_student": "EX-STU-1",
            "student_name": "Ramesh Sharma",
            "heads": [{"account": "Hostel Fee A/c - TC", "amount": 60000},
                      {"account": "Mess Fees - TC", "amount": 30000}]})
        self.assertEqual(doc.narration(), "Fee charged to Ramesh Sharma — Hostel Fee A/c, Mess Fees")
        doc.remarks = "  Hostel fee for the year  "
        self.assertEqual(doc.narration(), "Hostel fee for the year")


class TestFinancialYear(unittest.TestCase):

    def test_bounds(self):
        bounds = esj._indian_fy_bounds
        self.assertEqual([str(d) for d in bounds("2026-11-29")], ["2026-04-01", "2027-03-31"])
        self.assertEqual([str(d) for d in bounds("2027-03-31")], ["2026-04-01", "2027-03-31"])
        self.assertEqual([str(d) for d in bounds("2027-04-01")], ["2027-04-01", "2028-03-31"])
        self.assertEqual([str(d) for d in bounds("2026-01-15")], ["2025-04-01", "2026-03-31"])


# =====================================================================
# Reading an uploaded sheet
# =====================================================================

class TestSheetShape(unittest.TestCase):

    def test_cell_text(self):
        self.assertEqual(esj._cell_text(None), "")
        self.assertEqual(esj._cell_text(60000.0), "60000")       # Excel's whole numbers
        self.assertEqual(esj._cell_text(30000.5), "30000.5")
        self.assertEqual(esj._cell_text(2023001), "2023001")     # a Student ID typed as a number
        self.assertEqual(esj._cell_text("  Mess Fees "), "Mess Fees")

    def test_text_rows_drop_blank_rows(self):
        table = [[None, None], ["student_id", "Mess Fees"], [None, ""], [101.0, 30000.0]]
        self.assertEqual(esj._text_rows(table), [["student_id", "Mess Fees"], ["101", "30000"]])
        self.assertEqual(esj._text_rows([]), [])

    def test_column_kind(self):
        self.assertEqual(esj._column_kind("ex_student"), "ex_student")
        self.assertEqual(esj._column_kind("Student ID"), "student_id")
        self.assertEqual(esj._column_kind(" student_name "), "student_name")
        self.assertEqual(esj._column_kind("Remarks"), "remarks")
        self.assertEqual(esj._column_kind("Hostel Fee A/c"), "ledger")
        self.assertEqual(esj._column_kind("Total"), "ledger")      # no column is ignored by name
        self.assertIsNone(esj._column_kind(""))
        self.assertIsNone(esj._column_kind(None))

    def test_ledger_headers_keep_the_sheets_order(self):
        header = ["student_id", "Student Name", "Hostel Fee A/c", " Mess Fees ", "", "Remarks",
                  "Caution Money"]
        self.assertEqual(esj._ledger_headers(header), ["hostel fee a/c", "mess fees", "caution money"])

    def test_repeated_headers(self):
        self.assertEqual(esj._repeated_headers(["student_id", "Mess Fees", "Hostel Fee A/c"]), [])
        # two ledger columns of one name, and "Student ID" beside "student_id"
        self.assertEqual(
            esj._repeated_headers(["student_id", "Mess Fees", "mess fees ", "Student ID", "", ""]),
            ["mess fees", "student_id"])

    def test_split_rows(self):
        table = [["Student ID", "student_name", "Hostel Fee A/c", "Mess Fees", "Remarks"],
                 ["STU-001", "Ramesh Sharma", "60,000", "", "Room 204"],
                 ["STU-002"]]                                     # a short row
        rows = esj._split_rows(_records(table))
        self.assertEqual(rows[0][0], {"student_id": "STU-001", "student_name": "Ramesh Sharma",
                                      "remarks": "Room 204"})
        self.assertEqual(rows[0][1], {"hostel fee a/c": "60,000", "mess fees": ""})
        self.assertEqual(rows[1], ({"student_id": "STU-002"}, {}))
        self.assertEqual(esj._typed_student(rows[0][0]), "STU-001 / Ramesh Sharma")


ACCOUNTS = [
    _meta(),                                                                    # Hostel Fee A/c - TC
    _meta(name="Mess Fees - TC", account_name="Mess Fees"),
    _meta(name="Caution Money - TC", account_name="Caution Money", root_type="Liability"),
    _meta(name="4101 - Tuition Fees - TC", account_name="Tuition Fees"),
    _meta(name="Fees - TC", account_name="Fees", is_group=1),
    _meta(name="4300 - Fees - TC", account_name="Fees"),
    _meta(name="5001 - Sundry Income - TC", account_name="Sundry Income"),
    _meta(name="5002 - Sundry Income - TC", account_name="Sundry Income"),
    _meta(name="Direct Income - TC", account_name="Direct Income", is_group=1),
    _meta(name="HDFC Bank - TC", account_name="HDFC Bank", account_type="Bank", root_type="Asset"),
    _meta(name=RECEIVABLE, account_name="Ex-Students Receivable", root_type="Asset"),
    _meta(name=OPENING, account_name="Temporary Opening", root_type="Asset"),
]


class TestHeaderResolution(unittest.TestCase):

    def setUp(self):
        self.index = esj._ledger_index(ACCOUNTS)

    def _name(self, header):
        account, error = esj._resolve_ledger(header, self.index)
        self.assertIsNone(error, header)
        return account["name"]

    def test_with_or_without_the_company_suffix_in_any_case(self):
        self.assertEqual(self._name("Mess Fees - TC"), "Mess Fees - TC")
        self.assertEqual(self._name("mess fees"), "Mess Fees - TC")
        self.assertEqual(self._name("  MESS   FEES  "), "Mess Fees - TC")
        self.assertEqual(self._name("hostel fee a/c"), "Hostel Fee A/c - TC")

    def test_numbered_ledger_by_its_plain_name(self):
        self.assertEqual(self._name("tuition fees"), "4101 - Tuition Fees - TC")
        self.assertEqual(self._name("4101 - tuition fees - tc"), "4101 - Tuition Fees - TC")

    def test_ledger_wins_over_a_group_of_the_same_name(self):
        self.assertEqual(self._name("fees"), "4300 - Fees - TC")

    def test_ambiguous_header_is_refused_and_names_the_candidates(self):
        account, error = esj._resolve_ledger("Sundry Income", self.index)
        self.assertIsNone(account)
        self.assertIn("5001 - Sundry Income - TC", error)
        self.assertIn("5002 - Sundry Income - TC", error)

    def test_unknown_header_is_refused(self):
        account, error = esj._resolve_ledger("Total", self.index)
        self.assertIsNone(account)
        self.assertTrue(error)

    def _columns(self, headers, purpose="Fee Charged"):
        return esj._ledger_columns(headers, ACCOUNTS, COMPANY, purpose, RECEIVABLE, OPENING)

    def test_columns_for_a_clean_sheet(self):
        columns, bad = self._columns(["hostel fee a/c", "mess fees", "caution money"])
        self.assertEqual(bad, [])
        self.assertEqual(columns, [("hostel fee a/c", "Hostel Fee A/c - TC"),
                                   ("mess fees", "Mess Fees - TC"),
                                   ("caution money", "Caution Money - TC")])

    def test_a_ledger_the_purpose_cannot_take_is_a_bad_header(self):
        # caution money is a liability: fine on a fee, not on a fine
        columns, bad = self._columns(["mess fees", "caution money"], purpose="Fine / Penalty")
        self.assertEqual(columns, [("mess fees", "Mess Fees - TC")])
        self.assertEqual([b["header"] for b in bad], ["caution money"])
        self.assertIn("Liability", bad[0]["reason"])

    def test_every_bad_header_is_listed_with_its_reason(self):
        headers = ["total", "sundry income", "direct income", "hdfc bank",
                   "ex-students receivable", "temporary opening", "mess fees", "mess fees - tc"]
        columns, bad = self._columns(headers, purpose="Other Debit to Student")
        self.assertEqual(columns, [("mess fees", "Mess Fees - TC")])
        self.assertEqual([b["header"] for b in bad], [h for h in headers if h != "mess fees"])
        reasons = {b["header"]: b["reason"] for b in bad}
        self.assertIn("is a group", reasons["direct income"])
        self.assertIn("Bank", reasons["hdfc bank"])
        self.assertIn("Opening Adjustment", reasons["temporary opening"])
        self.assertIn('"mess fees"', reasons["mess fees - tc"])     # the same ledger twice
        self.assertTrue(all(reasons.values()))


COLUMNS = [("hostel fee a/c", "Hostel Fee A/c - TC"), ("mess fees", "Mess Fees - TC"),
           ("caution money", "Caution Money - TC")]


class TestRowHeads(unittest.TestCase):

    def test_a_head_per_amount_in_sheet_order(self):
        heads, error = esj._row_heads(
            {"hostel fee a/c": "60000", "mess fees": " 30000.00 ", "caution money": "15,000"}, COLUMNS)
        self.assertIsNone(error)
        self.assertEqual(heads, [{"account": "Hostel Fee A/c - TC", "amount": 60000.0},
                                 {"account": "Mess Fees - TC", "amount": 30000.0},
                                 {"account": "Caution Money - TC", "amount": 15000.0}])

    def test_indian_grouping(self):
        heads, error = esj._row_heads({"hostel fee a/c": "1,05,000"}, COLUMNS)
        self.assertIsNone(error)
        self.assertEqual(heads, [{"account": "Hostel Fee A/c - TC", "amount": 105000.0}])

    def test_blank_zero_and_missing_cells_are_left_out(self):
        heads, error = esj._row_heads({"hostel fee a/c": "", "mess fees": "0"}, COLUMNS + [("x", "X - TC")])
        self.assertIsNone(heads)
        self.assertTrue(error)                       # nothing left: the row has no amounts
        heads, error = esj._row_heads({"hostel fee a/c": "", "mess fees": "0.00", "caution money": "15000"},
                                      COLUMNS)
        self.assertIsNone(error)
        self.assertEqual(heads, [{"account": "Caution Money - TC", "amount": 15000.0}])

    def test_a_cell_that_is_not_an_amount_refuses_the_row(self):
        heads, error = esj._row_heads({"hostel fee a/c": "60000", "mess fees": "as usual"}, COLUMNS)
        self.assertIsNone(heads)
        self.assertIn("mess fees", error)
        self.assertIsNotNone(esj._row_heads({"hostel fee a/c": "-500"}, COLUMNS)[1])


STUDENTS = [
    {"name": "EX-STU-1", "student_name": "Ramesh Sharma", "student_id": "STU-001", "is_disabled": 0},
    {"name": "EX-STU-2", "student_name": "Amit Patil", "student_id": "", "is_disabled": 0},
    {"name": "EX-STU-3", "student_name": "Amit Patil", "student_id": "", "is_disabled": 0},
]


class TestSheetStudents(unittest.TestCase):
    """The sheet's rows are matched by the helper the opening corrections
    use; these pin that a row read from a sheet reaches it in the right
    shape."""

    def setUp(self):
        self.index = _student_index(STUDENTS)

    def _who(self, header, line):
        return esj._split_rows(_records([header, line]))[0][0]

    def test_student_id_column_spelt_as_a_label(self):
        who = self._who(["Student ID", "Mess Fees"], ["stu-001", "30,000"])
        self.assertEqual(_match_student(who, self.index), ("EX-STU-1", None))

    def test_unmatched_student_is_an_error_not_a_new_student(self):
        name, error = _match_student(self._who(["student_id", "Mess Fees"], ["STU-404", "30000"]), self.index)
        self.assertIsNone(name)
        self.assertIn("STU-404", error)

    def test_ambiguous_name_is_an_error(self):
        name, error = _match_student(self._who(["student_name", "Mess Fees"], ["Amit Patil", "30000"]),
                                     self.index)
        self.assertIsNone(name)
        self.assertIn("EX-STU-2", error)
        self.assertIn("EX-STU-3", error)

    def test_row_naming_nobody(self):
        self.assertIsNotNone(_match_student(self._who(["student_id", "Mess Fees"], ["", "30000"]),
                                            self.index)[1])


class TestImportFromSheet(unittest.TestCase):
    """The upload end to end, with the file, the chart, the students and
    the insert replaced: what is created, what is skipped and why, and that
    a bad header creates nothing. Nothing is read from or written to the
    site."""

    HEADER = ["student_id", "student_name", "Hostel Fee A/c", "Mess Fees", "Caution Money", "remarks"]

    def setUp(self):
        self.table = [self.HEADER]
        self.drafts = []
        self.existing = {}

        def create_draft(company, posting_date, purpose, ex_student, heads, remarks=None):
            self.drafts.append(frappe._dict(ex_student=ex_student, heads=heads, remarks=remarks,
                                            purpose=purpose, posting_date=posting_date))
            if ex_student == "EX-STU-4":
                return None, "Row 1: something is wrong with this one"
            return frappe._dict(name=f"ESJ-TEST-{len(self.drafts)}",
                                total_amount=sum(h["amount"] for h in heads)), None

        students = [frappe._dict(s) for s in STUDENTS] + [
            frappe._dict(name="EX-STU-4", student_name="Priya Verma", student_id="STU-004", is_disabled=0),
            frappe._dict(name="EX-STU-5", student_name="Sunil Rao", student_id="STU-005", is_disabled=0),
        ]
        for target, attr, new in (
            (frappe, "has_permission", lambda *a, **k: True),
            (frappe, "get_all", lambda doctype, **k: list(ACCOUNTS)),
            (frappe, "get_list", lambda doctype, **k: list(students)),
            (esj, "_require_company_access", lambda company: None),
            (esj, "_get_ex_student_accounts", lambda company: (RECEIVABLE, OPENING)),
            (esj, "_check_posting_date", lambda posting_date: None),
            (esj, "_read_sheet", lambda file_url: self.table),
            (esj, "_already_has", lambda *a, **k: dict(self.existing)),
            (esj, "_create_draft", create_draft),
        ):
            patcher = patch.object(target, attr, new)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _run(self, **kw):
        return esj.import_from_sheet("/private/files/fees.xlsx", COMPANY, "2026-11-29",
                                     kw.pop("purpose", "Fee Charged"), **kw)

    def test_rows_become_drafts_and_the_rest_is_explained(self):
        self.table += [
            ["STU-001", "", "60,000", "30000", "15000", "Room 204"],    # 2: created
            ["STU-404", "", "60000", "", "", ""],                       # 3: nobody has this ID
            ["STU-004", "", "", "0", "", ""],                           # 4: no amounts
            ["STU-005", "", "1,05,000", "", "", ""],                    # 5: already has a voucher
            ["", "Ramesh Sharma", "100", "", "", ""],                   # 6: the student of row 2 again
            ["STU-004", "", "", "30000", "", ""],                       # 7: the insert refuses it
        ]
        self.existing = {"EX-STU-5": "Already has a Fee Charged voucher this year"}
        out = self._run(remarks="Hostel fee for the year")

        self.assertEqual(out["bad_headers"], [])
        self.assertEqual([(c["row"], c["ex_student"], c["amount"]) for c in out["created"]],
                         [(2, "EX-STU-1", 105000.0)])
        self.assertEqual(out["total"], 105000.0)
        self.assertEqual([(s["row"], s["ex_student"]) for s in out["skipped"]],
                         [(3, None), (4, "EX-STU-4"), (5, "EX-STU-5"), (6, "EX-STU-1")])
        self.assertIn("STU-404", out["skipped"][0]["reason"])
        self.assertEqual(out["skipped"][2]["reason"], self.existing["EX-STU-5"])
        self.assertIn("row 2", out["skipped"][3]["reason"])
        self.assertEqual([(f["row"], f["ex_student"]) for f in out["failed"]], [(7, "EX-STU-4")])

        # only rows 2 and 7 ever reached an insert, each with its own heads
        self.assertEqual([d.ex_student for d in self.drafts], ["EX-STU-1", "EX-STU-4"])
        self.assertEqual(self.drafts[0].heads, [{"account": "Hostel Fee A/c - TC", "amount": 60000.0},
                                                {"account": "Mess Fees - TC", "amount": 30000.0},
                                                {"account": "Caution Money - TC", "amount": 15000.0}])
        self.assertEqual(self.drafts[0].remarks, "Room 204")                    # the row's own
        self.assertEqual(self.drafts[1].remarks, "Hostel fee for the year")     # the run's

    def test_a_header_that_is_not_a_ledger_creates_nothing(self):
        self.table = [self.HEADER + ["Total"], ["STU-001", "", "60000", "30000", "15000", "", "105000"]]
        out = self._run()
        self.assertEqual([b["header"] for b in out["bad_headers"]], ["total"])
        self.assertEqual((out["created"], out["skipped"], out["failed"]), ([], [], []))
        self.assertEqual(self.drafts, [])

    def test_a_ledger_the_purpose_cannot_take_creates_nothing(self):
        self.table += [["STU-001", "", "500", "", "", ""]]
        out = self._run(purpose="Fine / Penalty")               # Caution Money is a liability
        self.assertEqual([b["header"] for b in out["bad_headers"]], ["caution money"])
        self.assertEqual(self.drafts, [])

    def test_two_columns_with_one_header_create_nothing(self):
        self.table = [["student_id", "Mess Fees", "mess fees"], ["STU-001", "30000", "1000"]]
        out = self._run()
        self.assertEqual([b["header"] for b in out["bad_headers"]], ["mess fees"])
        self.assertEqual(self.drafts, [])

    def test_a_sheet_without_rows_students_or_ledgers_is_refused(self):
        for table in ([self.HEADER],                                          # no data rows
                      [["Hostel Fee A/c", "Mess Fees"], ["60000", "30000"]],  # nobody named
                      [["student_id", "remarks"], ["STU-001", "x"]]):         # no ledger column
            self.table = table
            with self.assertRaises(frappe.ValidationError):
                self._run()
        self.assertEqual(self.drafts, [])


# =====================================================================
# A written-off student is never left in credit
# =====================================================================

class TestWrittenOffRule(unittest.TestCase):

    def test_credit_past_nil_with_a_write_off_is_caught(self):
        after, written_off = written_off_advance({"balance": 5000, "written_off": 2000}, -6000)
        self.assertEqual((after, written_off), (-1000, 2000))

    def test_no_write_off_or_still_owing_is_fine(self):
        self.assertIsNone(written_off_advance({"balance": 5000, "written_off": 0}, -6000))
        self.assertIsNone(written_off_advance({"balance": 5000, "written_off": 2000}, -5000))   # nil
        self.assertIsNone(written_off_advance({"balance": 5000, "written_off": 2000}, -1000))
        self.assertIsNone(written_off_advance({}, -100))    # no rows at all: nothing written off


if __name__ == "__main__":
    unittest.main()
