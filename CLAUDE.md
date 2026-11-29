# Dux Voucher — Claude Code Context

## Project Overview

A Tally-style simplified financial workflow layered on top of ERPNext v16.
Replaces complex Payment Entry / Journal Entry interactions with one-screen
vouchers, adds management-view reports (Day Book / Cash Book / Ledger /
Party Ledger / Party Trial Balance / Student Ledger), ships polished Excel
exports of the standard reports, and enforces site-wide controls such as a
configurable backdating policy. Built and maintained for the JEWIPL / RGI
institutional setup.

- **App name:** `dux_voucher`
- **GitHub:** https://github.com/suranaaditya/dux_voucher
- **Active branches**
  - `version-1` — the original main line. **Stale — production does not track it.** Kept as history until the feature branches are merged back.
  - `feature/combined-entry-mode` — Party + Head Entry on PV/RV (rolled forward into ex-student)
  - `feature/ex-student-module` — Ex-Student opening balances, fee receipts, write-offs, plus Tally-style report Pages
  - `feature/formatted-tb-export` — Excel exports for the three Pages, formatted Trial Balance, and the site-wide Backdating Policy
  - `feature/new-student-module` — **current branch, and what dev + production both run.** Everything below has accumulated on this one tip: admission-fee receipts and refunds, the retained-fee income flow, and the whole Tally-style report layer. Do not expect the other feature branches to carry any of it.
  - `feat/ict-permissions-and-confirm` — Inter-Company Transfer permissions
- **Stack:** Frappe `16.12.0`, ERPNext `16.10.0`
- **Environments:** dev and production both deploy this repo's
  `feature/new-student-module` branch. There is **no separate release
  branch** — both run the same tip, so anything pushed reaches both.
  Dev additionally carries 30+ other in-house apps; production does not.
- **Server details are deliberately not recorded here.** This repository
  is public. Host names, IPs, bench paths, site names and any credentials
  live in the team's private notes — never in a committed file. Commands
  below use `<bench>` and `<site>` placeholders.

---

## App Structure

The app uses Frappe's nested-package layout — three levels deep — because
`dux_voucher.dux_voucher.<...>` was where the original code landed and the
nesting now carries history. **New code at the second level** (e.g.
`formatted_reports/`) imports as `dux_voucher.formatted_reports.<...>`
single-prefix; **older code at the third level** imports as
`dux_voucher.dux_voucher.<...>` double-prefix. Both work; just notice
which level a file sits at before writing dotted paths.

```
dux_voucher/                              repo root (pyproject, README, CLAUDE.md, .git)
└── dux_voucher/                          Python package root
    ├── hooks.py                          doc_events, app_include_js, fixtures, perms
    ├── patches.txt
    ├── modules.txt
    ├── public/
    │   └── js/formatted_tb_button.bundle.js   "Download Formatted TB" injector
    ├── fixtures/custom_field.json
    ├── patches/
    │   ├── v1_0/seed_backdating_rules.py      seeds one rule per SUPPORTED_DOCTYPES
    │   ├── v1_1/backfill_date_field.py        fills date_field for PO
    │   ├── v1_2/seed_student_fee_receipt_rule.py   adds the 8th rule on existing sites
    │   ├── v1_3/seed_ex_student_refund_rule.py     adds the 9th
    │   ├── v1_4/seed_student_fee_refund_rule.py    adds the 10th
    │   ├── v1_5/seed_trial_balance_roles.py        the two TB roles
    │   └── v1_9/seed_ex_student_journal_voucher_rule.py   adds the 12th rule
    ├── formatted_reports/                     formatted Excel exports (single-prefix)
    │   ├── PLAN.md                            v5 design contract for TB
    │   ├── build_v5_reference.py              visual logic source-of-truth
    │   └── trial_balance/
    │       ├── api.py                         export_formatted_tb endpoint
    │       ├── builder.py                     openpyxl two-sheet workbook
    │       └── tests/test_builder.py
    └── dux_voucher/                           submodule with all doctypes (double-prefix)
        ├── api/
        │   ├── utils.py                       shared helpers
        │   ├── payment_voucher_api.py
        │   ├── ex_student_api.py              CSV import, opening helpers, adjustment
        │   │                                  CSV import + matching
        │   ├── ex_student_recon.py            Ex-Students Receivable vs the students'
        │   │                                  ledgers; nightly gap alert
        │   ├── ic_transfer_api.py
        │   ├── ic_hand_booking.py             a pending transfer the other company
        │   │                                  already booked by hand: pairing, close
        │   │                                  without posting, reopen
        │   ├── reports_api.py                 ledger / daybook / cashbook / party TB /
        │   │                                  student ledger data + T-account helper
        │   ├── reports_export.py              xlsx exports for those Pages
        │   ├── backdating.py                  posting-date enforcement
        │   ├── student_fee.py                 admission-fee + retained-income accounts,
        │   │                                  book_income, paid/remaining helpers
        │   ├── trial_balance.py               whitelisted API behind the TB page;
        │   │                                  every endpoint calls require_access()
        │   ├── tb_aggregate.py                monthly pre-aggregation + nightly job
        │   ├── cancelled_vouchers.py          the one rule every report reads by: a GL
        │   │                                  row is left out when its voucher is
        │   │                                  cancelled (docstatus 2)
        │   └── student_ledger.py              students as GL parties: balances,
        │                                      JE/PE guards, one-time migrate()
        ├── doctype/
        │   ├── payment_voucher/  + child rows + backend ref
        │   ├── receipt_voucher/  + child rows + backend ref
        │   ├── ex_student/       + opening_row / opening_batch / receipt /
        │   │                       refund / writeoff / ledger_entry /
        │   │                       opening_adjustment (+ _row)
        │   ├── ex_student_journal_voucher/    fee, fine, concession against an
        │   │                                  ex-student under chosen ledgers;
        │   │                                  ESJ-.YYYY.-; bulk create + sheet
        │   │                                  upload; rows are
        │   │                                  student_journal_voucher_head
        │   ├── inter_company_transfer/
        │   ├── ic_company_account_mapping/
        │   ├── inter_company_transfer_settings/
        │   ├── dux_backdating_settings/   site-wide posting-date policy
        │   ├── dux_backdating_rule/
        │   ├── dux_backdating_bypass_role/
        │   ├── course/                        admission-fee module — global
        │   ├── course_fee_head/               sibling, course-scoped
        │   ├── student/                       per-company; STU-####;
        │   │                                  dedup on (name, father, course, company)
        │   ├── student_fee_receipt/           submittable; SFR-.YYYY.-
        │   ├── student_fee_receipt_head/      child rows on receipt
        │   ├── student_fee_refund/            submittable; SRF-.YYYY.- (+ income_* fields)
        │   ├── student_fee_refund_head/       child rows on refund
        │   ├── student_fee_settings/          Single; retained-income account override
        │   ├── student_journal_voucher/       non-cash student entries (transfer to
        │   │                                  institute, fee, fine, concession …) + head rows
        │   ├── student_transfer_account/      settings row: ledger credited per institute
        │   └── dux_tb_period_balance/         pre-aggregated TB, one row per
        │                                      (period, company, account, party)
        ├── page/
        │   ├── dux_ledger/                    Ledger Statement
        │   ├── dux_daybook/                   Day Book
        │   ├── dux_cashbook/                  Cash & Bank Book
        │   ├── dux_party_ledger/              Party Ledger (System Manager)
        │   ├── dux_party_trial_balance/       Party Trial Balance → click-through
        │   │                                  to Party Ledger
        │   ├── dux_student_ledger/            Student Ledger (ex + new student)
        │   └── dux_trial_balance/             Trial Balance — the primary UI
        ├── report/
        │   ├── ex_student_outstanding/
        │   ├── ex_student_reconciliation/     GL vs students per company, gap items
        │   ├── ict_pending_confirmation/
        │   ├── admission_fee_register/        flat list + KPI summary
        │   ├── student_fee_refund_income/     retained fee → income; KPI cards +
        │                                      per-row "Book as income" action
        │   └── dux_trial_balance/             the TB engine; the page calls it
        ├── print_format/                      polished print formats
        │   ├── dux_payment_voucher / dux_receipt_voucher
        │   ├── ex_student_receipt / ex_student_refund / ex_student_writeoff
        │   ├── ex_student_journal_voucher
        │   └── student_fee_receipt / student_fee_refund
        ├── tests/
        │   ├── test_backdating.py             27 tests
        │   ├── test_student_masters.py        19 tests (Course/Fee Head/Student)
        │   ├── test_student_fee_receipt.py    13 tests (validate + FY helper)
        │   ├── test_student_fee_refund_income.py   7 tests (income-account
        │   │                                  resolver guards + balance helper)
        │   ├── test_ledger_particulars.py     19 tests (purchase heads, invoice
        │   │                                  make-up / drill-down tie, labels)
        │   ├── test_ledger_voucher_makeup.py  38 tests (party JV / payment "as per
        │   │                                  details": bill TDS shows and ties;
        │   │                                  parties opposite are named; receipts,
        │   │                                  refunds and payments beside other
        │   │                                  heads, another party on the row's
        │   │                                  side or in a money journal, and
        │   │                                  sheets as before; "Various" order kept)
        │   ├── test_ex_student_adjustment.py  17 tests (adjustment Dr/Cr, CSV cells
        │   │                                  and matching, reconciliation items)
        │   ├── test_ex_student_batch_import.py  7 tests (batch CSV importer guards:
        │   │                                  write on the batch, create on Ex
        │   │                                  Student, the caller's own fresh upload)
        │   ├── test_ex_student_journal_voucher.py  46 tests (student side per
        │   │                                  purpose; which ledgers a head may
        │   │                                  be; ledger-row remarks and
        │   │                                  narration; reading a sheet: cells,
        │   │                                  column kinds, headers to ledgers,
        │   │                                  amounts, students; the upload as a
        │   │                                  whole with stand-ins; a written-off
        │   │                                  student is not left in credit)
        │   ├── test_trial_balance_views.py    71 tests (every view carries the
        │   │                                  prior-year P&L and ties; Cost Center /
        │   │                                  Project on a trust; By Party as a net;
        │   │                                  comparison bounds; Excel labels; a
        │   │                                  column per company adds up to the
        │   │                                  consolidated figure, each company's
        │   │                                  groups roll up as in its own chart,
        │   │                                  accounts filed apart stay apart;
        │   │                                  Compare = Company, workbook by company;
        │   │                                  a party's ledger account; an Account →
        │   │                                  Party row names its company; workbook
        │   │                                  prints a page wide, names starting
        │   │                                  with "=" stay text)
        │   ├── test_cancelled_vouchers.py     19 tests (a cancelled voucher is left
        │   │                                  out by its document's state: the rule's
        │   │                                  text, every query that carries it, and
        │   │                                  real GL rows for a voucher cancelled
        │   │                                  under the immutable ledger)
        │   └── test_ic_hand_booking.py        40 tests (a transfer the other company
        │                                      booked by hand: the pairing, what the
        │                                      close refuses, close / reopen, their
        │                                      entry cancelled, real journal entries)
        └── utils.py                           cancel cascade for PE/JE + income JE;
                                               reopens a transfer whose hand-booked
                                               entry is cancelled
```

