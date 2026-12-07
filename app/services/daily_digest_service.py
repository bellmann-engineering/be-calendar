"""
Tägliche Übersicht per Slack und/oder E-Mail – zwei Varianten (``art``):

    * ``morgens`` (08:00): "Guten Morgen …, heute steht bei dir Folgendes an:"
    * ``abends``  (17:30): "Guten Abend …, morgen steht bei dir Folgendes an:" –
      freitags (ohne Wochenend-Versand) schon die Vorschau auf Montag.

Ablauf (``send_all``, per Cron: ``flask send-daily-digest [--art abends]``):
    1. Für jeden aktiven Mitarbeiter die Einstellungen lesen (ohne gespeicherte
       Einstellungen gelten die Standardwerte: Slack an, E-Mail aus).
    2. Übersprungen wird, wer die Variante ausgeschaltet hat, am Wochenende (außer
       gewünscht) und wer sie heute schon bekommen hat (``last_digest_on`` bzw.
       ``last_preview_on``) – ein zweiter Cron-Lauf verschickt also nichts doppelt.
    3. Termine des Zieltags sammeln: eigene App-Termine (zugewiesen) + Termine aus dem
       zugeordneten Google-Kalender (ohne die von der App selbst übertragenen).
    4. Keine Termine -> nur senden, wenn "auch an freien Tagen" eingeschaltet ist.
    5. Über die gewählten Kanäle verschicken; das Versanddatum wird gemerkt, sobald
       mindestens ein Kanal geklappt hat.

``send_for_user(..., test=True)`` verschickt sofort (Knöpfe "… testen"), ohne
Ein/Aus-, Wochenend- und Doppelversand-Regeln und ohne das Versanddatum zu ändern.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from flask import current_app, render_template
from sqlalchemy.orm import joinedload

from app import db
from app.models import Event, NotificationSetting, User
from app.models.notification_setting import DEFAULTS
from app.services import slack_service
from app.services.email_service import EmailService
from app.utils.time import business_timezone, parse_iso_datetime, to_utc

logger = logging.getLogger(__name__)

_WOCHENTAGE = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
_MONATE = [
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
]


# ---------------------------------------------------------------- Einstellungen
def get_settings(user: User) -> dict:
    """Einstellungen des Benutzers (gespeichert oder Standardwerte)."""
    row = db.session.get(NotificationSetting, user.id)
    return row.as_dict() if row else dict(DEFAULTS)


def save_settings(user: User, data: dict) -> tuple[dict | None, str | None]:
    """Speichert die Einstellungen. Nur bekannte Schlüssel, nur echte Booleans."""
    if not isinstance(data, dict):
        return None, "Ungültige Anfrage."
    unbekannt = set(data) - set(DEFAULTS)
    if unbekannt:
        return None, f"Unbekannte Einstellung: {', '.join(sorted(unbekannt))}."
    for key, value in data.items():
        if not isinstance(value, bool):
            return None, f"{key} muss true oder false sein."
    row = db.session.get(NotificationSetting, user.id)
    if row is None:
        row = NotificationSetting(user_id=user.id, **DEFAULTS)
        db.session.add(row)
    for key, value in data.items():
        setattr(row, key, value)
    db.session.commit()
    return row.as_dict(), None


# ---------------------------------------------------------------- Termine des Tages
@dataclass
class Termin:
    title: str
    start: datetime
    end: datetime
    all_day: bool
    location: str | None = None
    link: str | None = None
    customer: str | None = None
    zeit: str = field(default="")


def _tag_grenzen(tag: date) -> tuple[datetime, datetime]:
    tz = business_timezone()
    beginn = datetime.combine(tag, time.min, tzinfo=tz)
    return to_utc(beginn), to_utc(beginn + timedelta(days=1))


def _zeittext(t: Termin, tag: date) -> str:
    """'09:00–10:30', 'ganztägig', 'ganztägig (bis 12.12.)', 'ab 22:00', 'bis 11:00'."""
    tz = business_timezone()
    if t.all_day:
        letzter = (t.end.astimezone(tz) - timedelta(seconds=1)).date()
        return "ganztägig" if letzter <= tag else f"ganztägig (bis {letzter:%d.%m.})"
    s, e = t.start.astimezone(tz), t.end.astimezone(tz)
    if s.date() < tag and e.date() > tag:
        return "ganztägig (mehrtägig)"
    if s.date() < tag:
        return f"bis {e:%H:%M}"
    if e.date() > tag and not (e.date() == tag + timedelta(days=1) and e.time() == time.min):
        return f"ab {s:%H:%M}"
    return f"{s:%H:%M}–{e:%H:%M}"


def termine_fuer(user: User, tag: date) -> tuple[list[Termin], str | None]:
    """Alle Termine des Mitarbeiters an ``tag`` (sortiert) + ggf. Hinweis zu Google."""
    von, bis = _tag_grenzen(tag)
    termine: list[Termin] = []

    events = (
        Event.query.options(joinedload(Event.customer))
        .filter(
            Event.assigned_to_id == user.id,
            Event.is_deleted.is_(False),
            Event.end_time > von,
            Event.start_time < bis,
        )
        .all()
    )
    for e in events:
        termine.append(
            Termin(
                title=e.title,
                start=to_utc(e.start_time),
                end=to_utc(e.end_time),
                all_day=e.is_all_day,
                link=e.meeting_link,
                customer=e.customer.name if e.customer else None,
            )
        )

    hinweis = None
    if user.google_calendar_id:
        from app.services.calendar_service import GoogleCalendarService

        google = GoogleCalendarService()
        if google.verfuegbar:
            gefunden, fehler = google.list_events([user.google_calendar_id], von, bis)
            if user.google_calendar_id in fehler:
                hinweis = "Google-Kalender war nicht lesbar – es fehlen evtl. Termine."
            eigene = {
                gid
                for (gid,) in db.session.query(Event.google_event_id).filter(
                    Event.google_event_id.isnot(None)
                )
            }
            for g in gefunden.get(user.google_calendar_id, []):
                if g.get("id") in eigene:
                    continue
                try:
                    start, end = parse_iso_datetime(g["start"]), parse_iso_datetime(g["end"])
                except (KeyError, ValueError):
                    continue
                if end <= von or start >= bis:
                    continue
                termine.append(
                    Termin(
                        title=g.get("title") or "(Ohne Titel)",
                        start=start,
                        end=end,
                        all_day=bool(g.get("all_day")),
                        location=g.get("location"),
                        link=g.get("meeting_url"),
                    )
                )
        else:
            hinweis = "Google-Kalender ist nicht verbunden – nur Termine aus der App."

    termine.sort(key=lambda t: (not t.all_day, t.start, t.title.lower()))
    for t in termine:
        t.zeit = _zeittext(t, tag)
    return termine, hinweis


# ---------------------------------------------------------------- Nachrichten
def _datum_lang(tag: date) -> str:
    return f"{_WOCHENTAGE[tag.weekday()]}, {tag.day}. {_MONATE[tag.month - 1]}"


def _kalender_url() -> str:
    # APP_BASE_URL enthält den Pfad-Präfix bereits (z. B. …/kalender), wie beim Passwort-Reset.
    return f"{current_app.config['APP_BASE_URL']}/dashboard"


def _slack_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# Abschluss der Nachricht – wechselt täglich der Reihe nach (nie zweimal hintereinander gleich).
GRUESSE = (
    "Hab einen schönen Tag!",
    "Frohes Schaffen!",
    "Hau rein!",
    "Viel Erfolg!",
    "Gutes Gelingen!",
)
ABENDGRUESSE = ("Schönen Feierabend!", "Bis morgen!", "Erhol dich gut!")
WOCHENENDGRUSS = "Schönes Wochenende!"

MORGENS, ABENDS = "morgens", "abends"


def zieltag(heute: date, art: str, weekends: bool) -> date:
    """Tag, um den es geht: morgens heute, abends der nächste (freitags ggf. Montag)."""
    if art == MORGENS:
        return heute
    ziel = heute + timedelta(days=1)
    if not weekends:
        while ziel.weekday() >= 5:
            ziel += timedelta(days=1)
    return ziel


def _wann(heute: date, ziel: date) -> str:
    if ziel == heute:
        return "heute"
    if ziel == heute + timedelta(days=1):
        return "morgen"
    return f"am {_WOCHENTAGE[ziel.weekday()]}"


def anrede(
    user: User,
    termine: list[Termin],
    art: str = MORGENS,
    heute: date | None = None,
    ziel: date | None = None,
) -> str:
    gruss_wort = "Guten Morgen" if art == MORGENS else "Guten Abend"
    wann = "heute" if art == MORGENS else _wann(heute, ziel)
    if termine:
        return f"{gruss_wort} {user.first_name}, {wann} steht bei dir Folgendes an:"
    return f"{gruss_wort} {user.first_name}, {wann} stehen bei dir keine Termine an."


def gruss(user: User, tag: date, art: str = MORGENS) -> str:
    """Spruch des Tages; versetzt je Mitarbeiter, damit nicht alle denselben bekommen.

    ``tag`` ist der Versandtag. Abends am Freitag: "Schönes Wochenende!".
    """
    if art == ABENDS:
        if tag.weekday() == 4:
            return WOCHENENDGRUSS
        return ABENDGRUESSE[(tag.toordinal() + user.id) % len(ABENDGRUESSE)]
    return GRUESSE[(tag.toordinal() + user.id) % len(GRUESSE)]


def _titel(art: str, ziel: date) -> str:
    return f"{'Dein Tag' if art == MORGENS else 'Vorschau'} – {_datum_lang(ziel)}"


def slack_nachricht(
    user: User,
    tag: date,
    termine: list[Termin],
    hinweis: str | None,
    art: str = MORGENS,
    heute: date | None = None,
) -> tuple[str, list[dict]]:
    """Text (Fallback/Push-Vorschau) und Block-Kit-Blöcke für Slack.

    ``tag`` ist der Tag der Termine, ``heute`` der Versandtag (nur abends relevant).
    """
    heute = heute or tag
    titel = _titel(art, tag)
    kopf = _slack_escape(anrede(user, termine, art, heute, tag))
    if termine:
        anzahl = f"{len(termine)} Termin{'e' if len(termine) != 1 else ''}"
        zeilen = []
        for t in termine:
            zeile = f"• *{t.zeit}*  {_slack_escape(t.title)}"
            extras = [x for x in (t.customer, t.location) if x]
            if extras:
                zeile += f"  _({_slack_escape(', '.join(extras))})_"
            if t.link and t.link.startswith(("https://", "http://")):
                zeile += f"  <{t.link}|Link>"
            zeilen.append(zeile)
        body = "\n".join([kopf, "", *zeilen])
        fallback = f"{titel}: {anzahl}"
    else:
        body = kopf
        fallback = f"{titel}: keine Termine"
    body += f"\n\n{gruss(user, heute, art)}"

    blocks: list[dict] = [
        {"type": "header", "text": {"type": "plain_text", "text": titel}},
        # Slack begrenzt Textblöcke auf 3000 Zeichen.
        {"type": "section", "text": {"type": "mrkdwn", "text": body[:2900]}},
    ]
    kontext = [f"<{_kalender_url()}|Im Kalender öffnen>"]
    if hinweis:
        kontext.insert(0, f"⚠️ {hinweis}")
    blocks.append(
        {"type": "context", "elements": [{"type": "mrkdwn", "text": " · ".join(kontext)}]}
    )
    return fallback, blocks


def email_nachricht(
    user: User,
    tag: date,
    termine: list[Termin],
    hinweis: str | None,
    art: str = MORGENS,
    heute: date | None = None,
) -> tuple[str, str, str]:
    """Betreff, Text- und HTML-Fassung der E-Mail."""
    heute = heute or tag
    betreff = _titel(art, tag)
    kopf, schluss = anrede(user, termine, art, heute, tag), gruss(user, heute, art)
    if termine:
        text = "\n".join(
            f"- {t.zeit}  {t.title}"
            + (
                f" ({', '.join(x for x in (t.customer, t.location) if x)})"
                if (t.customer or t.location)
                else ""
            )
            for t in termine
        )
    else:
        text = ""
    text = (
        f"{kopf}\n\n{text + chr(10) * 2 if text else ''}"
        f"{schluss}\n\n{hinweis + chr(10) * 2 if hinweis else ''}"
        f"Kalender: {_kalender_url()}\n"
    )
    html = render_template(
        "email/daily_digest.html",
        user=user,
        titel=betreff,
        termine=termine,
        hinweis=hinweis,
        kalender_url=_kalender_url(),
        anrede=kopf,
        gruss=schluss,
    )
    return betreff, text, html


# ---------------------------------------------------------------- Versand
@dataclass
class Ergebnis:
    gesendet: list[str] = field(default_factory=list)  # Kanäle, die geklappt haben
    fehler: dict[str, str] = field(default_factory=dict)  # Kanal -> Meldung
    uebersprungen: str | None = None  # Grund, falls nichts versucht
    anzahl_termine: int = 0


def send_for_user(user: User, tag: date, test: bool = False, art: str = MORGENS) -> Ergebnis:
    """Übersicht für einen Mitarbeiter verschicken (siehe Modul-Docstring).

    ``tag`` ist der Versandtag; abends geht es um den Zieltag (siehe ``zieltag``).
    """
    settings = get_settings(user)
    ergebnis = Ergebnis()
    schalter, gemerkt = (
        ("daily_digest", "last_digest_on")
        if art == MORGENS
        else ("evening_preview", "last_preview_on")
    )
    if not test:
        row = db.session.get(NotificationSetting, user.id)
        if not settings[schalter]:
            ergebnis.uebersprungen = "ausgeschaltet"
            return ergebnis
        if tag.weekday() >= 5 and not settings["digest_weekends"]:
            ergebnis.uebersprungen = "Wochenende"
            return ergebnis
        if row and getattr(row, gemerkt) == tag:
            ergebnis.uebersprungen = "heute schon gesendet"
            return ergebnis

    kanaele = [
        k
        for k, an in (("slack", settings["digest_slack"]), ("email", settings["digest_email"]))
        if an
    ]
    if not kanaele:
        ergebnis.uebersprungen = "kein Kanal gewählt"
        return ergebnis

    ziel = zieltag(tag, art, settings["digest_weekends"])
    termine, hinweis = termine_fuer(user, ziel)
    ergebnis.anzahl_termine = len(termine)
    if not termine and not settings["digest_empty_days"] and not test:
        ergebnis.uebersprungen = "keine Termine"
        _merke_versand(user, tag, gemerkt)
        return ergebnis

    if "slack" in kanaele:
        text, blocks = slack_nachricht(user, ziel, termine, hinweis, art, tag)
        fehler = slack_service.send_direct_message(user.email, text, blocks)
        if fehler:
            ergebnis.fehler["slack"] = fehler
        else:
            ergebnis.gesendet.append("slack")
    if "email" in kanaele:
        if not current_app.config.get("SMTP_SERVER"):
            ergebnis.fehler["email"] = "E-Mail-Versand ist in der Kalender-App nicht eingerichtet."
        else:
            betreff, text, html = email_nachricht(user, ziel, termine, hinweis, art, tag)
            if EmailService.send_email(user.email, betreff, text, html):
                ergebnis.gesendet.append("email")
            else:
                ergebnis.fehler["email"] = "E-Mail konnte nicht versendet werden."

    if ergebnis.gesendet and not test:
        _merke_versand(user, tag, gemerkt)
    return ergebnis


def _merke_versand(user: User, tag: date, feld: str = "last_digest_on") -> None:
    row = db.session.get(NotificationSetting, user.id)
    if row is None:
        row = NotificationSetting(user_id=user.id, **DEFAULTS)
        db.session.add(row)
    setattr(row, feld, tag)
    db.session.commit()


def send_all(
    tag: date | None = None, only_email: str | None = None, art: str = MORGENS
) -> dict[str, Ergebnis]:
    """Übersicht an alle aktiven Mitarbeiter (oder nur ``only_email``)."""
    tag = tag or datetime.now(business_timezone()).date()
    query = User.query.filter(User.is_active.is_(True))
    if only_email:
        query = query.filter(db.func.lower(User.email) == only_email.lower())
    ergebnisse = {}
    for user in query.order_by(User.id).all():
        try:
            ergebnisse[user.email] = send_for_user(user, tag, art=art)
        except Exception:  # noqa: BLE001 - ein Fehler darf die anderen nicht aufhalten
            db.session.rollback()
            logger.exception("Tagesübersicht für %s fehlgeschlagen", user.email)
            ergebnisse[user.email] = Ergebnis(fehler={"intern": "Unerwarteter Fehler (siehe Log)."})
    return ergebnisse
