import logging
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from datetime import date
from urllib.parse import urlparse

import httpx

from zr_cz.config import Settings
from zr_cz.models import Entrepreneur

log = logging.getLogger(__name__)
NS = "urn:cz:isvs:rzp:schemas:VerejnaCast:v1"
ET.register_namespace("", NS)
DEFAULT_ENDPOINT = "https://rzp.gov.cz/rzp/api3-c/srv/vw/v31/vwinterface/xml"
DEFAULT_CATALOGUE = "https://rzp.gov.cz/rzp/api-ext/srv/ciselniky/v1/publikace/std/ziv.xml"
ACTIVITY_LABEL = "Projektová činnost ve výstavbě"
EMAIL_RE = re.compile(r"(?i)(?<![A-Za-z0-9_.+-])[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?(?:[.][A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?)+")
PHONE_RE = re.compile(r"(?<![A-Za-z0-9])(?:[+]420[ ]?)?(?:[0-9][ .-]?){9}(?![A-Za-z0-9])")
WEBSITE_RE = re.compile(r"(?i)(?:https?://|www\\.)[A-Z0-9][A-Z0-9.-]+\\.[A-Z]{2,}(?:/[^\\s<>]*)?")


class RzpError(RuntimeError):
    pass


def q(name: str) -> str:
    return f"{{{NS}}}{name}"


def _xml_bytes(root: ET.Element) -> bytes:
    return ET.tostring(root, encoding="iso-8859-2", xml_declaration=True)


def _text(node: ET.Element | None) -> str | None:
    if node is None:
        return None
    value = (node.text or "").strip()
    return value or None


def _first_text(parent: ET.Element, path: str) -> str | None:
    return _text(parent.find(path))


def parse_catalogue(xml_text: str, activity_label: str) -> list[tuple[str, str]]:
    """Find exact activity label in the official RŽP catalogue.

    The catalogue structure may change; accept the code from either an
    attribute or a child element and never guess a code when none is present.
    """
    root = ET.fromstring(xml_text)
    target = " ".join(activity_label.casefold().split())
    matches: list[tuple[str, str]] = []
    for node in root.iter():
        raw_label = (
            node.attrib.get("Popis") or node.attrib.get("Nazev")
            or node.attrib.get("name") or node.text or ""
        )
        label = " ".join(raw_label.casefold().split())
        if label != target:
            continue
        code = node.attrib.get("Kod") or node.attrib.get("kod") or node.attrib.get("ID")
        if not code:
            for child in list(node):
                if child.tag.rsplit("}", 1)[-1].casefold() in {"kod", "id", "zivnostkod"}:
                    code = _text(child)
                    break
        if code:
            matches.append((code, raw_label.strip()))
    return sorted(set(matches))


