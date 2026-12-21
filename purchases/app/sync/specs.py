"""Every module the sync knows, in one place."""

from app.sync.documents import DOC_SPECS, DOCUMENT_ORDER
from app.sync.reference import REFERENCE_ORDER, Spec
from app.sync.reference import SPECS as REFERENCE_SPECS

SPECS: dict[str, Spec] = {**REFERENCE_SPECS, **DOC_SPECS}
ALL_ORDER = (*REFERENCE_ORDER, *DOCUMENT_ORDER)
# Modules whose rows other rows link to (zoho id -> our id), loaded per page.
LINK_TARGETS = ("accounts", "taxes", "items", "vendors", "purchase_orders", "bills")

__all__ = ["SPECS", "ALL_ORDER", "REFERENCE_ORDER", "DOCUMENT_ORDER", "LINK_TARGETS", "Spec"]
