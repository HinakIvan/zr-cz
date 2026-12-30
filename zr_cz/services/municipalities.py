from __future__ import annotations

import csv
from pathlib import Path


def load_municipalities_csv(path: Path) -> list[str]:
    """Load an official municipality-name CSV with a 'name' column."""
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        sample = file.read(4096)
        file.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(file, dialect=dialect)
        if not reader.fieldnames or "name" not in reader.fieldnames:
            raise ValueError("Municipality CSV must contain a 'name' column")
        names = {
            (row.get("name") or "").strip()
            for row in reader
            if (row.get("name") or "").strip()
        }
    return sorted(names, key=str.casefold)


def load_websites_csv(path: Path) -> dict[str, str]:
    """Load manually verified public business websites: ico,website."""
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not reader.fieldnames or not {"ico", "website"}.issubset(reader.fieldnames):
            raise ValueError("Website CSV must contain 'ico' and 'website' columns")
        result = {}
        for row in reader:
            ico = (row.get("ico") or "").strip()
            website = (row.get("website") or "").strip()
            if len(ico) == 8 and ico.isdigit() and website.startswith("https://"):
                result[ico] = website
    return result
