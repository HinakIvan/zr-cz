import ipaddress
import logging
import re
import time
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from zr_cz.config import Settings
from zr_cz.db import Database
from zr_cz.models import Contact

log = logging.getLogger(__name__)
EMAIL_RE = re.compile(r"(?i)(?<![A-Za-z0-9_.+-])[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?(?:[.][A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?)+")
PHONE_RE = re.compile(r"(?<![A-Za-z0-9])(?:[+]420[ ]?)?(?:[0-9][ .-]?){9}(?![A-Za-z0-9])")


class PublicContactFinder:
    """Collect contacts from the subject's own public website only.

    The website must be independently supplied or confirmed. No guessed
    domains, personal-email generation, directory crawling or access-control
    circumvention is performed.
    """

    def __init__(self, settings: Settings, db: Database):
        self.settings = settings
        self.db = db
        self.client = httpx.Client(
            timeout=15,
            follow_redirects=False,
            headers={"User-Agent": settings.contacts_user_agent},
        )
        self._last_request = 0.0

    def close(self) -> None:
        self.client.close()

    def _allowed_by_robots(self, url: str) -> bool:
        parsed = urlparse(url)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        try:
            response = self.client.get(robots_url)
            if response.status_code == 404:
                return True
            response.raise_for_status()
            parser = RobotFileParser()
            parser.set_url(robots_url)
            parser.parse(response.text.splitlines())
            return parser.can_fetch(self.settings.contacts_user_agent, url)
        except httpx.HTTPError as exc:
            log.warning("Could not verify robots.txt for %s: %s; skipping host", parsed.netloc, exc)
            return False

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
        host = parsed.hostname or ""
        if host.casefold() in {"localhost", "localhost.localdomain"}:
            raise ValueError("Local website addresses are not allowed")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None and not address.is_global:
            raise ValueError("Private or reserved IP addresses are not allowed")
        if not self._allowed_by_robots(url):
            log.info("robots.txt disallows or could not verify %s", url)
            return ""
        interval = 60.0 / max(1, self.settings.contacts_requests_per_minute)
        delay = interval - (time.monotonic() - self._last_request)
        if delay > 0:
            time.sleep(delay)
        self._last_request = time.monotonic()
        response = self.client.get(url)
        response.raise_for_status()
        if "text/html" not in response.headers.get("content-type", ""):
            return ""
        return response.text

    def collect(self, ico: str, website: str) -> int:
        root_html = self.fetch(website)
        if not root_html:
            return 0
        root = BeautifulSoup(root_html, "html.parser")
        base_host = urlparse(website).netloc.casefold()
        pages = [website]
        keywords = ("kontakt", "contact", "impressum", "about", "spojeni")
        for anchor in root.select("a[href]"):
            href = anchor.get("href", "").strip()
            label = (anchor.get_text(" ", strip=True) + " " + href).casefold()
            if not any(word in label for word in keywords):
                continue
            candidate = urljoin(website, href)
            parsed = urlparse(candidate)
            if parsed.scheme == "https" and parsed.netloc.casefold() == base_host and candidate not in pages:
                pages.append(candidate)
            if len(pages) >= max(1, self.settings.contacts_max_pages_per_subject):
                break

        found: set[tuple[str, str, str]] = set()
        for page_url in pages:
            html = root_html if page_url == website else self.fetch(page_url)
            if not html:
                continue
            soup = BeautifulSoup(html, "html.parser")
            text = soup.get_text(" ", strip=True)
            for anchor in soup.select("a[href]"):
                href = anchor.get("href", "").strip()
                lower = href.lower()
                if lower.startswith("mailto:"):
                    value = href[7:].split("?", 1)[0].strip()
                    if "@" in value:
                        found.add(("email", value, page_url))
                elif lower.startswith("tel:"):
                    value = href[4:].strip()
                    if value:
                        found.add(("phone", value, page_url))
            for value in EMAIL_RE.findall(text):
                found.add(("email", value.rstrip(".,;:"), page_url))
            for value in PHONE_RE.findall(text):
                compact = "".join(ch for ch in value if ch.isdigit())
                if len(compact) in (9, 12):
                    found.add(("phone", value.strip(), page_url))

        for kind, value, source_url in found:
            self.db.add_contact(Contact(
                ico=ico, contact_type=kind, value=value,
                source_url=source_url, confidence=0.8,
            ))
        self.db.add_contact(Contact(
            ico=ico, contact_type="website", value=website,
            source_url=website, confidence=1.0,
        ))
        return len(found)
