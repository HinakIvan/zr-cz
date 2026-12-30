import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from zr_cz.config import Settings
from zr_cz.db import Database
from zr_cz.logging_config import configure_logging
from zr_cz.services.export import export_csv, export_xlsx
from zr_cz.sources.rzp import RzpAdapter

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
    table.add_row("RŽP adapter ready", str(not adapter.readiness_errors()))
    for error in adapter.readiness_errors():
        table.add_row("RŽP", error)
    console.print(table)
    console.print("Official RŽP XML 3.1 endpoint configured. Nationwide run still requires a municipality dataset and a completeness test.")


@app.command("init-db")
def init_db() -> None:
    """Create the local SQLite database and schema."""
    settings, db = runtime()
    db.close()
    console.print(f"Database initialized: {settings.db_path}")


@app.command()
def run(
    mode: str = typer.Option("test", help="test or full"),
    limit: int = typer.Option(5, min=1, max=100000),
) -> None:
    """Run RŽP collection. Full run is intentionally gated."""
    settings, db = runtime()
    try:
        if mode not in {"test", "full"}:
            raise typer.BadParameter("mode must be test or full")
        adapter = RzpAdapter(settings)
        errors = adapter.readiness_errors()
        if mode == "full" and not settings.rzp_full_run_acknowledged:
            raise typer.BadParameter(
                "Full collection disabled. Verify official RŽP contract, set "
                "RZP_SCHEMA_VERIFIED=true and RZP_FULL_RUN_ACKNOWLEDGED=true."
            )
        if errors:
            console.print("[yellow]RŽP is not configured for live collection:[/yellow]")
            for error in errors:
                console.print(f" • {error}")
            console.print("No network requests were made and no sample records were fabricated.")
            raise typer.Exit(2)
        # RzpAdapter currently fails closed until an independently validated mapping is added.
        records = adapter.search_individuals(limit=limit)
        count = 0
        for person in records:
            db.upsert_entrepreneur(person)
            count += 1
            if count >= limit:
                break
        console.print(f"Stored {count} OSVČ records.")
    finally:
        db.close()


@app.command()
def enrich(
    source: str = typer.Option("ares", help="ares"),
    limit: int = typer.Option(100, min=1, max=100000),
) -> None:
    """ARES enrichment is available per known IČO; RŽP remains activity authority."""
    if source != "ares":
        raise typer.BadParameter("Only ares is currently supported")
    console.print("ARES enrichment will be enabled once candidate IČOs exist in the database.")
    console.print("The implementation deliberately does not infer a trade authorization from ARES.")


@app.command()
def contacts(limit: int = typer.Option(100, min=1, max=100000)) -> None:
    """Contact discovery for verified HTTPS websites stored on entrepreneur records."""
    settings, db = runtime()
    try:
        if not settings.contacts_enabled:
            console.print("Contact discovery disabled. Set CONTACTS_ENABLED=true after review.")
            raise typer.Exit(2)
        console.print(
            "No website queue is available yet. Contact finder only visits verified HTTPS "
            "websites; it does not guess domains or crawl search engines."
        )
    finally:
        db.close()


@app.command()
def export(format: str = typer.Option("xlsx", help="xlsx or csv")) -> None:
    """Export individual entrepreneurs and their public sourced contacts."""
    settings, db = runtime()
    try:
        if format not in {"xlsx", "csv"}:
            raise typer.BadParameter("format must be xlsx or csv")
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        extension = "xlsx" if format == "xlsx" else "csv"
        path = settings.export_path / f"entrepreneurs-{timestamp}.{extension}"
        count = export_xlsx(db, path) if format == "xlsx" else export_csv(db, path)
        console.print(f"Exported {count} records to {path}")
    finally:
        db.close()


@app.command()
def catalogue() -> None:
    """Download the official RŽP catalogue and locate exact activity labels."""
    settings = Settings()
    from zr_cz.sources.rzp import DEFAULT_CATALOGUE, parse_catalogue
    import httpx
    response = httpx.get(DEFAULT_CATALOGUE, timeout=30)
    response.raise_for_status()
    matches = parse_catalogue(response.text, "Projektová činnost ve výstavbě")
    console.print(f"Catalogue URL: {DEFAULT_CATALOGUE}")
    if not matches:
        console.print("[yellow]Exact activity label not found. Inspect official catalogue format manually.[/yellow]")
        console.print("No activity code has been guessed.")
        raise typer.Exit(1)
    for code, label in matches:
        console.print(f"Found: {label} | code={code}")
    console.print("Copy the verified code into RZP_ACTIVITY_CODE in .env.")
