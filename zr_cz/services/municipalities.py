from __future__ import annotations

import csv
import io
import logging
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

# Official ČÚZK RÚIAN VFR download is released as nationwide files.
# The CLI accepts a locally downloaded/officially acquired CSV so the project
# does not guess an unstable ZIP layout or scrape a dynamic portal.
REQUIRED_COLUMNS = {"name"}


def load_municipalities_csv(path: Path) -> list[str]:
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        sample = file.read(4096)
        file.seek(0)
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\\t")
        reader = csv.DictReader(file, dialect=dialect)
        if not reader.fieldnames or "name" not in reader.fieldnames:
            raise ValueError("Municipality CSV must contain a 'name' column")
        names = sorted({(row.get("name") or "").strip() for row in reader if (row.get("name") or "").strip()})
        return names