---

## Features

### 1. Payment Voucher / Receipt Voucher (one-screen replacements for PE/JE)

Tally-style entry that posts to ERPNext via Payment Entry or Journal
Entry under the hood. Entry modes:

- **Payment Voucher** — Party-wise (one PE per row) · Head-wise (one JE) ·
  Contra Entry (PE Internal Transfer) · **Party + Head Entry** (one JE
  mixing parties and account heads, with auto-resolution of party
  ledgers via `get_party_default_account`)
- **Receipt Voucher** — Party-wise · Head-wise · Party + Head Entry
  (mirror of PV with credit-first auto-fill)

Cancel-cascade: cancelling a parent voucher cancels every backend PE/JE;
cancelling a backend PE/JE directly cancels the parent voucher
(`dux_voucher/utils.py`).

### 2. Ex-Student Module

Tracks outstanding fee balances for graduated students who still owe the
institution (handed over after the lifecycle software wrote off the
ledger). Submittable doctypes:

- **Ex Student** — per-student master with mixed Dr/Cr opening balance
- **Ex Student Opening Batch** — bulk-upload opening balances with CSV
  import. The importer (`ex_student_api.import_from_csv`) needs write on
  the batch, and create on Ex Student for each student it adds. It reads
  only the caller's own upload of the last hour, through the same
  `_read_own_upload` as the adjustment importer, and keeps that sheet on
  the batch. It matches existing students by exact name and company
  only, never Student ID, so a re-spelt name creates a duplicate master.
  Correct openings with an adjustment, not by re-batching.
- **Ex Student Receipt** — fee collection → posts JE (Dr Bank/Cash, Cr
  Receivable)
- **Ex Student Refund** — pay a credit balance back → posts JE (Dr
  Receivable, Cr Bank/Cash); mirror of Receipt with reversed legs,
  orange-accented print format, soft-warn on Dr balance and overpay
- **Ex Student Writeoff** — partial / full writeoff → posts JE
- **Ex Student Journal Voucher** (`ESJ-.YYYY.-`) — charges an ex-student,
  or credits one, under chosen ledgers: the Student Journal Voucher (§10)
  for students who are not ledger parties, without its two transfers.
  Fee Charged, Fine / Penalty and Other Debit debit the student;
  Concession and Other Credit credit them. The purposes, the root types a
  ledger may have for each and the checks on a ledger are imported from
  the Student Journal Voucher, so the two cannot drift; here a ledger may
  also not be Ex-Students Receivable itself or Temporary Opening (an
  opening is corrected by an adjustment). The rows are the
  `Student Journal Voucher Head` child table, shared as it is.
  - **Posting:** one JE, the total on Ex-Students Receivable on the
    student's side with no party and one line per ledger opposite; and
    **one ledger row per ledger**, so the student's statement names each
    head ("Fee Charged: Hostel Fee A/c") instead of one lump. The rows add
    up to the JE's line on the receivable, which is what the
    reconciliation compares.
  - **Bulk Create** (list view): the same ledgers and amounts for every
    enabled student ticked in a preview, which shows what each owes now
    (one grouped query) and can tick only the students in credit.
    **Upload Sheet** (list view): a .csv or .xlsx with a row per student
    and a column per ledger, for amounts that differ. Students are matched
    as the opening corrections match them, and nobody is created. Every
    column that is not `ex_student` / `student_id` / `student_name` /
    `remarks` must name exactly one ledger the purpose can take, with or
    without the company suffix; one that does not, or a header used
    twice, and **nothing is created**: the headers come back with the
    reason. Both make **drafts**, one per student, each in its own
    savepoint, and leave out a student who already has a draft of that
    purpose or, unless unticked, a submitted one in the same Apr–Mar year.
    The sheet is only read: it stays the uploader's own private file,
    attached to nothing.
  - **Cancel rule:** a voucher may not leave a student with a live
    write-off in credit, which is the Opening Adjustment's rule and query
    (`student_facts`, `written_off_advance`). A credit is checked on
    submit, a debit when it is cancelled, both under the adjustment's
    `FOR UPDATE` lock on the student. Cancelling the voucher cancels its
    JE and the other way round, like its siblings.
- **Ex Student Opening Adjustment** — corrects some students' openings
  without cancelling their batch (a batch posts ONE netted JE for every
  student in it, so cancelling it to fix one figure reversed everyone).
  The user types the CORRECT opening; per student the voucher posts the
  difference as a ledger row (Dr raises what is owed, Cr lowers it) and
  one Opening Entry JE (`is_opening = Yes`, Ex-Students Receivable vs
  Temporary Opening) for the net — a move between two students nets nil
  and posts no JE. The difference is recomputed on save and re-checked on
  submit under a `FOR UPDATE` lock on the students, read with locking reads
  so a waiting submit sees what the other committed ("opening changed since
  this was saved"). Refused: a blank Correct Opening (never read as nil —
  the form prefills the current figure on its own side), a posting date
  before the student's first opening row, a student with rows in another
  company, a result that would turn a write-off into a Cr advance, and
  cancelling a correction while a LATER one touches the same students
  (corrections stack, like the batch guard). CSV import of correct
  openings matches by Ex Student id, then Student ID, then name — only a
  single enabled student of the company, never creating one — and keeps
  the sheet on the voucher. Accounts User drafts; Accounts Manager /
  System Manager submit and cancel. **Every Ex Student voucher** (batch,
  adjustment, receipt, refund, write-off, journal voucher) refuses a
  cancel that arrives through its journal entry from someone without
  cancel on the voucher
  (`ex_student_ledger_entry.require_cancel_right`): the cascade runs with
  `ignore_permissions`, and an Accounts User could otherwise reverse a
  whole batch by cancelling its JE.
  "Correct Opening" on the Ex Student form and "Correct Openings" on a
  submitted batch start one. Batches and corrections are back-dated, so
  each queues `tb_aggregate.refresh_month` for its company-month — the
  nightly aggregate only rebuilds the last two months.
- **Ex Student Ledger Entry** — denormalised running-balance rows for
  the Outstanding report. **Read-only**: no role may write, create or
  delete, and the controller refuses an edit, a delete, or an insert not
  made by the voucher posting it right now (`posting_ledger_rows`, a
  request-local `frappe.flags` marker no client can set) — even for
  Administrator. A row edited by hand moved a student without moving the
  GL (it happened on production). Vouchers flag their rows cancelled with
  SQL from `on_cancel`, which the lock does not touch, and a deleted
  (cancelled) voucher takes its cancelled rows with it in `on_trash`.

**"Opening" = live Opening Batch + Opening Adjustment rows**
(`ex_student_api.OPENING_VOUCHER_TYPES`). `Ex Student.opening_balance` is
labelled *Current Balance*: it has always been the net of every live row,
receipts included. An Opening Batch cannot be cancelled while a live
adjustment touches its students (the adjustment's difference would stand
alone as the opening). A Journal Voucher's rows are never part of the
opening. Amending a cancelled Batch, Receipt, Writeoff, Adjustment or
Journal Voucher works: each clears the inherited `backend_je` in
`insert()`.

