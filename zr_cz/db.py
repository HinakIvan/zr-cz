import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from zr_cz.models import Contact, Entrepreneur

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS entrepreneurs (
    ico TEXT PRIMARY KEY,
    rzp_id TEXT,
    subject_type TEXT NOT NULL DEFAULT 'individual',
    first_name TEXT, last_name TEXT, business_name TEXT,
    street TEXT, house_number TEXT, city TEXT, postal_code TEXT, region TEXT,
    activity_name TEXT NOT NULL, activity_code TEXT, activity_active INTEGER,
    registration_status TEXT, source TEXT NOT NULL, source_url TEXT,
    last_checked TEXT, raw_metadata TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS authorizations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ico TEXT NOT NULL REFERENCES entrepreneurs(ico) ON DELETE CASCADE,
    activity_name TEXT NOT NULL, activity_code TEXT,
    valid_from TEXT, valid_to TEXT, active INTEGER,
    source_url TEXT, retrieved_at TEXT NOT NULL,
    UNIQUE(ico, activity_name, activity_code, valid_from, valid_to)
);
CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ico TEXT NOT NULL REFERENCES entrepreneurs(ico) ON DELETE CASCADE,
    contact_type TEXT NOT NULL CHECK(contact_type IN ('email','phone','website')),
    value TEXT NOT NULL, normalized_value TEXT NOT NULL,
    source_url TEXT NOT NULL, confidence REAL NOT NULL DEFAULT 0.5,
    retrieved_at TEXT NOT NULL,
    UNIQUE(ico, contact_type, normalized_value, source_url)
);
CREATE TABLE IF NOT EXISTS source_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ico TEXT, source TEXT NOT NULL, source_url TEXT,
    retrieved_at TEXT NOT NULL, outcome TEXT NOT NULL, note TEXT
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_type TEXT NOT NULL, status TEXT NOT NULL,
    started_at TEXT NOT NULL, finished_at TEXT,
    config_json TEXT NOT NULL DEFAULT '{}', note TEXT
);
CREATE TABLE IF NOT EXISTS checkpoints (
    key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_entrepreneurs_city ON entrepreneurs(city);
CREATE INDEX IF NOT EXISTS idx_contacts_ico ON contacts(ico);
CREATE INDEX IF NOT EXISTS idx_authorizations_code ON authorizations(activity_code);
"""


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        columns = {
            row["name"] for row in self.conn.execute("PRAGMA table_info(entrepreneurs)")
        }
        if "rzp_id" not in columns:
            self.conn.execute("ALTER TABLE entrepreneurs ADD COLUMN rzp_id TEXT")
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def upsert_entrepreneur(self, person: Entrepreneur) -> None:
        now = datetime.now(UTC).isoformat()
        values = (
            person.ico, person.rzp_id, person.subject_type, person.first_name, person.last_name,
            person.business_name, person.street, person.house_number, person.city,
            person.postal_code, person.region, person.activity_name, person.activity_code,
            None if person.activity_active is None else int(person.activity_active),
            person.registration_status, person.source, person.source_url, person.last_checked,
            json.dumps(person.raw_metadata or {}, ensure_ascii=False), now, now,
        )
        self.conn.execute(
            """INSERT INTO entrepreneurs (
                ico,rzp_id,subject_type,first_name,last_name,business_name,street,house_number,
                city,postal_code,region,activity_name,activity_code,activity_active,
                registration_status,source,source_url,last_checked,raw_metadata,created_at,updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(ico) DO UPDATE SET
                rzp_id=COALESCE(excluded.rzp_id, entrepreneurs.rzp_id),
                subject_type=excluded.subject_type,
                first_name=COALESCE(excluded.first_name, entrepreneurs.first_name),
                last_name=COALESCE(excluded.last_name, entrepreneurs.last_name),
                business_name=COALESCE(excluded.business_name, entrepreneurs.business_name),
                street=COALESCE(excluded.street, entrepreneurs.street),
                house_number=COALESCE(excluded.house_number, entrepreneurs.house_number),
                city=COALESCE(excluded.city, entrepreneurs.city),
                postal_code=COALESCE(excluded.postal_code, entrepreneurs.postal_code),
                region=COALESCE(excluded.region, entrepreneurs.region),
                activity_code=COALESCE(excluded.activity_code, entrepreneurs.activity_code),
                activity_active=COALESCE(excluded.activity_active, entrepreneurs.activity_active),
                registration_status=COALESCE(excluded.registration_status, entrepreneurs.registration_status),
                source_url=COALESCE(excluded.source_url, entrepreneurs.source_url),
                last_checked=COALESCE(excluded.last_checked, entrepreneurs.last_checked),
                raw_metadata=excluded.raw_metadata,
                updated_at=excluded.updated_at
            """,
            values,
        )
        self.conn.commit()

    def add_contact(self, contact: Contact) -> None:
        value = contact.value.strip()
        if contact.contact_type == "email":
            normalized = value.casefold()
        elif contact.contact_type == "phone":
            normalized = "".join(char for char in value if char.isdigit())
            if len(normalized) == 12 and normalized.startswith("420"):
                normalized = normalized[3:]
        else:
            normalized = value.casefold().rstrip("/")
        now = contact.retrieved_at or datetime.now(UTC).isoformat()
        existing = self.conn.execute(
            "SELECT 1 FROM contacts WHERE ico=? AND contact_type=? AND normalized_value=? LIMIT 1",
            (contact.ico, contact.contact_type, normalized),
        ).fetchone()
        if existing:
            return
        self.conn.execute(
            """INSERT OR IGNORE INTO contacts
               (ico,contact_type,value,normalized_value,source_url,confidence,retrieved_at)
               VALUES (?,?,?,?,?,?,?)""",
            (contact.ico, contact.contact_type, value, normalized,
             contact.source_url, contact.confidence, now),
        )
        self.conn.commit()

    def record_source(self, ico: str | None, source: str, url: str | None,
                      outcome: str, note: str | None = None) -> None:
        self.conn.execute(
            "INSERT INTO source_records(ico,source,source_url,retrieved_at,outcome,note) VALUES(?,?,?,?,?,?)",
            (ico, source, url, datetime.now(UTC).isoformat(), outcome, note),
        )
        self.conn.commit()

    def checkpoint(self, key: str, value: str) -> None:
        self.conn.execute(
            """INSERT INTO checkpoints(key,value,updated_at) VALUES(?,?,?)
               ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at""",
            (key, value, datetime.now(UTC).isoformat()),
        )
        self.conn.commit()

    def get_checkpoint(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM checkpoints WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None

    def export_rows(self) -> list[dict[str, Any]]:
        query = """
        SELECT e.*, GROUP_CONCAT(DISTINCT CASE WHEN c.contact_type='email' THEN c.value END) emails,
               GROUP_CONCAT(DISTINCT CASE WHEN c.contact_type='phone' THEN c.value END) phones,
               GROUP_CONCAT(DISTINCT CASE WHEN c.contact_type='website' THEN c.value END) websites
        FROM entrepreneurs e LEFT JOIN contacts c ON c.ico=e.ico
        WHERE e.subject_type='individual'
        GROUP BY e.ico ORDER BY e.last_name, e.first_name
        """
        return [dict(row) for row in self.conn.execute(query).fetchall()]

    def get_verified_without_website(self, limit: int = 100) -> list[dict[str, Any]]:
        return [dict(row) for row in self.conn.execute(
            """SELECT e.* FROM entrepreneurs e
               WHERE e.subject_type='individual' AND e.activity_active=1
               AND NOT EXISTS (
                 SELECT 1 FROM contacts c WHERE c.ico=e.ico AND c.contact_type='website'
               )
               ORDER BY e.updated_at DESC LIMIT ?""", (limit,)
        ).fetchall()]

    def get_candidates(self, limit: int = 100) -> list[dict[str, Any]]:
        return [dict(row) for row in self.conn.execute(
            "SELECT * FROM entrepreneurs WHERE subject_type='candidate' AND rzp_id IS NOT NULL "
            "ORDER BY updated_at DESC LIMIT ?", (limit,)
        ).fetchall()]

    def save_authorization(self, ico: str, activity_name: str, activity_code: str | None,
                           active: bool, source_url: str | None = None) -> None:
        self.conn.execute(
            """INSERT INTO authorizations
               (ico,activity_name,activity_code,active,source_url,retrieved_at)
               VALUES (?,?,?,?,?,?)""",
            (ico, activity_name, activity_code, int(active), source_url,
             datetime.now(UTC).isoformat()),
        )
        self.conn.commit()

    def count_entrepreneurs(self) -> int:
        return int(self.conn.execute(
            "SELECT COUNT(*) FROM entrepreneurs WHERE subject_type='individual'"
        ).fetchone()[0])
