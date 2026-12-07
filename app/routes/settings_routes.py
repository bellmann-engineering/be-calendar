"""
Persönliche Einstellungen (/api/v1/settings/...) – Seite "Einstellungen".

Endpunkte (jeweils nur für den angemeldeten Benutzer selbst):
    GET  /api/v1/settings/notifications       Einstellungen + was technisch verfügbar ist
    PUT  /api/v1/settings/notifications       Einstellungen speichern (nur Booleans)
    POST /api/v1/settings/notifications/test  sofort verschicken; Body {"art": "morgens"|"abends"}

Wovon hängt die Datei ab?
    daily_digest_service (Einstellungen, Versand), slack_service (verfügbar?).
"""

from datetime import datetime

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import current_user, jwt_required

from app import limiter
from app.services import daily_digest_service, slack_service
from app.utils.time import business_timezone

settings_bp = Blueprint("settings", __name__, url_prefix="/api/v1/settings")

KANAL_NAMEN = {"slack": "Slack", "email": "E-Mail"}


def _payload(settings: dict) -> dict:
    return {
        "settings": settings,
        "digest_time": current_app.config.get("DAILY_DIGEST_TIME", "08:00"),
        "preview_time": current_app.config.get("EVENING_PREVIEW_TIME", "17:30"),
        "email": current_user.email,
        "available": {
            "slack": slack_service.verfuegbar(),
            "email": bool(current_app.config.get("SMTP_SERVER")),
        },
    }


@settings_bp.route("/notifications", methods=["GET"])
@jwt_required()
def get_notification_settings():
    return jsonify(_payload(daily_digest_service.get_settings(current_user))), 200


@settings_bp.route("/notifications", methods=["PUT"])
@jwt_required()
def save_notification_settings():
    settings, error = daily_digest_service.save_settings(
        current_user, request.get_json(silent=True)
    )
    if error:
        return jsonify({"error": error}), 400
    return jsonify(_payload(settings)), 200


@settings_bp.route("/notifications/test", methods=["POST"])
@jwt_required()
@limiter.limit("10 per hour")
def send_test_digest():
    """Verschickt die Übersicht (morgens) bzw. Vorschau (abends) sofort zum Testen."""
    body = request.get_json(silent=True) or {}
    art = body.get("art", daily_digest_service.MORGENS) if isinstance(body, dict) else None
    if art not in (daily_digest_service.MORGENS, daily_digest_service.ABENDS):
        return jsonify({"error": "art muss morgens oder abends sein."}), 400
    heute = datetime.now(business_timezone()).date()
    ergebnis = daily_digest_service.send_for_user(current_user, heute, test=True, art=art)
    if ergebnis.uebersprungen:
        return jsonify({"error": "Kein Kanal gewählt – bitte Slack oder E-Mail einschalten."}), 400
    return jsonify(
        {
            "sent": [KANAL_NAMEN[k] for k in ergebnis.gesendet],
            "errors": {KANAL_NAMEN.get(k, k): v for k, v in ergebnis.fehler.items()},
            "event_count": ergebnis.anzahl_termine,
        }
    ), (200 if ergebnis.gesendet else 502)
