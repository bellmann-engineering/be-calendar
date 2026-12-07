"""
Kommandozeilen-Befehle (``flask <befehl>``) für den Betrieb.

``flask send-daily-digest [--art morgens|abends]``
    Verschickt die tägliche Übersicht ("heute", morgens) bzw. die Vorschau ("morgen",
    abends) an alle aktiven Mitarbeiter (Slack/E-Mail je nach Einstellung). Server-Cron:
        0 8 * * *    docker exec bellmann_web flask send-daily-digest
        30 17 * * *  docker exec bellmann_web flask send-daily-digest --art abends
    Mehrfaches Ausführen am selben Tag verschickt nichts doppelt. Exit-Code 1, wenn
    bei mindestens einem Mitarbeiter ein Kanal fehlgeschlagen ist (für Monitoring).
"""

from datetime import date

import click
from flask import Flask

from app.services import daily_digest_service


def register_commands(app: Flask) -> None:
    @app.cli.command("send-daily-digest")
    @click.option("--date", "tag", default=None, help="Tag (JJJJ-MM-TT), Standard: heute.")
    @click.option("--user", "email", default=None, help="Nur an diese E-Mail-Adresse.")
    @click.option(
        "--art",
        type=click.Choice([daily_digest_service.MORGENS, daily_digest_service.ABENDS]),
        default=daily_digest_service.MORGENS,
        help="morgens = heute (08:00), abends = Vorschau auf morgen (17:30).",
    )
    def send_daily_digest(tag: str | None, email: str | None, art: str) -> None:
        """Tägliche Übersicht ("heute") bzw. Abend-Vorschau ("morgen") verschicken."""
        ergebnisse = daily_digest_service.send_all(
            date.fromisoformat(tag) if tag else None, only_email=email, art=art
        )
        fehlgeschlagen = False
        for adresse, e in ergebnisse.items():
            if e.uebersprungen:
                click.echo(f"[--] {adresse}: übersprungen ({e.uebersprungen})")
                continue
            for kanal in e.gesendet:
                click.echo(f"[OK] {adresse}: {kanal} ({e.anzahl_termine} Termine)")
            for kanal, meldung in e.fehler.items():
                fehlgeschlagen = True
                click.echo(f"[FEHLER] {adresse}: {kanal}: {meldung}")
        if fehlgeschlagen:
            raise SystemExit(1)
