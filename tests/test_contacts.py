from zr_cz.services.contacts import EMAIL_RE, PHONE_RE


def test_contact_patterns_match_realistic_czech_contacts():
    assert EMAIL_RE.search("Napište nám: info@example.cz")
    assert PHONE_RE.search("Tel.: +420 777 123 456")
    assert PHONE_RE.search("Telefon 222 123 456")


def test_contact_patterns_do_not_match_fake_or_partial_values():
    assert not EMAIL_RE.search("not an email")
    assert not PHONE_RE.search("12345")
