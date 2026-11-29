"""Ex Student Journal Voucher — a charge or a credit against an ex-student,
under the ledgers chosen on it.

One voucher, one ex-student. The purpose decides which side the student
goes on; the other side is the list of ledgers ("heads"):

    Purpose                       Student   Other side
    ----------------------------  --------  ---------------------------------
    Fee Charged                   Dr        Cr income / deposit ledgers
    Fine / Penalty                Dr        Cr fine income ledgers
    Concession                    Cr        Dr concession ledger
    Other Debit / Other Credit    Dr / Cr   any non-cash ledger

It is the Student Journal Voucher for students who are NOT ledger parties.
An ex-student has no party in the GL: each company keeps ONE ledger,
``Ex-Students Receivable - {abbr}``, and what each student owes lives in
``Ex Student Ledger Entry``. So a submit posts

* one Journal Entry — the total on Ex-Students Receivable (no party) on the
  student's side, one line per head on the other; and
* one ledger row PER HEAD for the student, so the statement names what was
  charged (hostel fee, mess fee, caution money ...) instead of one lump.

The purposes, the root types a head may have for each and the checks on a
head ledger are the Student Journal Voucher's own, imported from there, so
the two cannot drift. Cash never moves here: money goes through Ex Student
Receipt / Refund. A head may also not be Ex-Students Receivable itself, nor
Temporary Opening — an opening is corrected by an Opening Adjustment.

A voucher may not leave a student whose dues were partly written off in
credit: the Opening Adjustment's rule and its query. A credit is checked on
submit, a debit when it is cancelled, both under a lock on the student.

Cancel-cascade in both directions reuses ``utils.on_journal_entry_cancel``
(doctype-agnostic); ``require_cancel_right`` keeps a cancel that arrives
through the journal entry to those allowed to cancel the voucher.

Bulk Create (the same ledgers and amounts for many students) and Upload
Sheet (a column per ledger, a row per student) both make DRAFTS — one per
student, never submitted.
"""

import io
import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, getdate, strip_html

from dux_voucher.dux_voucher.api.backdating import enforce as enforce_posting_date
from dux_voucher.dux_voucher.api.ex_student_api import (
    _csv_rows,
    _current_outstanding,
    _match_student,
    _own_upload,
    _parse_amount,
    _records,
    _student_index,
)
from dux_voucher.dux_voucher.api.ex_student_recon import permitted_companies
from dux_voucher.dux_voucher.api.utils import (
    _get_ex_student_accounts,
    _safe_cancel,
    _submit_doc,
)
from dux_voucher.dux_voucher.doctype.ex_student_ledger_entry.ex_student_ledger_entry import (
    delete_cancelled_ledger_rows,
    posting_ledger_rows,
    require_cancel_right,
)
from dux_voucher.dux_voucher.doctype.ex_student_opening_adjustment.ex_student_opening_adjustment import (
    lock_students,
    student_facts,
    written_off_advance,
)
from dux_voucher.dux_voucher.doctype.student_journal_voucher.student_journal_voucher import (
    ALLOWED_ROOT_TYPES,
    CONCESSION,
    CREDIT_PURPOSES,
    FEE_CHARGED,
    FINE,
    MONEY_ACCOUNT_TYPES,
    OTHER_CREDIT,
    OTHER_DEBIT,
    _account_meta,
    _check_postable,
    _control_account_or_none,
    _indian_fy_bounds,
    _money,
)


DOCTYPE = "Ex Student Journal Voucher"

# The Student Journal Voucher's purposes, without its two transfers.
PURPOSES = (FEE_CHARGED, FINE, CONCESSION, OTHER_DEBIT, OTHER_CREDIT)

# Columns of an uploaded sheet that say who the row is for, and the one
# that carries a narration. Every other column is a ledger.
STUDENT_COLUMNS = ("ex_student", "student_id", "student_name")
REMARKS_COLUMN = "remarks"

# A workbook formatted to the bottom carries a million empty rows: reading
# stops after this many blank ones in a row. And nobody charges more
# students than this in one upload — a longer sheet is refused, not cut.
SHEET_END_BLANK_ROWS = 1000
MAX_SHEET_ROWS = 20000


