import logging
from collections.abc import Iterator
from urllib.parse import urlparse

import httpx

from zr_cz.config import Settings
from zr_cz.models import Entrepreneur

log = logging.getLogger(__name__)


class RzpNotConfigured(RuntimeError):
    pass


class RzpAdapter:
    """Strict adapter shell.

    RŽP API method names, XML schema, paging and address criteria must be
    confirmed from the current official RŽP technical documentation before
    enabling this adapter. This class intentionally does not invent an
    endpoint or query structure.
    """

    def __init__(self, settings: Settings):
        self.settings = settings

    def readiness_errors(self) -> list[str]:
        s = self.settings
        errors = []
        if not s.rzp_enabled:
            errors.append("RZP_ENABLED is false")
        if not s.rzp_base_url or not s.rzp_search_path or not s.rzp_activity_code:
            errors.append("RŽP base URL, search path and exact activity code are required")
        if not s.rzp_schema_verified:
            errors.append("RZP_SCHEMA_VERIFIED must be true after official contract validation")
        if s.rzp_requests_per_minute < 1:
            errors.append("RŽP request rate must be positive")
        if s.rzp_max_pages_per_query < 1 or s.rzp_max_results_per_query < 1:
            errors.append("RŽP page/result limits must be positive")
        if s.rzp_base_url:
            parsed = urlparse(s.rzp_base_url)
            if parsed.scheme != "https" or not parsed.netloc:
                errors.append("RŽP base URL must be a valid HTTPS URL")
        return errors

    def search_individuals(self, *, limit: int) -> Iterator[Entrepreneur]:
        errors = self.readiness_errors()
        if errors:
            raise RzpNotConfigured("; ".join(errors))
        # Deliberately fail closed until the request/response contract is
        # implemented against the actual, current official documentation.
        raise RzpNotConfigured(
            "RŽP request mapping is not implemented. Verify the current official XML "
            "contract and implement/validate the mapping before running any collection."
        )
        yield  # pragma: no cover — keeps this method an iterator

    def probe(self) -> dict[str, object]:
        errors = self.readiness_errors()
        return {"ready": not errors, "errors": errors,
                "note": "No network request is performed by the readiness probe."}
