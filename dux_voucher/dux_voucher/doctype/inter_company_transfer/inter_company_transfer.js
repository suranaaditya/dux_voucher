// Inter-Company Transfer — Client Script
// Two-stage flow:
// Stage 1: User A fills and submits → JE created in their company
// Stage 2: User B opens pending ICT, selects their account, clicks Confirm
//          — or, when User B's company had already booked the money by hand,
//          closes the transfer against that entry (nothing is posted).

frappe.ui.form.on('Inter-Company Transfer', {

	refresh(frm) {
		_ict_apply_type(frm);
		_ict_set_account_filter(frm);
		_ict_set_other_company_query(frm);
		frm.set_query('company', function() {
			return {
				query: 'dux_voucher.dux_voucher.api.ic_transfer_api.get_user_companies'
			};
		});
		_ict_show_status_banner(frm);
		_ict_add_confirm_button(frm);
		_ict_add_hand_booked_buttons(frm);
	},

	transfer_type(frm) {
		frm.set_value('paid_from_account', '');
		frm.set_value('paid_to_company', '');
		frm.set_value('received_in_account', '');
		frm.set_value('received_from_company', '');
		_ict_apply_type(frm);
		_ict_set_account_filter(frm);
	},

	company(frm) {
		frm.set_value('paid_from_account', '');
		frm.set_value('received_in_account', '');
		_ict_set_account_filter(frm);
		_ict_set_other_company_query(frm);
	},

	paid_to_company(frm) {
		if (frm.doc.paid_to_company && frm.doc.paid_to_company === frm.doc.company) {
			frappe.show_alert({ message: __('Cannot select your own company'), indicator: 'red' });
			frm.set_value('paid_to_company', '');
		}
	},

	received_from_company(frm) {
		if (frm.doc.received_from_company && frm.doc.received_from_company === frm.doc.company) {
			frappe.show_alert({ message: __('Cannot select your own company'), indicator: 'red' });
			frm.set_value('received_from_company', '');
		}
	},

	before_submit(frm) {
		if (frm.doc.transfer_type === 'Payment' && !frm.doc.paid_to_company) {
			frappe.throw(__('Please select Paid To Company before submitting'));
		}
		if (frm.doc.transfer_type === 'Receipt' && !frm.doc.received_from_company) {
			frappe.throw(__('Please select Received From Company before submitting'));
		}
	},

	after_submit(frm) {
		// Reload so mirror_status and from_je populate without manual refresh
		frm.reload_doc();
	},
});


// ── Type toggle — label adjustments ────────────────────────────────────

function _ict_apply_type(frm) {
	const is_payment = frm.doc.transfer_type === 'Payment';
	if (is_payment) {
		frm.set_df_property('paid_from_account', 'description',
			__('Bank or cash account from which money was paid out'));
		frm.set_df_property('paid_to_company', 'description',
			__('The company that received this payment'));
	} else {
		frm.set_df_property('received_in_account', 'description',
			__('Bank or cash account into which money was received'));
		frm.set_df_property('received_from_company', 'description',
			__('The company that sent this payment'));
	}
	frm.refresh_fields();
}


// ── Bank/Cash filter scoped to selected company ─────────────────────────

function _ict_set_account_filter(frm) {
	if (!frm.doc.company) return;
	const filter = {
		company: frm.doc.company,
		account_type: ['in', ['Bank', 'Cash']],
		is_group: 0,
	};
	frm.set_query('paid_from_account', () => ({ filters: filter }));
	frm.set_query('received_in_account', () => ({ filters: filter }));
}


// ── Other company selector — all companies, bypasses User Permission ────

function _ict_set_other_company_query(frm) {
	const own_company = frm.doc.company || '';
	const query_opts = {
		query: 'dux_voucher.dux_voucher.api.ic_transfer_api.get_all_companies',
		filters: { exclude_company: own_company },
	};
	frm.set_query('paid_to_company', () => query_opts);
	frm.set_query('received_from_company', () => query_opts);
}


// ── Status banner ───────────────────────────────────────────────────────