`Ex Student Outstanding` (Script Report) shows each student's opening
(netted onto one side), Charged and Concession / Credit (the Journal
Voucher's debits and credits), Received, Refunded, Written Off and
Outstanding, and warns when the GL disagrees.
**`Ex Student Reconciliation`** compares
Ex-Students Receivable with the students' rows per company and lists the
entries behind any gap: postings on the account from outside the module
(manual JVs, migration opening entries) and vouchers whose JE and rows
disagree; the items always add up to the gap. `ex_student_recon.daily_check`
(nightly) sends Accounts Managers an in-app alert — never email — when the
gaps change, remembering the last state in DefaultValue parent
`__dux_ex_student_recon`. Report, banner and alert show only the companies
a user's Company User Permissions allow (`ex_student_recon.permitted_companies`).

### 3. Inter-Company Transfer

Two-step settlement between sister companies (cash/bank movement on
company A is acknowledged via confirmation on company B). Permission-
scoped via custom hooks (`api/ic_transfer_api.py`).

**A transfer the other company already booked by hand.** In practice
company B often enters the money straight from its bank statement, with a
Receipt or Payment Voucher on its own branch ledger, and never opens the
transfer. It then sits at Pending Review for good, and **confirming it
later books the same money twice**. Such a transfer is closed against the
entry that already exists (`api/ic_hand_booking.py`):

- **Nothing is posted.** The transfer stores the other company's journal
  entry in `hand_booked_je` and becomes `Completed`. `to_je` stays empty,
  which is how the two kinds of Completed are told apart.
- **What qualifies:** a submitted Journal Entry of the other company, not
  one a transfer posted, with a line on a ledger directly under its
  Branch & Division group, on the mirror's side (credit when they
  received, debit when they paid), for exactly the transfer's amount, and
  that line not already used for another transfer.
- **Whose ledger** (`ledger_standing`): the entry may sit on the ledger
  the settings name for the company that raised the transfer (*theirs*)
  or on one the settings do not mention at all (*unknown*: the company's
  own name for that counterparty, which the mapping never learnt, and the
  usual reason the transfer was never confirmed). It may **not** sit on a
  ledger the settings give to a different company (*another*): round
  amounts coincide, and that entry is the other company's money. A looser
  first version paired 14 transfers that way on production.
- **Who:** the same people who may Confirm (a Company user-permission for
  the other company, or System Manager).
- **Where:** the transfer form shows "Already Booked By Hand" beside
  Confirm, and warns when an entry of the same amount is already in the
  other company's books. The **ICT Pending Confirmation** report has
  "Find Entries Already Booked", which pairs every pending transfer the
  user can act on (same amount, nearest date within 7 days, one entry for
  one transfer) and closes the ticked ones; only exact same-day pairs
  with no equal alternative, on the ledger the settings name, are ticked
  for the user. Each row shows the ledger they used and, where it
  differs, the ledger a Confirm would have posted to.
- **Undo:** "Reopen" on the form. Cancelling the other company's entry
  reopens the transfer by itself (`utils.on_journal_entry_cancel`, before
  the `in_dux_voucher_cancel` guard, because a Receipt Voucher cancelling
  its own backend entry arrives with that flag set).
- `hand_booked_je` is a **Data** field, deliberately not a Link: a Link
  would make Frappe list the transfer among the entry's linked documents
  and offer to cancel it along with the entry, which would cancel the
  first company's own posting.
- The lookup on every Journal Entry cancel is guarded by
  `frappe.db.has_column`, so code pulled before `bench migrate` cannot
  break a cancel.

### 4. Tally-style Pages — Day Book / Cash Book / Ledger / Party TB

Custom Frappe Pages (not Reports) styled to match the on-screen
expectations of an accountant familiar with Tally:

- **Dux Ledger** (`/app/dux-ledger`) — party / account ledger statement
  with running balance, search-as-you-type for accounts and parties
- **Dux Daybook** (`/app/dux-daybook`) — chronological voucher list,
  voucher-type filter
- **Dux Cashbook** (`/app/dux-cashbook`) — bank/cash account ledger
- **Dux Party Ledger** (`/app/dux-party-ledger`) — parties-only picker
  (`search_ledger(parties_only=1)`), System Manager role-gated
- **Dux Party Trial Balance** (`/app/dux-party-trial-balance`) — every
  party of one type (Customer / Supplier / Employee) in a company with
  Opening Dr/Cr, period Debit, period Credit and Closing Dr/Cr per party.
  Column layout matches ERPNext's "Trial Balance for Party". Backend
  `get_party_trial_balance` runs two batched GL queries grouped by party,
  reusing the ledger's opening rule and cancelled-voucher exclusion.
  Single Party column with a party search box; a `show_zero` toggle; and
  **clicking a party opens that exact party** in the Party Ledger page
  (same company + party) via `frappe.route_options` → `applyRouteOptions`.
- **Dux Student Ledger** (`/app/dux-student-ledger`) — unified Dr/Cr
  statement for a single **Ex Student** or **New Student**, picked via a
  company-scoped toggle + student picker. NOT GL-Entry based (neither
  student kind is a GL party, and both share one company-wide account):
  the ex-student side reads the `Ex Student Ledger Entry` table, the
  new-student side unions submitted Student Fee Receipts (→ Credit) and
  Refunds (→ Debit). Backend `get_student_ledger` / `search_students`
  return the SAME dict shape as `get_ledger_statement`, so the page
  renderer and the openpyxl workbook builder are reused verbatim.
  Role-gated (System Manager / Accounts Manager / Accounts User).

Each page has filters, an in-window print (portrait/landscape), and a
green **Excel** button → calls `api/reports_export.py`. The Excel
output uses openpyxl with banded rows, frozen header, INR number
format, and Dr/Cr suffix on balance cells.

#### 4a. Ledger presentation rules (apply to all four ledger surfaces)

These are display-time rules. None of them write GL, and all are
retroactive for existing entries.

- **Strict T-account layout** — the opening balance renders in its
  NATURAL column (Dr balance → Debit, Cr balance → Credit) and the
  closing balance is carried down as a **balancing contra on the
  OPPOSITE column**, so the bottom row ties exactly: Total Debit ==
  Total Credit. Driven by the single helper
  `reports_api._taccount_summary(ob_net, period_dr, period_cr)` so
  screen, print and Excel cannot drift. Before this, opening showed
  only in the Balance column and the footer summed period movement
  alone, which never reconciled to the closing.
- **"Various" drill-down** — a row whose counter side spans 2+ accounts
  renders as "Various". `get_ledger_statement` attaches a per-row
  `breakdown` list (counter account + amount on the opposite side),
  fetched in one batched GL query keyed by `voucher_no`, for those rows
  and, in party mode, for every Journal / Payment Entry row too (next
  bullet), plus one `Account` lookup for the bank ledgers on those
  vouchers (`_bank_accounts`). Pages get a "Show details" toolbar
  toggle plus a per-row chevron; print renders whatever is currently
  expanded; Excel writes indented sub-rows — always, whatever the
  screen shows. `against` is a comma-joined list, so ONE account whose
  own name holds a comma also reads "Various" (and opens to that one
  line).
- **Journal and payment rows read "as per details"** — on a bill booked
  as a Journal Entry net of TDS (Dr expense gross, Cr TDS, Cr supplier
  net) the TDS sits on the supplier's OWN side, so `against` never
  carried it: the party ledger read "To <expense>" at the net with
  nothing to open, while TDS taken on a payment (the opposite side)
  showed. In party mode a Journal / Payment Entry row now opens to its
  whole voucher, both sides, each line on its own Dr/Cr, adding up
  exactly to the row (`reports_api._voucher_makeup`) — Tally's "as per
  details". A row alone on its side names the parties opposite it, with
  their amounts: a contra between creditors names the creditors it went
  to, a claim that also pays a vendor names the vendor (the old
  drill-down skipped every line on the party's own control account).
  Only where the voucher is the party's own, since the statement goes
  to the party and Excel always writes the drill-down:
  - Accounts beside the party (no party of their own, on its side)
    count as its own only on a **bill**, where they are what was taken
    off it (TDS, a recovery, a discount): the row must sit on the side
    the party's bills post (Cr for a Payable party type, i.e. supplier
    or employee; Dr for a Receivable one, i.e. customer or student; read
    from `Party Type.account_type` by `_party_bill_side`), in a journal
    that moves no money. That side is only where the party's balance
    grows, and a supplier's or a customer's refund posts there too, so
    a journal made by a Payment / Receipt Voucher, or one with an
    account typed **Bank** on it (overdrafts are typed Bank under
    Liabilities here, `_bank_accounts`), does not count: its bank line
    is the voucher's whole total. "Cash" typing is not read (this chart
    types income, expense, tax and capital-work heads Cash), so a
    hand-made cash journal of that shape still opens. Production had
    none in FY 26-27: the 32 journals that open with accounts beside the
    party and no TDS line are all bills (an advance or a staff imprest
    set off, cash from a self cheque, a recovery, a discount, a
    round-off, a reclass), and of the 1,565 that also carry TDS only one
    has an asset ledger typed Cash or named like money on it: a
    capital-work head typed Cash, on a bill. A Payment Entry is one
    party's payment, so all its lines count.
  - The helper returns `None`, and the row keeps the "Various"
    drill-down above exactly as before, in these cases:
    - another party shares the row's side (one transfer paying several
      suppliers, a bill for two, payroll);
    - another party is on a journal that moves money (as above: made by
      a Payment / Receipt Voucher, or with a Bank-typed account on it),
      even with nothing beside the party: the bank line is the
      voucher's whole total, and the other party's lines are its own
      payment or receipt;
    - accounts sit beside the party and the rule above fails;
    - accounts sit beside it and another party appears anywhere on the
      voucher, judged by its gross lines, so one billed and paid in the
      same journal (lines that cancel out) counts;
    - more than five accounts sit beside it (a salary sheet, an opening
      entry; staff loans are accounts by name here);
    - there is nothing to add.
  - Within each side the lines keep the query's account order, opposite
    side first, so a row that already opened under "Various" with the
    same lines reads byte-for-byte as before.
  Particulars text unchanged; account ledgers untouched.
