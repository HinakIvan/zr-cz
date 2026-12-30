# zr-cz — Czech trade-register research and export

A Python CLI for collecting and organizing **publicly available business-register data** about natural persons (OSVČ) whose trade authorization includes `Projektová činnost ve výstavbě`.

## Important scope and limitations

- The application is designed for compliant, rate-limited use of official public sources.
- The RŽP search interface/API must be verified against its current official documentation before any nationwide run. The application does **not** assume that one query or an unverified endpoint returns all people.
- RŽP XML 3.1 endpoint and municipality-search request are implemented. The exact activity code must be obtained from the live official catalogue. Nationwide iteration, detailed person/authorization validation, result-cap detection and completeness proof are not yet wired, so full collection remains gated.
- ARES is used only as a secondary enrichment/validation source; it is not treated as a source of trade-authorization activity.
- Contact discovery is restricted to public business contact details published by the relevant person/business. Every contact stores its source URL and retrieval timestamp. No personal-email guessing, private databases, login circumvention, CAPTCHA circumvention, or bulk scraping against site terms.
- Public availability does not automatically make contact details lawful for any marketing use. Check GDPR and Czech rules for each intended use.

## Features

- SQLite storage with unique IČO and normalized contacts
- Test mode and bounded limits
- Resume-friendly job/checkpoint tables
- Deduplication and per-source provenance
- CSV and XLSX export
- Structured logging and retry/backoff
- Separate RŽP, ARES and public-website adapters
- No fabricated records: unverified/unavailable data remains blank

## Quick start

Python 3.11+ is recommended.

```bash
git clone https://github.com/HinakIvan/zr-cz.git
cd zr-cz
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
cp .env.example .env
python -m zr_cz doctor
python -m zr_cz init-db
```

## Commands

```bash
# Validate local configuration and source adapter readiness
python -m zr_cz doctor

# Inspect the official activity-code catalogue (when configured)
python -m zr_cz catalogue

# Read the exact activity code from the official catalogue
python -m zr_cz catalogue

# Check the official XML API readiness without launching a nationwide scan
python -m zr_cz doctor

# Current status: test/full collection is gated until municipality traversal and detail validation are complete.
python -m zr_cz run --mode test --limit 5

# Nationwide collection remains disabled until completeness/coverage is proven.
python -m zr_cz run --mode full

# Enrich already stored entrepreneurs with ARES
python -m zr_cz enrich --source ares --limit 100

# Discover contacts on verified public websites only
python -m zr_cz contacts --limit 100

# Export
python -m zr_cz export --format xlsx
python -m zr_cz export --format csv
```

## RŽP adapter configuration

See `.env.example`. The documented XML 3.1 endpoint is preconfigured. Obtain the exact activity code using `python -m zr_cz catalogue`. The RŽP adapter uses one municipality per search request.

A nationwide search by municipalities is only valid if the API's actual semantics support it and the result cap/paging behaviour is known. The municipality dataset must also be sourced from an official RÚIAN dataset and stored with its release date and licence.

## Data model

- `entrepreneurs`: IČO, subject type, public name, registered address, activity and status
- `authorizations`: activity name/code and validity dates
- `contacts`: email/phone/website, public source URL, retrieval time and confidence
- `source_records`: provenance and original-source metadata (not raw sensitive payloads)
- `jobs` / `checkpoints`: progress and resumability

## Data handling

The database is local. Do not commit `.env`, the SQLite database, exports, logs, or collected personal data. See `.gitignore`.

## Development

```bash
pytest
ruff check .
```

## License

Private project. Add a license only after deciding how collected data and derived outputs may be used.