function _ict_show_status_banner(frm) {
	if (frm.doc.docstatus !== 1) return;

	const other_company = frm.doc.transfer_type === 'Payment'
		? frm.doc.paid_to_company
		: frm.doc.received_from_company;

	if (frm.doc.mirror_status === 'Pending Review') {
		frm.dashboard.set_headline(
			`<span style="color:#d97706;font-weight:600">` +
			`⏳ Pending confirmation from <b>${other_company || 'other company'}</b>. ` +
			`Their accountant must open this entry and confirm receipt.` +
			`</span>`
		);
	} else if (frm.doc.mirror_status === 'Completed' && frm.doc.hand_booked_je) {
		const je = frappe.utils.escape_html(frm.doc.hand_booked_je);
		frm.dashboard.set_headline(
			`<span style="color:#059669;font-weight:600">` +
			`✓ Closed. <b>${frappe.utils.escape_html(other_company || 'The other company')}</b> ` +
			`had already booked this by hand in ` +
			`<a href="/app/journal-entry/${encodeURIComponent(frm.doc.hand_booked_je)}">${je}</a>. ` +
			`No new entry was posted.` +
			`</span>`
		);
	} else if (frm.doc.mirror_status === 'Completed') {
		frm.dashboard.set_headline(
			`<span style="color:#059669;font-weight:600">` +
			`✓ Fully confirmed. Journal entries posted in both companies.` +
			`</span>`
		);
	} else if (frm.doc.mirror_status === 'Cancelled') {
		frm.dashboard.set_headline(
			`<span style="color:#dc2626;font-weight:600">` +
			`✗ Cancelled. All journal entries have been reversed.` +
			`</span>`
		);
	}
}


// ── Confirm button — shown only to User B (the other company's accountant)
function _ict_add_confirm_button(frm) {
	if (frm.doc.docstatus !== 1) return;
	if (frm.doc.mirror_status !== 'Pending Review') return;

	frappe.call({
		method: 'dux_voucher.dux_voucher.api.ic_transfer_api.can_user_confirm',
		args: { docname: frm.doc.name },
		callback: function(r) {
			if (!r.message) return;
			const label = frm.doc.transfer_type === 'Payment'
				? __('Confirm Receipt')
				: __('Confirm Payment');
			const confirm_btn = frm.add_custom_button(label, function() {
				_ict_show_confirm_dialog(frm, r.message.other_company);
			}).addClass('btn-primary');
			_ict_offer_hand_booked(frm, r.message.other_company, confirm_btn);
		}
	});
}


// ── Confirm dialog — User B selects their bank/cash account ─────────────

function _ict_show_confirm_dialog(frm, other_company) {
	const is_payment = frm.doc.transfer_type === 'Payment';
	const account_label = is_payment
		? __('Account money was received into')
		: __('Account money was paid from');
	const description = is_payment
		? __(
			'Select the bank or cash account in {0} into which ₹{1} was received from {2}.',
			[other_company, frappe.format(frm.doc.amount, {fieldtype: 'Currency'}), frm.doc.company]
		  )
		: __(
			'Select the bank or cash account in {0} from which ₹{1} was paid to {2}.',
			[other_company, frappe.format(frm.doc.amount, {fieldtype: 'Currency'}), frm.doc.company]
		  );

	const dialog = new frappe.ui.Dialog({
		title: is_payment ? __('Confirm Receipt of Payment') : __('Confirm Outgoing Payment'),
		fields: [
			{
				fieldtype: 'HTML',
				options: `<div style="
					background:#f0fdf4;border:1px solid #bbf7d0;border-radius:8px;
					padding:12px 16px;margin-bottom:12px;font-size:13px;color:#166534;
					line-height:1.6;
				">${description}</div>`,
			},
			{
				fieldname: 'to_account',
				fieldtype: 'Link',
				label: account_label,
				options: 'Account',
				reqd: 1,
				get_query() {
					return {
						filters: {
							company: other_company,
							account_type: ['in', ['Bank', 'Cash']],
							is_group: 0,
						}
					};
				}
			},
		],
		primary_action_label: is_payment ? __('Confirm Receipt') : __('Confirm Payment'),
		primary_action(values) {
			if (!values.to_account) {
				frappe.show_alert({ message: __('Please select an account'), indicator: 'red' });
				return;
			}

			dialog.hide();

			frappe.call({
				method: 'confirm_mirror',
				doc: frm.doc,
				args: { to_account: values.to_account },
				freeze: true,
				freeze_message: __('Creating journal entry...'),
				callback(r) {
					if (!r.exc) {
						frappe.show_alert({
							message: __('Transfer confirmed. Journal entry {0} created in {1}.', [r.message, other_company]),
							indicator: 'green',
						}, 6);
						frm.reload_doc();
					}
				}
			});
		}
	});

	dialog.show();
}


// ── Already booked by hand ──────────────────────────────────────────────
// The other company often enters the money straight from its bank
// statement and never opens the transfer. Confirming would book it twice,
// so the transfer is closed against the entry that already exists.