class ExStudentJournalVoucher(Document):

    # ── Lifecycle ────────────────────────────────────────────────────

    def insert(self, *args, **kwargs):
        """Clear the cancelled journal an amendment inherits before
        Frappe's link check refuses it (same as Ex Student Refund)."""
        if self.amended_from:
            self.backend_je = None
            self.is_posted = 0
        return super().insert(*args, **kwargs)

    def validate(self):
        self._validate_basic()
        receivable, opening = _get_ex_student_accounts(self.company)
        self.control_account = receivable
        self._validate_student()
        self._validate_heads(receivable, opening)
        self._snapshot_balance()

    def before_submit(self):
        # One posting at a time per student, so the write-off check below
        # reads what the last one committed.
        lock_students([self.ex_student])
        if self.student_side == "Cr":
            self._refuse_written_off_advance(_("This voucher"))

    def on_submit(self):
        sign = 1 if self.student_side == "Dr" else -1
        balance_before = _current_outstanding(self.ex_student)
        balance_after = balance_before + sign * flt(self.total_amount)

        je_name = self._create_journal_entry()
        self._insert_ledger_entries()

        self.db_set("backend_je", je_name, update_modified=False)
        self.db_set("is_posted", 1, update_modified=False)
        self.db_set("balance_before", balance_before, update_modified=False)
        self.db_set("balance_after", balance_after, update_modified=False)

        student = frappe.get_doc("Ex Student", self.ex_student)
        student.recompute_opening_balance()

    def before_cancel(self):
        # also when the cancel starts from its journal entry
        require_cancel_right(self)
        lock_students([self.ex_student])
        if self.student_side == "Dr":
            self._refuse_written_off_advance(_("Cancelling this voucher"))

    def on_cancel(self):
        if self.backend_je:
            _safe_cancel("Journal Entry", self.backend_je)

        frappe.db.sql(
            """
            UPDATE `tabEx Student Ledger Entry`
            SET is_cancelled = 1
            WHERE voucher_type = %s AND voucher_no = %s
            """,
            (self.doctype, self.name),
        )

        self.db_set("is_posted", 0, update_modified=False)

        if self.ex_student and frappe.db.exists("Ex Student", self.ex_student):
            student = frappe.get_doc("Ex Student", self.ex_student)
            student.recompute_opening_balance()

    def on_trash(self):
        # Frappe deletes only a cancelled voucher; its cancelled rows go with it.
        delete_cancelled_ledger_rows(self)

    # ── Validation ───────────────────────────────────────────────────

    @property
    def student_side(self):
        return "Cr" if self.purpose in CREDIT_PURPOSES else "Dr"

    def _validate_basic(self):
        if self.purpose not in PURPOSES:
            frappe.throw(_("Select a valid Purpose."))
        if not self.company:
            frappe.throw(_("Company is required."))
        if not self.posting_date:
            frappe.throw(_("Posting Date is required."))
        if not self.ex_student:
            frappe.throw(_("Ex Student is required."))

    def _validate_student(self):
        st = frappe.db.get_value(
            "Ex Student", self.ex_student, ["company", "is_disabled", "student_name"], as_dict=True)
        if not st:
            frappe.throw(_("Ex Student {0} does not exist.").format(self.ex_student))
        if st.company != self.company:
            frappe.throw(_("Ex Student {0} ({1}) belongs to {2}, not {3}.")
                         .format(st.student_name or self.ex_student, self.ex_student,
                                 st.company, self.company))
        if cint(st.is_disabled):
            frappe.throw(_("Ex Student {0} is disabled.").format(st.student_name or self.ex_student))

    def _validate_heads(self, receivable, opening):
        if not self.heads:
            frappe.throw(_("Add at least one ledger row."))
        student_ledger = _control_account_or_none(self.company)
        total = 0.0
        for row in self.heads:
            if not row.account:
                frappe.throw(_("Row {0}: Ledger is required.").format(row.idx))
            # To the paisa, so the journal's two sides cannot differ by one.
            row.amount = flt(row.amount, row.precision("amount"))
            if row.amount <= 0:
                frappe.throw(_("Row {0}: Amount must be greater than zero.").format(row.idx))
            check_head(_account_meta(row.account), self.company, self.purpose,
                       receivable, opening, _("Row {0}").format(row.idx), student_ledger)
            total += row.amount
        self.total_amount = flt(total, self.precision("total_amount"))

    def _snapshot_balance(self):
        """What the student owes before and after this voucher (positive =
        owes, as on Ex Student Receipt). Read again in ``on_submit``, so the
        printed figures are the ones true at posting time."""
        before = _current_outstanding(self.ex_student)
        sign = 1 if self.student_side == "Dr" else -1
        self.balance_before = flt(before)
        self.balance_after = flt(before + sign * flt(self.total_amount))

    def _refuse_written_off_advance(self, doing):
        """Taking this amount off what the student owes — a credit being
        posted, or a debit being cancelled — must not leave them in credit
        while part of their dues was written off: the write-off would
        become an advance that could be refunded. The Opening Adjustment's
        rule, read under the same lock."""
        facts = student_facts(self.company, [self.ex_student], locking=True).get(self.ex_student, {})
        advance = written_off_advance(facts, -flt(self.total_amount))
        if advance:
            frappe.throw(_(
                "{0} would leave {1} with an advance of {2}, but {3} of their dues was "
                "written off. Cancel or amend the write-off first, so the expense is "
                "corrected instead of becoming an advance that could be refunded.")
                .format(doing, self.student_name or self.ex_student,
                        _money(abs(advance[0]), self.company), _money(advance[1], self.company)))

    # ── Posting ──────────────────────────────────────────────────────

    def _create_journal_entry(self):
        """One journal: the total on Ex-Students Receivable on the student's
        side, with no party (an ex-student is not one), and one line per
        head on the other side."""
        receivable, _opening = _get_ex_student_accounts(self.company)
        amount = flt(self.total_amount)
        side = self.student_side
        other = "Cr" if side == "Dr" else "Dr"

        je = frappe.new_doc("Journal Entry")
        # No money movement — a plain Journal Entry, like the write-off.
        je.voucher_type = "Journal Entry"
        je.company = self.company
        je.posting_date = self.posting_date
        je.user_remark = self.narration()
        je.custom_source_voucher_doctype = self.doctype
        je.custom_source_voucher = self.name

        # Neither side of the entry carries a party: the receivable is shared
        # by every ex-student, and a fee ledger by every student charged. So
        # each line says whose it is, and each ledger can be read by student.
        who = "{0} ({1})".format(self.student_name or self.ex_student, self.ex_student)
        je.append("accounts", {
            "account": receivable,
            "debit_in_account_currency": amount if side == "Dr" else 0,
            "credit_in_account_currency": amount if side == "Cr" else 0,
            "user_remark": who,
        })
        for row in self.heads:
            je.append("accounts", {
                "account": row.account,
                "debit_in_account_currency": flt(row.amount) if other == "Dr" else 0,
                "credit_in_account_currency": flt(row.amount) if other == "Cr" else 0,
                "user_remark": head_line_remark(who, row.remarks),
            })
        _submit_doc(je)
        return je.name

    def _insert_ledger_entries(self):
        """One row per head, so the student's statement shows each of them.
        Together they equal the journal's line on Ex-Students Receivable."""
        side = self.student_side
        with posting_ledger_rows(self):
            for row in self.heads:
                ledger = frappe.new_doc("Ex Student Ledger Entry")
                ledger.ex_student = self.ex_student
                ledger.company = self.company
                ledger.posting_date = self.posting_date
                ledger.debit = flt(row.amount) if side == "Dr" else 0
                ledger.credit = flt(row.amount) if side == "Cr" else 0
                ledger.voucher_type = self.doctype
                ledger.voucher_no = self.name
                ledger.remarks = ledger_row_remarks(self.purpose, row.account, row.remarks)
                ledger.is_cancelled = 0
                ledger.insert(ignore_permissions=True)

    def narration(self):
        if (self.remarks or "").strip():
            return self.remarks.strip()
        who = self.student_name or self.ex_student
        heads = ", ".join(ledger_label(r.account) for r in (self.heads or []))
        if self.purpose == FEE_CHARGED:
            return _("Fee charged to {0} — {1}").format(who, heads)
        if self.purpose == FINE:
            return _("Fine debited to {0} — {1}").format(who, heads)
        if self.purpose == CONCESSION:
            return _("Fee concession to {0} — {1}").format(who, heads)
        return _("Ex-student journal — {0} — {1}").format(who, heads)