- **Party surfaced in Particulars** — GL `against` only reflects the
  OPPOSITE Dr/Cr side, so a party on the SAME side as the viewed row
  (the supplier credit next to a TDS credit) never reaches it, and the
  TDS ledger showed the expense head instead of the deductee. Rows with
  no party of their own now surface the **voucher's** party, falling
  back to "First & N more" for multi-party vouchers and to the old
  against/account text when there is none. Ledger Statement and Cash &
  Bank Book inherit it; Party Ledger, Day Book and Party TB are
  unchanged.
- **Purchases read as what was bought and who it came from** — the
  two-step purchase parks goods on "Stock / Asset Received But Not
  Billed" between GRN and invoice, and a statement naming that clearing
  account told the reader nothing. Two rules, both in
  `get_ledger_statement`:
  - *Party Ledger, Purchase Invoice bill row* → the **head** it bought,
    without the company suffix ("Computer & Accessories", "X & 2 more").
    Per line: the invoice line's own account unless it is a clearing
    account, else the GRN line's, else asset category → item default →
    item group default. The company default expense account ("Cost of
    Goods Sold", stamped on a GRN line when the item had no head) yields
    to a real item head. The drill-down splits each clearing line over
    the heads behind *that* clearing account and adds GST / TDS /
    round-off as posted, so it ties to the bill. The invoice's own
    settlement legs (`is_paid` bank, write-off) are taken out **by
    amount**, not by account type — banks can be overdrafts. For goods
    received on a GRN the head is what they were bought *for*: the
    invoice posted to the clearing account, and a stock item's head is
    only charged on issue. Payment / write-off rows of the same invoice
    are unchanged.
  - *Any account ledger, Purchase Receipt row* → the GRN's **supplier**,
    and the items received ("Interactive Flat Panel × 15") replace
    ERPNext's "Accounting Entry for Stock/Asset" narration — a narration
    someone typed is kept. Landed Cost Voucher charge lines (freight …)
    posted under the GRN keep their old text: another vendor's charge.
- **RGI house convention (inverted To/By)** — applies to the party
  ledger and to Bank/Cash accounts (Cash & Bank Book): Dr → "By",
  Cr → "To". Plain non-bank account views keep the textbook rule.
- **Cancelled vouchers hidden** — a voucher cancelled while ERPNext's
  *immutable ledger* setting was on keeps the original GL rows *and*
  sign-flipped reversals dated the day of the cancel, **both with
  `is_cancelled=0`**, for good. Filter on the voucher's own
  `docstatus=2` instead. The rule is written once, in
  `api/cancelled_vouchers.py` → `live_only(alias)`, for every submittable
  voucher type found in the ledger (not only PE/JE), and the Ledger
  Statement, Party Ledger, Cash & Bank Book, Party TB, **Day Book** and
  the Dux Trial Balance all read by it — so a row on one never opens an
  empty other.
- **Responsive** — all five report pages shrink to fit narrow screens
  via two `@media` breakpoints, and long unbroken UPI/reference strings
  in remark rows wrap (`overflow-wrap:anywhere`) instead of setting the
  table's minimum width and pushing Debit/Credit off-screen.

#### 4b. Day Book specifics

- **Date on every row** (Date column; the per-day divider was removed).
- **Debit and Credit columns**, not a single Amount column — and the
  amount sits on **one side only**, by voucher nature: Receipts / Sales
  on Credit, Payments / Journals / Contra on Debit, via
  `_DAYBOOK_CREDIT_TYPES`. The empty side reads "—". Column totals are
  per-side sums and **do not tie** — a day book's don't.
- **Particulars** — `"Various"` is replaced with per-voucher-type
  labels: Purchase Receipt → `supplier_name`; Stock Entry →
  `custom_department` (falls back to `stock_entry_type`, guarded by
  `frappe.db.has_column`); PV / RV Head-wise → first Account Row +
  `" & more"` if >1; **any** Journal Entry without parties → first JE
  Account + `" & more"`.

### 5. Formatted Trial Balance

A **"Download Formatted TB"** button is added to ERPNext's standard
Trial Balance Script Report. Clicking it produces a polished two-sheet
xlsx — `Summary` (KPI dashboard view with tie-status banner) and
`Detail` (full hierarchical TB) — both sheets driven from the same
formula references so they cannot drift.

The visual contract is locked in `formatted_reports/PLAN.md` v5. The
button is injected via `app_include_js` (and **not** Frappe's Client
Script DocType, because the `view` enum on Frappe 16.12 only allows
`List|Form` — not `Report`). The bundle uses `Object.defineProperty`
on `frappe.query_reports["Trial Balance"]` to wrap the report's
`onload` regardless of when ERPNext lazy-loads its module.

### 6. Backdating Policy (site-wide)

A System-Manager-only Single doctype `Dux Backdating Settings`
controls whether back-dated and forward-dated postings are accepted on
twelve controlled doctypes. Each rule has independent `allow_*` flags
plus day caps; **`max_days_* = 0` is treated as unlimited**, mirroring
the natural "checked = open, integer = limit" semantics. A global
bypass-roles list short-circuits the check for users holding any of
those roles.

The twelve controlled doctypes:

- Payment Voucher · Receipt Voucher · Ex Student Receipt · Ex Student Refund · Ex Student Journal Voucher · Student Fee Receipt · Student Fee Refund · Student Journal Voucher · Journal Entry
- Purchase Order (uses `transaction_date`, configured per-rule via the
  optional `date_field` override)
- Purchase Receipt · Purchase Invoice

Rules carry a `date_field` column so future doctypes with non-standard
fieldnames can be wired in via the Settings page — no code change.

Enforcement is a single `validate` hook (`api/backdating.enforce`)
wired in `hooks.py`. Sub-millisecond no-op when the master switch is
off, so the cost on every controlled-doctype save is negligible
unless the policy is actively enforced.

**Adding a 13th needs FOUR edits, not one:**

1. `SUPPORTED_DOCTYPES` in `doctype/dux_backdating_settings/dux_backdating_settings.py`
2. the `target_doctype` **Select options string** in
   `doctype/dux_backdating_rule/dux_backdating_rule.json` — *and bump its
   `modified` timestamp* so migrate re-syncs it
3. a new `patches/v1_N/seed_…_rule.py` + a line in `patches.txt`
4. a `validate` entry for it in `doc_events` (`hooks.py`)

Missing step 2 makes `bench migrate` fail with
`Row #N: DocType cannot be "X". It should be one of …`. Missing step 4
fails silently: the rule row is there and nothing ever asks it. Ex Student
Refund went without its hook until the Ex Student Journal Voucher was
wired in.

### 7. New Student Admission Receipts

Admission-fee counter for incoming students. Doctypes plus reports and
print formats:

- **Course** — *global* (not company-scoped); autoname is the course
  name itself (`field:course_name`) so Link pickers display "MBA"
  rather than a synthetic id; `unique=1` enforces single-row-per-name
  at the DB level.
- **Course Fee Head** — sibling doctype linked to Course; defines the
  fee-head labels valid for that course (Tuition, Hostel, etc.). The
  receipt's head picker is `set_query`-filtered to the student's
  course so MBA receipts can't see BCom heads.
- **Student** — per-company; `STU-####` autoname; dedup on
  `(student_name, father_name, course, company)` — same person at
  two institutions stays as two records by design. `student_display`
  is recomputed on every save and used as `title_field`. Mobile
  number normalised + Indian-format-validated (`^[6-9]\d{9}$` after
  stripping `+91`/`91` prefix).
- **Student Fee Receipt** (submittable, `SFR-.YYYY.-`) — multi-head
  split into a child table; on submit posts a **single 2-line JE**
  crediting `Admission/Registration Fee (Provisional) - {abbr}` under
  the `Admission Fee (Provisional)` group (under Current Liabilities),
  debiting `received_in_account`.
  `voucher_type` derives from the received-in account type (Bank vs
  Cash). Cancel cascade in both directions reuses
  `utils.on_journal_entry_cancel` (generic over source doctype).
- **Student Fee Receipt Head** — child row holding `(head, amount)`.
- **Student Fee Refund** (submittable, `SRF-.YYYY.-`) — refund a paid
  admission fee. Mirror of Receipt with reversed JE legs: debits
  `Admission/Registration Fee (Provisional)`, credits `paid_from_account`.
  Same heads child table for itemised refunds. Soft-warns when the
  refund exceeds the student's total paid to date or when the student
  has no fee receipt on file; never hard-blocks. Orange-accented print
  format ("Admission Fee Refund Voucher"). Wired into the Backdating
  Policy as the 10th controlled doctype via `v1_3`/`v1_4` patches.
  Also carries the four read-only `income_*` tracking fields — see §8.
- **Student Fee Refund Head** — child row mirror of Student Fee
  Receipt Head: `(head, amount)`.

Receipt form behaviour (`student_fee_receipt.js`): admission_year
auto-defaulted to the current Indian FY (computed sync in JS, format
`FY YYYY-YY`); Student picker scoped to receipt's company; Fee Head
picker on each row scoped to student's course; Received In Account
picker scoped to company + Mode-of-Payment type (Bank or Cash);
switching student or company clears stale dependent fields. Inline-
create on the Student field for register-as-you-collect.

**Print Format**: green-accented receipt mirroring the Ex Student
Receipt style; itemised Fee Heads table replacing the Outstanding
Ledger block; amount-in-words; signature strip.

**Report — `Admission Fee Register`** (Script Report): flat list of
submitted receipts with KPI cards (Receipts count / Total Collected /
Distinct Students) and a bar chart of receipt count per Admission
Year when the result spans more than one year. Filters: Company,
From/To Date (defaults to current FY), Course, Admission Year, MOP.

Wired into the **Backdating Policy** as the eighth controlled
doctype; `v1_2/seed_student_fee_receipt_rule` patch adds the rule
row on already-deployed sites.

### 8. Retained Admission Fee → Income

When an admission fee is only *partly* refunded, the amount the
institution keeps stays parked in the `Admission Fee (Provisional)`
liability for that student. This books it out to income:

```
Dr  Admission/Registration Fee (Provisional) - {abbr}
Cr  Income From Admi Cancellation - {abbr}      (Income → Indirect Income)
```

- **`Student Fee Settings`** (Single, System Manager / Accounts Manager
  write, Accounts User read) — one optional field,
  `retained_fee_income_account`. Leave it blank and the account resolves
  **by per-company convention** to `Income From Admi Cancellation -
  {abbr}`, mirroring how the Admission Fee account is named. Set it only
  to override with a differently-named account.
- **`student_fee.get_retained_income_account(company)`** — override wins,
  else the convention name. Either path runs
  `_validate_income_account`: must exist, must be a ledger (non-group),
  and must belong to that company (ERPNext rejects a cross-company
  account in the JE).
- **`student_fee.book_income(refund, posting_date=None)`** (whitelisted)
  — posts the 2-line JE for the student's FULL current remaining,
  anchored to a submitted Student Fee Refund, then stamps that refund's
  `income_*` fields. Idempotent: one booking per refund.
- **"Remaining" is student-level**, computed across ALL of the student's
  submitted docs, not just the filtered window:
  `remaining = total paid − total refunded − income already booked`.
  So it stays correct regardless of the date filter and drops to zero
  once booked.
- **Cancel semantics** (`utils.py`): cancelling the **income JE** clears
  the booking *without* cancelling the refund; cancelling the **refund**
  reverses the income JE. That branch sits before the
  `custom_source_voucher` logic and cannot match a normal backend JE —
  the income JE is deliberately NOT linked back via
  `custom_source_voucher`.

**Report — `Student Fee Refund Income`** (Script Report): every submitted
refund in the window with Paid / Refunded / Remaining / income status,
KPI cards (Refunds · Total Refunded · Pending Income · Income Booked)
and a per-row **"Book as income"** button so the whole flow runs from one
screen. Pending Income is de-duplicated per student, so a student with
two refund rows is not counted twice. Balances come from
`_bulk_balances` — one grouped query per leg, not a query per row.
Filters: Company, From/To Date, Course, Status (All / Pending / Booked).

---
### 9. Dux Trial Balance

Replaces ERPNext's **Trial Balance** and **Trial Balance for Party** —
two disconnected reports that cannot see each other. This is one engine
(`report/dux_trial_balance/`) parameterised by a grouping, with a custom
Page (`/app/dux-trial-balance`) as the primary surface. The Page calls the
SAME `execute()`; it never recomputes, so the two cannot disagree.

Four views, one GL slice at different resolutions:

| View | Rows are |
|---|---|
| By Account | CoA tree, child values rolled into groups |
| By Party | every party, **all party types at once** |
| Account → Party | control accounts expanded into their parties, plus an explicit **Unattributed** row; other accounts open only when they carry party lines |
| By Company | one row per company, for trusts and comparison |

**A column per company** (By Account and By Party, two or more
companies). The strip above the page's table switches *Combined* /
*By company* and picks the figure shown: Closing, Opening, Debit or
Credit. A hand-picked selection of up to six companies opens By company.
With the `company_columns` filter the engine gives each row `cv`: per
company, aligned with the run's resolved companies, its six figures or
`None`. The consolidated figures are untouched (summed gross, netted
once) and each company's are netted on their own, so the columns add up
to the consolidated figure in signed terms.
- The consolidated Total is pinned beside the names. For Debit and Credit
  the bottom row is plain sums in both views. For Opening and Closing it is
  each company's own difference in By Account, nil when its books tie, and
  each company's net of parties in By Party. The By Account badge says how
  many companies are out on their own at the close: a consolidated tie can
  hide two companies out by opposite amounts.
- The *b/f* row is split by company and named neutrally when one company
  carries a loss and another a profit: in one `GROUP BY` on the aggregate
  tier (`tb_aggregate.unclosed_pl(..., by_company=True)`), one carry
  query per company it touches on the live tier.
- A company's cell opens that company's own ledger
  (`get_company_accounts` turns the row key back into its account; it
  takes ledger companies only, as a run resolves them); a dash is not a
  link. A By Party row names no account, so a party opens its Party
  Ledger on the account most of its lines sit on in that company
  (`get_party_account`). A party opened under a control row keeps each
  company's figure. Combined, a merged row names no ledger: a control
  account held by one company opens that one, any other row asks for
  *By company*. Elsewhere the row says whose ledger opens, not the run's
  first company: an Account → Party account row carries its company
  (`account_company`; not `company`, which the row filter searches), and
  the parties and Unattributed row under it are its. No drill reads the
  Account doctype on the desk, which a reader with only the trial balance
  role may not be allowed. A By Company row, a group, the *b/f* line and,
  by company, a row or party no company has a figure on (*Zero rows*) open
  nothing, and their names do not look like links. The classic report's
  own drills are simpler: they open the first company picked, and a By
  Party or By Company name carries no account, so only a one-company
  By Account or Account → Party run drills reliably there.
- Printing more than six company columns offers the workbook instead;
  what was run (every company picked, view, dates, source, tie, the row
  filter, the companies left out of the columns) prints above the table.
  Each run is numbered and an answer to an older one is dropped. Labels,
  drills, party loads and Excel follow the run that produced the table on
  screen; while a run is out, or after one failed, nothing redraws the
  previous table under the new ask, and once anything has run, a view
  picked with no company to run is refused, as Run is.
- Excel writes a sheet per figure (Total in column B, frozen with the
  names; a company with nothing is left out and named) plus the
  Consolidated sheet; every sheet's status line is read at the close and
  the other figures' sheets say so. The classic report's Compare =
  Company is built in one pass from the same rows, so each account is one
  row there too.

**Things that will bite you if you do not know them:**

- **No fiscal-year clamp.** ERPNext's `validate_filters` silently rewrites
  an out-of-year range, so a period spanning two fiscal years is not
  expressible there. Here Fiscal Year only fills the dates. This site has
  *overlapping* fiscal years (`2026-2027` Apr–Mar and `2026-2028`
  Jan–Dec), so never derive "the" fiscal year from a date.
- **P&L opening resets at the fiscal-year boundary**, and the amount
  removed is surfaced as a computed *Accumulated Loss/Profit b/f* row.
  Without it this ledger reads ~68 crore out of balance — which is
  exactly what ERPNext's own TB shows, unexplained. No Period Closing
  Voucher has ever been run here, so the reset happens at query time.
- **Cancelled entries: `is_cancelled = 0` alone is NOT sufficient.** An
  earlier note here said it was, measured on the dev ledger (5,088,888 GL
  rows, zero live rows with a cancelled parent). Dev never ran with the
  *immutable ledger* on. A site that did keeps, for every voucher
  cancelled in that window, the original rows and a reversal dated the
  day of the cancel, all unflagged: on production that was 13% of the
  live ledger across six voucher types. Counted, the pair inflates Debit
  and Credit alike and puts a dead voucher into any balance struck
  between its date and its cancel date — re-done opening entries made an
  April-end Trial Balance wrong on thousands of accounts — while the
  ledger pages showed nothing, so the row opened an empty ledger. The
  live slice, the carry-forward and the aggregate build all add
  `cancelled_vouchers.live_only("gle")`. It costs about a tenth of a
  second per company query. After deploying a change to that rule the
  aggregate must be rebuilt over its whole span (the `v1_8` patch does
  it); the nightly job only refreshes two months.
- **One wide `company IN (...)` GROUP BY is pathological here.** 69
  companies took 38–77s and blew gunicorn's 120s worker timeout, which
  surfaced as a bare "Internal Server Error" with nothing in the Error
  Log. Query **per company** and accumulate — the arithmetic is
  identical. This lesson has paid out three times now.
- **Party attribution is largely absent.** ~₹88.8M sits on
  Receivable/Payable accounts with no party at all, 93–100% of rows on
  some companies. The Unattributed row is permanent furniture, not an
  error state.
- **Every view carries the prior-year P&L, or it does not tie.** By
  Account and Account → Party add the computed *b/f* row (not with
  *Control accounts only*: that subset never ties). By Company folds each
  company's share into that company's own opening and closing
  (`carry_forward` on the row), also for a company whose narrowed slice is
  otherwise empty, so a company whose books tie reads nil; its workbook
  says so in a note under the status line. Without it every company of a
  trust read "out" by its own unclosed result.
- **Cost Center, Project and Party Type filters always read the live
  ledger.** The monthly aggregate has no such columns and used to drop the
  filter without a word. Live queries first find which companies have a
  matching line at all (`_touched_companies`: one `DISTINCT company` query,
  cached on the filters) and skip the rest, and the carry is narrowed the
  same way. `project` is not indexed on GL Entry, so a Project filter on a
  wide trust is a full scan (about 30 s on the dev data).
- **A comparison range resets at its own fiscal year.** The chosen Fiscal
  Year belongs to the main range only; `_build_comparison` clears it for
  the other range, and `tb_aggregate.unclosed_pl` takes the same date
  bounds as the live carry query.
- **By Party does not tie, by design.** Most of a ledger has no party, so
  its total is the net of the parties: message, page badge, summary card
  and Excel all say "net of parties", never "out of balance".
- **The colleges' charts have drifted apart.** Merged by name or number
  alone, a row sat under whichever parent the company read last: one
  college filing Temporary Opening under Equity pulled every college's
  Temporary Opening into Source of Funds (about 110 crore each on a
  ten-college trust), and Secured Loans, a group in one college and a
  ledger in the rest, put a college 16.6 crore out with group accounts
  hidden. The consolidated total still tied, so nothing said so.
  `_merge_keys` keeps such accounts apart: the placement most companies
  share keeps the row, the others become "X (under Parent)", and a group
  and a ledger of one name are two rows. Keys may then carry `KEY_SEP`
  (`\x1f`); reach a company's account through `get_company_accounts`,
  never by parsing a key.

**Trusts** use ERPNext's **native** company nested set (`parent_company` /
`is_group` / `lft` / `rgt`); selecting a group company expands to the
ledger companies of its subtree, read from that nested set
(`expand_company`). Do not build a parallel
hierarchy — production already maintains this one.

