# Zoho WorkDrive client folders

On every verification (Verify Account and batch checks) the engine first looks for the client's
folder and makes it only if missing:

```
Client Documents / <Account Name> (<Customer Number>) / 1. Order Documents
                                                      2. Company Documents
                                                      3. Other Documents
```

Example: `Client Documents / ZOHO FORM TEST ACCOUNT (RGFC-00545) / ...`. An existing client folder is
reused (same name, or a name ending with `(RGFC-00545)`; an older `NAME+RGFC-00545` folder is
renamed), and only missing subfolders are created. An
older `1. Orders Documents` subfolder is renamed to `1. Order Documents`. Characters WorkDrive does not allow
(`\ / : * ? " < > |`) become `-`. The files in the Account's **Attachments** related list are
copied into `2. Company Documents`; a file whose name is already there is skipped, so re-checks
never duplicate. An Account without a name or Customer Number gets no folder (job warning
`WORKDRIVE_SKIPPED`). Any WorkDrive problem is a job warning (`WORKDRIVE_FAILED`); the verification
itself is never affected.

## Switch on

1. Zoho API Console (Self Client): generate a grant code with scopes
   `WorkDrive.files.ALL,WorkDrive.team.READ` and exchange it (`scripts/zoho_auth.py exchange-code`).
   Use this token as `ZOHO_WORKDRIVE_REFRESH_TOKEN` (or add the scopes to the CRM token).
2. Open the *Client Documents* team folder in WorkDrive; copy the long id in the address after
   `/ws/` into `WORKDRIVE_PARENT_FOLDER_ID`. The Zoho user of the token must be able to add to it.
3. `WORKDRIVE_ENABLED=true`, redeploy.

Other settings: `WORKDRIVE_IN_BATCHES` (default `true`; `false` = only Verify Account), `WORKDRIVE_SOURCES` (default `["ATTACHMENT"]`; add `"FILE_FIELD"` for the file
fields such as Business_Permit, `"NOTE_ATTACHMENT"` for Note files), `ZOHO_WORKDRIVE_URL`
(default `https://workdrive.zoho.com/api/v1`; other data centers: `.eu`, `.in`, ...).

Limits: the client folder is found by listing the parent folder (50 per call), so it gets slower
with many thousands of clients. The folder name is not renamed when the Account name changes.

## File names in 2. Company Documents

Each copy is named by the document type the engine detected, plus the customer number:
`BIR 2303 (RGFC-00545).pdf`, `Mayors Permit (RGFC-00545).jpg`, `DTI Certificate (...)`,
`SEC Certificate (...)`, `Barangay Clearance (...)`, `Government ID (...)`,
`Food Safety Permit (...)`, `GIS (...)`. A file of unknown type keeps its own name plus the
number (`IMG_0012 (RGFC-00545).jpg`). Readable files are copied after reading; files the engine
cannot read are copied at once under their own name. A second file of the same type gets
`(2)`, `(3)`. Content copied before (and still in the folder) is not copied again; a copy
deleted in WorkDrive is made again on the next check.
