"""Closing an Inter-Company Transfer the other company has already booked by hand.

A transfer is two entries: the company that raises it posts its own side on
submit, and the other company posts the mirror when its accountant confirms.
In practice the other company often books the money straight from its bank
statement, with a Receipt or Payment Voucher against its own branch ledger,
and never opens the transfer. The transfer then sits at Pending Review for
good, and confirming it later would book the same money a second time.

This module lets such a transfer be closed against the entry that already
exists. Nothing is posted and nothing in either ledger changes: the transfer
records which journal entry of the other company carries its mirror, and
its status becomes Completed.

What counts as "the entry that already exists" is deliberately narrow:

  * a submitted Journal Entry of the OTHER company, not one a transfer made;
  * with a line on a ledger directly under that company's Branch & Division
    group, on the side a mirror would use (credit when they received the
    money, debit when they paid it);
  * for exactly the transfer's amount;
  * on a ledger that is not some OTHER company's;
  * and that line not already used to close another transfer.

The ledger need not be the one the settings' mapping names for the company
that raised the transfer. Companies book the same counterparty on a
differently named ledger than the mapping holds, and that mismatch is the
usual reason the transfer was never confirmed. What is refused is a ledger
the mapping gives to a different company: an entry there of the same amount
is that company's money, however close the date.
"""

import json
from collections import Counter, defaultdict

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate
from frappe.utils.caching import request_cache

ICT = "Inter-Company Transfer"
FIELD = "hand_booked_je"
DEFAULT_DAYS = 7
MAX_PAIRS = 500


def field_ready():
    """The column exists. Code can be pulled before ``bench migrate`` has
    run; nothing here may break a Journal Entry cancel in that window."""
    return frappe.db.has_column(ICT, FIELD)


def other_company(transfer):
    return (transfer.get("paid_to_company") if transfer.get("transfer_type") == "Payment"
            else transfer.get("received_from_company"))


def mirror_side(transfer_type):
    """The side of its own branch ledger the other company uses: it credits
    the ledger for money it received (our Payment), debits it for money it
    paid (our Receipt)."""
    return "credit" if transfer_type == "Payment" else "debit"


def _branch_group():
    return (frappe.db.get_single_value("Inter-Company Transfer Settings", "branch_group_name")
            or "Branch / Divisions")


def hand_lines(company, side, from_date=None, to_date=None, journal_entry=None):
    """Journal lines of ``company`` on its branch ledgers, on one side, that
    no transfer made. Oldest first."""
    col = "ja.credit" if side == "credit" else "ja.debit"
    params = {"company": company, "group": _branch_group()}
    where = ""
    if from_date and to_date:
        params.update(d1=from_date, d2=to_date)
        where += " AND je.posting_date BETWEEN %(d1)s AND %(d2)s"
    if journal_entry:
        params["je"] = journal_entry
        where += " AND je.name = %(je)s"
    return frappe.db.sql(f"""
        SELECT je.name AS journal_entry, je.posting_date, ja.name AS line, ja.account,
               a.account_name AS ledger_name,
               {col} AS amount, je.cheque_no AS reference_no,
               je.custom_source_voucher_doctype AS source_doctype,
               je.custom_source_voucher AS source_voucher
        FROM `tabJournal Entry Account` ja
        JOIN `tabJournal Entry` je ON je.name = ja.parent
        JOIN `tabAccount` a ON a.name = ja.account
        JOIN `tabAccount` g ON g.name = a.parent_account
        WHERE je.company = %(company)s AND je.docstatus = 1
          AND g.account_name = %(group)s AND g.company = %(company)s
          AND {col} > 0
          AND COALESCE(je.custom_source_voucher_doctype, '') != 'Inter-Company Transfer'
          AND COALESCE(je.is_opening, 'No') = 'No'{where}
        ORDER BY je.posting_date, je.name, ja.idx
    """, params, as_dict=True)


@request_cache
def ledger_owners():
    """``{ledger name: the companies the settings give it to}``.

    A company listed twice in the settings owns both of its names, and one
    name can stand for several companies (a university and its offices)."""
    owners = defaultdict(set)
    for row in frappe.get_all(
            "IC Company Account Mapping",
            filters={"parent": "Inter-Company Transfer Settings"},
            fields=["company", "account_label"], limit=0):
        if row.account_label:
            owners[row.account_label.strip()].add(row.company)
    return dict(owners)


def ledger_standing(ledger_name, company):
    """Whose ledger a hand entry sits on, as far as a transfer raised by
    ``company`` is concerned:

    theirs   the settings give this ledger to that company
    unknown  the settings do not mention it (a company's own name for the
             counterparty, which the mapping never learnt)
    another  the settings give it to a different company: not this money
    """
    who = ledger_owners().get((ledger_name or "").strip())
    if not who:
        return "unknown"
    return "theirs" if company in who else "another"


def _amount_key(value):
    return round(flt(value), 2)