**Two tiers.** A few companies → live GL. A trust or many companies →
`Dux TB Period Balance`, rebuilt nightly, because live is not possible at
that width. The report **always states which source it used and when the
aggregate was built**.

**Roles** (seeded by `v1_5`): `Dux Trial Balance` reads;
`Dux Trial Balance Manager` also rebuilds the aggregate. Gating the
Report and Page records only hides it from the menu, so every page
endpoint (`api/trial_balance.py`) calls `require_access()` and then
`_guard()` for the user's Company User Permissions, and
`tb_aggregate.rebuild` calls `require_manager()`.

### 10. Students as ledger parties + Student Journal Voucher

`Student` (the app's own doctype) is an ERPNext **Party Type** (patch
`v1_6`, account_type Receivable). The per-company
`Admission/Registration Fee (Provisional) - {abbr}` account is the
**student ledger**: receipts, refunds, income bookings and Student
Journal Vouchers all post `party_type='Student'` on it, and a student's
balance is the GL sum by party (Cr = held for the student, Dr = owed).

- **The account keeps its blank `account_type`.** ERPNext only *requires*
  a party on Receivable/Payable accounts and only *forbids* one on
  accounts typed Bank/Cash/Income/… (`party.validate_account_party_type`),
  so a blank-typed liability takes a party without making it mandatory.
  Do **not** retype it — every party-less line (RV head-wise PhD receipts,
  manual JVs) would start failing. Upstream ERPNext has discussed closing
  this allowance; re-test a student JE on every ERPNext upgrade.
