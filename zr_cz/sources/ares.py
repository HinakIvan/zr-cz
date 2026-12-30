import logging
import re
import time
from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from zr_cz.config import Settings
from zr_cz.models import Entrepreneur

log = logging.getLogger(__name__)
ICO_RE = re.compile("^[0-9]{8}$")


class AresClient:
    """ARES enrichment client. ARES is not the source of RŽP authorizations."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = httpx.Client(
            base_url=settings.ares_base_url.rstrip("/") + "/",
            timeout=settings.ares_request_timeout_seconds,
            headers={"Accept": "application/json", "User-Agent": "zr-cz/0.1"},
        )
        self._last_request = 0.0

    def _throttle(self) -> None:
        interval = 60.0 / max(1, self.settings.ares_requests_per_minute)
        delay = interval - (time.monotonic() - self._last_request)
        if delay > 0:
            time.sleep(delay)
        self._last_request = time.monotonic()

    def close(self) -> None:
        self.client.close()

    @retry(
        retry=retry_if_exception_type((httpx.TimeoutException, httpx.TransportError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        reraise=True,
    )
    def get_subject(self, ico: str) -> dict[str, Any] | None:
        if not self.settings.ares_enabled:
            return None
        if not ICO_RE.fullmatch(ico):
            raise ValueError(f"Invalid Czech IČO: {ico!r}")
        self._throttle()
        response = self.client.get(f"ekonomicke-subjekty/{ico}")
        if response.status_code == 404:
            return None
        response.raise_for_status()
        payload = response.json()
        return payload if isinstance(payload, dict) else None

    @staticmethod
    def enrich(person: Entrepreneur, payload: dict[str, Any]) -> Entrepreneur:
        # ARES response schemas can evolve. Only map fields whose shape is
        # confirmed; retain the raw payload for transparent review.
        person.raw_metadata = {**(person.raw_metadata or {}), "ares": payload}
        person.source = "RZP+ARES"
        return person
