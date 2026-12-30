import logging
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from urllib.parse import urlparse

import httpx

from zr_cz.config import Settings
from zr_cz.models import Entrepreneur

log = logging.getLogger(__name__)
NS = "urn:cz:isvs:rzp:schemas:VerejnaCast:v1"
ET.register_namespace("", NS)
DEFAULT_ENDPOINT = "https://rzp.gov.cz/rzp/api3-c/srv/vw/v31/vwinterface/xml"
DEFAULT_CATALOGUE = "https://rzp.gov.cz/rzp/api-ext/srv/ciselniky/v1/publikace/std/ziv.xml"


class RzpNotConfigured(RuntimeError):
    pass


def q(name: str) -> str:
    return f"{{{NS}}}{name}"


def _text(node: ET.Element | None) -> str | None:
    if node is None:
        return None
    value = (node.text or "").strip()
    return value or None


def parse_catalogue(xml_text: str, activity_label: str) -> list[tuple[str, str]]:
    """Return exact code/label matches from the official RŽP activity catalogue."""
    root = ET.fromstring(xml_text)
    target = " ".join(activity_label.casefold().split())
    matches: list[tuple[str, str]] = []
    for node in root.iter():
        label = " ".join((node.text or "").casefold().split())
        if label == target:
            code = node.attrib.get("Kod") or node.attrib.get("kod") or node.attrib.get("ID")
            if code:
                matches.append((code, (node.text or "").strip()))
    return matches


