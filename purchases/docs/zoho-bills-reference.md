# Zoho Books' Bills page: the reference for our Purchases pages

Inspected on Rare Global Food's own Zoho Books on 23 Dec 2026, viewing only. Check this before changing a page.

| Zoho Books | Finance Hub |
| --- | --- |
| Search in the dark top bar, `/` shortcut | Same |
| View menu with search: All, Draft, Pending Approval, Open, Overdue, Unpaid, Partially Paid, Paid, Void | Same |
| Views Self-billed Invoices, Self-Billed Debit Notes, Yet To Be Received, Received; New View; favourite stars | Not built |
| Payables bar, Hide. Due Within 30 Days includes bills due today | Same |
| 10 columns of 150 px, sideways scroll, sticky titles, Customize Columns, Clip Text | Same (choices kept per browser) |
| Sort by: 9 choices, default Created Time, newest first | Same |
| Import Bills, Preferences, calendar view | Not built (Zoho settings and writes) |
| Tick rows: Bulk Update, PDF, print, Record Bulk Payment, Submit for Approval | Export Selected only |
| Pager: 25 per page, total count | Same (25, 50, 100, 200) |
| Open bill: 360 px list on the left, bill on the right | Same; the address carries `?open=<id>` |
| Submitted / Approved by, View Approval Details | Same |
| Related tabs: Payments Made, Purchase Orders | Same; read from the bill itself until those modules are imported |
| Paper: status ribbon, logo, dark line table, totals | Same |
| What's Next strip (draft, pending approval) | Same; its button opens Zoho |
| Attachments popup | Names and sizes; files open in Zoho |
| Comments & History | History from the record; Zoho's comments are not in the copy |
| Journal | Not built: not in the copy, one more API call per bill |
| New, Edit, Record Payment, Clone, Void, Delete, uploads | Not built: writes to Zoho need Prince's approval |

The New Bill form could not be inspected: the Zoho login used has no permission to create bills.

## Data rules learned
- "Transaction Posting Date" is `txn_value_date`.
- `is_inclusive_tax`: the record holds amounts without tax, Zoho prints lines and Sub Total with it.
- Withholding (`tds_summary`) is taken off before Total.
- A bill turns overdue without an edit, so without a webhook: Open, Overdue and Unpaid are worked out from the due date.
