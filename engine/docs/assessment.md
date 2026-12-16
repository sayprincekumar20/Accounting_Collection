# Phase 1D: customer assessment and Zoho change proposals

After extraction, the worker assesses the customer (job status `ASSESSED`):
`GET /v1/jobs/{id}/assessment`, or offline: `scripts/assess_account.py samples/<account_id>`.

## 1. Facts and cross-document checks

| Attribute | Sources (preference order) | Disagreement |
|---|---|---|
| owner_name | DTI owner, permit owner, government ID holder, BIR taxpayer (sole proprietors only) | **CRITICAL** |
| tin | BIR 2303, TIN on a government ID (first 9 digits) | **CRITICAL** |
| business_name | DTI business name, BIR trade name, permit business name | WARNING |
| registered_name | BIR taxpayer name | WARNING |
| address | BIR registered address, permit business address | INFO (stall vs residence is normal) |

Matching rules learned from real documents: `DELA CRUZ, JUAN` = `JUAN DELA CRUZ`; middle initials
ignored; a left-out middle name is LIKELY_SAME; possessives/legal suffixes ignored in business
names; address abbreviations (BLK, LT, BRGY, ST, PH...) and filler words (CITY, OF, PHILIPPINES...)
normalized; one address containing the other is SAME; **any changed number is DIFFERENT**.

## Customer Information Sheet and other data

- RGF's own **Customer Information Sheet** (.xlsx) is read directly from its cells (no OCR, no
  AI): TIN, company name, trade name, addresses, contact person and position, email, phone
  (leading 0 restored), receivers, etc. It is self-declared, so it confirms documents (e.g. TIN)
  but never outranks the BIR 2303 / DTI / permit. Its contact person counts as the owner only if
  the position says Owner.
- The AI also returns **every other labelled item** on a document (`other_fields`): telephone,
  email, BIN, eOR No., employees... Emails and phone numbers are used as contact facts.
- `document_data` in the assessment (and `extracted_data.json` from `assess_account.py`) holds
  everything read from every file, next to the Zoho values.
- Contact proposals: **Email, Phone, Contact_Person** - fill only (an existing Zoho value is
  shown as DIFFERS, never overwritten). Different emails/phones across sources are normal
  (status DIFFERS, INFO).

Other rules from real customers: a business name differing by a misread letter or two (>= 90%
similar, same numbers) is LIKELY_CONSISTENT; a required document whose validity is UNKNOWN blocks
ACTIVE.

**Expiry dates (rules-1.1):** only printed expiry dates are used. A document without one is
NO_EXPIRY ("No expiry date printed on this document", WARNING for the reviewer to check) and
counts as valid. Assumed expiries are added per document type in the rule book
`policy.ASSUMED_EXPIRY`, e.g. `{"MAYORS_PERMIT": "DEC_31_OF_ISSUE_YEAR"}` (then VALIDITY_DERIVED).
The engine re-applies the current rules at every assessment, also to cached AI results.

## 2. Proposals for Zoho

| Action | Meaning |
|---|---|
| FILL | Zoho is empty; documents give the value |
| CORRECT | Zoho differs; documents give the value (with reason, e.g. Owner_Name holds the sales rep) |
| MATCH | Zoho already agrees |
| DIFFERS | Zoho differs but is never changed automatically (Account_Name, address, line of business) |
| REVIEW_CONFLICT | Documents disagree; the reviewer chooses |
| HOLD | Documents disagree on owner/TIN: **nothing** is applied until the reviewer confirms which documents belong to the customer; suggestions stay visible |
| NO_PICKLIST_VALUE | e.g. Corporation: the Zoho picklist has no value for it |
| ATTACH | Put the latest valid document into the empty fileupload field |

