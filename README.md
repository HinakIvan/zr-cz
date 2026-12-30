# zr-cz — Czech OSVČ research and public business contacts

Python 3.11+ CLI for identifying Czech natural-person entrepreneurs whose RŽP authorization includes **Projektová činnost ve výstavbě**, validating their current authorization, enriching records with ARES, and extracting public business contacts from websites supplied as verified URLs.

## What it does

1. Searches the official Czech Trade Licensing Register (RŽP) XML 3.1 by activity code and municipality.
2. Fetches the detail for each result and keeps only natural persons with the target authorization currently not suspended or terminated.
3. Stores verified records in SQLite, keyed by IČO, with source provenance and job checkpoints.
4. Optionally enriches records with ARES. ARES does **not** provide email, phone or website fields.
5. Extracts any explicitly published contact values present in RŽP's free-text additional-information fields. It can also extract public email/phone details from verified HTTPS business websites, checking `robots.txt` and recording the exact source URL.
6. Exports CSV or Excel.

The program does not invent contact data, guess personal email addresses, or assume a company website based on a person's name. Websites must be supplied in a reviewed CSV.

## Setup (macOS)

```bash
git clone https://github.com/HinakIvan/zr-cz.git
cd zr-cz
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
python -m zr_cz doctor
python -m zr_cz init-db
```

## Configure RŽP

The [official RŽP XML 3.1 interface specification](https://rzp.gov.cz/docs/RZP02_XML_31.pdf) documents the POST/XML contract, the `KriteriaZivnost` query, municipality filter, result records and detail lookup. The official endpoint is preconfigured. First obtain the exact activity code:

```bash
python -m zr_cz catalogue
```

Put the exact returned code into `.env`:

```dotenv
RZP_ENABLED=true
RZP_ACTIVITY_CODE=THE_VERIFIED_CODE
RZP_SCHEMA_VERIFIED=true
RZP_REQUESTS_PER_MINUTE=20
```

`RZP_SCHEMA_VERIFIED=true` is an explicit operator acknowledgement that the official XML 3.1 contract has been checked. The application sends XML in ISO-8859-2, as specified by RŽP.

## Test run — maximum 5 verified people

The default test municipality is Praha. You can choose another municipality:

```bash
python -m zr_cz run --mode test --limit 5 --municipality Brno
```

Test mode searches only the one named municipality and stops after 5 verified individual records. It does not scan all Czechia.

## Full run

Download the official RÚIAN municipality code list `UI_OBEC` from the [ČÚZK RÚIAN code lists](https://www.cuzk.gov.cz/ruian/Poskytovani-udaju-ISUI-RUIAN-VDP/Ciselniky-ISUI/Nizsi-uzemni-prvky-a-uzemne-evidencni-jednotky.aspx), extract the CSV from ZIP, and pass it to the program. The loader accepts the official `NAZEV` column or a simplified `name` column. A simplified CSV looks like:

```csv
name
Praha
Brno
Ostrava
```

This tiny example is for testing the CSV format only; it is **not** a complete Czech municipality list. For nationwide coverage, use the complete, current RÚIAN municipality dataset from ČÚZK and retain its release date and licence.

After the test run succeeds, explicitly enable full collection in `.env`:

```dotenv
RZP_FULL_RUN_ACKNOWLEDGED=true
```

Then run:

```bash
python -m zr_cz run --mode full --limit 100000 --municipalities-csv data/municipalities.csv
```

The service's response does not provide a paging contract for this activity query. The parser therefore flags municipalities where the response reaches the configured result cap. Such municipalities must be reviewed separately; the program does not claim exhaustive coverage when a result cap may have been reached.

The full-run checkpoint is stored in SQLite. Re-running the same mode resumes after the last completed municipality. Use a fresh checkpoint key/database if you intentionally want a full rescan.

## Public contact extraction

ARES does not return public phone, email or website details. RŽP's structured XML schema also has no dedicated phone/email fields; the parser checks its free-text additional-information fields, but these may be empty. To find more contacts, provide a CSV of websites that have been independently matched to each IČO:

```csv
ico,website
12345678,https://example.cz/kontakt
```

Run:

```bash
cp data/websites.example.csv data/websites.csv
# Edit the file and add one reviewed IČO + HTTPS website per row.
python -m zr_cz contacts --website-csv data/websites.csv --limit 100
```

The collector checks the site's `robots.txt`, only requests HTTPS pages, rate-limits requests and records the page URL beside each extracted contact. A website URL is stored as a website contact. Email and phone values should still be reviewed before use.

## Enrich and export

```bash
python -m zr_cz enrich --limit 100
python -m zr_cz export --format xlsx
python -m zr_cz export --format csv
```

Exports are written to `exports/`. The SQLite database is stored in `data/zr_cz.sqlite3`.

## Commands

```bash
python -m zr_cz doctor
python -m zr_cz init-db
python -m zr_cz catalogue
python -m zr_cz run --mode test --limit 5 --municipality Praha
python -m zr_cz run --mode full --limit 100000 --municipalities-csv data/municipalities.csv
python -m zr_cz enrich --limit 100
python -m zr_cz contacts --website-csv data/websites.csv --limit 100
python -m zr_cz export --format xlsx
python -m zr_cz export --format csv
```

## Data protection and responsible use

The project processes public business-register information, including personal data of sole traders. Public accessibility is not blanket permission for direct marketing. Before using contact data, assess GDPR lawful basis, transparency, purpose limitation, data minimisation and applicable Czech electronic-marketing rules. Respect source terms, robots.txt and rate limits. Do not commit `.env`, the local database, logs or exports.

## CI / development

```bash
pip install -e ".[dev]"
pytest -q
ruff check .
```

GitHub Actions runs installation, bytecode compilation, tests and Ruff on pushes and pull requests.
