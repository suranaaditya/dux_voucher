"""An Inter-Company Transfer the other company had already booked by hand.

The other company often enters the money from its bank statement, on its
own branch ledger, and never opens the transfer. Confirming it afterwards
would book the same money twice, so the transfer is closed against the
entry that already exists and nothing is posted (api/ic_hand_booking.py).

The first classes mock the database: the pairing rule, the refusals, the
close and its undo. ``TestAgainstRealEntries`` writes journal entries
(rolled back) and runs the queries; the part of it that writes the
transfer's new column is skipped on a site that has not been migrated yet.
"""

import unittest
from unittest import mock

import frappe

from dux_voucher.dux_voucher import utils
from dux_voucher.dux_voucher.api import ic_hand_booking as hand

ICT = "Inter-Company Transfer"


def _transfer(name, amount, date, kind="Payment", company="Office", other="College"):
    return frappe._dict(
        name=name, transfer_type=kind, company=company, amount=amount, transaction_date=date,
        paid_to_company=other if kind == "Payment" else None,
        received_from_company=other if kind == "Receipt" else None)


def _line(je, amount, date, line=None, ledger="Office (N)"):
    return frappe._dict(journal_entry=je, posting_date=date, line=line or f"{je}-1",
                        account=f"{ledger} - C", ledger_name=ledger, amount=amount,
                        reference_no=None, source_doctype="Receipt Voucher",
                        source_voucher=f"RV-{je}")


# What the settings say: "Office" is the name kept for the company Office,
# "School" for another company. "Office (N)" is in nobody's row.
OWNERS = {"Office": {"Office"}, "School": {"School Co"}}


class TestWhichSide(unittest.TestCase):

    def test_they_credit_their_ledger_for_money_they_received(self):
        self.assertEqual(hand.mirror_side("Payment"), "credit")
        self.assertEqual(hand.mirror_side("Receipt"), "debit")

    def test_the_other_company_is_the_one_named_on_the_transfer(self):
        self.assertEqual(hand.other_company(_transfer("T", 1, "2026-04-01")), "College")
        self.assertEqual(hand.other_company(_transfer("T", 1, "2026-04-01", kind="Receipt")), "College")


