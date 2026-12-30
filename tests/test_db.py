from zr_cz.db import Database
from zr_cz.models import Contact, Entrepreneur


def test_upsert_and_deduplicate(tmp_path):
    db = Database(tmp_path / "test.sqlite")
    person = Entrepreneur(ico="12345678", first_name="Jan", last_name="Novak")
    db.upsert_entrepreneur(person)
    db.upsert_entrepreneur(person)
    assert db.count_entrepreneurs() == 1
    db.add_contact(Contact(
        ico="12345678", contact_type="email", value="JAN@example.cz",
        source_url="https://example.cz/contact",
    ))
    db.add_contact(Contact(
        ico="12345678", contact_type="email", value="jan@example.cz",
        source_url="https://example.cz/contact",
    ))
    rows = db.export_rows()
    assert len(rows) == 1
    assert "JAN@example.cz" in rows[0]["emails"]
    db.close()


def test_only_individuals_exported(tmp_path):
    db = Database(tmp_path / "test.sqlite")
    db.upsert_entrepreneur(Entrepreneur(ico="11111111", subject_type="individual"))
    db.upsert_entrepreneur(Entrepreneur(ico="22222222", subject_type="company"))
    assert db.count_entrepreneurs() == 1
    assert len(db.export_rows()) == 1
    db.close()
