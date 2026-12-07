"""
Direktnachrichten über Slack (Bot einer Slack-App) – fehlertolerant, ohne Zusatzpaket.

Was macht diese Datei?
    * ``verfuegbar()``        – ist ein Bot-Token (SLACK_BOT_TOKEN) konfiguriert?
    * ``send_direct_message`` – sucht den Mitarbeiter über seine E-Mail-Adresse in Slack
                                (``users.lookupByEmail``) und schickt ihm eine
                                Direktnachricht vom Bot (``chat.postMessage``).

Wer benutzt sie?
    ``daily_digest_service`` (tägliche Übersicht um 8 Uhr, "Test senden").

Benötigte Bot-Scopes der Slack-App: ``chat:write``, ``users:read``, ``users:read.email``.
Fehler werden nie geworfen, sondern als lesbare Meldung zurückgegeben.
"""

from __future__ import annotations

import logging

import requests
from flask import current_app

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 10

# Slack-Fehlercodes -> verständliche Meldung für die Einstellungsseite.
_FEHLERTEXTE = {
    "users_not_found": "In Slack gibt es kein Konto mit der E-Mail-Adresse {email}.",
    "invalid_auth": "Das Slack-Bot-Token ist ungültig.",
    "not_authed": "Das Slack-Bot-Token fehlt.",
    "account_inactive": "Das Slack-Bot-Token gehört zu einer deaktivierten App.",
    "token_revoked": "Das Slack-Bot-Token wurde widerrufen.",
    "missing_scope": "Der Slack-App fehlt eine Berechtigung (chat:write, users:read, users:read.email).",
    "ratelimited": "Slack hat zu viele Anfragen gemeldet – bitte später erneut versuchen.",
}


def verfuegbar() -> bool:
    return bool(current_app.config.get("SLACK_BOT_TOKEN"))


def _api(method: str, payload: dict) -> dict:
    """POST an die Slack Web API; liefert die JSON-Antwort (``ok`` True/False)."""
    url = f"{current_app.config['SLACK_API_URL'].rstrip('/')}/{method}"
    response = requests.post(
        url,
        json=payload if method == "chat.postMessage" else None,
        data=None if method == "chat.postMessage" else payload,
        headers={"Authorization": f"Bearer {current_app.config['SLACK_BOT_TOKEN']}"},
        timeout=_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json()


def _fehler(code: str | None, email: str) -> str:
    return _FEHLERTEXTE.get(code or "", "Slack meldet einen Fehler: {code}").format(
        email=email, code=code or "unbekannt"
    )


def send_direct_message(email: str, text: str, blocks: list[dict] | None = None) -> str | None:
    """Schickt ``text`` (bzw. ``blocks``) als Direktnachricht an den Slack-Nutzer ``email``.

    Returns:
        None bei Erfolg, sonst eine lesbare Fehlermeldung.
    """
    if not verfuegbar():
        return "Slack ist in der Kalender-App noch nicht eingerichtet."
    try:
        lookup = _api("users.lookupByEmail", {"email": email})
        if not lookup.get("ok"):
            return _fehler(lookup.get("error"), email)
        slack_user_id = lookup["user"]["id"]
        message = {"channel": slack_user_id, "text": text, "unfurl_links": False}
        if blocks:
            message["blocks"] = blocks
        sent = _api("chat.postMessage", message)
        if not sent.get("ok"):
            return _fehler(sent.get("error"), email)
        return None
    except requests.RequestException:
        logger.warning("Slack nicht erreichbar (Nachricht an %s)", email, exc_info=True)
        return "Slack ist gerade nicht erreichbar."