- **History is backfilled once**, by hand, not by a patch:
  `student_ledger.migrate(dry_run=1)` → read the report → `dry_run=0`.
  It only writes the party columns of existing lines (GL Entry + Journal
  Entry Account), proves every student's ledger balance equals the old
  document formula, and sets `Student Fee Settings.student_ledger_migrated`.
  Until that flag is set balances come from documents and the Student
  Journal Voucher refuses to post. `revert_migration()` undoes it until the
  first voucher is submitted.
- **Student Journal Voucher** — one voucher per student. Purposes:
  Transfer to Institute (posts *both* companies' JEs in one submit:
  Dr student / Cr Branch & Division here; Dr Branch & Division / Cr the
  ledger chosen at the institute there — never an income ledger),
  Fee Charged, Fine / Penalty, Concession (credits the student), Transfer
  to Another Student, Other Debit / Credit. A transfer can only move money
  actually held. Both JEs carry `custom_source_voucher`, so cancelling
  either — including the institute's — cancels the voucher and the other.
  Bulk Create (list view) makes one *draft* per student; submit from the
  list (Frappe backgrounds large bulk submits).
- **Branch & Division accounts** come from Inter-Company Transfer
  Settings (`inter_company_transfer.get_branch_account`) — same resolver
  ICT uses, so transfers net against the cash already moved by ICT.
- **Guards**: a Student on any Journal Entry must belong to the JE's
  company and sit on its student ledger (`validate_journal_entry` hook);
  once migrated, **every** line on the student ledger must name a student
  (head-wise PV/RV and manual JVs onto it are refused — they would move the
  account without moving any student); Payment Entry never takes a Student
  or the student ledger; a student's company is locked once anything is
  posted.