class TestPairing(unittest.TestCase):
    """Same amount, nearest date, one entry for one transfer."""

    def _pair(self, transfers, lines, used=None, days=7):
        with mock.patch.object(hand, "hand_lines", return_value=lines), \
                mock.patch.object(hand, "ledger_owners", return_value=OWNERS), \
                mock.patch.object(hand, "claimed", return_value=used or {}):
            return hand.pair_up(transfers, days)

    def test_an_entry_on_another_companys_ledger_is_never_its_pair(self):
        # Same amount, same day, but on the ledger kept for a different
        # company: that is the other company's money.
        got = self._pair([_transfer("T1", 1000000, "2026-05-02")],
                         [_line("JV-1", 1000000, "2026-05-02", ledger="School")])
        self.assertIsNone(got["T1"])

    def test_a_ledger_the_settings_do_not_know_is_offered_and_says_so(self):
        got = self._pair([_transfer("T1", 4900, "2026-04-08")], [_line("JV-1", 4900, "2026-04-08")])
        self.assertEqual((got["T1"].journal_entry, got["T1"].standing), ("JV-1", "unknown"))

    def test_between_two_equal_entries_the_one_on_the_settings_ledger_wins(self):
        got = self._pair([_transfer("T1", 500, "2026-04-08")],
                         [_line("JV-1", 500, "2026-04-08"),
                          _line("JV-2", 500, "2026-04-08", ledger="Office")])
        self.assertEqual((got["T1"].journal_entry, got["T1"].standing), ("JV-2", "theirs"))

    def test_a_same_day_entry_of_the_same_amount_is_its_pair(self):
        got = self._pair([_transfer("T1", 4900, "2026-04-08")], [_line("JV-1", 4900, "2026-04-08")])
        self.assertEqual(got["T1"].journal_entry, "JV-1")
        self.assertEqual((got["T1"].days_apart, got["T1"].alternatives), (0, 0))

    def test_a_different_amount_is_never_a_pair(self):
        got = self._pair([_transfer("T1", 2660, "2026-04-15")], [_line("JV-1", 2600, "2026-04-15")])
        self.assertIsNone(got["T1"])

    def test_an_entry_too_far_away_in_time_is_not_offered(self):
        lines = [_line("JV-1", 500, "2026-04-20")]
        self.assertIsNone(self._pair([_transfer("T1", 500, "2026-04-08")], lines, days=7)["T1"])
        self.assertEqual(self._pair([_transfer("T1", 500, "2026-04-08")], lines, days=15)["T1"].days_apart, 12)

    def test_one_entry_closes_one_transfer_only(self):
        # Two transfers of 1,000 on one day and a single hand entry of 1,000.
        got = self._pair([_transfer("T1", 1000, "2026-05-02"), _transfer("T2", 1000, "2026-05-02")],
                         [_line("JV-1", 1000, "2026-05-02")])
        self.assertEqual(got["T1"].journal_entry, "JV-1")
        self.assertIsNone(got["T2"])

    def test_equal_transfers_each_get_their_own_entry_nearest_first(self):
        got = self._pair([_transfer("T1", 1000, "2026-05-02"), _transfer("T2", 1000, "2026-05-05")],
                         [_line("JV-9", 1000, "2026-05-05"), _line("JV-3", 1000, "2026-05-02")])
        self.assertEqual((got["T1"].journal_entry, got["T2"].journal_entry), ("JV-3", "JV-9"))
        self.assertEqual(got["T1"].alternatives, 1)       # says another equal entry was in range

    def test_an_entry_already_used_is_not_offered_again(self):
        got = self._pair([_transfer("T1", 1000, "2026-05-02")], [_line("JV-1", 1000, "2026-05-02")],
                         used={("JV-1", 1000.0): 1})
        self.assertIsNone(got["T1"])

    def test_each_side_reads_the_other_companys_own_side(self):
        seen = []
        def lines(company, side, d1=None, d2=None, journal_entry=None):
            seen.append((company, side))
            return []
        with mock.patch.object(hand, "hand_lines", side_effect=lines), \
                mock.patch.object(hand, "ledger_owners", return_value=OWNERS), \
                mock.patch.object(hand, "claimed", return_value={}):
            hand.pair_up([_transfer("T1", 5, "2026-04-01"),
                          _transfer("T2", 5, "2026-04-01", kind="Receipt", other="School")])
        self.assertEqual(sorted(seen), [("College", "credit"), ("School", "debit")])


class TestTheEntryMustBeTheOtherSide(unittest.TestCase):
    """What close_as_booked_by_hand refuses."""

    def _check(self, je=None, lines=(), used=None, transfer=None):
        je = je if je is not None else frappe._dict(
            name="JV-1", company="College", docstatus=1, custom_source_voucher_doctype="Receipt Voucher")
        with mock.patch.object(frappe.db, "get_value", return_value=je), \
                mock.patch.object(hand, "hand_lines", return_value=list(lines)), \
                mock.patch.object(hand, "ledger_owners", return_value=OWNERS), \
                mock.patch.object(hand, "claimed", return_value=used or {}), \
                mock.patch.object(hand, "_branch_group", return_value="Branch & Division"):
            return hand.matching_line(transfer or _transfer("T1", 4900, "2026-04-08"), "JV-1")

    def test_the_right_entry_is_accepted(self):
        self.assertEqual(self._check(lines=[_line("JV-1", 4900, "2026-04-08")]).journal_entry, "JV-1")

    def test_an_entry_that_does_not_exist(self):
        with self.assertRaises(frappe.ValidationError):
            self._check(je=False)

    def test_a_cancelled_or_draft_entry(self):
        for docstatus in (0, 2):
            with self.assertRaises(frappe.ValidationError):
                self._check(je=frappe._dict(name="JV-1", company="College", docstatus=docstatus,
                                            custom_source_voucher_doctype=None))

    def test_an_entry_of_another_company(self):
        with self.assertRaises(frappe.ValidationError):
            self._check(je=frappe._dict(name="JV-1", company="Office", docstatus=1,
                                        custom_source_voucher_doctype=None))

    def test_the_mirror_a_transfer_itself_posted(self):
        with self.assertRaises(frappe.ValidationError):
            self._check(je=frappe._dict(name="JV-1", company="College", docstatus=1,
                                        custom_source_voucher_doctype=ICT))

    def test_an_entry_for_another_amount(self):
        with self.assertRaises(frappe.ValidationError):
            self._check(lines=[_line("JV-1", 4901, "2026-04-08")])

    def test_an_entry_on_a_ledger_kept_for_another_company(self):
        with self.assertRaises(frappe.ValidationError):
            self._check(lines=[_line("JV-1", 4900, "2026-04-08", ledger="School")])

    def test_it_says_whether_the_ledger_is_the_one_in_the_settings(self):
        self.assertEqual(self._check(lines=[_line("JV-1", 4900, "2026-04-08")]).standing, "unknown")
        self.assertEqual(
            self._check(lines=[_line("JV-1", 4900, "2026-04-08", ledger="Office")]).standing, "theirs")

    def test_an_entry_already_used_for_another_transfer(self):
        with self.assertRaises(frappe.ValidationError):
            self._check(lines=[_line("JV-1", 4900, "2026-04-08")], used={("JV-1", 4900.0): 1})

    def test_an_entry_with_two_such_lines_closes_two_transfers(self):
        lines = [_line("JV-1", 4900, "2026-04-08", line="a"), _line("JV-1", 4900, "2026-04-08", line="b")]
        self.assertEqual(self._check(lines=lines, used={("JV-1", 4900.0): 1}).line, "b")