def claimed(journal_entries=None, exclude=None):
    """How many lines of each (journal entry, amount) transfers have already
    been closed against."""
    if not field_ready():
        return Counter()
    filters = {"docstatus": 1, FIELD: ["is", "set"]}
    if journal_entries is not None:
        if not journal_entries:
            return Counter()
        filters[FIELD] = ["in", list(journal_entries)]
    if exclude:
        filters["name"] = ["!=", exclude]
    rows = frappe.get_all(ICT, filters=filters, fields=[FIELD, "amount"], limit=0)
    return Counter((r[FIELD], _amount_key(r.amount)) for r in rows)


def _free(lines, used):
    """``lines`` less the ones already closed against, oldest dropped first."""
    left = Counter(used)
    out = []
    for line in lines:
        key = (line.journal_entry, _amount_key(line.amount))
        if left[key] > 0:
            left[key] -= 1
            continue
        out.append(line)
    return out


def matching_line(transfer, journal_entry):
    """The line of ``journal_entry`` that carries this transfer's mirror.
    Throws, saying why, when there is none."""
    other = other_company(transfer)
    je = frappe.db.get_value(
        "Journal Entry", journal_entry,
        ["name", "company", "docstatus", "custom_source_voucher_doctype"], as_dict=True)
    if not je:
        frappe.throw(_("Journal Entry {0} was not found.").format(journal_entry))
    if je.docstatus != 1:
        frappe.throw(_("Journal Entry {0} is not a submitted entry.").format(journal_entry))
    if je.company != other:
        frappe.throw(_("Journal Entry {0} belongs to {1}. The entry must be one of {2}.")
                     .format(journal_entry, je.company, other))
    if je.custom_source_voucher_doctype == ICT:
        frappe.throw(_("Journal Entry {0} was posted by a transfer. Pick the entry "
                       "{1} made by hand.").format(journal_entry, other))

    side = mirror_side(transfer.get("transfer_type"))
    lines = [l for l in hand_lines(other, side, journal_entry=journal_entry)
             if _amount_key(l.amount) == _amount_key(transfer.get("amount"))]
    if not lines:
        frappe.throw(_(
            "Journal Entry {0} has no {1} of {2} on a ledger under {3} in {4}, so it "
            "is not the other side of this transfer.").format(
                journal_entry, _("credit") if side == "credit" else _("debit"),
                frappe.format_value(flt(transfer.get("amount")), {"fieldtype": "Currency"}),
                _branch_group(), other))

    company = transfer.get("company")
    mine = [l for l in lines if ledger_standing(l.ledger_name, company) != "another"]
    if not mine:
        frappe.throw(_(
            "Journal Entry {0} has that amount on {1}, which the Inter-Company Transfer "
            "Settings keep for another company. It is not an entry for {2}.").format(
                journal_entry, lines[0].account, company))

    mine = _free(mine, claimed([journal_entry], exclude=transfer.get("name")))
    if not mine:
        frappe.throw(_("Journal Entry {0} has already been used to close another "
                       "transfer of the same amount.").format(journal_entry))
    line = frappe._dict(mine[0])
    line.standing = ledger_standing(line.ledger_name, company)
    return line


def pair_up(transfers, days=DEFAULT_DAYS):
    """Pair each pending transfer with a hand-booked line of the other
    company: same amount, the nearest date within ``days``, and each line
    for one transfer only. Returns ``{transfer name: line or None}``.

    An entry on a ledger the settings give to a different company is never
    offered: round amounts coincide, and two colleges paying the same sum on
    the same day is ordinary. Between two candidates equally near, the one
    on the ledger the settings name for this company is preferred.

    Two transfers of one amount on one day are interchangeable in money, so
    the pairing only has to be one to one and repeatable: transfers are
    taken oldest first, and ties go to the earlier journal entry."""
    days = max(0, cint(days))
    out = {t["name"]: None for t in transfers}
    groups = defaultdict(list)
    for t in transfers:
        other = other_company(t)
        if other:
            groups[(other, mirror_side(t["transfer_type"]))].append(t)

    for (other, side), group in groups.items():
        dates = [getdate(t["transaction_date"]) for t in group]
        lines = hand_lines(other, side, add_days(min(dates), -days), add_days(max(dates), days))
        lines = _free(lines, claimed({l.journal_entry for l in lines}))
        by_amount = defaultdict(list)
        for line in lines:
            by_amount[_amount_key(line.amount)].append(line)

        taken = set()
        for t in sorted(group, key=lambda t: (getdate(t["transaction_date"]), t["name"])):
            on = getdate(t["transaction_date"])
            near = [l for l in by_amount.get(_amount_key(t["amount"]), [])
                    if l.line not in taken and abs((getdate(l.posting_date) - on).days) <= days
                    and ledger_standing(l.ledger_name, t["company"]) != "another"]
            if not near:
                continue
            best = min(near, key=lambda l: (
                abs((getdate(l.posting_date) - on).days),
                ledger_standing(l.ledger_name, t["company"]) != "theirs",
                getdate(l.posting_date), l.journal_entry))
            taken.add(best.line)
            best = frappe._dict(best)
            best.days_apart = abs((getdate(best.posting_date) - on).days)
            best.alternatives = len(near) - 1
            best.standing = ledger_standing(best.ledger_name, t["company"])
            out[t["name"]] = best
    return out