# =====================================================================
# Helpers
# =====================================================================

def ledger_label(account):
    """A ledger's name without its `` - ABBR`` company suffix (pure)."""
    return (account or "").rsplit(" - ", 1)[0]


def head_line_remark(who, row_remarks=None):
    """What a head's line of the journal says (pure): the student, then the
    row's own remark — so the fee ledger's statement names each student."""
    extra = (row_remarks or "").strip()
    return "{0} — {1}".format(who, extra) if extra else who


def ledger_row_remarks(purpose, account, row_remarks=None):
    """What a student's ledger row says for one head (pure): the purpose and
    the ledger — "Fee Charged: Hostel Fee A/c" — then the row's own remark."""
    text = "{0}: {1}".format(purpose, ledger_label(account))
    extra = (row_remarks or "").strip()
    return "{0} — {1}".format(text, extra) if extra else text


def check_head(meta, company, purpose, receivable, opening, label, student_ledger=None):
    """Throw unless this ledger may sit on the other side of the entry.

    ``meta`` is the ledger's Account row (``_account_meta``); nothing is
    read here. The Student Journal Voucher's own checks — same company, a
    ledger not a group, not disabled, no Receivable / Payable, no real Bank
    or Cash, the root types the purpose takes — plus the two ledgers this
    module itself posts to, and ``student_ledger``: the new students'
    ledger of the company, where every line must name its student (the
    Journal Entry would be refused at submit; say so on the draft).
    """
    if meta.company != company:
        frappe.throw(_("{0}: Ledger {1} belongs to {2}, not {3}.")
                     .format(label, meta.name, meta.company, company))
    if meta.account_type in MONEY_ACCOUNT_TYPES and meta.root_type == "Asset":
        # _check_postable's own rule, said first so that it names the
        # vouchers an ex-student's money goes through, not a new student's.
        frappe.throw(_(
            "{0}: {1} is a {2} account. Money received or paid goes through "
            "Ex Student Receipt / Refund; this voucher only moves amounts "
            "between ledgers.").format(label, meta.name, meta.account_type))
    _check_postable(meta, label)
    if meta.name == receivable:
        frappe.throw(_("{0}: {1} is the ex-students' ledger itself — choose the "
                       "ledger on the other side of the entry.").format(label, meta.name))
    if meta.name == opening:
        frappe.throw(_("{0}: {1} is where opening balances are posted. To change a "
                       "student's opening, use an Ex Student Opening Adjustment.")
                     .format(label, meta.name))
    if student_ledger and meta.name == student_ledger:
        frappe.throw(_("{0}: {1} is the new students' ledger — every entry on it must "
                       "name its student, and an ex-student is not one. Use a Student "
                       "Journal Voucher for that student instead.").format(label, meta.name))
    allowed = ALLOWED_ROOT_TYPES.get(purpose)
    if allowed and meta.root_type not in allowed:
        frappe.throw(_("{0}: a {1} entry takes {2} ledgers; {3} is {4}.")
                     .format(label, purpose, _(" / ").join(allowed), meta.name, meta.root_type))