Fields: Owner_Name, Tax_Identification_Number_TIN, Type_of_Business_Organization,
Invoice_Company_Name (registered name for corporations), Business_Style, Billing_Street,
Account_Name (compare only), Business_Permit / BIR_Registration_COR / Business_registration.
Confidence = best source confidence + 0.05 per agreeing document (max 0.98); below 0.6 = needs
attention.

## 3. Recommendation (DRAFT rules: `app/assessment/policy.py`, needs business sign-off)

Required documents: sole proprietorship = BIR 2303 + DTI + Mayor's permit; corporation or
partnership = BIR 2303 + SEC + Mayor's permit; unknown = BIR 2303 + Mayor's permit.

1. Critical cross-document conflict, missing required document, or critical document issue
   (e.g. BRANCH_MISMATCH) -> **MANUAL_REVIEW**
2. Otherwise an expired required document -> **INACTIVE** (`EXPIRED_REQUIRED_DOCUMENT` can be
   switched to MANUAL_REVIEW for a renewal grace period)
3. Otherwise -> **ACTIVE**

Every recommendation and proposal goes to a human reviewer (Phase 3) before Zoho is changed.

## Results on the real test customers (2026-10-07, using verified values)

| Customer | Recommendation | Main reasons |
|---|---|---|
| Meat shop, Laguna | INACTIVE | DTI and Mayor's permit expired; Owner_Name -> owner (Zoho had sales rep); TIN, business type filled |
| Bistro, Tacloban | INACTIVE | 2025 Mayor's permit expired; owner, TIN, type, invoice name filled |
| Account with permit + ID | MANUAL_REVIEW | permit and ID belong to different people (all changes on HOLD); BIR 2303 missing |
| Restaurant branch (corporation) | MANUAL_REVIEW | SEC certificate and Mayor's permit missing; brand name differs from registered name |

## Activation checks (rules-1.2)

Besides valid, consistent documents, an Account becomes **Active automatically** only if:

| Check | Passes when |
| --- | --- |
| Payment Terms is COD | `Credit_Terms` is "COD" / "Cash on Delivery" (the button also refuses non-COD accounts) |
| Accounting or primary contact | a Contact of the Account with "Contact of" (or Department / Position / Category) = Accounting, **or** marked as the primary contact (`Account_Primary_Contact` / `Primary_Contact` = true), with a name, a mobile number in Philippine format (Mobile, or Phone if Mobile is empty: 09XX XXX XXXX / +63 9XX XXX XXXX; shown as +63 9XX XXX XXXX) and an email in a valid format. Values are taken as the sales team entered them: only the format is checked, on the qualifying contact only |
| TIN | the Account's TIN equals the BIR 2303 TIN (format ignored), or it is filled/corrected automatically in the same run |
| Invoice Company Name | matches the registered name (corporations) / business name, or is filled automatically |
| Billing Address | Street + City + Province + Code match the BIR 2303 address, or an empty address is filled automatically |

"Automatically" = the update passes the auto-apply rules (confidence >= 0.95, OCR-confirmed).
A check that is not met makes the recommendation MANUAL_REVIEW; the review record lists every
check (OK / AFTER UPDATE / NOT MET) under "Activation checks". The values and field names are in
`app/assessment/policy.py` (COD_PAYMENT_TERMS, CONTACT_ROLE_FIELDS, ACCOUNTING_ROLE, PRIMARY_CONTACT_FIELDS, ph_mobile).


## rules-1.3 (2026-11-23): one valid document is enough

`policy.ACTIVATION_DOCUMENTS = "ANY_ONE"`: when at least one required document is valid, its values
are correct (the five activation checks pass) and no document is expired or in conflict, the
recommendation is ACTIVE; the missing documents are listed "still to collect" and raised as
alerts. With no valid document, an expired document or a conflict, nothing changes from
rules-1.2. `"ALL_REQUIRED"` restores rules-1.2. Activation runs through the Zoho function behind
the Accounts "Activate or Inactive" button when `ZOHO_ACTIVATE_FUNCTION` is set, with its own switch
`AUTO_ACTIVATE_MODE`, and is confirmed by reading Customer Status back.