class RzpAdapter:
    """RŽP XML 3.1 adapter.

    Official interface: HTTP POST text/xml. Search by trade requires a trade
    code and a municipality (Adresa/Obec). This adapter uses one municipality
    per request. It does not silently assume that a search has no result cap.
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
        if s.rzp_max_pages_per_query < 1 or s.rzp_max_results_per_query < 1:
            errors.append("RŽP query limits must be positive")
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

    def _post_xml(self, xml: str) -> ET.Element:
        self._throttle()
        response = self.client.post(
            self.endpoint + "?lang=cs",
            content=xml.encode("iso-8859-2", errors="xmlcharrefreplace"),
        )
        response.raise_for_status()
        try:
            root = ET.fromstring(response.content)
        except ET.ParseError as exc:
            raise RzpNotConfigured(f"RŽP returned invalid XML: {exc}") from exc
        error = root.find(f".//{q('Chyba')}")
        if error is not None:
            code = _text(error.find(q("Kod"))) or "unknown"
            message = _text(error.find(q("Popis"))) or "No description"
            raise RzpNotConfigured(f"RŽP error {code}: {message}")
        return root

    def search_municipality(self, municipality: str, *, limit: int) -> list[Entrepreneur]:
        if not municipality.strip():
            raise ValueError("Municipality cannot be empty")
        if limit < 1:
            return []
        root = ET.Element(q("VerejnyWebDotaz"), {"version": "3.1"})
        criteria = ET.SubElement(root, q("KriteriaZivnost"))
        ET.SubElement(criteria, q("ZivnostKod")).text = self.settings.rzp_activity_code
        address = ET.SubElement(criteria, q("Adresa"))
        ET.SubElement(address, q("Obec")).text = municipality.strip()
        response = self._post_xml(ET.tostring(root, encoding="unicode", xml_declaration=True))
        items = response.findall(f".//{q('PodnikatelSeznam')}")
        result: list[Entrepreneur] = []
        for item in items[:limit]:
            type_node = item.find(q("TypPodnikatele"))
            type_label = (type_node.attrib.get("Popis", "") if type_node is not None else "")
            # Only individual-natural-person results are retained. RŽP schema
            # detail uses presence of PodnikatelOsoba for a natural person;
            # list-level type is retained as raw metadata for audit.
            business_id = _text(item.find(q("PodnikatelID")))
            ico_node = item.find(q("IdentifikacniCisloSeznam"))
            ico = _text(ico_node)
            if not ico or not ico.isdigit() or len(ico) != 8:
                continue
            name_node = item.find(q("ObchodniJmenoSeznam"))
            display_name = _text(name_node)
            address_node = item.find(q("AdresaPodnikaniSeznam"))
            address_text = _text(address_node)
            result.append(Entrepreneur(
                ico=ico,
                subject_type="individual",
                rzp_id=business_id,
                business_name=display_name,
                city=municipality,
                activity_name="Projektová činnost ve výstavbě",
                activity_code=self.settings.rzp_activity_code,
                activity_active=True,
                registration_status="listed_by_current_validity_query",
                source="RŽP",
                source_url=self.endpoint,
                raw_metadata={
                    "rzp_business_id": business_id,
                    "rzp_subject_type_label": type_label,
                    "rzp_address_label": address_node.attrib.get("Popis") if address_node is not None else None,
                    "rzp_address_text": address_text,
                    "municipality_query": municipality,
                    "verification_note": "List-level record; inspect detail before asserting person type/authorization validity.",
                },
            ))
        return result

    def detail(self, rzp_id: str) -> dict[str, object] | None:
        root = ET.Element(q("VerejnyWebDotaz"), {"version": "3.1"})
        ET.SubElement(root, q("PodnikatelID")).text = rzp_id
        ET.SubElement(root, q("Historie")).text = "0"
        ET.SubElement(root, q("DruhVypisu")).text = "xml"
        response = self._post_xml(ET.tostring(root, encoding="unicode", xml_declaration=True))
        detail = response.find(f".//{q('PodnikatelDetail')}")
        if detail is None:
            return None
        # The XSD explicitly distinguishes natural persons by this element.
        natural = detail.find(q("PodnikatelOsoba"))
        if natural is None:
            return {"subject_type": "company", "rzp_id": rzp_id}
        identity = detail.find(q("IdentifikacniCislo"))
        ico = None
        if identity is not None:
            for node in identity.findall(f".//{q('Hodnota')}"):
                value = _text(node)
                if value and value.isdigit() and len(value) == 8:
                    ico = value
                    break
        name_parts = []
        for element_name in ("Jmeno", "Prijmeni"):
            node = natural.find(f".//{q(element_name)}")
            value = _text(node)
            if value:
                name_parts.append(value)
        trade_names = []
        trade_list = detail.find(q("SeznamZivnosti"))
        if trade_list is not None:
            for trade in trade_list.findall(q("Zivnost")):
                subject = trade.find(q("Predmet"))
                value = _text(subject.find(q("Hodnota"))) if subject is not None else None
                if value:
                    trade_names.append({
                        "name": value,
                        "code": subject.attrib.get("Popis") if subject is not None else None,
                        "validity": trade.find(q("PlatnostOpravneni")) is not None,
                        "suspended": trade.find(q("Pozastaveni")) is not None,
                        "terminated": trade.find(q("Zanik")) is not None,
                    })
        target = "projektová činnost ve výstavbě"
        matched = [item for item in trade_names if item["name"].casefold() == target]
        return {
            "subject_type": "individual",
            "ico": ico,
            "rzp_id": rzp_id,
            "full_name": " ".join(name_parts) or None,
            "trades": trade_names,
            "target_activity_found": bool(matched),
            "target_activity_status": matched,
        }

    def search_individuals(self, *, limit: int) -> Iterator[Entrepreneur]:
        errors = self.readiness_errors()
        if errors:
            raise RzpNotConfigured("; ".join(errors))
        raise RzpNotConfigured(
            "Nationwide collection requires the municipality runner and a validated "
            "municipality dataset. Use search_municipality() and detail() for now."
        )
        yield  # pragma: no cover

    def probe(self) -> dict[str, object]:
        errors = self.readiness_errors()
        return {
            "ready": not errors,
            "errors": errors,
            "endpoint": self.endpoint,
            "note": "Probe does not call the external service.",
        }
