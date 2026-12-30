import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import httpx
import typer
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from zr_cz.config import Settings
from zr_cz.db import Database
from zr_cz.logging_config import configure_logging
from zr_cz.models import Contact, Entrepreneur
from zr_cz.services.contacts import PublicContactFinder
from zr_cz.services.export import export_csv, export_xlsx
from zr_cz.services.municipalities import load_municipalities_csv, load_websites_csv
from zr_cz.sources.ares import AresClient
from zr_cz.sources.rzp import ACTIVITY_LABEL, DEFAULT_CATALOGUE, RzpAdapter, parse_catalogue

app = typer.Typer(no_args_is_help=True, help="Czech OSVČ public-register research tool.")
console = Console()
log = logging.getLogger(__name__)


def runtime() -> tuple[Settings, Database]:
    settings = Settings()
    configure_logging(settings.log_level)
    return settings, Database(settings.db_path)


@app.command()
def doctor() -> None:
    """Check configuration and source readiness without querying external services."""
    settings = Settings()
    adapter = RzpAdapter(settings)
    table = Table(title="zr-cz readiness")
    table.add_column("Check")
    table.add_column("Result")
    table.add_row("Database", str(settings.db_path))
    table.add_row("Export directory", str(settings.export_path))
    table.add_row("ARES enabled", str(settings.ares_enabled))
    table.add_row("RŽP ready", "yes" if not adapter.readiness_errors() else "no")
    for error in adapter.readiness_errors():
        table.add_row("RŽP issue", error)
    console.print(table)
    console.print("Official RŽP XML 3.1 endpoint: " + adapter.endpoint)
    console.print("A readiness check does not send network requests.")


@app.command("init-db")
def init_db() -> None:
    """Create the local SQLite database and schema."""
    settings, db = runtime()
    db.close()
    console.print(f"Database initialized: {settings.db_path}")


@app.command()
def catalogue() -> None:
    """Download the official RŽP activity catalogue and locate the target activity."""
    response = httpx.get(DEFAULT_CATALOGUE, timeout=30, follow_redirects=True)
    response.raise_for_status()
    matches = parse_catalogue(response.text, ACTIVITY_LABEL)
    console.print(f"Catalogue: {DEFAULT_CATALOGUE}")
    if not matches:
        console.print("[yellow]Exact activity label/code was not parsed.[/yellow]")
        console.print("No activity code has been guessed. Inspect the downloaded catalogue structure.")
        raise typer.Exit(1)
    for code, label in matches:
        console.print(f"{label} | code={code}")
    console.print("Set the verified code as RZP_ACTIVITY_CODE in .env.")


@app.command()
def run(
    mode: str = typer.Option("test", help="test or full"),
    limit: int = typer.Option(5, min=1, max=100000),
    municipality: str = typer.Option("Praha", help="Single municipality for test mode"),
    municipalities_csv: Path | None = typer.Option(
        None, exists=True, dir_okay=False, help="CSV with a 'name' column; required for full mode"
    ),
) -> None:
    """Collect and verify OSVČ records from RŽP."""
    if mode not in {"test", "full"}:
        raise typer.BadParameter("mode must be test or full")
    settings, db = runtime()
    adapter = RzpAdapter(settings)
    started = datetime.now(UTC).isoformat()
    job_id = None
    try:
        errors = adapter.readiness_errors()
        if errors:
            for error in errors:
                console.print(f"[red]RŽP configuration:[/red] {error}")
            raise typer.Exit(2)
        if mode == "full":
            if not settings.rzp_full_run_acknowledged:
                raise typer.BadParameter(
                    "Full run requires RZP_FULL_RUN_ACKNOWLEDGED=true after a successful test."
                )
            if municipalities_csv is None:
                raise typer.BadParameter("--municipalities-csv is required for full mode")
            municipalities = load_municipalities_csv(municipalities_csv)
        else:
            municipalities = [municipality]
        db.conn.execute(
            "INSERT INTO jobs(job_type,status,started_at,config_json,note) VALUES(?,?,?,?,?)",
            ("rzp_" + mode, "running", started,
             '{"limit": ' + str(limit) + '}', "Municipality-based RŽP scan"),
        )
        db.conn.commit()
        job_id = db.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        saved = 0
        examined = 0
        incomplete = []
        with Progress(SpinnerColumn(), TextColumn("{task.description}"), console=console) as progress:
            task = progress.add_task("Searching RŽP", total=limit)
            for city_index, city in enumerate(municipalities):
                if saved >= limit:
                    break
                checkpoint = db.get_checkpoint("rzp_" + mode)
                if mode == "full" and checkpoint:
                    try:
                        if city in municipalities[:municipalities.index(checkpoint) + 1]:
                            continue
                    except ValueError:
                        pass
                candidates = adapter.search_municipality(
                    city, limit=settings.rzp_max_results_per_query
                )
                if len(candidates) >= settings.rzp_max_results_per_query:
                    incomplete.append(city)
                    db.record_source(None, "RŽP", adapter.endpoint, "possible_result_cap",
                                      f"{city}: result count reached configured cap")
                for candidate in candidates:
                    if saved >= limit:
                        break
                    examined += 1
                    try:
                        person = adapter.verify_candidate(candidate, city)
                    except Exception as exc:
                        log.exception("RŽP detail failed for %s", candidate["ico"])
                        db.record_source(candidate["ico"], "RŽP", adapter.endpoint, "detail_error", str(exc))
                        continue
                    if person is None:
                        db.record_source(candidate["ico"], "RŽP", adapter.endpoint,
                                         "not_matching_active_individual")
                        continue
                    db.upsert_entrepreneur(person)
                    for item in (person.raw_metadata or {}).get("rzp_contacts", []):
                        db.add_contact(Contact(
                            ico=person.ico,
                            contact_type=item["type"],
                            value=item["value"],
                            source_url=adapter.endpoint,
                            confidence=0.9,
                        ))
                    db.save_authorization(
                        person.ico, ACTIVITY_LABEL, settings.rzp_activity_code, True, adapter.endpoint
                    )
                    db.record_source(person.ico, "RŽP", adapter.endpoint, "verified_individual_active")
                    saved += 1
                    progress.update(task, completed=saved,
                                    description=f"{city}: verified {saved}/{limit}")
                db.checkpoint("rzp_" + mode, city)
                if mode == "test":
                    break
        status = "completed_with_possible_caps" if incomplete else "completed"
        db.conn.execute(
            "UPDATE jobs SET status=?,finished_at=?,note=? WHERE id=?",
            (status, datetime.now(UTC).isoformat(),
             f"Candidates checked={examined}; saved={saved}; capped municipalities={len(incomplete)}",
             job_id),
        )
        db.conn.commit()
        console.print(f"[green]Verified OSVČ saved: {saved}[/green]")
        console.print(f"RŽP candidates inspected: {examined}")
        if incomplete:
            console.print("[yellow]Possible result cap in: " + ", ".join(incomplete) + "[/yellow]")
        if saved < limit:
            console.print("[yellow]The requested number was not reached. No records were fabricated.[/yellow]")
        console.print("Export with: python -m zr_cz export --format xlsx")
    except Exception:
        if job_id is not None:
            db.conn.execute(
                "UPDATE jobs SET status='failed',finished_at=? WHERE id=?",
                (datetime.now(UTC).isoformat(), job_id),
            )
            db.conn.commit()
        raise
    finally:
        adapter.close()
        db.close()


