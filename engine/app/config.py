"""Application settings, loaded from environment variables (or a .env file)."""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Account fileupload fields that may hold customer documents (api names from Zoho field metadata).
DEFAULT_FILE_FIELDS = [
    "BIR_Registration_COR",
    "Business_registration",
    "Business_Permit",
    "General_Information_Sheet",
]


# Account fields saved in each job's snapshot. Later phases compare documents against these, and
# the write-back step uses them to detect CRM edits made during review.
DEFAULT_SNAPSHOT_FIELDS = [
    "id", "Account_Name", "Invoice_Company_Name", "Inventory_Customer_Number",
    "Customer_Status", "Lead_Category", "Credit_Terms", "Owner",
    "Owner_Name", "Owner_Position", "Owner_Address",
    "Type_of_Business_Organization", "Business_Style",
    "Tax_Identification_Number_TIN", "Corp_Tax_Cert_No",
    "Billing_Street", "Billing_Barangay", "Billing_City", "Billing_City1",
    "Billing_Province", "Billing_State", "Billing_Code", "Billing_Country",
    "Shipping_Street", "Shipping_Barangay", "Shipping_City", "Shipping_Province",
    "Shipping_State", "Shipping_Code",
    "Email", "Phone", "Phone_Number", "Contact_Number", "Contact_Person", "Employees",
    "Delivery_Permit", "Special_Permit",
    "BIR_Registration_COR", "Business_registration", "Business_Permit",
    "General_Information_Sheet",
    "Created_Time", "Modified_Time", "Modified_By",
]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"
    log_level: str = "INFO"
    api_key: SecretStr

    database_url: str = "postgresql+psycopg://dv:dv@localhost:5432/dv"
    redis_url: str = "redis://localhost:6379/0"

    zoho_accounts_url: str = "https://accounts.zoho.com"
    zoho_api_domain: str = "https://www.zohoapis.com"
    zoho_api_version: str = "v8"
    zoho_client_id: str
    zoho_client_secret: SecretStr
    zoho_refresh_token: SecretStr
    zoho_max_retries: int = 5
    # ---- Zoho WorkDrive: a folder per client (see docs/workdrive.md) ----
    workdrive_enabled: bool = False
    zoho_workdrive_url: str = "https://workdrive.zoho.com/api/v1"
    # refresh token with WorkDrive.files.ALL + WorkDrive.team.READ; empty = the CRM token
    zoho_workdrive_refresh_token: SecretStr | None = None
    # id of the "Client Documents" team folder (the long id in its WorkDrive web address)
    workdrive_parent_folder_id: str = ""
    workdrive_sources: list[str] = ["ATTACHMENT"]   # which Zoho files are copied
    workdrive_in_batches: bool = True   # batch checks also make the folder / copy the files
    # ---- reliability: job recovery, alerts, execution logs ----
    job_lock_ttl_seconds: int = 900          # a job lock lives this long without a heartbeat
    job_recover_after_minutes: int = 10      # no progress this long, no lock: re-queue the job
    job_max_recoveries: int = 3              # then the job is closed as failed
    job_max_minutes: int = 240               # no lock and older than this: closed as failed
    alert_emails: str = ""                   # comma list; empty = no alert emails
    alert_batch_completed: bool = False      # email when a batch finishes (off: see the Logs tab)
    alert_failure_rate: float = 0.3          # batch: alert when this share of checks failed
    alert_failure_min_checks: int = 5        # ... once at least this many have finished
    alert_failed_jobs_per_hour: int = 5      # any source: alert when this many fail in 1 hour
    alert_service_down_minutes: int = 10     # scheduler / worker quiet this long: alert
    log_to_database: bool = True             # INFO+ engine logs into execution_logs
    log_retention_days: int = 90
    workdrive_rate_per_minute: int = 60      # all processes together (F7008 throttling)
    workdrive_max_uploads: int = 2           # uploads at the same time, all processes together
    workdrive_max_retries: int = 6           # throttled / server error: retries per call
    workdrive_backoff_base_seconds: float = 2.0   # 2, 4, 8, ... seconds, with jitter
    workdrive_backoff_max_seconds: float = 120.0
    zoho_timeout_seconds: float = 60.0
    zoho_file_fields: list[str] = DEFAULT_FILE_FIELDS
    zoho_snapshot_fields: list[str] = DEFAULT_SNAPSHOT_FIELDS

    storage_backend: str = "local"  # "local" | "s3"
    storage_local_dir: str = "/data/files"
    s3_endpoint_url: str | None = None
    s3_region: str = "ap-southeast-1"
    s3_bucket: str = "dv-documents"
    s3_access_key_id: SecretStr | None = None
    s3_secret_access_key: SecretStr | None = None

    max_file_bytes: int = 25 * 1024 * 1024
    # false = no document copies kept: after each job the downloaded files, page images and
    # page OCR text are deleted; only fingerprints and verification results remain (Zoho keeps
    # the documents). Re-checks download again from Zoho and reuse cached AI results by hash.
    keep_document_files: bool = False

    # Pull mode: the Verify Account button only marks the Account in Zoho; the engine polls for
    # marked Accounts (no inbound connection to the engine needed: works behind any router).
    # ---- Reviews in the Accounts dashboard (engine review API) ----
    engine_reviews: bool = False             # create a review in the engine for the dashboard
    review_image_days: int = 30              # keep review page images N days after closing
    dashboard_origins: str = ""              # comma list for browser calls (CORS); empty = off

    # ---- Notifications: Zoho Cliq channel + Google Sheets log (both optional) ----
    # Cliq: channel message endpoint + webhook token (Cliq > Bots & Tools > Webhook Tokens)
    cliq_message_url: str = ""      # https://cliq.zoho.com/company/<id>/api/v2/channelsbyname/<channel>/message
    cliq_webhook_token: str = ""
    # Google Sheets: spreadsheet id + service-account key (file path or the JSON itself)
    google_sheet_id: str = ""
    google_service_account_file: str = ""
    google_service_account_json: str = ""
    notify_verifications: bool = True        # Cliq message + row for every verification
    notify_reviews: bool = True              # approved / applied reviews (checked by the scheduler)
    expiry_alert_days: str = "30,7,0"        # reminder levels (days before expiry)
    expiry_check_hour: int = 8               # daily expiry check, Manila time
    expired_repeat_days: int = 7             # after expiry: remind again every N days until renewed
    new_file_scan_days: int = 60             # weekly: re-verify accounts with documents expiring
    new_file_scan_weekday: int = 0           # within N days that have new files (0 = Monday)
    zoho_crm_web_url: str = ""               # e.g. https://crm.zoho.com/crm/org824163551 (links)
    dashboard_url: str = ""                  # e.g. https://accounting.rareglobalfood.com (links)
    request_link_days: int = 14              # document request upload links stay valid N days
    # Zoho workflow "Customer Status changed to Active": skip when the account was verified in
    # the last N hours (the engine's own activation always follows a verification)
    workflow_skip_hours: int = 24
    # Emails (company Gmail, same mailbox as the dashboard): to the person who clicked Verify
    # Account, CC the Account owner; expiry reminders to the owner, CC the last requester.
    gmail_business_email: str = ""
    gmail_client_id: str = ""
    gmail_client_secret: str = ""
    gmail_refresh_token: str = ""
    notify_emails: bool = True
    expiry_cliq: bool = False                # expiry reminders by email only (decision 2026-11-18)

    request_polling: bool = False                      # pull mode off unless switched on
    poll_interval_seconds: int = 60
    # Approved reviews in Zoho are applied to their Accounts by the scheduler every N seconds.
    apply_approved_reviews: bool = True
    review_apply_interval_seconds: int = 120
    request_flag_field: str = "DV_Requested"            # Checkbox on Accounts
    request_reason_field: str = "DV_Request_Reason"     # Multi-line
    request_by_field: str = "DV_Requested_By"           # Single line (email)
    request_at_field: str = "DV_Requested_At"           # Date/Time

    # Phase 1C: vision-model extraction. "none" stops jobs after reading.
    extraction_provider: str = "none"          # anthropic | openai | none
    extraction_model: str | None = None        # default for anthropic: claude-sonnet-5-5
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    extraction_reasoning_effort: str = "low"   # OpenAI only: none | low | medium | high

    # Automatic Zoho updates for high-confidence proposals (app/assessment/policy.py rules).
    auto_apply_mode: str = "off"               # off | shadow (record only) | on (write)
    # Activation (Customer Status -> Active) has its own switch, so it can run while field
    # updates stay in shadow mode. Empty = same as AUTO_APPLY_MODE.
    auto_activate_mode: str = ""
    # Zoho function behind the Accounts "Activate or Inactive" button (it may change Customer
    # Status where the API user's profile may not). Empty = write the field directly.
    zoho_activate_function: str = ""
    zoho_activate_function_arg: str = "accId"
    auto_apply_threshold: float = 0.95
    zoho_update_triggers: list[str] = []       # [] = our updates start no Zoho workflows
    # Alerts (same mode): a Note on the Account + a Task for the Account owner.
    alert_tasks: bool = True
    alert_task_due_days: int = 3
    alert_repeat_after_days: int = 7           # same issues -> no new task within this window
    # Phase 3: create a "Document Verifications" review record in Zoho for every assessed job
    create_review_records: bool = False
    review_max_images: int = 40

    sentry_dsn: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
