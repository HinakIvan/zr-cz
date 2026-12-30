import xml.etree.ElementTree as ET

from zr_cz.config import Settings
from zr_cz.sources.rzp import (
    ACTIVITY_LABEL,
    NS,
    RzpAdapter,
    RzpError,
    parse_catalogue,
    parse_detail,
)


def test_rzp_disabled_by_default():
    adapter = RzpAdapter(Settings())
    assert "RZP_ENABLED is false" in adapter.readiness_errors()


def test_rzp_never_claims_ready_without_schema_validation():
    settings = Settings(
        rzp_enabled=True,
        rzp_base_url="https://example.gov.cz",
        rzp_activity_code="test",
        rzp_schema_verified=False,
    )
    assert RzpAdapter(settings).readiness_errors()
    try:
        list(RzpAdapter(settings).search_individuals(limit=5))
    except RzpError:
        pass
    else:
        raise AssertionError("Must fail closed")



def test_parse_detail_keeps_only_current_individual_authorization():
    xml = f"""<VerejnyWebOdpoved xmlns="{NS}" version="3.1">
      <PodnikatelVypis><PodnikatelDetail>
        <PodnikatelOsoba><ZucastnenaOsobaDetail>
          <Jmeno Popis="Jméno"><Hodnota>Jan</Hodnota></Jmeno>
          <Prijmeni Popis="Příjmení"><Hodnota>Novák</Hodnota></Prijmeni>
        </ZucastnenaOsobaDetail></PodnikatelOsoba>
        <IdentifikacniCislo Popis="IČO"><PlatnostHodnoty><Hodnota>12345678</Hodnota></PlatnostHodnoty></IdentifikacniCislo>
        <SeznamZivnosti Popis="Živnosti"><Zivnost Popis="živnost">
          <Predmet><Hodnota>{ACTIVITY_LABEL}</Hodnota></Predmet>
          <PlatnostOpravneni Popis="Platnost"><Hodnota>Platné</Hodnota></PlatnostOpravneni>
        </Zivnost></SeznamZivnosti>
      </PodnikatelDetail></PodnikatelVypis>
    </VerejnyWebOdpoved>"""
    result = parse_detail(ET.fromstring(xml), "rzp-1")
    assert result is not None
    assert result["subject_type"] == "individual"
    assert result["ico"] == "12345678"
    assert result["first_name"] == "Jan"
    assert result["last_name"] == "Novák"
    assert result["target_activity_active"] is True


def test_parse_detail_rejects_company():
    xml = f"""<VerejnyWebOdpoved xmlns="{NS}" version="3.1">
      <PodnikatelVypis><PodnikatelDetail><ObchodniJmeno Popis="Název"/></PodnikatelDetail></PodnikatelVypis>
    </VerejnyWebOdpoved>"""
    result = parse_detail(ET.fromstring(xml), "rzp-company")
    assert result == {"subject_type": "company", "rzp_id": "rzp-company"}


def test_parse_detail_marks_suspended_authorization_inactive():
    xml = f"""<VerejnyWebOdpoved xmlns="{NS}" version="3.1">
      <PodnikatelVypis><PodnikatelDetail>
        <PodnikatelOsoba><ZucastnenaOsobaDetail>
          <Jmeno Popis="Jméno"><Hodnota>Eva</Hodnota></Jmeno>
          <Prijmeni Popis="Příjmení"><Hodnota>Svobodová</Hodnota></Prijmeni>
        </ZucastnenaOsobaDetail></PodnikatelOsoba>
        <IdentifikacniCislo Popis="IČO"><PlatnostHodnoty><Hodnota>87654321</Hodnota></PlatnostHodnoty></IdentifikacniCislo>
        <SeznamZivnosti Popis="Živnosti"><Zivnost Popis="živnost">
          <Predmet><Hodnota>{ACTIVITY_LABEL}</Hodnota></Predmet>
          <PlatnostOpravneni Popis="Platnost"><Hodnota>Platné</Hodnota></PlatnostOpravneni>
          <Pozastaveni Popis="Pozastavení"><PozastaveniAktivni><PozastaveniOd Popis="Od">2026-01-01</PozastaveniOd></PozastaveniAktivni></Pozastaveni>
        </Zivnost></SeznamZivnosti>
      </PodnikatelDetail></PodnikatelVypis>
    </VerejnyWebOdpoved>"""
    result = parse_detail(ET.fromstring(xml), "rzp-2")
    assert result is not None
    assert result["target_activity_active"] is False