## rules-1.4 (2026-11-23): an expired document alerts, it does not block

`policy.EXPIRED_REQUIRED_DOCUMENT = "ALERT"` (business decision "for now"): an expired required
document still counts as present; when the activation checks pass, the account is activated and an
URGENT "expired, collect the renewal" alert is raised; the activation email's subject says
"expired document to renew" and lists them, the Cliq message too. `"INACTIVE"` (rules-1.2/1.3) or
`"MANUAL_REVIEW"` restore the stricter behaviour.


## rules-1.5 (2026-11-24): contacts, Channel, Wet Market

- **All channels:** the Accounting or primary contact needs a name and a PH mobile **or** a valid
  email (before: both).
- **Channel** (Account field Channel) is recorded on every assessment and shown on the review.
- **General Trade - Wet Market:** any one valid business document of this customer is enough (BIR
  2303, DTI, SEC, Mayor's permit, barangay clearance, food safety permit); TIN is checked only when
  a TIN is on the documents; Invoice Company Name and Billing Address only need to be filled;
  activation needs COD, the contact and one document confirmed as this customer's (name or TIN).

- **Contact details (Phone, Email)** are proposed only from the customer's own form (Customer
  Information Sheet / credit application fields), never from numbers printed elsewhere, and never
  Rare Global Food's own (policy.OWN_PHONES, OWN_EMAIL_DOMAINS: e.g. 02-886-8579 on the Credit
  Application letterhead).


## rules-1.6 (2026-11-27): billing address split into Zoho's fields

The address of one document, by priority Customer Information Sheet (billing address) > BIR 2303
(registered address) > Mayor's permit (business address), is split (app/assessment/address.py) into
Billing_Street, Billing_Barangay, Billing_City1 (lookup to Master_Location), Billing_Province (the
picklist; Metro Manila cities give "National Capital Region (Manila)") and Billing_Code (ZIP). Each
part is a review row: empty -> fill, same -> information only, different -> the reviewer decides.
On approval the city is written as the Master_Location record found by name (variants: "X City",
"City of X", without ñ); a city not in the list is not written (row failed with the reason).


## BIR 2303 first for TIN and address (Dec 2026)

When the account has a BIR 2303 that gives the value, the TIN and the address (the five billing
fields and the "Billing Address matches the BIR 2303" check) come only from it
(`assess.OFFICIAL_SOURCE`); the same values on other documents are shown on the review as "Seen on
the documents (not written)" but not used. When there is no BIR 2303 (or it does not show that
value), the other documents are used: for the address the Customer Information Sheet, then the
Mayor's permit; for the TIN the other documents in their usual order. Proposals are always
decided by a reviewer.

## rules-1.7 (2026-12-02): real Channel value; Government ID for Wet Market

- Zoho's Channel picklist value is **"General Trade - Traders/Wet Market"**. The 1.5 rule only
  matched "General Trade - Wet Market", so real Wet Market accounts were checked with the full
  business rules. Both values (spacing and dash variants ignored) now use the Wet Market rule.
- Wet Market: a valid **Government ID** (driver's license, etc.) also counts, but only when the
  name on it matches the Account's Owner Name or its Accounting / primary contact.
- Unchanged: COD and the contact (name + PH mobile or email) are still required; other channels
  do not count a Government ID.

## rules-1.8 (2026-12-16): PH mobile number required for the contact

- Activation check "Accounting or primary contact": the contact needs a **name** and a valid
  **Philippine mobile number** (e.g. 0917 123 4567). An email is optional: shown when present,
  noted when its format is wrong, never required. An email without a mobile no longer passes.
- The number is taken from the Contact's Mobile field, or from Phone when Mobile is empty or not
  a PH mobile (e.g. a landline in Mobile and the cell in Phone).
- All channels, Wet Market included.
