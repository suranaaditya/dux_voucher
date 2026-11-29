# Copyright (c) 2026, Dux Digitech and Contributors
# See license.txt

from frappe.tests import IntegrationTestCase


# On IntegrationTestCase, the doctype test records and all
# link-field test record dependencies are recursively loaded
# Use these module variables to add/remove to/from that list
EXTRA_TEST_RECORD_DEPENDENCIES = []
IGNORE_TEST_RECORD_DEPENDENCIES = []


class IntegrationTestExStudentJournalVoucher(IntegrationTestCase):
    """
    Integration tests for ExStudentJournalVoucher.

    A stub in the shape of test_ex_student_receipt.py. The rules that
    decide what may post are covered without posting anything in
    ``dux_voucher/tests/test_ex_student_journal_voucher.py``.
    """

    pass