def test_parse_catalogue_supports_code_and_label_attributes():
    xml = '<Katalog><Zivnost Kod="V21301" Popis="Projektová činnost ve výstavbě"/></Katalog>'
    assert parse_catalogue(xml, ACTIVITY_LABEL) == [("V21301", ACTIVITY_LABEL)]


def test_rzp_xml_serialization_uses_declared_encoding():
    from zr_cz.sources.rzp import _xml_bytes, q
    root = ET.Element(q("VerejnyWebDotaz"), {"version": "3.1"})
    ET.SubElement(root, q("Obec")).text = "České Budějovice"
    payload = _xml_bytes(root)
    assert b"encoding='iso-8859-2'" in payload.lower()
    assert ET.fromstring(payload).find(q("Obec")).text == "České Budějovice"



def test_parse_detail_extracts_public_contacts_from_additional_information():
    xml = f"""<VerejnyWebOdpoved xmlns="{NS}" version="3.1">
      <PodnikatelVypis><PodnikatelDetail>
        <PodnikatelOsoba><ZucastnenaOsobaDetail>
          <Jmeno Popis="Jméno"><Hodnota>Jan</Hodnota></Jmeno>
          <Prijmeni Popis="Příjmení"><Hodnota>Novák</Hodnota></Prijmeni>
        </ZucastnenaOsobaDetail></PodnikatelOsoba>
        <IdentifikacniCislo Popis="IČO"><PlatnostHodnoty><Hodnota>12345678</Hodnota></PlatnostHodnoty></IdentifikacniCislo>
        <DoplnkoveInformace Popis="Doplňující informace">
          <TextDoplnkoveInformace>Kontakt: info@example.cz, tel. +420 777 123 456, www.example.cz</TextDoplnkoveInformace>
        </DoplnkoveInformace>
        <SeznamZivnosti Popis="Živnosti"><Zivnost Popis="živnost">
          <Predmet><Hodnota>{ACTIVITY_LABEL}</Hodnota></Predmet>
          <PlatnostOpravneni Popis="Platnost"><Hodnota>Platné</Hodnota></PlatnostOpravneni>
        </Zivnost></SeznamZivnosti>
      </PodnikatelDetail></PodnikatelVypis>
    </VerejnyWebOdpoved>"""
    result = parse_detail(ET.fromstring(xml), "rzp-contact")
    assert result is not None
    assert {item["type"] for item in result["contacts"]} == {"email", "phone", "website"}


def test_parse_detail_marks_active_interruption_inactive():
    xml = f"""<VerejnyWebOdpoved xmlns="{NS}" version="3.1">
      <PodnikatelVypis><PodnikatelDetail>
        <PodnikatelOsoba><ZucastnenaOsobaDetail>
          <Jmeno Popis="Jméno"><Hodnota>Eva</Hodnota></Jmeno>
          <Prijmeni Popis="Příjmení"><Hodnota>Svobodová</Hodnota></Prijmeni>
        </ZucastnenaOsobaDetail></PodnikatelOsoba>
        <IdentifikacniCislo Popis="IČO"><PlatnostHodnoty><Hodnota>87654321</Hodnota></PlatnostHodnoty></IdentifikacniCislo>
        <SeznamZivnosti Popis="Živnosti"><Zivnost Popis="živnost">
          <Predmet><Hodnota>{ACTIVITY_LABEL}</Hodnota></Predmet>
          <PlatnostOpravneni Popis="Platnost"><Hodnota>Platné</Hodnota></PlatnostOpravneni>
          <Preruseni Popis="Přerušení"><PreruseniAktivni><PreruseniOd Popis="Od">2026-01-01</PreruseniOd></PreruseniAktivni></Preruseni>
        </Zivnost></SeznamZivnosti>
      </PodnikatelDetail></PodnikatelVypis>
    </VerejnyWebOdpoved>"""
    result = parse_detail(ET.fromstring(xml), "rzp-interrupted")
    assert result is not None
    assert result["target_activity_active"] is False