def head_problem(meta, company, purpose, receivable, opening, student_ledger=None):
    """Why :func:`check_head` refuses this ledger, as plain text, or ``None``
    when it may be used. For a sheet's column headers, where every refusal
    is listed instead of the first one being thrown."""
    label = _("Ledger")
    try:
        check_head(meta, company, purpose, receivable, opening, label, student_ledger)
    except frappe.ValidationError as e:
        frappe.clear_last_message()
        text = strip_html(str(e))
        prefix = label + ": "
        return text[len(prefix):] if text.startswith(prefix) else text
    return None


def _require_company_access(company):
    """Ex-student balances are one company's money: a user limited to some
    institutes by Company User Permissions works only in those (the rule
    the Ex Student Reconciliation reads by)."""
    allowed = permitted_companies()
    if company and allowed is not None and company not in allowed:
        frappe.throw(_("You do not have access to {0}.").format(company), frappe.PermissionError)


def get_balances(ex_students):
    """``{ex_student: what they owe}`` for many students — one grouped
    query. Positive = owes (Dr), negative = an advance (Cr); a student with
    no rows is left out."""
    names = tuple({s for s in (ex_students or []) if s})
    if not names:
        return {}
    return {s: flt(v) for s, v in frappe.db.sql(
        """
        SELECT ex_student, SUM(debit - credit)
        FROM `tabEx Student Ledger Entry`
        WHERE ex_student IN %s AND is_cancelled = 0
        GROUP BY ex_student
        """, (names,))}


# =====================================================================
# Form helpers
# =====================================================================

@frappe.whitelist()
def get_context(company, ex_student=None):
    """What the form shows before posting: the ledger the student's side
    posts to, the two ledgers a head may not be, and what the student owes
    now (positive = owes)."""
    frappe.has_permission(DOCTYPE, "read", throw=True)
    _require_company_access(company)
    out = {"account": None, "opening_account": None, "balance": None}
    if company:
        try:
            out["account"], out["opening_account"] = _get_ex_student_accounts(company)
        except frappe.ValidationError as e:
            frappe.clear_last_message()
            out["account_error"] = strip_html(str(e))
    if company and ex_student and frappe.db.get_value("Ex Student", ex_student, "company") == company:
        out["balance"] = _current_outstanding(ex_student)
    return out