- **Cancel cascade is all-or-nothing** (`utils._cancel_parent_voucher`):
  if the parent voucher cannot be cancelled with the entry (e.g. the other
  company's period is closed), the whole cancel is refused and rolled back
  instead of logging and leaving a half-cancelled voucher.
- **Other side ledgers**: Receivable/Payable refused (need their own
  party); Bank/Cash refused only when they are *Assets* — the RGI chart
  types many income heads "Cash" (Student ID Card Fine …) and those must
  stay usable.

### 11. Set Project on a Purchase Order (late project tagging)

A PO is often raised, received and billed before anyone notices it never
named its project. ERPNext offers no way back: PO and GRN lock `project`
on submit, and on invoices and payments, where the field may be edited,
the save triggers a repost that `Repost Accounting Ledger Settings` must
whitelist (empty on both sites, so the save is refused). The Capital
Projects dashboard reads Committed from PO lines and Invoiced / Paid from
`GL Entry.project`, so a late tag has to reach the ledger.

`api/project_tagging.py` (`preview` / `apply` / `read_sheet`), driven from a
**Set Project** button on a submitted PO, a **Set Project** list action on
ticked POs, and **Set Project from Excel** in the PO list menu (the site
teams' sheet layout — PO Number / Vendor / Amount / Project Name, found by
header). One script, `public/js/purchase_order_project.js`, serves both the
form and the list.

- **Each PO line moves as one CHAIN with what was made from it**: PO line →
  GRN line (`purchase_order_item`) → invoice line (`po_detail` /
  `pr_detail`). ERPNext re-checks on every later document that a GRN /
  invoice line's project equals the line it came from, so a half-moved chain
  makes the next invoice or return unsaveable. Any link on a different
  project (unless *Replace* is ticked), in a frozen / closed period, or not
  readable holds the whole chain back, reported with the reason.
- **"On a project" means the effective project** — the line's own, else its
  header's — which is what the dashboard (`COALESCE`) and the posted ledger
  already treat it as. A blank line under a header on another project is
  NOT free to take.
- **Ledger, per document.** A GRN's GL rows carry its *header* project only
  (`add_gl_entry` never passes the line's); its stock rows point at their
  line and are tagged per line. An invoice wholly on one project gets every
  row tagged; a mixed one is re-derived in memory with `get_gl_entries` +
  `process_gl_map(merge_entries=False)` (how ERPNext posts an invoice) and
  paired row-for-row, since invoice / GRN ledger rows carry no
  `voucher_detail_no` (0 of 960 / 791 on production). Unpaired → left and
  reported; the preview already says so. Payments whose *every* reference
  belongs to the project, and journal rows whose own GL row can be
  identified, follow.
- **A blank line on a touched document inherits its own PO line's project.**
  Production GRNs receive two POs at once; without this, one tagged earlier
  left them "mixed" for no reason. **Only the project column ever changes.**
  Each changed document gets a timeline comment naming the POs that reached it.
- Roles: System Manager / Accounts Manager — it rewrites ledger rows.
  `read_sheet` only reads (and then deletes) an unattached file the caller
  uploaded in the last hour — anything looser lets a caller delete another
  file by URL. Sheet values are untrusted: the dialog escapes everything.

---


## Key Business Logic

- Auto-detect party type (Customer / Supplier / Employee) from a single
  search dialog on the Vouchers
- Party search dialog with keyboard navigation (arrow keys + enter)
- Amount auto-sums from party rows; head-wise auto-balances
- **Party + Head Entry**: party selection auto-fills the ledger account
  via `get_party_default_account`; backend JE populates `party_type` +
  `party` so ERPNext's native party validation runs (Sundry Creditors
  for Supplier, Sundry Debtors for Customer, etc.)
- Cancel a voucher → cancels all backend entries; cancel a backend
  entry directly → cancels the parent voucher
- `custom_remarks = 1` on Payment Entry; Reference No → UTR (Bank/UPI)
  or Cheque Number (Cheque)
- Backdating policy `validate` hook is the only cross-cutting guard;
  individual doctype controllers don't second-guess the date
- **Ledgers must tie**: every ledger surface routes its opening/closing
  through `_taccount_summary`, so Total Debit == Total Credit. The Day
  Book is the deliberate exception — one-sided per voucher, totals do
  not tie
- **Retained-fee income is one booking per refund**, sized to the
  student-level remaining, and is reversible from either end

---

## Pending Work

- [ ] Smoke tests for Formatted TB and Backdating (planned in
      `formatted_reports/PLAN.md` §5.3 — needs the marker assertion
      against the built bundle)
- [ ] Eventual merge of accumulated feature branches back into
      `version-1` so main reflects production reality
- [ ] Tag `formatted-tb-v1.0.0` for a clean rollback point on the
      formatted-TB feature

> **Note:** this repository is public. Keep credentials, tokens and
> internal hostnames out of committed files — including this one.

## Recently Completed

- [x] **Ex Student Journal Voucher** — a fee, a fine or a concession
      against an ex-student under chosen ledgers, which the module could
      not post before (it only knew openings, receipts, refunds and
      write-offs). One JE on Ex-Students Receivable and one student ledger
      row per ledger; Bulk Create for the same charge to many students and
      Upload Sheet for a column per ledger, both making drafts; a
      written-off student is never left in credit; print format; the
      Charged and Concession / Credit columns on Ex Student Outstanding;
      the 12th controlled doctype of the Backdating Policy (`v1_9`), with
      the `validate` hook Ex Student Refund had been missing
- [x] **Dux Trial Balance: a column per company** — By Account and By
      Party show each company's figure beside the consolidated one, on the
      page, in the workbook (a sheet per figure) and in the classic
      report's Compare = Company, which now puts each account on one row;
      the badge says how many companies are out on their own. The columns
      exposed a merged-chart error in the combined view too: accounts the
      colleges file under different parents now stay apart, so every group
      is the sum of its rows and every company's column matches its own
      trial balance. On the dev data a ten-college trust had 100 company
      group subtotals that disagreed with that company's own trial
      balance; across all five trusts none do now, on any row or figure
- [x] **Dux Trial Balance: views agree** — every view carries the
      prior-year P&L (By Company per company, Account → Party as the b/f
      row), Cost Center / Project filters are honoured on a trust, a period
      comparison no longer adds this year's carry to last year's column,
      By Party reads as a net of parties, Account → Party stops hanging a
      lone Unattributed under plain accounts, the pinned Total no longer
      shows rows through its nil cells, and the By Party and By Company
      workbooks say what their figures are. On the dev data a seven-company
      trust now reads the same difference in By Account, Account → Party
      and By Company, where two of them had read hundreds of crores out
- [x] **TDS on bills in the party ledger** — a party's journal / payment
      row opens to its whole voucher ("as per details"), so the TDS and
      other deductions taken on the supplier's own side of a bill JV show
      beside the gross head, and a row alone on its side names the
      parties opposite it (a contra between creditors, a claim that also
      pays a vendor). Receipts, refunds and payments made beside other
      heads, vouchers with another party on the row's side or on a
      journal that moves money, salary sheets and opening entries read
      as before. Display-time only, retroactive.
      Checked read-only against production:
      - 568 party ledgers, 9,247 rows, of which 1,328 changed, all on a
        supplier's credit (bill) side; TDS newly visible on 1,310 of them
      - none removed, no other field changed, no row's existing lines
        reordered, every new drill-down ties to its row
      - 1,988 of the 14,905 party journal / payment rows of FY 26-27
        open "as per details", 1,736 of them with TDS
      - 48 account ledgers identical
- [x] **Ex Student opening corrections** — Opening Adjustment voucher
      (posts only the per-student difference; CSV of correct openings),
      read-only student ledger rows, Amend fixed on Batch / Receipt /
      Writeoff, batch cancel refused under a live correction, and the Ex
      Student Reconciliation report with a nightly in-app gap alert.
      Production had 23 of 59 batches cancelled and re-entered to fix
      single figures, and five companies' GL out of step with the students
- [x] **Purchases in ledger Particulars** — supplier invoices read as the
      head bought (with a drill-down that ties to the bill), GRNs as
      their supplier with the items as narration, instead of "Stock /
      Asset Received But Not Billed". Display-time only, retroactive.
      Checked read-only against production: 57 ledgers, 12,495 rows,
      money identical, only PI/PR rows change, every drill-down ties
- [x] **Dux Trial Balance** — one engine, four groupings, replacing
      ERPNext's two disconnected trial balances. Free date range,
      native trust roll-up, monthly aggregate for wide multi-company
      runs, period/company comparison, inline party expansion on
      control accounts, drill-through into the Dux ledgers in a new
      tab, formatted xlsx export, and two dedicated roles. Validated
      against ERPNext's own Trial Balance: 113 accounts, zero
      differences on all six value columns, 0.45s against its 48.79s
- [x] **Party surfaced in ledger Particulars** — rows with no party of
      their own show the voucher's party, so a TDS ledger names the
      deductee instead of the expense head. Display-time only,
      retroactive
- [x] **Day Book one-sided Dr/Cr** — Tally shows each voucher's value in
      a single column by nature; per-row dates; responsive breakpoints
      and wrapping remark strings across all five report pages
- [x] **Party Trial Balance page** — per-party Opening / Debit / Credit /
      Closing matching ERPNext's column layout, party search, single
      Party column, and click-through into that party's Party Ledger
- [x] **Strict T-account layout** — opening on its natural side, closing
      carried down as a balancing contra, footer ties Debit == Credit,
      via one shared `_taccount_summary` helper
- [x] **"Various" drill-down** — per-row counter-account breakdown on
      screen, in print and in Excel, from one batched GL query
- [x] **Retained admission fee → income** — Student Fee Settings single
      doctype, `book_income` + account resolver, `income_*` fields on
      Student Fee Refund, two-way cancel handling, and the Student Fee
      Refund Income report with a per-row booking action
- [x] **Student Fee Refund** — submittable doctype mirroring Student
      Fee Receipt with reversed JE legs (Dr Admission/Registration Fee
      (Provisional), Cr Bank/Cash) and the same `heads` child table
      for itemised refunds. Soft-warns when the refund exceeds the
      student's total paid to date (via `get_student_paid_summary`)
      or when the student has no fee receipt on file. Never hard-
      blocks. Orange-accented print format ("Admission Fee Refund
      Voucher"). Wired into the Backdating Policy as the 10th
      controlled doctype via `v1_4` patch. Reuses
      `get_admission_fee_account`, `_validate_bank_cash_account`,
      `_submit_doc`, `_safe_cancel`, and the existing generic
      `on_journal_entry_cancel` cascade hook
- [x] **Ex Student Refund** — submittable doctype mirroring Ex Student
      Receipt with reversed JE legs (Dr Receivable, Cr Bank/Cash) and
      a ledger entry on the debit side. Soft-warns when paying a Dr-
      balance student or when refund exceeds available Cr; never hard-
      blocks. Orange-accented print format. Wired into the Backdating
      Policy as the 9th controlled doctype via `v1_3` patch. Reuses
      `_get_ex_student_accounts`, `_validate_bank_cash_account`,
      `_submit_doc`, `_safe_cancel`, and the existing generic
      `on_journal_entry_cancel` cascade hook
- [x] **Student Ledger page** — unified ex + new student statement,
      reusing the ledger renderer and workbook builder verbatim
- [x] **New Student Admission Receipts** — Course + Course Fee Head +
      Student + Student Fee Receipt + child table; receipt posts a
      single 2-line JE; polished print format; Admission Fee Register
      report with KPI cards; 32 new unit tests across the masters and
      receipt validation; wired into the Backdating Policy as the 8th
      controlled doctype via `v1_2` patch
- [x] **Backdating Policy** — Single doctype + 3 child tables + seed
      patch + backfill patch + per-rule `date_field` override; 27 unit
      tests; wired into 10 controlled doctypes via `doc_events`
- [x] **Formatted Trial Balance** — two-sheet polished xlsx, hooked via
      `app_include_js` with `Object.defineProperty` setter to survive
      ERPNext's lazy load
- [x] **Excel exports** for Dux Ledger / Day Book / Cash & Bank Book —
      green button on each Page, openpyxl-built workbook
- [x] **Ex Student Receipt and Ex Student Writeoff `posting_date`
      unlocks** — sister fixes to the PV/RV revert (commit `72cdc4c`)
- [x] **Combined Entry Mode** (Party + Head) on PV/RV from earlier
      branches — merged into ex-student tip

---

## Deployment

```bash
# On the target server — pick up changes from a branch
cd <bench>/apps/dux_voucher
git pull origin <branch>

cd <bench>
bench --site <site> migrate      # only when doctypes / patches change
bench --site <site> clear-cache
bench build --app dux_voucher    # only when JS / CSS bundles change

# IMPORTANT: bench restart is a NO-OP on the dev host — that account
# cannot sudo supervisorctl. Always reload via SIGHUP:
pkill -HUP -f "gunicorn.*frappe"
```

Browser hard-refresh (Ctrl+Shift+R) when a JS bundle hash changes.

**One-time, after the deploy that introduced students as ledger parties**
(§10) — attach students to historic lines, dry run first:

```bash
bench --site <site> execute dux_voucher.dux_voucher.api.student_ledger.migrate --kwargs "{'dry_run': 1}"
bench --site <site> execute dux_voucher.dux_voucher.api.student_ledger.migrate --kwargs "{'dry_run': 0}"
```

Read the dry-run report before the real run: `off_account` lists receipts
that credited a different ledger, `mismatches` should contain only those
students, `student_moved_company` lists lines left alone because the
student now belongs elsewhere, and `unattributed` is what stays on the
account with no student (manual JVs). The real run refuses while
`off_account` is non-empty — re-run with `'accept_off_account': 1` and
immediately post one *Other Credit to Student* voucher per receipt
(Dr the ledger it hit / Cr the student). It also rebuilds the Dux TB
monthly aggregate for the companies it touched.

Frappe **Pages** (`page/*.js`) load from disk per request — no build and
no migrate needed, a hard refresh is enough.

**Production flow:** edits land on dev first → `git push origin
<branch>` → on production `git pull` + the migrate/build/HUP trio above.
No `bench restart` anywhere.

### Dev-server gotcha — reports disappearing

The dev bench carries 30+ apps and something in its deploy cycle
periodically deletes standard `Report` records; with `developer_mode=1`
that also removes the report folder from disk. Symptom: `git status` in
the app shows report files as deleted, and the report 404s in Desk.
Recovery is non-destructive:

```bash
cd <bench>/apps/dux_voucher
git checkout -- dux_voucher/dux_voucher/report/
bench --site <site> migrate      # re-imports the standard Report records
bench --site <site> clear-cache
```

Production has never been affected.

---

## Gotchas learned the hard way

- **`frappe.db.get_value` rejects SQL aggregates as column strings** —
  `["SUM(x) AS y"]` throws "SQL functions are not allowed as strings in
  SELECT". Use `frappe.db.sql` for aggregates.
- **JS `validate(frm)` runs BEFORE the server computes read-only fields**
  — a controller-computed field like `total_amount` is still `0` in the
  client `validate`. Sum the live grid instead:
  `(frm.doc.heads || []).reduce((s, r) => s + flt(r.amount), 0)`.
- **Amending a cancelled submittable → "Cannot link cancelled document"**
  — `Document.insert` runs `_validate_links()` *before* `before_insert`,
  so cleanup there is too late. Override `insert()` and clear
  `backend_je` / `is_posted` when `amended_from` is set. Already applied
  to PV, RV, Student Fee Receipt, Student Fee Refund, Ex Student Refund.
- **A corrupted DocType JSON can hide for weeks** —
  `student_fee_receipt.json` was once overwritten with Print Format
  content. The site kept working (the DocType was already in the DB) but
  `bench migrate` silently skipped it, so JSON edits stopped applying.
  Sanity-check that a doctype JSON says `"doctype": "DocType"` before
  assuming a migrate no-op is fine.
- **Form handlers on a child table are kept by the child doctype alone.**
  `frappe.ui.form.on("<Child DocType>", …)` fires in EVERY form whose
  table uses that child doctype, once the script has been loaded in the
  browser. `Student Journal Voucher Head` is the table of both Student
  Journal Voucher and Ex Student Journal Voucher, so each script's row
  handlers start with a `frm.doctype` check; without it one form's
  handler runs inside the other and fails on fields that are not there.
- **Never put two git worktrees on the same branch.** A branch ref is
  shared across worktrees, so when one session commits, the ref advances
  underneath the other while its files stay old — and git reads that gap
  as "delete everything new". Work in the main checkout, or let the tool
  create a worktree on its own scratch branch.

---

## Source layout cheatsheet

Notable cross-cutting files when you need to find something fast:

| Concern | File |
|---|---|
| `doc_events`, `app_include_js`, fixtures, permissions | `dux_voucher/hooks.py` |
| Cancel-cascade between PE/JE and parent vouchers | `dux_voucher/dux_voucher/utils.py` |
| Posting-date enforcement | `dux_voucher/dux_voucher/api/backdating.py` |
| Admission-fee + retained-income account resolvers, `book_income` | `dux_voucher/dux_voucher/api/student_fee.py` |
| Page reports + xlsx exports | `dux_voucher/dux_voucher/api/reports_api.py`, `reports_export.py` |
| T-account opening/closing maths (all ledger surfaces) | `reports_api.py` → `_taccount_summary` |
| Party ledger journal / payment drill-down ("as per details") | `reports_api.py` → `_voucher_makeup` |
| Day Book particulars resolution | `reports_api.py` → `_build_day_book_particulars_map` |
| Party Trial Balance page | `dux_voucher/dux_voucher/page/dux_party_trial_balance/` |
| Party Trial Balance backend | `reports_api.py` → `get_party_trial_balance` |
| Student Ledger page (ex + new student) | `dux_voucher/dux_voucher/page/dux_student_ledger/` |
| Student Ledger backend (`get_student_ledger`, `search_students`) | `dux_voucher/dux_voucher/api/reports_api.py` |
| Formatted TB workbook builder | `dux_voucher/formatted_reports/trial_balance/builder.py` |
| Site-wide settings doctypes | `doctype/dux_backdating_settings/`, `doctype/student_fee_settings/` |
| Student Fee Receipt controller + JE posting | `dux_voucher/dux_voucher/doctype/student_fee_receipt/student_fee_receipt.py` |
| Student Fee Receipt form behaviour (picker filters, FY default) | `dux_voucher/dux_voucher/doctype/student_fee_receipt/student_fee_receipt.js` |
| Student Fee Refund controller + income fields | `dux_voucher/dux_voucher/doctype/student_fee_refund/student_fee_refund.py` |
| Admission Fee Register report | `dux_voucher/dux_voucher/report/admission_fee_register/` |
| Student Fee Refund Income report | `dux_voucher/dux_voucher/report/student_fee_refund_income/` |
| Trial Balance engine (all four views) | `dux_voucher/dux_voucher/report/dux_trial_balance/dux_trial_balance.py` |
| Accounts merged across companies, and kept apart | `dux_trial_balance.py` → `_merge_key`, `_merge_keys` |
| Company columns (`cv`) on the page / in Excel | `page/dux_trial_balance/dux_trial_balance.js` → `_coCells`; `reports_export.py` → `_tb_company_sheet` |
| Trial Balance page (the primary UI) | `dux_voucher/dux_voucher/page/dux_trial_balance/dux_trial_balance.js` |
| Trial Balance API + role guards | `dux_voucher/dux_voucher/api/trial_balance.py` |
| TB monthly aggregate + nightly job | `dux_voucher/dux_voucher/api/tb_aggregate.py` |
| Which GL rows count as live (cancelled-voucher rule, all reports) | `dux_voucher/dux_voucher/api/cancelled_vouchers.py` → `live_only` |
| Closing a transfer the other company booked by hand | `dux_voucher/dux_voucher/api/ic_hand_booking.py`; `doctype/inter_company_transfer/` → `close_as_booked_by_hand`, `reopen_hand_booking` |
| TB Excel export | `reports_export.py` → `export_trial_balance_xlsx` |
| Voucher controllers | `dux_voucher/dux_voucher/doctype/{payment,receipt}_voucher/` |
| Ex-student lifecycle | `dux_voucher/dux_voucher/doctype/ex_student*/` |
| Ex-student opening corrections + CSV matching | `doctype/ex_student_opening_adjustment/`, `api/ex_student_api.py` |
| Ex-student fees, fines, concessions; bulk create; sheet upload | `doctype/ex_student_journal_voucher/` (`check_head`, `bulk_preview` / `bulk_create`, `import_from_sheet`) |
| Ex-student GL reconciliation + nightly alert | `api/ex_student_recon.py`, `report/ex_student_reconciliation/` |
| Set Project on a PO and everything made from it | `dux_voucher/dux_voucher/api/project_tagging.py` + `public/js/purchase_order_project.js` |

For exact source, browse on GitHub or `git ls-files` on the server.