class TestWhoseLedger(unittest.TestCase):

    def _owners(self, rows):
        with mock.patch.object(frappe, "get_all",
                               return_value=[frappe._dict(company=c, account_label=l) for c, l in rows]):
            return hand.ledger_owners.__wrapped__()      # past the per-request cache

    def test_a_company_listed_twice_owns_both_names(self):
        got = self._owners([("School Co", "School"), ("School Co", "School, Nagpur")])
        self.assertEqual(got, {"School": {"School Co"}, "School, Nagpur": {"School Co"}})

    def test_one_name_can_stand_for_a_university_and_its_offices(self):
        got = self._owners([("University", "University"), ("University Office", "University ")])
        self.assertEqual(got, {"University": {"University", "University Office"}})

    def test_theirs_another_or_unknown(self):
        with mock.patch.object(hand, "ledger_owners", return_value=OWNERS):
            self.assertEqual(hand.ledger_standing("Office", "Office"), "theirs")
            self.assertEqual(hand.ledger_standing("School", "Office"), "another")
            self.assertEqual(hand.ledger_standing("Office (N)", "Office"), "unknown")
            self.assertEqual(hand.ledger_standing(None, "Office"), "unknown")


class TestCloseAndReopen(unittest.TestCase):

    def _doc(self):
        return frappe.get_doc({
            "doctype": ICT, "name": "ICT-T", "transfer_type": "Payment", "company": "Office",
            "paid_to_company": "College", "amount": 4900, "transaction_date": "2026-04-08"})

    def _close(self, status, allowed=True, line=None):
        doc = self._doc()
        doc.name = "ICT-T"
        guard = mock.Mock() if allowed else mock.Mock(side_effect=frappe.PermissionError("no"))
        with mock.patch.object(hand, "field_ready", return_value=True), \
                mock.patch.object(frappe.db, "get_value", return_value=status), \
                mock.patch.object(frappe.db, "sql"), \
                mock.patch.object(doc, "_validate_user_can_confirm", guard), \
                mock.patch.object(hand, "matching_line",
                                  return_value=line or _line("JV-1", 4900, "2026-04-08")), \
                mock.patch.object(frappe.db, "set_value") as write, \
                mock.patch.object(doc, "add_comment") as note:
            out = doc.close_as_booked_by_hand("JV-1")
        return out, write, note, guard

    def test_it_records_the_entry_and_posts_nothing(self):
        out, write, note, guard = self._close(frappe._dict(docstatus=1, mirror_status="Pending Review"))
        self.assertEqual(out, "JV-1")
        write.assert_called_once_with(ICT, "ICT-T", {"hand_booked_je": "JV-1", "mirror_status": "Completed"})
        guard.assert_called_once_with("College")       # the same people who may confirm
        self.assertIn("JV-1", note.call_args[0][1])

    def test_only_a_pending_submitted_transfer_can_be_closed(self):
        for status in (frappe._dict(docstatus=1, mirror_status="Completed"),
                       frappe._dict(docstatus=1, mirror_status="Cancelled"),
                       frappe._dict(docstatus=0, mirror_status=None), None):
            with self.assertRaises(frappe.ValidationError):
                self._close(status)

    def test_someone_who_may_not_confirm_may_not_close(self):
        with self.assertRaises(frappe.PermissionError):
            self._close(frappe._dict(docstatus=1, mirror_status="Pending Review"), allowed=False)

    def test_before_the_database_update_it_says_so(self):
        doc = self._doc()
        with mock.patch.object(hand, "field_ready", return_value=False), \
                mock.patch.object(frappe.db, "set_value") as write:
            with self.assertRaises(frappe.ValidationError):
                doc.close_as_booked_by_hand("JV-1")
        write.assert_not_called()

    def test_reopening_makes_it_pending_again(self):
        doc = self._doc()
        doc.name = "ICT-T"
        now = frappe._dict(docstatus=1, mirror_status="Completed", hand_booked_je="JV-1")
        with mock.patch.object(hand, "field_ready", return_value=True), \
                mock.patch.object(frappe.db, "get_value", return_value=now), \
                mock.patch.object(doc, "_validate_user_can_confirm"), \
                mock.patch.object(frappe.db, "set_value") as write, \
                mock.patch.object(doc, "add_comment"):
            doc.reopen_hand_booking()
        write.assert_called_once_with(ICT, "ICT-T", {"hand_booked_je": None, "mirror_status": "Pending Review"})

    def test_a_transfer_confirmed_the_usual_way_cannot_be_reopened(self):
        doc = self._doc()
        now = frappe._dict(docstatus=1, mirror_status="Completed", hand_booked_je=None)
        with mock.patch.object(hand, "field_ready", return_value=True), \
                mock.patch.object(frappe.db, "get_value", return_value=now), \
                mock.patch.object(frappe.db, "set_value") as write:
            with self.assertRaises(frappe.ValidationError):
                doc.reopen_hand_booking()
        write.assert_not_called()


