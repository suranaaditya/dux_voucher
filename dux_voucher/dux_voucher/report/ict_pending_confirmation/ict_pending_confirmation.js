// ICT Pending Confirmation — toolbar action.
//
// Many pending transfers are not waiting for anything: the other company
// booked the money by hand, from its bank statement, and never opened the
// transfer. "Find Entries Already Booked" pairs each pending transfer with
// such an entry (same amount, nearest date) and closes the chosen ones
// against it. Nothing is posted; confirming them instead would book the
// money twice. The pairing and every check live in api/ic_hand_booking.py.

frappe.query_reports['ICT Pending Confirmation'] = {
	filters: [],

	onload(report) {
		report.page.add_inner_button(__('Find Entries Already Booked'), function() {
			_ict_find_hand_booked(report);
		});
	},
};


function _ict_find_hand_booked(report) {
	frappe.call({
		method: 'dux_voucher.dux_voucher.api.ic_hand_booking.suggestions',
		freeze: true,
		freeze_message: __('Looking through the other companies\' entries...'),
		callback(r) {
			const rows = r.message || [];
			const found = rows.filter(row => row.journal_entry);
			if (!found.length) {
				frappe.msgprint(__('None of the {0} pending transfers you can act on has a matching hand-booked entry within 7 days.', [rows.length]));
				return;
			}
			_ict_show_hand_booked_list(report, rows, found);
		}
	});
}


function _ict_show_hand_booked_list(report, rows, found) {
	const esc = frappe.utils.escape_html;
	const money = v => format_currency(v);
	const total = found.reduce((sum, row) => sum + flt(row.amount), 0);

	const body = found.map((row, i) => {
		// Ticked only when nothing is left to judge: the same day, no other
		// equal entry, and on the ledger the settings name for that company.
		// Anything else is shown with its reason and left for the accountant.
		const sure = !row.days_apart && !row.alternatives && row.ledger_in_settings;
		const note = [
			row.days_apart ? __('{0} day(s) apart', [row.days_apart]) : '',
			row.alternatives ? __('{0} other equal entry(ies)', [row.alternatives]) : '',
			row.ledger_in_settings ? '' : __('not the ledger in the settings'),
		].filter(Boolean).join(' · ');
		const confirm_to = (row.confirm_ledger && row.confirm_ledger !== row.ledger)
			? `<div class="text-muted small">${esc(__('Confirm would post to {0}', [row.confirm_ledger]))}</div>` : '';
		return `<tr>
			<td><input type="checkbox" class="ict-hb-pick" data-i="${i}" ${sure ? 'checked' : ''}></td>
			<td><a href="/app/inter-company-transfer/${encodeURIComponent(row.transfer)}" target="_blank">${esc(row.transfer)}</a></td>
			<td>${frappe.datetime.str_to_user(row.transaction_date)}</td>
			<td style="text-align:right">${money(row.amount)}</td>
			<td>${esc(row.company)} → ${esc(row.other_company)}</td>
			<td><a href="/app/journal-entry/${encodeURIComponent(row.journal_entry)}" target="_blank">${esc(row.journal_entry)}</a>
				<div class="text-muted small">${frappe.datetime.str_to_user(row.entry_date)} · ${esc(row.ledger || '')}${row.source_voucher ? ' · ' + esc(row.source_voucher) : ''}</div>${confirm_to}</td>
			<td class="text-muted small">${esc(note)}</td>
		</tr>`;
	}).join('');

	const dialog = new frappe.ui.Dialog({
		title: __('Transfers Already Booked By Hand'),
		size: 'extra-large',
		fields: [{
			fieldtype: 'HTML',
			options: `
				<div style="background:#fffbeb;border:1px solid #fde68a;border-radius:8px;padding:12px 16px;margin-bottom:12px;font-size:13px;color:#92400e;line-height:1.6">
					${esc(__('{0} of your {1} pending transfers ({2}) already have an entry for the same amount in the other company\'s books. Closing them posts nothing: each transfer just records the entry that already carries its other side. Each can be reopened from its own form.',
						[found.length, rows.length, money(total)]))}
				</div>
				<div style="max-height:55vh;overflow:auto">
				<table class="table table-bordered table-condensed" style="font-size:12px">
					<thead><tr>
						<th><input type="checkbox" class="ict-hb-all" title="${esc(__('Tick or untick all'))}"></th>
						<th>${esc(__('Transfer'))}</th><th>${esc(__('Date'))}</th>
						<th style="text-align:right">${esc(__('Amount'))}</th>
						<th>${esc(__('Raised by → other company'))}</th>
						<th>${esc(__('Their entry'))}</th><th></th>
					</tr></thead>
					<tbody>${body}</tbody>
				</table>
				</div>`,
		}],
		primary_action_label: __('Close Ticked Without A New Entry'),
		primary_action() {
			const picked = dialog.$wrapper.find('.ict-hb-pick:checked').map(function() {
				return found[cint($(this).attr('data-i'))];
			}).get();
			if (!picked.length) {
				frappe.show_alert({ message: __('Nothing is ticked'), indicator: 'orange' });
				return;
			}
			frappe.confirm(
				__('Close {0} transfer(s) against the entries shown? No journal entry is posted.', [picked.length]),
				function() {
					dialog.hide();
					frappe.call({
						method: 'dux_voucher.dux_voucher.api.ic_hand_booking.close_many',
						args: { pairs: picked.map(row => ({ transfer: row.transfer, journal_entry: row.journal_entry })) },
						freeze: true,
						freeze_message: __('Closing...'),
						callback(res) {
							const out = res.message || { closed: [], failed: [] };
							let msg = __('{0} transfer(s) closed. No entry was posted.', [out.closed.length]);
							if (out.failed.length) {
								msg += '<br><br>' + __('{0} could not be closed:', [out.failed.length]) + '<ul>' +
									out.failed.map(f => `<li>${esc(f.transfer || '')}: ${esc(f.reason || '')}</li>`).join('') + '</ul>';
							}
							frappe.msgprint({ title: __('Done'), message: msg, indicator: out.failed.length ? 'orange' : 'green' });
							report.refresh();
						}
					});
				}
			);
		},
	});

	dialog.show();
	dialog.$wrapper.find('.ict-hb-all').on('change', function() {
		dialog.$wrapper.find('.ict-hb-pick').prop('checked', $(this).is(':checked'));
	});
}
