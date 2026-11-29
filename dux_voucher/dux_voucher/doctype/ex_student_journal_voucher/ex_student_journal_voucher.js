/* ============================================================
   Ex Student Journal Voucher — form behaviour
   Dux Digitech · dux_voucher

   One ex-student per voucher. The form keeps three things in view
   before anything posts:
     * what the student owes now (from the student's ledger rows) and
       what that becomes after this voucher;
     * a Tally-style preview of every Dr / Cr line that will post;
     * a ledger picker narrowed to what the purpose allows (no
       Bank/Cash, no Receivable/Payable, root types per purpose, never
       Ex-Students Receivable or Temporary Opening), so a wrong ledger
       is hard to pick in the first place. The server checks all of it
       again.
   The purposes and their rules are the Student Journal Voucher's,
   without its two transfers.
   ============================================================ */

const ESJ_DOCTYPE = "Ex Student Journal Voucher";
const ESJ_METHOD = "dux_voucher.dux_voucher.doctype.ex_student_journal_voucher.ex_student_journal_voucher.";
const ESJ_CREDIT = ["Concession", "Other Credit to Student"];
const ESJ_ROOT_TYPES = {
    "Fee Charged": ["Income", "Liability"],
    "Fine / Penalty": ["Income"],
    "Concession": ["Income", "Expense"],
};
const ESJ_BLOCKED = ["Bank", "Cash", "Receivable", "Payable"];
// With a root-type filter in place Bank/Cash assets are already excluded,
// and income heads the chart types "Cash" (Student ID Card Fine …) must
// stay pickable — so only the party types are filtered out then.
const ESJ_PARTY_TYPES = ["Receivable", "Payable"];

frappe.ui.form.on(ESJ_DOCTYPE, {
    setup(frm) {
        frm.set_query("ex_student", () => ({
            filters: { company: frm.doc.company || "__none__", is_disabled: 0 },
        }));
        frm.set_query("account", "heads", () => {
            const roots = ESJ_ROOT_TYPES[frm.doc.purpose];
            const filters = {
                company: frm.doc.company || "__none__",
                is_group: 0, disabled: 0,
                account_type: ["not in", roots ? ESJ_PARTY_TYPES : ESJ_BLOCKED],
            };
            if (roots) filters.root_type = ["in", roots];
            // Never the two ledgers this module itself posts to.
            const own = frm._esj ? [frm._esj.account, frm._esj.opening_account].filter(Boolean) : [];
            if (own.length) filters.name = ["not in", own];
            return { filters };
        });
    },

    refresh(frm) {
        if (frm.doc.docstatus === 1 && frm.doc.backend_je) {
            frm.add_custom_button(__("Journal Entry"), () =>
                frappe.set_route("Form", "Journal Entry", frm.doc.backend_je), __("Open"));
        }
        if (frm.doc.ex_student && frm.doc.company) {
            frm.add_custom_button(__("Student Ledger"), () => {
                frappe.route_options = {
                    company: frm.doc.company, kind: "ex", student: frm.doc.ex_student,
                    student_label: frm.doc.student_name,
                };
                frappe.set_route("dux-student-ledger");
            }, __("Open"));
        }
        _esj_load(frm);
    },

    company(frm) {
        if (frm.doc.docstatus !== 0) return;
        frm.set_value("ex_student", null);
        if ((frm.doc.heads || []).length) {
            // Ledgers belong to the old company — they cannot carry over.
            frm.clear_table("heads");
            frm.refresh_field("heads");
        }
        _esj_load(frm);
    },

    purpose(frm) { _esj_render(frm); },

    ex_student(frm) {
        if (frm.doc.docstatus !== 0) return;
        _esj_load(frm);
    },

    heads_remove(frm) { _esj_render(frm); },
});

// The rows are shared with Student Journal Voucher, and Frappe keeps these
// handlers by the child doctype alone — so they also fire inside that
// form once this script has been loaded. Stay out of it.
frappe.ui.form.on("Student Journal Voucher Head", {
    account(frm) { if (frm.doctype === ESJ_DOCTYPE) _esj_render(frm); },
    amount(frm) { if (frm.doctype === ESJ_DOCTYPE) _esj_render(frm); },
});


/* ── Server context: the ledgers and what the student owes ───────── */
function _esj_load(frm) {
    if (!frm.doc.company) { frm._esj = null; _esj_render(frm); return; }
    const asked = [frm.doc.company, frm.doc.ex_student || ""].join("|");
    frm._esj_asked = asked;
    frappe.call({
        method: ESJ_METHOD + "get_context",
        args: { company: frm.doc.company, ex_student: frm.doc.ex_student },
        callback: (r) => {
            // an answer for a company or student since changed is dropped
            if (frm._esj_asked !== asked) return;
            frm._esj = r.message || {};
            _esj_render(frm);
        },
    });
}


/* ── Balance + entry preview ─────────────────────────────────────── */
function _esj_money(v) { return format_currency(Math.abs(flt(v)), frappe.defaults.get_default("currency") || "INR"); }

