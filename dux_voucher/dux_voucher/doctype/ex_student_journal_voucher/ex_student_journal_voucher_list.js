/* Ex Student Journal Voucher — list view.
   Two ways to make one DRAFT voucher per student (one voucher per student
   is the rule), both reviewed and then submitted from this list — Frappe
   runs a large bulk submit in the background:
     * "Bulk Create"  — the same ledgers and amounts for every student
                        ticked in a preview;
     * "Upload Sheet" — a sheet with a row per student and a column per
                        ledger, for amounts that differ by student. */

const ESJ_LIST_METHOD = "dux_voucher.dux_voucher.doctype.ex_student_journal_voucher.ex_student_journal_voucher.";
const ESJ_LIST_PURPOSES = ["Fee Charged", "Fine / Penalty", "Concession",
                           "Other Debit to Student", "Other Credit to Student"];
const ESJ_LIST_ROOTS = { "Fee Charged": ["Income", "Liability"], "Fine / Penalty": ["Income"], "Concession": ["Income", "Expense"] };

frappe.listview_settings["Ex Student Journal Voucher"] = {
    add_fields: ["purpose", "total_amount", "docstatus"],
    get_indicator(doc) {
        if (doc.docstatus === 2) return [__("Cancelled"), "red", "docstatus,=,2"];
        if (doc.docstatus === 0) return [__("Draft"), "orange", "docstatus,=,0"];
        const credit = ["Concession", "Other Credit to Student"].includes(doc.purpose);
        return [__(doc.purpose), credit ? "green" : "blue", "purpose,=," + doc.purpose];
    },
    onload(listview) {
        if (!frappe.model.can_create("Ex Student Journal Voucher")) return;
        listview.page.add_inner_button(__("Bulk Create"), () => esj_bulk_dialog(listview));
        listview.page.add_inner_button(__("Upload Sheet"), () => esj_upload_dialog(listview));
    },
};

// Positive = the student owes (Dr), as everywhere in the Ex Student module.
function esj_bal(x) {
    x = flt(x);
    if (Math.abs(x) < 0.005) return "Nil";
    return format_currency(Math.abs(x), "INR") + (x > 0 ? " Dr" : " Cr");
}

