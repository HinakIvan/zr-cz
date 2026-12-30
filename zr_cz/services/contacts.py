import logging
import re
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from zr_cz.config import Settings
from zr_cz.db import Database
from zr_cz.models import Contact

log = logging.getLogger(__name__)
EMAIL_RE = re.compile(r"(?i)(?<![\\w.+-])[\\w.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?(?:\\.[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?)+")
PHONE_RE = re.compile(r"(?<!\\w)(?:\\+420\\s?)?(?:\\d[\\s.-]?){9}(?!\\w)")
SKIP_SCHEMES = ("mailto:", "tel:", "javascript:")


class PublicContactFinder:
    """Extract contacts only from a website URL already supplied/verified.

    It does not search the web, guess domains, bypass access controls or crawl
    arbitrary third-party directories. Respect robots.txt, terms and rate limits.
    """

    def __init__(self, settings: Settings, db: Database):
        self.settings = settings
        self.db = db
        self.client = httpx.Client(
            timeout=15,
            follow_redirects=True,
            headers={"User-Agent": settings.contacts_user_agent},
        )

    def close(self) -> None:
        self.client.close()

    @retry(
        retry=retry_if_exception_type((httpx.TimeoutException, httpx.TransportError)),
        stop=stop_after_attempt(2),
        wait=wait_exponential(multiplier=1, min=1, max=4),
        reraise=True,
    )
    def fetch(self, url: str) -> str:
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError("Only absolute HTTPS website URLs are accepted")
        response = self.client.get(url)
        response.raise_for_status()
        if "text/html" not in response.headers.get("content-type", ""):
            return ""
        return response.text

    def collect(self, ico: str, website: str) -> int:
        html = self.fetch(website)
        if not html:
            return 0
        soup = BeautifulSoup(html, "html.parser")
        text = soup.get_text(" ", strip=True)
        found: set[tuple[str, str]] = set()
        for href in [a.get("href", "") for a in soup.select("a[href]")]:
            lower = href.lower()
            if lower.startswith("mailto:"):
                value = href[7:].split("?", 1)[0].strip()
                if "@" in value:
                    found.add(("email", value))
            elif lower.startswith("tel:"):
                value = href[4:].strip()
                if value:
                    found.add(("phone", value))
        for value in EMAIL_RE.findall(text):
            found.add(("email", value.rstrip(".,;:")))

        # A phone regex is intentionally conservative; it only extracts
        # Czech-shaped numbers and stores the source page for manual validation.
        for value in PHONE_RE.findall(text):
            compact = re.sub(r"\\D", "", value)
            if len(compact) in (9, 12):
                found.add(("phone", value.strip()))

        count = 0
        for kind, value in found:
            self.db.add_contact(Contact(
                ico=ico, contact_type=kind, value=value,
                source_url=website, confidence=0.65,
            ))
            count += 1
        self.db.add_contact(Contact(
            ico=ico, contact_type="website", value=website,
            source_url=website, confidence=1.0,
        ))
        return count