class TestSeveralAtOnce(unittest.TestCase):

    def test_one_that_fails_does_not_undo_the_others(self):
        def close(self_doc, je):
            if je == "BAD":
                frappe.throw("not the other side")
            return je
        docs = {n: mock.Mock(close_as_booked_by_hand=lambda je, n=n: close(None, je)) for n in ("T1", "T2", "T3")}
        with mock.patch.object(frappe, "get_doc", side_effect=lambda dt, n: docs[n]), \
                mock.patch.object(frappe.db, "savepoint"), \
                mock.patch.object(frappe.db, "rollback") as back:
            out = hand.close_many([{"transfer": "T1", "journal_entry": "JV-1"},
                                   {"transfer": "T2", "journal_entry": "BAD"},
                                   {"transfer": "T3", "journal_entry": "JV-3"}])
        self.assertEqual(out["closed"], ["T1", "T3"])
        self.assertEqual([f["transfer"] for f in out["failed"]], ["T2"])
        self.assertIn("not the other side", out["failed"][0]["reason"])
        back.assert_called_once()                       # only the failed one is rolled back

    def test_a_pair_missing_its_entry_is_reported_not_guessed(self):
        with mock.patch.object(frappe.db, "savepoint"), mock.patch.object(frappe.db, "rollback"):
            out = hand.close_many('[{"transfer": "T1"}]')
        self.assertEqual((out["closed"], len(out["failed"])), ([], 1))