# =====================================================================
# Bulk creation — one voucher per student, created as drafts
# =====================================================================

def _parse(params):
    p = frappe._dict(json.loads(params) if isinstance(params, str) else (params or {}))
    if p.purpose not in PURPOSES:
        frappe.throw(_("Select a valid Purpose."))
    if not p.company:
        frappe.throw(_("Company is required."))
    p.heads = [frappe._dict(h) for h in (p.heads or []) if h.get("account") and flt(h.get("amount")) > 0]
    return p


def _check_heads(heads, company, purpose):
    """The same ledgers go on every voucher of a bulk run, so a wrong one is
    refused once, before anything is listed or created."""
    if not heads:
        frappe.throw(_("Add at least one ledger row."))
    receivable, opening = _get_ex_student_accounts(company)
    student_ledger = _control_account_or_none(company)
    for i, h in enumerate(heads, start=1):
        check_head(_account_meta(h.account), company, purpose, receivable, opening,
                   _("Row {0}").format(i), student_ledger)


def _check_posting_date(posting_date):
    """Every draft of a run carries the same date, so the Backdating Policy
    would refuse them all alike — once per student. Ask it here instead,
    as each draft's own ``validate`` will, and say so once."""
    enforce_posting_date(frappe._dict(
        doctype=DOCTYPE, posting_date=posting_date or getdate(), amended_from=None))


def _already_has(company, purpose, posting_date, skip_existing=1):
    """``{ex_student: why}`` for the students a run leaves out.

    A draft of the same purpose is always a duplicate (a second click
    before the first run was submitted — drafts do not move the balance, so
    nothing else would catch it). Submitted ones in the same financial year
    (Apr–Mar) as the posting date are left out too unless the operator
    unticks the box, so a second run cannot charge the hostel fee twice.
    """
    out = {}
    if cint(skip_existing):
        fy_start, fy_end = _indian_fy_bounds(posting_date or getdate())
        for s in frappe.get_all(
                DOCTYPE,
                filters={"company": company, "purpose": purpose, "docstatus": 1,
                         "posting_date": ["between", [fy_start, fy_end]]},
                pluck="ex_student", limit_page_length=0):
            out[s] = _("Already has a {0} voucher this year").format(purpose)
    for s in frappe.get_all(
            DOCTYPE, filters={"company": company, "purpose": purpose, "docstatus": 0},
            pluck="ex_student", limit_page_length=0):
        out[s] = _("Already has a draft {0} voucher").format(purpose)
    return out


def _create_draft(company, posting_date, purpose, ex_student, heads, remarks=None):
    """Insert one DRAFT voucher in a savepoint of its own: ``(doc, None)``,
    or ``(None, why)`` for a student that fails validation — the others
    still go in. Inserted with the caller's own permissions."""
    doc = frappe.new_doc(DOCTYPE)
    doc.update({
        "company": company,
        "posting_date": posting_date or getdate(),
        "purpose": purpose,
        "ex_student": ex_student,
        "remarks": remarks,
    })
    for h in heads:
        doc.append("heads", {"account": h["account"], "amount": flt(h["amount"]),
                             "remarks": h.get("remarks")})
    try:
        frappe.db.savepoint("esj_bulk")
        doc.insert()
        return doc, None
    except Exception as e:
        frappe.db.rollback(save_point="esj_bulk")
        frappe.clear_last_message()
        return None, strip_html(str(e))


@frappe.whitelist()
def bulk_preview(params):
    """Which ex-students a bulk run would create vouchers for, and for how
    much: the company's enabled students (optionally those whose course
    contains the text given, or exactly the ones ticked), each with what
    they owe now. Every voucher of a run carries the same ledgers and
    amounts; see :func:`_already_has` for who is left out.
    """
    frappe.has_permission(DOCTYPE, "create", throw=True)
    p = _parse(params)
    _require_company_access(p.company)
    _check_heads(p.heads, p.company, p.purpose)
    _check_posting_date(p.posting_date)

    filters = {"company": p.company, "is_disabled": 0}
    if (p.course or "").strip():
        filters["course"] = ["like", "%{0}%".format(p.course.strip())]
    # An explicit selection (the ticks in the Bulk Create preview) restricts
    # the run — and an empty selection means nobody, never "everybody".
    if p.get("students") is not None:
        if not p.students:
            return {"rows": [], "eligible": 0, "total": 0.0}
        filters["name"] = ["in", list(p.students)]
    # get_list, not get_all: a user limited to one institute sees only its students
    students = frappe.get_list("Ex Student", filters=filters,
                               fields=["name", "student_name", "student_id", "course"],
                               order_by="student_name asc", limit_page_length=0)
    balances = get_balances([s.name for s in students])
    existing = _already_has(p.company, p.purpose, p.posting_date, p.get("skip_existing", 1))

    heads_total = flt(sum(flt(h.amount) for h in p.heads))
    rows = []
    for s in students:
        bal = flt(balances.get(s.name))
        row = {"ex_student": s.name, "student_name": s.student_name, "student_id": s.student_id,
               "course": s.course, "balance": bal, "in_credit": 1 if bal < -0.005 else 0,
               "amount": heads_total, "ok": 1, "note": ""}
        if s.name in existing:
            row.update(ok=0, note=existing[s.name])
        rows.append(row)
    return {"rows": rows, "eligible": sum(r["ok"] for r in rows),
            "total": flt(sum(r["amount"] for r in rows if r["ok"]))}