def parse_detail(root: ET.Element, rzp_id: str, activity_label: str = ACTIVITY_LABEL) -> dict[str, object] | None:
    """Parse the documented XML 3.1 detail response."""
    detail = root.find(f".//{q('PodnikatelVypis')}/{q('PodnikatelDetail')}")
    if detail is None:
        return None

    natural = detail.find(q("PodnikatelOsoba"))
    if natural is None:
        return {"subject_type": "company", "rzp_id": rzp_id}

    person_detail = natural.find(f".//{q('ZucastnenaOsobaDetail')}")
    first_name = _first_text(person_detail, f"{q('Jmeno')}/{q('Hodnota')}") if person_detail is not None else None
    last_name = _first_text(person_detail, f"{q('Prijmeni')}/{q('Hodnota')}") if person_detail is not None else None
    title_before = _first_text(person_detail, f"{q('TitulPredJmenem')}/{q('Hodnota')}") if person_detail is not None else None
    title_after = _first_text(person_detail, f"{q('TitulZaJmenem')}/{q('Hodnota')}") if person_detail is not None else None

    ico = None
    ico_node = detail.find(q("IdentifikacniCislo"))
    if ico_node is not None:
        for value_node in ico_node.findall(f".//{q('Hodnota')}"):
            value = _text(value_node)
            if value and value.isdigit() and len(value) == 8:
                ico = value
                break

    address_lines: list[str] = []
    address_node = detail.find(q("AdresaPodnikani"))
    if address_node is not None:
        for node in address_node.findall(f".//{q('TextAdresy')}"):
            value = _text(node)
            if value:
                address_lines.append(value)

    contact_texts = []
    for info in detail.findall(q("DoplnkoveInformace")):
        for tag in ("DetailDoplnkoveInformace", "TextDoplnkoveInformace"):
            contact_texts.extend(
                value for value in (_text(node) for node in info.findall(q(tag))) if value
            )
    contact_blob = " ".join(contact_texts)
    contacts: set[tuple[str, str]] = set()
    for value in EMAIL_RE.findall(contact_blob):
        contacts.add(("email", value.rstrip(".,;:")))
    for value in PHONE_RE.findall(contact_blob):
        digits = "".join(char for char in value if char.isdigit())
        if len(digits) in (9, 12):
            contacts.add(("phone", value.strip()))
    for value in WEBSITE_RE.findall(contact_blob):
        contacts.add(("website", value.rstrip(".,;:)")))

    trades: list[dict[str, object]] = []
    trade_list = detail.find(q("SeznamZivnosti"))
    target = " ".join(activity_label.casefold().split())
    if trade_list is not None:
        for trade in trade_list.findall(q("Zivnost")):
            subject = trade.find(q("Predmet"))
            value = _first_text(subject, q("Hodnota")) if subject is not None else None
            if not value:
                continue
            normalized = " ".join(value.casefold().split())
            validity_node = trade.find(q("PlatnostOpravneni"))
            suspensions = trade.findall(q("Pozastaveni"))
            active_suspension = any(
                item.find(q("PozastaveniAktivni")) is not None for item in suspensions
            )
            interruptions = trade.findall(q("Preruseni"))
            active_interruption = any(
                item.find(q("PreruseniAktivni")) is not None for item in interruptions
            )
            terminated = trade.find(q("Zanik"))
            trade_active = (
                validity_node is not None and not active_suspension
                and not active_interruption and terminated is None
            )
            valid_until = None
            if validity_node is not None:
                valid_until = _first_text(validity_node, f"{q('Hodnota')}/{q('Platnost')}/{q('DatumPlatnostiDo')}")
            trades.append({
                "name": value,
                "matched": normalized == target,
                "active": bool(trade_active),
                "suspended": bool(active_suspension),
                "interrupted": bool(active_interruption),
                "terminated": terminated is not None,
                "validity_text": _first_text(validity_node, q("Hodnota")) if validity_node is not None else None,
                "valid_until": valid_until,
            })

    matched = [item for item in trades if item["matched"]]
    active = any(bool(item["active"]) for item in matched)
    full_name = " ".join(part for part in (title_before, first_name, last_name, title_after) if part)
    return {
        "subject_type": "individual",
        "ico": ico,
        "rzp_id": rzp_id,
        "first_name": first_name,
        "last_name": last_name,
        "full_name": full_name or None,
        "address": address_lines[-1] if address_lines else None,
        "trades": trades,
        "target_activity_found": bool(matched),
        "target_activity_active": active,
        "target_activity_status": matched,
        "contacts": [{"type": kind, "value": value} for kind, value in sorted(contacts)],
    }