// A transfer closed that way: a way to its entry, and a way back.
function _ict_add_hand_booked_buttons(frm) {
	if (frm.doc.docstatus !== 1) return;

	const other_company = frm.doc.transfer_type === 'Payment'
		? frm.doc.paid_to_company
		: frm.doc.received_from_company;
	if (!other_company) return;

	if (frm.doc.mirror_status === 'Completed' && frm.doc.hand_booked_je) {
		frm.add_custom_button(__('Open Their Entry'), function() {
			frappe.set_route('Form', 'Journal Entry', frm.doc.hand_booked_je);
		});
		frappe.call({
			method: 'dux_voucher.dux_voucher.api.ic_transfer_api.user_has_company_permission',
			args: { company: other_company },
			callback: function(r) {
				if (!r.message) return;
				frm.add_custom_button(__('Reopen'), function() {
					frappe.confirm(
						__('Reopen this transfer? It will be pending again and no longer closed against {0}. No entry is posted or cancelled.',
							[frm.doc.hand_booked_je]),
						function() {
							frappe.call({
								method: 'reopen_hand_booking',
								doc: frm.doc,
								freeze: true,
								callback(res) { if (!res.exc) frm.reload_doc(); }
							});
						}
					);
				});
			}
		});
	}
}


// Offered beside the Confirm button, to the same person. When the other
// company's books already show an entry for this amount, this becomes the
// main button and the form says why.
function _ict_offer_hand_booked(frm, other_company, confirm_btn) {
	// The field arrives with bench migrate. Until then there is nothing to offer.
	if (!frappe.meta.has_field('Inter-Company Transfer', 'hand_booked_je')) return;

	frappe.call({
		method: 'dux_voucher.dux_voucher.api.ic_hand_booking.suggestions',
		args: { transfer: frm.doc.name },
		callback: function(s) {
			const found = (s.message || []).find(row => row.transfer === frm.doc.name && row.journal_entry);
			const btn = frm.add_custom_button(__('Already Booked By Hand'), function() {
				_ict_show_hand_booked_dialog(frm, other_company, found);
			});
			if (!found) return;
			if (confirm_btn) confirm_btn.removeClass('btn-primary');
			btn.addClass('btn-primary');
			// Replaces the plain "pending confirmation" line, which tells
			// their accountant to confirm: the opposite of what is right here.
			frm.dashboard.clear_headline();
			frm.dashboard.set_headline(
				`<span style="color:#b45309;font-weight:600">` +
				`⚠ Pending, but ${frappe.utils.escape_html(other_company)} seems to have booked this already: ` +
				`<a href="/app/journal-entry/${encodeURIComponent(found.journal_entry)}">` +
				`${frappe.utils.escape_html(found.journal_entry)}</a> ` +
				`(${frappe.datetime.str_to_user(found.entry_date)}, same amount). ` +
				`Confirming would book the money a second time. Use "Already Booked By Hand" instead.` +
				`</span>`
			);
		}
	});
}


function _ict_show_hand_booked_dialog(frm, other_company, found) {
	// Plain text: frappe.format() wraps a Currency in markup, and this text is escaped.
	const amount = format_currency(frm.doc.amount);
	const elsewhere = found && found.confirm_ledger && found.confirm_ledger !== found.ledger
		? ' ' + __('Confirm would have posted to {0}.', [found.confirm_ledger]) : '';
	const intro = found
		? __('{0} already has an entry for the same amount: {1} dated {2}, on {3}. Closing against it posts nothing.',
			[other_company, found.journal_entry, frappe.datetime.str_to_user(found.entry_date), found.ledger]) + elsewhere
		: __('No entry of {0} for {1} was found near {2}. If it was booked by hand, select that journal entry. Closing against it posts nothing.',
			[other_company, amount, frappe.datetime.str_to_user(frm.doc.transaction_date)]);

	const dialog = new frappe.ui.Dialog({
		title: __('Already Booked By Hand'),
		fields: [
			{
				fieldtype: 'HTML',
				options: `<div style="
					background:#fffbeb;border:1px solid #fde68a;border-radius:8px;
					padding:12px 16px;margin-bottom:12px;font-size:13px;color:#92400e;
					line-height:1.6;
				">${frappe.utils.escape_html(intro)}</div>`,
			},
			{
				fieldname: 'journal_entry',
				fieldtype: 'Link',
				label: __('Journal entry in {0} that booked it', [other_company]),
				options: 'Journal Entry',
				reqd: 1,
				default: found ? found.journal_entry : undefined,
				get_query() {
					return { filters: { company: other_company, docstatus: 1 } };
				}
			},
		],
		primary_action_label: __('Close Without A New Entry'),
		primary_action(values) {
			if (!values.journal_entry) return;
			dialog.hide();
			frappe.call({
				method: 'close_as_booked_by_hand',
				doc: frm.doc,
				args: { journal_entry: values.journal_entry },
				freeze: true,
				freeze_message: __('Closing...'),
				callback(r) {
					if (!r.exc) {
						frappe.show_alert({
							message: __('Closed against {0}. No entry was posted.', [r.message]),
							indicator: 'green',
						}, 6);
						frm.reload_doc();
					}
				}
			});
		}
	});

	dialog.show();
}