function esj_bulk_dialog(listview) {
    let preview = null;
    let previewed_with = null;   // the inputs the shown preview was built from
    let selected = new Set();    // students ticked in the preview

    const d = new frappe.ui.Dialog({
        title: __("Bulk Create Ex Student Journal Vouchers"),
        size: "extra-large",
        fields: [
            { fieldname: "company", fieldtype: "Link", options: "Company", label: __("Company"), reqd: 1,
              get_query: () => ({ filters: { is_group: 0 } }), onchange: () => reset() },
            { fieldname: "purpose", fieldtype: "Select", label: __("Purpose"), reqd: 1,
              options: [""].concat(ESJ_LIST_PURPOSES).join("\n"), onchange: () => reset() },
            { fieldtype: "Column Break" },
            { fieldname: "posting_date", fieldtype: "Date", label: __("Posting Date"), reqd: 1,
              default: frappe.datetime.get_today(), onchange: () => reset() },
            { fieldname: "course", fieldtype: "Data", label: __("Course contains (optional)"),
              onchange: () => reset() },

            { fieldtype: "Section Break", label: __("Ledgers (same for every student)"),
              depends_on: "eval:doc.purpose" },
            { fieldname: "heads", fieldtype: "Table", label: __("Ledgers"), cannot_add_rows: false, in_place_edit: true,
              data: [], fields: [
                  { fieldname: "account", fieldtype: "Link", options: "Account", label: __("Ledger"), in_list_view: 1, reqd: 1,
                    get_query: () => {
                        const r = ESJ_LIST_ROOTS[d.get_value("purpose")];
                        const f = { company: d.get_value("company") || "__none__", is_group: 0, disabled: 0,
                                    account_type: ["not in", r ? ["Receivable", "Payable"]
                                                              : ["Bank", "Cash", "Receivable", "Payable"]] };
                        if (r) f.root_type = ["in", r];
                        return { filters: f };
                    } },
                  { fieldname: "amount", fieldtype: "Currency", label: __("Amount"), in_list_view: 1, reqd: 1 },
              ] },
            { fieldname: "skip_existing", fieldtype: "Check", default: 1,
              label: __("Skip students who already have a voucher of this purpose this financial year") },

            { fieldtype: "Section Break" },
            { fieldname: "remarks", fieldtype: "Small Text", label: __("Narration (optional, same for all)") },
            { fieldtype: "Section Break", label: __("Preview") },
            { fieldname: "preview_html", fieldtype: "HTML" },
        ],
        primary_action_label: __("Preview"),
        primary_action: () => (preview ? create() : run_preview()),
    });

    function params() {
        const v = d.get_values(true) || {};
        v.heads = (d.fields_dict.heads.df.data || []).filter(h => h.account && flt(h.amount) > 0)
            .map(h => ({ account: h.account, amount: flt(h.amount) }));
        return v;
    }

    function reset() {
        preview = null;
        selected = new Set();
        d.set_primary_action(__("Preview"), () => run_preview());
        d.get_primary_btn().prop("disabled", false);
        d.fields_dict.preview_html.$wrapper.empty();
    }

    function run_preview() {
        const v = params();
        if (!v.company || !v.purpose) { frappe.msgprint(__("Select Company and Purpose.")); return; }
        if (!v.posting_date) { frappe.msgprint(__("Set the Posting Date.")); return; }
        if (!v.heads.length) { frappe.msgprint(__("Add at least one ledger row.")); return; }
        frappe.call({
            method: ESJ_LIST_METHOD + "bulk_preview",
            args: { params: v },
            freeze: true,
            callback: (r) => {
                if (!r.message) return;
                preview = r.message;
                previewed_with = JSON.stringify(v);
                // Every eligible student starts ticked; the operator unticks
                // whoever should be left out (or clears and picks a few).
                selected = new Set(preview.rows.filter(x => x.ok).map(x => x.ex_student));
                render_preview();
            },
        });
    }

    function render_preview() {
        const fmt = (x) => format_currency(Math.abs(flt(x)), "INR");
        const esc = frappe.utils.escape_html;
        const rows = preview.rows.map(x => `<tr class="esj-bk-row" data-student="${esc(x.ex_student)}"
                data-credit="${x.in_credit ? 1 : 0}"
                data-search="${esc(((x.student_name || "") + " " + x.ex_student + " " + (x.student_id || "") + " " + (x.course || "")).toLowerCase())}"
                style="${x.ok ? "" : "color:#94a3b8"}">
            <td style="padding:3px 6px;width:28px"><input type="checkbox" class="esj-bk-tick" ${x.ok ? "" : "disabled"}
                ${selected.has(x.ex_student) ? "checked" : ""}></td>
            <td style="padding:3px 6px">${esc(x.student_name || x.ex_student)} <span style="color:#94a3b8">${esc(x.student_id || x.ex_student)}</span></td>
            <td style="padding:3px 6px">${esc(x.course || "")}</td>
            <td style="padding:3px 6px;text-align:right;${x.in_credit ? "color:#047857" : ""}">${esj_bal(x.balance)}</td>
            <td style="padding:3px 6px;text-align:right">${x.ok ? fmt(x.amount) : ""}</td>
            <td style="padding:3px 6px">${esc(x.note || "")}</td></tr>`).join("");
        const $w = d.fields_dict.preview_html.$wrapper;
        $w.html(`
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:8px">
              <input type="text" class="form-control input-sm esj-bk-search" style="max-width:260px"
                     placeholder="${__("Search student, ID or course…")}">
              <button class="btn btn-xs btn-default esj-bk-all">${__("Select all")}</button>
              <button class="btn btn-xs btn-default esj-bk-none">${__("Clear")}</button>
              <button class="btn btn-xs btn-default esj-bk-credit">${__("Tick only students in credit")}</button>
              <span class="esj-bk-count" style="font-size:12px;margin-left:auto"></span>
            </div>
            <div class="esj-bk-scroll" style="max-height:320px;overflow:auto;border:1px solid #e2e8f0;border-radius:6px">
            <table style="width:100%;font-size:12px;border-collapse:collapse">
              <tr style="background:#f8fafc;color:#64748b"><th style="padding:4px 6px"></th>
                <th style="text-align:left;padding:4px 6px">Student</th>
                <th style="text-align:left;padding:4px 6px">Course</th><th style="text-align:right;padding:4px 6px">Balance now</th>
                <th style="text-align:right;padding:4px 6px">Amount</th><th style="text-align:left;padding:4px 6px">Note</th></tr>
              ${rows || `<tr><td colspan="6" style="padding:8px">No students found.</td></tr>`}
            </table></div>
            <div style="font-size:11px;color:#64748b;margin-top:6px">
              ${__("Untick anyone to leave them out. Select all / Clear act on the students shown by the search; Tick only students in credit acts on everyone. Balance: Dr = the student owes, Cr = an advance. Greyed rows cannot be posted.")}</div>`);

        const visible_ok = () => $w.find(".esj-bk-row:visible .esj-bk-tick:not(:disabled)");
        const student_of = (tick) => $(tick).closest(".esj-bk-row").attr("data-student");
        $w.find(".esj-bk-search").on("input", function () {
            const q = (this.value || "").trim().toLowerCase();
            $w.find(".esj-bk-row").each(function () {
                $(this).toggle(!q || this.dataset.search.includes(q));
            });
        });
        $w.off("change.esjbk").on("change.esjbk", ".esj-bk-tick", function () {
            this.checked ? selected.add(student_of(this)) : selected.delete(student_of(this));
            update_count();
        });
        $w.find(".esj-bk-all").on("click", () => {
            visible_ok().each(function () { this.checked = true; selected.add(student_of(this)); });
            update_count();
        });
        $w.find(".esj-bk-none").on("click", () => {
            visible_ok().each(function () { this.checked = false; selected.delete(student_of(this)); });
            update_count();
        });
        // Every eligible student, shown by the search or not: the ticks
        // left must be exactly the students holding an advance.
        $w.find(".esj-bk-credit").on("click", () => {
            $w.find(".esj-bk-tick:not(:disabled)").each(function () {
                const credit = $(this).closest(".esj-bk-row").attr("data-credit") === "1";
                this.checked = credit;
                credit ? selected.add(student_of(this)) : selected.delete(student_of(this));
            });
            update_count();
        });
        update_count();
    }

    function update_count() {
        const amount = preview.rows.filter(x => x.ok && selected.has(x.ex_student))
            .reduce((s, x) => s + flt(x.amount), 0);
        d.fields_dict.preview_html.$wrapper.find(".esj-bk-count").html(
            __("<b>{0}</b> of {1} selected · total <b>{2}</b>",
               [selected.size, preview.eligible, format_currency(amount, "INR")]));
        if (selected.size) {
            d.set_primary_action(__("Create {0} Drafts", [selected.size]), () => create());
            d.get_primary_btn().prop("disabled", false);
        } else {
            d.set_primary_action(__("Create Drafts"), () => {});
            d.get_primary_btn().prop("disabled", true);
        }
    }

    function create() {
        // Ledgers / narration / dates edited after the preview? Show the
        // new preview first — never create something nobody has looked at.
        if (JSON.stringify(params()) !== previewed_with) {
            run_preview();
            return;
        }
        if (!selected.size) return;
        frappe.call({
            method: ESJ_LIST_METHOD + "bulk_create",
            args: { params: Object.assign(params(), { students: [...selected] }) },
            freeze: true,
            freeze_message: __("Creating vouchers…"),
            callback: (r) => {
                const m = r.message || { created: [], failed: [] };
                let msg = __("{0} draft voucher(s) created.", [m.created.length]);
                if (m.failed.length) {
                    msg += "<br><br><b>" + __("Not created") + ":</b><br>" + m.failed.map(f =>
                        `${frappe.utils.escape_html(f.student_name || f.ex_student)} — ${frappe.utils.escape_html(f.error)}`).join("<br>");
                }
                frappe.msgprint({ title: __("Bulk Create"), message: msg, indicator: m.failed.length ? "orange" : "green" });
                d.hide();
                listview.refresh();
            },
        });
    }

    d.show();
}


