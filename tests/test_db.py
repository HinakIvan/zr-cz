import sqlite3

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
    db.add_contact(Contact(
        ico="12345678", contact_type="phone", value="777 123 456",
        source_url="https://example.cz/contact",
    ))
    db.add_contact(Contact(
        ico="12345678", contact_type="phone", value="+420 777 123 456",
        source_url="https://example.cz/kontakt",
    ))
    assert db.conn.execute(
        "SELECT COUNT(*) FROM contacts WHERE contact_type='phone'"
    ).fetchone()[0] == 1
    db.close()


def test_only_individuals_exported(tmp_path):
    db = Database(tmp_path / "test.sqlite")
    db.upsert_entrepreneur(Entrepreneur(ico="11111111", subject_type="individual"))
    db.upsert_entrepreneur(Entrepreneur(ico="22222222", subject_type="company"))
    assert db.count_entrepreneurs() == 1
    assert len(db.export_rows()) == 1
    db.close()


def test_migrates_database_without_rzp_id(tmp_path):
    path = tmp_path / "legacy.sqlite"
    connection = sqlite3.connect(path)
    connection.execute("""CREATE TABLE entrepreneurs (
        ico TEXT PRIMARY KEY, subject_type TEXT NOT NULL DEFAULT 'individual',
        first_name TEXT, last_name TEXT, business_name TEXT,
        street TEXT, house_number TEXT, city TEXT, postal_code TEXT, region TEXT,
        activity_name TEXT NOT NULL, activity_code TEXT, activity_active INTEGER,
        registration_status TEXT, source TEXT NOT NULL, source_url TEXT,
        last_checked TEXT, raw_metadata TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    )""")
    connection.commit()
    connection.close()

    db = Database(path)
    columns = {row["name"] for row in db.conn.execute("PRAGMA table_info(entrepreneurs)")}
    assert "rzp_id" in columns
    db.close()