class RzpAdapter:
    """Client for the official RŽP XML 3.1 public interface.

    The documented service accepts XML POST requests. Searches by trade
    require a trade code and municipality. Each result is checked through its
    detail endpoint before being classified as an individual with an active
    authorization.
    """

    def __init__(self, settings: Settings):
        self.settings = settings
        self.endpoint = settings.rzp_base_url or DEFAULT_ENDPOINT
        self.client = httpx.Client(
            timeout=settings.rzp_request_timeout_seconds,
            headers={"Content-Type": "text/xml", "Accept": "text/xml"},
        )
        self._last_request = 0.0

    def close(self) -> None:
        self.client.close()

    def readiness_errors(self) -> list[str]:
        s = self.settings
        errors = []
        if not s.rzp_enabled:
            errors.append("RZP_ENABLED is false")
        if not s.rzp_activity_code:
            errors.append("RZP_ACTIVITY_CODE is required (exact code from official ziv.xml)")
        if not s.rzp_schema_verified:
            errors.append("RZP_SCHEMA_VERIFIED must be true after validation against official XML 3.1")
        if s.rzp_requests_per_minute < 1:
            errors.append("RZP_REQUESTS_PER_MINUTE must be positive")
        parsed = urlparse(self.endpoint)
        if parsed.scheme != "https" or not parsed.netloc:
            errors.append("RŽP endpoint must be HTTPS")
        return errors

    def _throttle(self) -> None:
        interval = 60.0 / max(1, self.settings.rzp_requests_per_minute)
        delay = interval - (time.monotonic() - self._last_request)
        if delay > 0:
            time.sleep(delay)
        self._last_request = time.monotonic()

    def _post_xml(self, xml: bytes) -> ET.Element:
        self._throttle()
        response = self.client.post(
            self.endpoint + "?lang=cs",
            content=xml,
        )
        response.raise_for_status()
        try:
            root = ET.fromstring(response.content)
        except ET.ParseError as exc:
            raise RzpError(f"RŽP returned invalid XML: {exc}") from exc
        error = root.find(f".//{q('Chyba')}")
        if error is not None:
            code = _text(error.find(q("KodChyby"))) or "unknown"
            messages = [_text(n) for n in error.findall(q("PopisChyby"))]
            message = "; ".join(m for m in messages if m) or "No description"
            raise RzpError(f"RŽP error {code}: {message}")
        return root

    def search_municipality(self, municipality: str, *, limit: int) -> list[dict[str, str]]:
        if not municipality.strip():
            raise ValueError("Municipality cannot be empty")
        if limit < 1:
            return []
        root = ET.Element(q("VerejnyWebDotaz"), {"version": "3.1"})
        criteria = ET.SubElement(root, q("KriteriaZivnost"))
        ET.SubElement(criteria, q("ZivnostKod")).text = self.settings.rzp_activity_code
        address = ET.SubElement(criteria, q("Adresa"))
        ET.SubElement(address, q("Obec")).text = municipality.strip()
        response = self._post_xml(_xml_bytes(root))
        items = response.findall(q("PodnikatelSeznam"))
        candidates: list[dict[str, str]] = []
        for item in items[:limit]:
            rzp_id = _first_text(item, q("PodnikatelID"))
            ico = _first_text(item, q("IdentifikacniCisloSeznam"))
            if not rzp_id or not ico or not ico.isdigit() or len(ico) != 8:
                continue
            candidates.append({
                "rzp_id": rzp_id,
                "ico": ico,
                "business_name": _first_text(item, q("ObchodniJmenoSeznam")) or "",
                "type_label": (item.find(q("TypPodnikatele")).attrib.get("Popis", "")
                               if item.find(q("TypPodnikatele")) is not None else ""),
                "address": _first_text(item, q("AdresaPodnikaniSeznam")) or "",
            })
        return candidates

    def detail(self, rzp_id: str) -> dict[str, object] | None:
        root = ET.Element(q("VerejnyWebDotaz"), {"version": "3.1"})
        ET.SubElement(root, q("PodnikatelID")).text = rzp_id
        ET.SubElement(root, q("Historie")).text = "0"
        ET.SubElement(root, q("DruhVypisu")).text = "xml"
        response = self._post_xml(_xml_bytes(root))
        return parse_detail(response, rzp_id)

    def verify_candidate(self, candidate: dict[str, str], municipality: str) -> Entrepreneur | None:
        detail = self.detail(candidate["rzp_id"])
        if not detail or detail.get("subject_type") != "individual":
            return None
        if detail.get("ico") != candidate["ico"]:
            log.warning("Missing or mismatched IČO for RŽP id %s; skipping", candidate["rzp_id"])
            return None
        if not detail.get("target_activity_active"):
            return None
        return Entrepreneur(
            ico=candidate["ico"],
            rzp_id=candidate["rzp_id"],
            subject_type="individual",
            first_name=detail.get("first_name"),
            last_name=detail.get("last_name"),
            business_name=candidate.get("business_name") or detail.get("full_name"),
            city=municipality,
            activity_name=ACTIVITY_LABEL,
            activity_code=self.settings.rzp_activity_code,
            activity_active=True,
            registration_status="active",
            source="RŽP",
            source_url=self.endpoint,
            last_checked=date.today().isoformat(),
            raw_metadata={
                "rzp_id": candidate["rzp_id"],
                "rzp_address": detail.get("address") or candidate.get("address"),
                "rzp_trades": detail.get("trades"),
                "rzp_contacts": detail.get("contacts", []),
                "verified_detail": True,
            },
        )

    def search_individuals(self, *, limit: int) -> Iterator[Entrepreneur]:
        errors = self.readiness_errors()
        if errors:
            raise RzpError("; ".join(errors))
        raise RzpError("Use the municipality runner; nationwide coverage requires an official municipality dataset.")
        yield  # pragma: no cover