class TestCancellingTheirEntry(unittest.TestCase):
    """The transfer loses its other side, so it is pending again."""

    def test_the_transfer_goes_back_to_pending(self):
        with mock.patch.object(hand, "field_ready", return_value=True), \
                mock.patch.object(frappe, "get_all", return_value=["ICT-T"]) as find, \
                mock.patch.object(frappe.db, "set_value") as write, \
                mock.patch.object(frappe, "get_doc") as doc, \
                mock.patch.object(frappe, "msgprint"):
            hand.reopen_for_cancelled_entry("JV-1")
        self.assertEqual(find.call_args[1]["filters"], {"hand_booked_je": "JV-1", "docstatus": 1})
        write.assert_called_once_with(ICT, "ICT-T", {"hand_booked_je": None, "mirror_status": "Pending Review"})
        doc.return_value.add_comment.assert_called_once()

    def test_before_the_database_update_a_cancel_is_left_alone(self):
        # Code pulled, migrate not yet run: a Journal Entry cancel must not
        # fail on a column that is not there.
        with mock.patch.object(hand, "field_ready", return_value=False), \
                mock.patch.object(frappe, "get_all") as find:
            hand.reopen_for_cancelled_entry("JV-1")
        find.assert_not_called()

    def test_it_runs_even_when_a_voucher_is_cancelling_its_own_entry(self):
        # A Receipt Voucher cancels its backend entry with the flag set, and
        # that entry is the kind a transfer is closed against.
        je = frappe._dict(name="JV-1", custom_source_voucher_doctype="Receipt Voucher",
                          custom_source_voucher="RV-1")
        frappe.flags.in_dux_voucher_cancel = True
        try:
            with mock.patch.object(hand, "reopen_for_cancelled_entry") as reopen, \
                    mock.patch.object(utils, "_cancel_parent_voucher") as parent:
                utils.on_journal_entry_cancel(je, "on_cancel")
        finally:
            frappe.flags.in_dux_voucher_cancel = False
        reopen.assert_called_once_with("JV-1")
        parent.assert_not_called()