@request_cache
def _confirm_ledger(other, company):
    """The ledger a Confirm would post to in ``other``'s books, or None when
    the settings cannot resolve one. Shown beside the ledger they used."""
    from dux_voucher.dux_voucher.doctype.inter_company_transfer.inter_company_transfer import (
        get_branch_account,
    )
    try:
        return get_branch_account(other, company)
    except Exception:
        frappe.clear_messages()
        return None


def _companies_user_acts_for():
    """Companies the user may confirm transfers for, or None for all of them
    (System Manager). The same rule the Confirm button uses."""
    if "System Manager" in frappe.get_roles():
        return None
    return {p.for_value for p in frappe.get_all(
        "User Permission", filters={"user": frappe.session.user, "allow": "Company"},
        fields=["for_value"], limit=0)}


@frappe.whitelist()
def suggestions(other_company_filter=None, transfer=None, days=DEFAULT_DAYS):
    """Pending transfers the user may act on, each with the hand-booked entry
    that looks like its other side (or none)."""
    if not field_ready():
        return []
    filters = {"docstatus": 1, "mirror_status": "Pending Review"}
    if transfer:
        filters["name"] = transfer
    pending = frappe.get_all(
        ICT, filters=filters,
        fields=["name", "transfer_type", "company", "paid_to_company", "received_from_company",
                "transaction_date", "amount", "reference_no"],
        order_by="transaction_date asc, name asc", limit=0)

    allowed = _companies_user_acts_for()
    mine = []
    for t in pending:
        other = other_company(t)
        if not other or (other_company_filter and other != other_company_filter):
            continue
        if allowed is not None and other not in allowed:
            continue
        mine.append(t)

    pairs = pair_up(mine, days)
    out = []
    for t in mine:
        line = pairs.get(t.name)
        out.append({
            "confirm_ledger": line and _confirm_ledger(other_company(t), t.company),
            "ledger_in_settings": bool(line and line.standing == "theirs"),
            "transfer": t.name, "transfer_type": t.transfer_type, "company": t.company,
            "other_company": other_company(t), "transaction_date": t.transaction_date,
            "amount": flt(t.amount), "reference_no": t.reference_no,
            "journal_entry": line and line.journal_entry,
            "entry_date": line and line.posting_date,
            "ledger": line and line.account,
            "entry_reference": line and line.reference_no,
            "source_doctype": line and line.source_doctype,
            "source_voucher": line and line.source_voucher,
            "days_apart": line and line.days_apart,
            "alternatives": line and line.alternatives,
        })
    return out


@frappe.whitelist()
def close_many(pairs):
    """Close several transfers, each against the journal entry given for it.
    Every pair goes through the same checks as a single close; one that
    fails is reported and leaves the others closed."""
    if isinstance(pairs, str):
        pairs = json.loads(pairs)
    pairs = pairs or []
    if len(pairs) > MAX_PAIRS:
        frappe.throw(_("At most {0} transfers can be closed in one go.").format(MAX_PAIRS))

    closed, failed = [], []
    for i, pair in enumerate(pairs):
        name, je = (pair or {}).get("transfer"), (pair or {}).get("journal_entry")
        point = f"ict_close_{i}"
        frappe.db.savepoint(point)
        try:
            if not name or not je:
                frappe.throw(_("A transfer and a journal entry are both needed."))
            frappe.get_doc(ICT, name).close_as_booked_by_hand(je)
            closed.append(name)
        except Exception as e:
            frappe.db.rollback(save_point=point)
            failed.append({"transfer": name, "reason": frappe.utils.strip_html(str(e))})
            frappe.clear_messages()
    return {"closed": closed, "failed": failed}


def reopen_for_cancelled_entry(journal_entry):
    """A hand-booked entry a transfer was closed against has been cancelled:
    that transfer is pending again. Called for every Journal Entry cancel,
    so it does one indexed lookup and nothing else when there is no such
    transfer."""
    if not field_ready():
        return
    for name in frappe.get_all(ICT, filters={FIELD: journal_entry, "docstatus": 1}, pluck="name"):
        frappe.db.set_value(ICT, name, {FIELD: None, "mirror_status": "Pending Review"})
        frappe.get_doc(ICT, name).add_comment(
            "Info", _("Pending again: {0}, the entry this transfer was closed against, "
                      "was cancelled.").format(journal_entry))
        frappe.msgprint(_("Inter-Company Transfer {0} was closed against this entry and is "
                          "pending again.").format(name), alert=True)
