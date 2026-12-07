"""
Tabelle ``notification_settings`` – persönliche Benachrichtigungs-Einstellungen.

Aktuell: die tägliche Übersicht ("Was steht heute an?"), die jeden Morgen um 8 Uhr
verschickt wird (``flask send-daily-digest``, per Cron auf dem Server).

Höchstens eine Zeile pro Benutzer (``user_id`` ist Primärschlüssel). Fehlt die Zeile,
gelten die Standardwerte aus ``DEFAULTS`` – die Übersicht ist also für alle aktiv,
ohne dass jemand erst etwas speichern muss: **Slack an, E-Mail aus**.

Geschrieben von: ``PUT /api/v1/settings/notifications`` (Seite "Einstellungen") und
dem Versand selbst (``last_digest_on``, verhindert doppelte Übersichten am selben Tag).

Beziehungen:
    * 1:1 ``users`` über ``user_id`` (ON DELETE CASCADE)
"""

from app import db
from app.utils.time import utc_now

# Standardwerte, solange der Benutzer nichts gespeichert hat (siehe Modul-Docstring).
DEFAULTS = {
    "daily_digest": True,
    "digest_slack": True,
    "digest_email": False,
    "digest_weekends": False,
    "digest_empty_days": False,
}


class NotificationSetting(db.Model):
    """Benachrichtigungs-Einstellungen eines Benutzers (eine Zeile pro Benutzer)."""

    __tablename__ = "notification_settings"

    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    # Tägliche Übersicht überhaupt verschicken?
    daily_digest = db.Column(db.Boolean, nullable=False, default=DEFAULTS["daily_digest"])
    # Kanäle
    digest_slack = db.Column(db.Boolean, nullable=False, default=DEFAULTS["digest_slack"])
    digest_email = db.Column(db.Boolean, nullable=False, default=DEFAULTS["digest_email"])
    # Auch Samstag/Sonntag senden?
    digest_weekends = db.Column(db.Boolean, nullable=False, default=DEFAULTS["digest_weekends"])
    # Auch senden, wenn heute nichts ansteht ("Heute keine Termine")?
    digest_empty_days = db.Column(db.Boolean, nullable=False, default=DEFAULTS["digest_empty_days"])
    # Tag (Ortszeit), für den die Übersicht zuletzt verschickt wurde.
    last_digest_on = db.Column(db.Date, nullable=True)
    updated_at = db.Column(db.DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    user = db.relationship(
        "User",
        backref=db.backref("notification_setting", uselist=False, passive_deletes=True),
    )

    def as_dict(self) -> dict:
        return {key: getattr(self, key) for key in DEFAULTS}

    def __repr__(self) -> str:
        return f"<NotificationSetting user={self.user_id} digest={self.daily_digest}>"