@frappe.whitelist()
def bulk_create(params):
    """Create one DRAFT voucher per eligible student from :func:`bulk_preview`.

    Drafts, not submitted vouchers: each one is reviewed (or bulk-submitted
    from the list view, which runs in the background for large batches) so
    a wrong ledger or amount is caught before anything posts. A student
    that fails validation is reported and skipped; the rest still go in.
    """
    frappe.has_permission(DOCTYPE, "create", throw=True)
    p = _parse(params)
    if p.get("students") is not None and not p.students:
        frappe.throw(_("No students are selected."))
    preview = bulk_preview(params)
    created, failed = [], []
    for r in preview["rows"]:
        if not r["ok"]:
            continue
        doc, error = _create_draft(p.company, p.posting_date, p.purpose, r["ex_student"],
                                   p.heads, p.remarks)
        if doc:
            created.append({"name": doc.name, "ex_student": r["ex_student"],
                            "student_name": r["student_name"], "amount": doc.total_amount})
        else:
            failed.append({"ex_student": r["ex_student"], "student_name": r["student_name"],
                           "error": error})
    return {"created": created, "failed": failed}


# =====================================================================
# Upload from a sheet — a row per student, a column per ledger
# =====================================================================

def _cell_text(value):
    """A worksheet cell as the text a CSV would carry (pure). A whole number
    Excel hands over as 1200.0 reads "1200", so a Student ID typed as a
    number still matches and an amount still parses."""
    if value is None:
        return ""
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else repr(value)
    return str(value).strip()


def _text_rows(table):
    """A worksheet's rows as ``_csv_rows`` gives delimited text (pure):
    every cell as text, blank rows dropped, header row first."""
    rows = [[_cell_text(c) for c in line] for line in (table or [])]
    return [r for r in rows if any(r)]


def _xlsx_table(content):
    """The non-blank rows of an .xlsx workbook's first sheet, as cell values
    — what a formula last worked out to, not the formula."""
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception:
        frappe.throw(_("That file could not be opened as an Excel workbook. "
                       "Save it as .xlsx or .csv and upload it again."))
    try:
        table, blank_run = [], 0
        for line in wb.worksheets[0].iter_rows(values_only=True):
            if not any(_cell_text(c) for c in line):
                blank_run += 1
                if blank_run >= SHEET_END_BLANK_ROWS:
                    break
                continue
            blank_run = 0
            table.append(list(line))
            if len(table) > MAX_SHEET_ROWS:
                frappe.throw(_("The sheet has more than {0} rows. Split it and upload the parts.")
                             .format(MAX_SHEET_ROWS))
        return table
    finally:
        wb.close()


def _read_sheet(file_url):
    """The non-blank rows, header first, of the sheet the caller has just
    uploaded (``_own_upload``: never another user's file, an old one, or
    one attached to a document). Delimited text goes through the reader the
    other Ex Student imports use; an .xlsx gives its first sheet. The file
    is only read: it stays the caller's own private upload."""
    _row, file_doc = _own_upload(file_url)
    name = (file_doc.file_name or file_url or "").lower()
    content = file_doc.get_content()
    if name.endswith(".xlsx"):
        if not isinstance(content, bytes):
            frappe.throw(_("That file is not an Excel workbook. "
                           "Save it as .xlsx or .csv and upload it again."))
        return _text_rows(_xlsx_table(content))
    if name.endswith((".xls", ".xlsm", ".xlsb", ".ods")):
        frappe.throw(_("Save the sheet as .xlsx or .csv and upload it again."))
    if isinstance(content, bytes):
        content = content.decode("utf-8-sig", errors="replace")
    return _csv_rows(content)


