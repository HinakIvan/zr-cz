from zr_cz.config import Settings
from zr_cz.sources.rzp import RzpAdapter, RzpNotConfigured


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
    except RzpNotConfigured:
        pass
    else:
        raise AssertionError("Must fail closed")



def test_parse_detail_keeps_only_current_individual_authorization():
    import xml.etree.ElementTree as ET
    from zr_cz.sources.rzp import ACTIVITY_LABEL, NS, parse_detail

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
    import xml.etree.ElementTree as ET
    from zr_cz.sources.rzp import NS, parse_detail

    xml = f"""<VerejnyWebOdpoved xmlns="{NS}" version="3.1">
      <PodnikatelVypis><PodnikatelDetail><ObchodniJmeno Popis="Název"/></PodnikatelDetail></PodnikatelVypis>
    </VerejnyWebOdpoved>"""
    result = parse_detail(ET.fromstring(xml), "rzp-company")
    assert result == {"subject_type": "company", "rzp_id": "rzp-company"}


def test_parse_detail_marks_suspended_authorization_inactive():
    import xml.etree.ElementTree as ET
    from zr_cz.sources.rzp import ACTIVITY_LABEL, NS, parse_detail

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