@app.command()
def enrich(limit: int = typer.Option(100, min=1, max=100000)) -> None:
    """Enrich verified IČO records with public ARES registry data."""
    settings, db = runtime()
    ares = AresClient(settings)
    try:
        rows = db.conn.execute(
            "SELECT * FROM entrepreneurs WHERE subject_type='individual' ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        updated = 0
        for row in rows:
            payload = ares.get_subject(row["ico"])
            if not payload:
                continue
            person = db_row_to_person(dict(row))
            person.raw_metadata = {**(person.raw_metadata or {}), "ares": payload}
            person.source = "RŽP+ARES"
            db.upsert_entrepreneur(person)
            db.record_source(person.ico, "ARES", f"{settings.ares_base_url}/ekonomicke-subjekty/{person.ico}",
                             "enriched")
            updated += 1
        console.print(f"ARES records enriched: {updated}")
        console.print("ARES does not provide public phone, email or website fields.")
    finally:
        ares.close()
        db.close()


def db_row_to_person(row: dict):
    return Entrepreneur(
        ico=row["ico"], rzp_id=row.get("rzp_id"), subject_type=row["subject_type"],
        first_name=row.get("first_name"), last_name=row.get("last_name"),
        business_name=row.get("business_name"), street=row.get("street"),
        house_number=row.get("house_number"), city=row.get("city"),
        postal_code=row.get("postal_code"), region=row.get("region"),
        activity_name=row["activity_name"], activity_code=row.get("activity_code"),
        activity_active=bool(row["activity_active"]) if row.get("activity_active") is not None else None,
        registration_status=row.get("registration_status"), source=row["source"],
        source_url=row.get("source_url"), last_checked=row.get("last_checked"),
        raw_metadata=json.loads(row.get("raw_metadata") or "{}"),
    )


@app.command()
def contacts(
    website_csv: Path = typer.Option(..., exists=True, dir_okay=False,
                                     help="CSV columns: ico,website; verified HTTPS websites only"),
    limit: int = typer.Option(100, min=1, max=100000),
) -> None:
    """Extract public business email/phone from verified company websites."""
    settings, db = runtime()
    finder = PublicContactFinder(settings, db)
    try:
        sites = load_websites_csv(website_csv)
        count = 0
        for ico, website in list(sites.items())[:limit]:
            exists = db.conn.execute(
                "SELECT 1 FROM entrepreneurs WHERE ico=? AND subject_type='individual' AND activity_active=1",
                (ico,),
            ).fetchone()
            if not exists:
                continue
            try:
                count += finder.collect(ico, website)
            except (httpx.HTTPError, ValueError) as exc:
                log.warning("Contact extraction failed for IČO %s: %s", ico, exc)
                db.record_source(ico, "website", website, "contact_error", str(exc))
        console.print(f"Contact values found: {count}")
    finally:
        finder.close()
        db.close()


@app.command()
def export(format: str = typer.Option("xlsx", help="xlsx or csv")) -> None:
    """Export verified individual entrepreneurs and sourced public contacts."""
    settings, db = runtime()
    try:
        if format not in {"xlsx", "csv"}:
            raise typer.BadParameter("format must be xlsx or csv")
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        extension = "xlsx" if format == "xlsx" else "csv"
        path = settings.export_path / f"entrepreneurs-{timestamp}.{extension}"
        count = export_xlsx(db, path) if format == "xlsx" else export_csv(db, path)
        console.print(f"Exported {count} verified records to {path}")
    finally:
        db.close()


if __name__ == "__main__":
    app()
