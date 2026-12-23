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
| New, Edit | Built for draft bills, for employees signed in with their own name (see below) |
| Submit, Record Payment, Clone, Void, Delete, uploads | Not built: each needs Prince's approval |

## New Bill, Edit Bill and Record Payment (inspected 23 Dec 2026, nothing saved)

**New Bill** (* required)
- Vendor Name*, Branch. After a vendor is chosen: currency, billing address, vendor details panel.
- Bill#*, Order Number, custom fields For Validation and 2307 (tick boxes), Bill Date*, Transaction Posting Date
  (default today, not on the PDF), Due Date, Payment Terms, Accounts Payable, reverse charge tick box.
- Above the lines: Warehouse, Tax Exclusive / Inclusive, discount level (At Transaction Level), Price List.
- Line columns: Item Details, Account, Vendor Rate, Vendor Item Name, Vendor SKU, Quantity, Rate, Tax, TDS
  (withholding; seen once a vendor is set), Customer Details, Amount. Add New Row, Add Landed Cost, Bulk Actions.
- Totals: Sub Total, Discount (%), TDS, Adjustment (its label can be edited), Total.
- Notes (not on the PDF), files (at most 5, 25 MB each). Save as Draft, Save and Submit, Cancel, Make Recurring.

**Edit Bill**: the same form, filled. Buttons Save, Save and Submit, Cancel.

**Record Payment**: Branch, Payment Made*, Deduct TDS, Bank Charges, Payment Mode, Payment Date*, Transaction Series,
Payment #*, Payment Made on, Paid Through*, Reference#, Release Date*; more fields below were not captured.

**Who can do what (as seen with this login)**
- Draft: Edit, Submit for Approval, Void, Record Payment, Clone, Make Recurring.
- Approved and open: Record Payment, Void, Expected Payment Date, Clone. Edit is refused: "This bill has been approved
  and you don't have permission to edit this bill".

**Built in the Finance Hub (step 1)**: vendor with billing address, Branch, Bill#, Order Number, tick boxes, three dates,
Payment Terms (fills the due date), Tax Exclusive / Inclusive, lines (item or free text, account, quantity, rate, tax,
TDS, reporting tags), Adjustment, Notes, Save as Draft / Save, Cancel. Different from Zoho: no Save and Submit, Discount,
Warehouse, Price List, Vendor Rate / Item Name / SKU and Customer columns, Landed Cost, Accounts Payable, files; reporting
tags sit under each line; dates use the browser's date box. Branches, tags and TDS taxes offered are those used on the
latest 500 bills. The sums are a preview; Zoho's own figures are shown after saving.

**Learned**: line reporting tags (Accounting Tags, Segment, Supplier classification) are mandatory in
the records Zoho sends, but were not seen on the form; warehouse and price lists are not in our copy.

## Data rules learned
- "Transaction Posting Date" is `txn_value_date`.
- `is_inclusive_tax`: the record holds amounts without tax, Zoho prints lines and Sub Total with it.
- Withholding (`tds_summary`) is taken off before Total.
- A bill turns overdue without an edit, so without a webhook: Open, Overdue and Unpaid are worked out from the due date.