def _column_kind(header):
    """What a column of the sheet is, from its header (pure): one of
    ``STUDENT_COLUMNS``, ``remarks``, ``"ledger"`` for anything else, or
    ``None`` for a column with no header. "Student ID" reads as
    ``student_id``."""
    key = "_".join((header or "").split()).lower()
    if not key:
        return None
    if key in STUDENT_COLUMNS or key == REMARKS_COLUMN:
        return key
    return "ledger"


def _repeated_headers(header_row):
    """The headers that label more than one column (pure). The rows are
    keyed by header, so of two columns with one name only the last would
    be read, and its amounts alone would reach the voucher."""
    seen, repeated = set(), []
    for header in header_row or []:
        kind = _column_kind(header)
        if kind is None:
            continue
        key = header.strip().lower() if kind == "ledger" else kind
        if key in seen and key not in repeated:
            repeated.append(key)
        seen.add(key)
    return repeated


def _ledger_headers(header_row):
    """The sheet's ledger columns, in its own order, as the rows are keyed:
    lower-cased, each once (pure)."""
    headers = []
    for header in header_row or []:
        key = (header or "").strip().lower()
        if _column_kind(header) == "ledger" and key not in headers:
            headers.append(key)
    return headers


def _split_rows(records):
    """Each of a sheet's records as ``(who, cells)`` (pure): the student
    and remarks columns under their own names, and the cell under each
    ledger header."""
    rows = []
    for record in records:
        who, cells = {}, {}
        for header, value in record.items():
            kind = _column_kind(header)
            if kind == "ledger":
                cells[header] = value
            elif kind:
                who[kind] = value
        rows.append((who, cells))
    return rows


def _ledger_index(accounts):
    """Lookup tables for matching column headers to a company's accounts,
    by full name and by name without the number and suffix (pure)."""
    index = {"name": {}, "account_name": {}}
    for a in accounts:
        for key in index:
            value = " ".join((a.get(key) or "").split()).lower()
            if value:
                index[key].setdefault(value, []).append(a)
    return index


def _resolve_ledger(header, index):
    """``(account, error)`` for a column header (pure). The header is the
    ledger written in full ("Mess Fees - ABC") or without the suffix ("Mess
    Fees"), in any case — and it must name exactly one account. Where a
    group and a ledger share the name, the ledger is meant."""
    wanted = " ".join((header or "").split()).lower()
    for key in ("name", "account_name"):
        found = index[key].get(wanted, [])
        found = [a for a in found if not cint(a.get("is_group"))] or found
        if len(found) == 1:
            return found[0], None
        if found:
            return None, _("matches {0} ledgers ({1}); write the full name").format(
                len(found), ", ".join(sorted(a["name"] for a in found)))
    return None, _("no ledger of this company has that name")


def _ledger_columns(headers, accounts, company, purpose, receivable, opening, student_ledger=None):
    """``(columns, bad_headers)`` (no DB): ``columns`` is ``[(header,
    account)]`` for the sheet's ledger headers; ``bad_headers`` lists every
    header that names no single ledger, repeats another column's ledger, or
    names one the purpose cannot take — ``[{header, reason}]``."""
    index = _ledger_index(accounts)
    columns, bad, used = [], [], {}
    for header in headers:
        account, reason = _resolve_ledger(header, index)
        if account and account["name"] in used:
            reason = _('the same ledger as column "{0}"').format(used[account["name"]])
        if account and not reason:
            reason = head_problem(frappe._dict(account), company, purpose, receivable, opening,
                                  student_ledger)
        if reason:
            bad.append({"header": header, "reason": reason})
        else:
            used[account["name"]] = header
            columns.append((header, account["name"]))
    return columns, bad


def _row_heads(cells, columns):
    """``(heads, error)`` for one row of the sheet (pure): a head for every
    ledger column with an amount in it. Blank and zero cells are left out;
    a cell that is not an amount refuses the row."""
    heads = []
    for header, account in columns:
        value, err = _parse_amount(cells.get(header))
        if err:
            return None, _("{0}: {1}").format(header, err)
        if value:
            heads.append({"account": account, "amount": value})
    if not heads:
        return None, _("no amounts on this row")
    return heads, None


def _typed_student(who):
    """How the sheet names the student of a row, for the result lists (pure)."""
    return " / ".join(v.strip() for v in (who.get(k) or "" for k in STUDENT_COLUMNS) if v.strip())