// Positive = the student owes (Dr), as on Ex Student Receipt.
function _esj_bal_text(v) {
    v = flt(v);
    if (Math.abs(v) < 0.005) return `<span style="color:#64748b">Nil</span>`;
    return v > 0
        ? `<span style="color:#b91c1c;font-weight:600">${_esj_money(v)} Dr</span> <span style="color:#64748b">the student owes</span>`
        : `<span style="color:#047857;font-weight:600">${_esj_money(v)} Cr</span> <span style="color:#64748b">advance held for the student</span>`;
}

function _esj_total(frm) {
    return (frm.doc.heads || []).reduce((s, r) => s + flt(r.amount), 0);
}

function _esj_render(frm) {
    const ctx = frm._esj || {};
    const bal_wrap = frm.get_field("balance_html").$wrapper;
    const prev_wrap = frm.get_field("preview_html").$wrapper;
    const esc = frappe.utils.escape_html;
    const total = _esj_total(frm);

    // Live total: the server works it out again on save.
    if (frm.doc.docstatus === 0 && Math.abs(flt(frm.doc.total_amount) - total) > 0.005) {
        frm.doc.total_amount = total;
        frm.refresh_field("total_amount");
    }

    // Balance block
    if (ctx.account_error) {
        bal_wrap.html(`<div style="padding:8px 10px;border-radius:6px;background:#fff7ed;color:#9a3412;font-size:12px">${esc(ctx.account_error)}</div>`);
    } else if (frm.doc.docstatus === 0 && frm.doc.ex_student && ctx.balance !== undefined && ctx.balance !== null) {
        const sign = ESJ_CREDIT.includes(frm.doc.purpose) ? -1 : 1;
        const after = flt(ctx.balance) + sign * total;
        bal_wrap.html(`<div style="font-size:12px;line-height:1.9;padding:2px 0">
            <div>Balance now: ${_esj_bal_text(ctx.balance)}</div>
            ${frm.doc.purpose && total ? `<div>After this voucher: ${_esj_bal_text(after)}</div>` : ""}
        </div>`);
    } else if (frm.doc.docstatus === 1) {
        bal_wrap.html(`<div style="font-size:12px;line-height:1.9;padding:2px 0">
            <div>Before: ${_esj_bal_text(frm.doc.balance_before)}</div>
            <div>After: ${_esj_bal_text(frm.doc.balance_after)}</div></div>`);
    } else {
        bal_wrap.empty();
    }

    // Entry preview
    const lines = _esj_lines(frm, ctx, total);
    if (!lines.length) { prev_wrap.empty(); return; }
    const dr = lines.reduce((s, l) => s + (l.side === "Dr" ? l.amount : 0), 0);
    const cr = lines.reduce((s, l) => s + (l.side === "Cr" ? l.amount : 0), 0);
    const title = frm.doc.docstatus === 1 ? __("Posted in {0}", [frm.doc.company])
        : frm.doc.docstatus === 2 ? __("Cancelled: was posted in {0}", [frm.doc.company])
        : __("Will post in {0}", [frm.doc.company || ""]);
    prev_wrap.html(`<div style="font-size:10.5px;text-transform:uppercase;letter-spacing:.5px;color:#64748b;margin:8px 0 4px">${esc(title)}</div>
        <table style="width:100%;border-collapse:collapse;font-size:12px">
          <tr style="color:#64748b;border-bottom:1px solid #e2e8f0"><th style="text-align:left;padding:4px 6px">Ledger</th>
            <th style="text-align:right;padding:4px 6px;width:120px">Debit</th><th style="text-align:right;padding:4px 6px;width:120px">Credit</th></tr>
          ${lines.map(l => `<tr style="border-bottom:1px solid #f1f5f9">
            <td style="padding:4px 6px">${esc(l.account || "—")}${l.who ? ` <span style="color:#3730a3">· ${esc(l.who)}</span>` : ""}</td>
            <td style="text-align:right;padding:4px 6px">${l.side === "Dr" ? _esj_money(l.amount) : ""}</td>
            <td style="text-align:right;padding:4px 6px">${l.side === "Cr" ? _esj_money(l.amount) : ""}</td></tr>`).join("")}
          <tr style="font-weight:600"><td style="padding:4px 6px">Total</td>
            <td style="text-align:right;padding:4px 6px">${_esj_money(dr)}</td><td style="text-align:right;padding:4px 6px">${_esj_money(cr)}</td></tr>
        </table>`);
}

function _esj_lines(frm, ctx, total) {
    const lines = [];
    if (!frm.doc.purpose || !frm.doc.ex_student || !total) return lines;
    const sside = ESJ_CREDIT.includes(frm.doc.purpose) ? "Cr" : "Dr";
    const other = sside === "Dr" ? "Cr" : "Dr";
    lines.push({
        account: frm.doc.control_account || ctx.account || __("Ex-Students Receivable"),
        who: frm.doc.student_name || frm.doc.ex_student, side: sside, amount: total,
    });
    (frm.doc.heads || []).forEach(r => {
        if (r.account && flt(r.amount)) lines.push({ account: r.account, side: other, amount: flt(r.amount) });
    });
    return lines;
}