function esj_upload_dialog(listview) {
    const esc = frappe.utils.escape_html;
    const help_html =
        '<div class="text-muted" style="margin-bottom:8px;font-size:12px">' +
        "<p>" + __("One row per student, one column per ledger. Use it when the amounts differ from student to student; each row becomes one <b>draft</b> voucher.") + "</p>" +
        "<p><b>" + __("Columns (first row = header):") + "</b><br>" +
        "<code>ex_student</code> " + __("or") + " <code>student_id</code> " + __("or") + " <code>student_name</code> " +
        __("to say who the row is for (nobody new is created);") + "<br>" +
        "<code>remarks</code> " + __("(optional) for that student's narration;") + "<br>" +
        __("<b>every other column is a ledger</b>: its header is the ledger's name, with or without the company suffix. A cell with an amount becomes a line of the voucher; a blank or 0 cell is left out.") + "</p>" +
        "<p>" + __("Example header:") + "<br><code>student_id, student_name, Hostel Fee A/c, Mess Fees, Caution Money</code></p>" +
        "<p>" + __("Remove any other column (serial number, total): a header that is not a ledger the purpose can take stops the upload, and nothing is created. Accepts .csv and .xlsx (the first sheet).") + "</p>" +
        "</div>";

    const d = new frappe.ui.Dialog({
        title: __("Upload Ex Student Journal Vouchers from a Sheet"),
        size: "large",
        fields: [
            { fieldname: "company", fieldtype: "Link", options: "Company", label: __("Company"), reqd: 1,
              get_query: () => ({ filters: { is_group: 0 } }) },
            { fieldname: "purpose", fieldtype: "Select", label: __("Purpose"), reqd: 1,
              options: [""].concat(ESJ_LIST_PURPOSES).join("\n") },
            { fieldtype: "Column Break" },
            { fieldname: "posting_date", fieldtype: "Date", label: __("Posting Date"), reqd: 1,
              default: frappe.datetime.get_today() },
            { fieldname: "skip_existing", fieldtype: "Check", default: 1,
              label: __("Skip students who already have a voucher of this purpose this financial year") },
            { fieldtype: "Section Break" },
            { fieldname: "remarks", fieldtype: "Small Text",
              label: __("Narration (optional, for rows without their own remarks)") },
            { fieldtype: "Section Break", label: __("Sheet") },
            { fieldname: "help", fieldtype: "HTML", options: help_html },
            { fieldname: "sheet", fieldtype: "Attach", label: __("Sheet (.csv or .xlsx)"), reqd: 1,
              options: { restrictions: { allowed_file_types: [".csv", ".xlsx"] } } },
            { fieldname: "result_html", fieldtype: "HTML" },
        ],
        primary_action_label: __("Create Drafts"),
        primary_action(values) {
            frappe.call({
                method: ESJ_LIST_METHOD + "import_from_sheet",
                args: {
                    file_url: values.sheet, company: values.company, posting_date: values.posting_date,
                    purpose: values.purpose, remarks: values.remarks, skip_existing: values.skip_existing ? 1 : 0,
                },
                freeze: true,
                freeze_message: __("Reading the sheet…"),
                callback: (r) => {
                    if (!r.message) return;
                    render_result(r.message);
                    if (r.message.created.length) listview.refresh();
                },
            });
        },
    });

    // Everything below came from the sheet or from ledger names: escape it all.
    function list(title, items, line, colour) {
        if (!items.length) return "";
        return `<div style="margin-top:10px"><b style="color:${colour}">${esc(title)} (${items.length})</b>
            <div style="max-height:180px;overflow:auto;border:1px solid #e2e8f0;border-radius:6px;padding:6px 8px;margin-top:4px;font-size:12px">
            ${items.map(line).join("<br>")}</div></div>`;
    }

    function render_result(m) {
        const who = (x) => esc(x.student_name || x.student || x.ex_student || "");
        let html = "";
        if (m.bad_headers.length) {
            html += `<div style="padding:8px 10px;border-radius:6px;background:#fef2f2;color:#991b1b;font-size:12px">
                <b>${__("Nothing was created.")}</b> ${__("Correct these column headers in the sheet and upload it again:")}</div>`;
            html += list(__("Column headers"), m.bad_headers,
                         (h) => `<b>${esc(h.header)}</b> — ${esc(h.reason)}`, "#991b1b");
        } else {
            html += `<div style="padding:8px 10px;border-radius:6px;background:${m.created.length ? "#f0fdf4" : "#fff7ed"};color:${m.created.length ? "#166534" : "#9a3412"};font-size:12px">
                ${__("<b>{0}</b> draft voucher(s) created, total <b>{1}</b>.", [m.created.length, format_currency(m.total, "INR")])}
                ${m.created.length ? __("Review them in the list, then submit.") : ""}</div>`;
            html += list(__("Created"), m.created,
                         (c) => `${__("Row {0}", [c.row])}: ${who(c)} — ${esc(c.name)} — ${format_currency(c.amount, "INR")}`, "#166534");
            html += list(__("Skipped"), m.skipped,
                         (s) => `${__("Row {0}", [s.row])}: ${who(s)} — ${esc(s.reason)}`, "#9a3412");
            html += list(__("Not created"), m.failed,
                         (f) => `${__("Row {0}", [f.row])}: ${who(f)} — ${esc(f.error)}`, "#991b1b");
        }
        d.fields_dict.result_html.$wrapper.html(html);
        if (!m.bad_headers.length && m.created.length) {
            // The drafts exist now: a second click would only skip them all.
            d.set_primary_action(__("Close"), () => d.hide());
        }
    }

    d.show();
}