@frappe.whitelist()
def import_from_sheet(file_url, company, posting_date, purpose, remarks=None, skip_existing=1):
    """Create one DRAFT voucher per student row of an uploaded sheet — for
    when the amounts differ from student to student.

    The sheet is delimited text or an .xlsx (its first sheet), with a
    header row:

    * ``ex_student`` or ``student_id`` or ``student_name`` says who the row
      is for (matched as the opening corrections are: exactly one enabled
      student of the company, nobody is created);
    * ``remarks`` (optional) is that voucher's narration, in place of
      ``remarks`` given here;
    * EVERY OTHER column is a ledger, its header the ledger's name with or
      without the `` - ABBR`` suffix. A cell with an amount becomes a row
      of the voucher; blank and zero cells are left out.

    If any header names no single ledger, or one the purpose cannot take,
    NOTHING is created and the headers come back in ``bad_headers``.
    Otherwise a row whose student is not found or ambiguous, that has no
    amounts, repeats a student, or whose student already has a voucher
    (:func:`_already_has`) is listed in ``skipped``; the rest become
    drafts, and one that fails validation is listed in ``failed``.

    Returns ``{created, skipped, failed, bad_headers, total}``.
    """
    frappe.has_permission(DOCTYPE, "create", throw=True)
    if purpose not in PURPOSES:
        frappe.throw(_("Select a valid Purpose."))
    if not company:
        frappe.throw(_("Company is required."))
    if not file_url:
        frappe.throw(_("Attach the sheet first."))
    _require_company_access(company)
    receivable, opening = _get_ex_student_accounts(company)
    _check_posting_date(posting_date)

    table = _read_sheet(file_url)
    if len(table) < 2:
        frappe.throw(_("The sheet has no data rows."))
    if len([h for h in table[0] if (h or "").strip()]) < 2:
        # e.g. tab-separated text whose amounts carry commas: the reader
        # takes the comma for the separator and finds one long header
        frappe.throw(_("The columns of that file could not be told apart. Save the sheet "
                       "as .xlsx, or as a comma-separated .csv, and upload it again."))
    headers, rows = _ledger_headers(table[0]), _split_rows(_records(table))
    if not any(_column_kind(h) in STUDENT_COLUMNS for h in table[0]):
        frappe.throw(_("The sheet needs a column named ex_student, student_id or student_name."))
    if not headers:
        frappe.throw(_("The sheet has no ledger columns. Add a column for each ledger, "
                       "with the ledger's name as its header."))

    out = {"created": [], "skipped": [], "failed": [], "bad_headers": [], "total": 0.0}
    out["bad_headers"] = [{"header": h, "reason": _("more than one column has this header")}
                          for h in _repeated_headers(table[0])]
    accounts = frappe.get_all(
        "Account", filters={"company": company},
        fields=["name", "account_name", "company", "is_group", "disabled", "account_type", "root_type"],
        limit_page_length=0)
    columns, bad_ledgers = _ledger_columns(headers, accounts, company, purpose, receivable, opening,
                                           _control_account_or_none(company))
    out["bad_headers"] += bad_ledgers
    if out["bad_headers"]:
        return out

    # get_list, not get_all: a user limited to one institute sees only its students
    students = frappe.get_list("Ex Student", filters={"company": company},
                               fields=["name", "student_name", "student_id", "is_disabled"],
                               limit_page_length=0)
    index = _student_index(students)
    names = {s.name: s.student_name for s in students}
    existing = _already_has(company, purpose, posting_date, skip_existing)

    seen = {}
    for line, (who, cells) in enumerate(rows, start=2):  # row 1 = header
        ex_student, err = _match_student(who, index)
        heads = None
        if not err:
            heads, err = _row_heads(cells, columns)
        if not err and ex_student in seen:
            err = _("already on row {0} of this sheet").format(seen[ex_student])
        if not err and ex_student in existing:
            err = existing[ex_student]
        if err:
            out["skipped"].append({"row": line, "student": _typed_student(who),
                                   "ex_student": ex_student, "student_name": names.get(ex_student),
                                   "reason": err})
            continue
        seen[ex_student] = line
        doc, error = _create_draft(company, posting_date, purpose, ex_student, heads,
                                   (who.get(REMARKS_COLUMN) or "").strip() or remarks)
        if doc:
            out["created"].append({"row": line, "name": doc.name, "ex_student": ex_student,
                                   "student_name": names.get(ex_student), "amount": doc.total_amount})
            out["total"] = flt(out["total"] + flt(doc.total_amount))
        else:
            out["failed"].append({"row": line, "ex_student": ex_student,
                                  "student_name": names.get(ex_student), "error": error})
    return out