class TestAgainstRealEntries(unittest.TestCase):
    """The queries, over journal entries written for the test (rolled back)."""

    CO, OFFICE = "ZZ Hand Booking College", "ZZ Hand Booking Office"

    def setUp(self):
        # The site's own settings are not this test's business.
        patcher = mock.patch.object(hand, "ledger_owners",
                                    return_value={"ZZ Other College": {"ZZ Some Other College"}})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.group = hand._branch_group()
        self._account("ZZ-HB Branch Group", self.group, group=True)
        self._account("ZZ-HB Other College", "ZZ Other College", parent="ZZ-HB Branch Group")
        self._account("ZZ-HB Office (N)", "ZZ Office (N)", parent="ZZ-HB Branch Group")
        self._account("ZZ-HB Bank", "ZZ Bank", parent=None)
        # two receipts booked by hand, one entry a transfer posted, one cancelled
        self._journal("ZZ-HB-JV-1", "2026-04-08", [("ZZ-HB Bank", 4900, 0), ("ZZ-HB Office (N)", 0, 4900)],
                      source="Receipt Voucher")
        self._journal("ZZ-HB-JV-2", "2026-04-09", [("ZZ-HB Bank", 2100, 0), ("ZZ-HB Office (N)", 0, 2100)],
                      source="Receipt Voucher")
        self._journal("ZZ-HB-JV-ICT", "2026-04-10", [("ZZ-HB Bank", 700, 0), ("ZZ-HB Office (N)", 0, 700)],
                      source=ICT)
        self._journal("ZZ-HB-JV-X", "2026-04-11", [("ZZ-HB Bank", 300, 0), ("ZZ-HB Office (N)", 0, 300)],
                      docstatus=2)
        # the same sum on the same day, but from another college
        self._journal("ZZ-HB-JV-O", "2026-04-12", [("ZZ-HB Bank", 900, 0), ("ZZ-HB Other College", 0, 900)],
                      source="Receipt Voucher")
        self.t1 = self._transfer("ZZ-HB-T1", 4900, "2026-04-08")
        self.t2 = self._transfer("ZZ-HB-T2", 2100, "2026-04-09")
        self.t3 = self._transfer("ZZ-HB-T3", 2660, "2026-04-15")      # never booked by them
        self.t4 = self._transfer("ZZ-HB-T4", 700, "2026-04-10")       # only a transfer's own mirror
        self.t5 = self._transfer("ZZ-HB-T5", 300, "2026-04-11")       # only a cancelled entry
        self.t6 = self._transfer("ZZ-HB-T6", 900, "2026-04-12")       # only another college's entry

    def tearDown(self):
        frappe.db.rollback()

    def _insert(self, doctype, name, docstatus=0, **fields):
        doc = frappe.get_doc({"doctype": doctype, **fields})
        doc.name = name
        doc.docstatus = docstatus
        doc.db_insert()
        return doc

    def _account(self, name, account_name, parent=None, group=False):
        self._insert("Account", name, account_name=account_name, company=self.CO,
                     parent_account=parent, is_group=1 if group else 0, root_type="Asset",
                     report_type="Balance Sheet")

    def _journal(self, name, date, lines, source=None, docstatus=1):
        self._insert("Journal Entry", name, docstatus=docstatus, company=self.CO, posting_date=date,
                     voucher_type="Journal Entry", custom_source_voucher_doctype=source)
        for i, (account, debit, credit) in enumerate(lines, 1):
            self._insert("Journal Entry Account", f"{name}-{i}", docstatus=docstatus, parent=name,
                         parenttype="Journal Entry", parentfield="accounts", idx=i, account=account,
                         debit=debit, credit=credit, debit_in_account_currency=debit,
                         credit_in_account_currency=credit)

    def _transfer(self, name, amount, date):
        self._insert(ICT, name, docstatus=1, transfer_type="Payment", company=self.OFFICE,
                     paid_to_company=self.CO, amount=amount, transaction_date=date,
                     mirror_status="Pending Review")
        return frappe._dict(name=name, transfer_type="Payment", company=self.OFFICE,
                            paid_to_company=self.CO, amount=amount, transaction_date=date)

    def test_only_their_hand_entries_on_a_branch_ledger_are_read(self):
        got = {l.journal_entry: float(l.amount) for l in hand.hand_lines(self.CO, "credit")}
        self.assertEqual(got, {"ZZ-HB-JV-1": 4900.0, "ZZ-HB-JV-2": 2100.0, "ZZ-HB-JV-O": 900.0})
        self.assertEqual(hand.hand_lines(self.CO, "debit"), [])      # the bank side is not a branch ledger

    def test_each_transfer_is_paired_with_the_entry_that_booked_it(self):
        got = hand.pair_up([self.t1, self.t2, self.t3, self.t4, self.t5, self.t6])
        self.assertEqual(got[self.t1.name].journal_entry, "ZZ-HB-JV-1")
        self.assertEqual(got[self.t2.name].journal_entry, "ZZ-HB-JV-2")
        self.assertEqual(got[self.t1.name].standing, "unknown")     # a ledger the settings never learnt
        for left in (self.t3, self.t4, self.t5, self.t6):
            self.assertIsNone(got[left.name])

    def test_the_check_accepts_the_pair_and_refuses_the_rest(self):
        self.assertEqual(hand.matching_line(self.t1, "ZZ-HB-JV-1").account, "ZZ-HB Office (N)")
        for transfer, entry in ((self.t1, "ZZ-HB-JV-2"), (self.t4, "ZZ-HB-JV-ICT"),
                                (self.t5, "ZZ-HB-JV-X"), (self.t6, "ZZ-HB-JV-O")):
            with self.assertRaises(frappe.ValidationError):
                hand.matching_line(transfer, entry)

    def test_closing_reopening_and_cancelling_their_entry(self):
        if not hand.field_ready():
            self.skipTest("the transfer's new column is added by bench migrate")
        frappe.set_user("Administrator")
        frappe.get_doc(ICT, self.t1.name).close_as_booked_by_hand("ZZ-HB-JV-1")
        self.assertEqual(frappe.db.get_value(ICT, self.t1.name, ["mirror_status", "hand_booked_je"]),
                         ("Completed", "ZZ-HB-JV-1"))
        # the entry is used up: a second transfer of that amount cannot take it
        twin = self._transfer("ZZ-HB-T1B", 4900, "2026-04-08")
        self.assertIsNone(hand.pair_up([twin])[twin.name])
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(ICT, twin.name).close_as_booked_by_hand("ZZ-HB-JV-1")

        frappe.get_doc(ICT, self.t1.name).reopen_hand_booking()
        self.assertEqual(frappe.db.get_value(ICT, self.t1.name, ["mirror_status", "hand_booked_je"]),
                         ("Pending Review", None))

        frappe.get_doc(ICT, self.t1.name).close_as_booked_by_hand("ZZ-HB-JV-1")
        hand.reopen_for_cancelled_entry("ZZ-HB-JV-1")
        self.assertEqual(frappe.db.get_value(ICT, self.t1.name, ["mirror_status", "hand_booked_je"]),
                         ("Pending Review", None))
