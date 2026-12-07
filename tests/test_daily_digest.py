"""
Tests für die tägliche Übersicht (8 Uhr, Slack/E-Mail) und die Seite "Einstellungen":
Standardwerte, Speichern/Validierung, Termine des Tages, Versandregeln (Wochenende,
doppelt, leere Tage), Slack-Fehlermeldungen, Test-Knopf und CLI-Befehl.
"""

from datetime import date, datetime, timedelta

import pytest
import requests

from app import db
from app.models import Event, NotificationSetting
from app.services import daily_digest_service, slack_service
from app.utils.time import business_timezone

MONTAG = date(2026, 12, 7)
SAMSTAG = date(2026, 12, 12)


def _local(tag: date, hour: int, minute: int = 0) -> datetime:
    return datetime(tag.year, tag.month, tag.day, hour, minute, tzinfo=business_timezone())


def _event(user, title, start, end, all_day=False):
    e = Event(
        title=title,
        start_time=start,
        end_time=end,
        is_all_day=all_day,
        created_by_id=user.id,
        assigned_to_id=user.id,
    )
    db.session.add(e)
    db.session.commit()
    return e


class FakeSlack:
    """Ersetzt die Slack Web API: merkt sich Nachrichten, Fehler pro Methode einstellbar."""

    def __init__(self):
        self.messages, self.errors = [], {}

    def post(self, url, json=None, data=None, headers=None, timeout=None):
        method = url.rsplit("/", 1)[-1]
        assert headers["Authorization"] == "Bearer xoxb-test"
        if method in self.errors:
            body = {"ok": False, "error": self.errors[method]}
        elif method == "users.lookupByEmail":
            body = {"ok": True, "user": {"id": "U" + data["email"].split("@")[0].upper()}}
        else:
            self.messages.append(json)
            body = {"ok": True}
        resp = requests.Response()
        resp.status_code = 200
        resp._content = __import__("json").dumps(body).encode()
        return resp


@pytest.fixture()
def slack(app, monkeypatch):
    fake = FakeSlack()
    monkeypatch.setattr(slack_service.requests, "post", fake.post)
    app.config.update(SLACK_BOT_TOKEN="xoxb-test", SMTP_SERVER="smtp.test")
    yield fake
    app.config.update(SLACK_BOT_TOKEN="", SMTP_SERVER="")


# ------------------------------------------------------------------ Einstellungen (API)
def test_einstellungen_erfordern_anmeldung(client):
    assert client.get("/api/v1/settings/notifications").status_code == 401


def test_standardwerte_slack_an_email_aus(app, client, make_user, login):
    app.config.update(SLACK_BOT_TOKEN="", SMTP_SERVER="")  # unabhängig von einer lokalen .env
    user = make_user()
    login(user)
    data = client.get("/api/v1/settings/notifications").get_json()
    assert data["settings"] == {
        "daily_digest": True,
        "evening_preview": True,
        "digest_slack": True,
        "digest_email": False,
        "digest_weekends": False,
        "digest_empty_days": False,
    }
    assert data["email"] == user.email
    assert data["digest_time"] == "08:00"
    assert data["preview_time"] == "17:30"
    assert data["available"] == {"slack": False, "email": False}


def test_einstellungen_speichern_und_validieren(client, make_user, login, csrf):
    user = make_user()
    login(user)
    url = "/api/v1/settings/notifications"
    r = client.put(url, json={"digest_email": True, "digest_slack": False}, headers=csrf())
    assert r.status_code == 200
    assert r.get_json()["settings"]["digest_email"] is True
    row = db.session.get(NotificationSetting, user.id)
    assert row.digest_email is True and row.digest_slack is False and row.daily_digest is True

    assert client.put(url, json={"digest_email": "ja"}, headers=csrf()).status_code == 400
    assert client.put(url, json={"is_admin": True}, headers=csrf()).status_code == 400
    assert client.put(url, json=["x"], headers=csrf()).status_code == 400
    # ohne CSRF-Header abgelehnt
    assert client.put(url, json={"digest_email": False}).status_code in (401, 422)


def test_einstellungsseite_wird_ausgeliefert(client):
    r = client.get("/settings")
    assert r.status_code == 200
    assert "Benachrichtigungen" in r.get_data(as_text=True)


# ------------------------------------------------------------------ Termine des Tages
def test_termine_des_tages_sortiert_mit_zeiten(app, make_user):
    user = make_user()
    _event(user, "Später", _local(MONTAG, 14), _local(MONTAG, 15, 30))
    _event(user, "Früh", _local(MONTAG, 9), _local(MONTAG, 10))
    _event(user, "Seminar", _local(MONTAG, 0), _local(MONTAG + timedelta(days=3), 0), all_day=True)
    _event(
        user,
        "Morgen",
        _local(MONTAG + timedelta(days=1), 9),
        _local(MONTAG + timedelta(days=1), 10),
    )
    _event(user, "Nacht", _local(MONTAG, 22), _local(MONTAG + timedelta(days=1), 2))

    termine, hinweis = daily_digest_service.termine_fuer(user, MONTAG)
    assert hinweis is None
    assert [(t.title, t.zeit) for t in termine] == [
        ("Seminar", "ganztägig (bis 09.12.)"),
        ("Früh", "09:00–10:00"),
        ("Später", "14:00–15:30"),
        ("Nacht", "ab 22:00"),
    ]


# ------------------------------------------------------------------ Versandregeln
def test_slack_standard_und_kein_doppelversand(app, make_user, slack, sent_mails):
    user = make_user(email="kai@example.com")
    _event(user, "Kunde <A> & B", _local(MONTAG, 9), _local(MONTAG, 10))

    e = daily_digest_service.send_for_user(user, MONTAG)
    assert e.gesendet == ["slack"] and not e.fehler and e.anzahl_termine == 1
    assert sent_mails == []  # E-Mail ist standardmäßig aus
    msg = slack.messages[0]
    assert msg["channel"] == "UKAI"
    assert "Montag, 7. Dezember" in msg["blocks"][0]["text"]["text"]
    assert "Kunde &lt;A&gt; &amp; B" in msg["blocks"][1]["text"]["text"]
    assert db.session.get(NotificationSetting, user.id).last_digest_on == MONTAG

    again = daily_digest_service.send_for_user(user, MONTAG)
    assert again.uebersprungen == "heute schon gesendet" and len(slack.messages) == 1


def test_wochenende_leere_tage_und_ausgeschaltet(app, make_user, slack, client, login, csrf):
    user = make_user()
    _event(user, "Samstagstermin", _local(SAMSTAG, 10), _local(SAMSTAG, 11))
    assert daily_digest_service.send_for_user(user, SAMSTAG).uebersprungen == "Wochenende"

    leer = daily_digest_service.send_for_user(user, MONTAG)
    assert leer.uebersprungen == "keine Termine" and slack.messages == []

    daily_digest_service.save_settings(user, {"digest_empty_days": True, "digest_weekends": True})
    db.session.get(NotificationSetting, user.id).last_digest_on = None
    db.session.commit()
    voll = daily_digest_service.send_for_user(user, MONTAG)
    assert voll.gesendet == ["slack"]
    assert "keine Termine" in slack.messages[-1]["blocks"][1]["text"]["text"]
    assert daily_digest_service.send_for_user(user, SAMSTAG).gesendet == ["slack"]

    daily_digest_service.save_settings(user, {"daily_digest": False})
    assert (
        daily_digest_service.send_for_user(user, MONTAG + timedelta(days=1)).uebersprungen
        == "ausgeschaltet"
    )
    daily_digest_service.save_settings(user, {"daily_digest": True, "digest_slack": False})
    assert (
        daily_digest_service.send_for_user(user, MONTAG + timedelta(days=2)).uebersprungen
        == "kein Kanal gewählt"
    )


def test_email_kanal(app, make_user, slack, sent_mails):
    user = make_user()
    daily_digest_service.save_settings(user, {"digest_email": True, "digest_slack": False})
    _event(user, "Workshop", _local(MONTAG, 9), _local(MONTAG, 12))
    e = daily_digest_service.send_for_user(user, MONTAG)
    assert e.gesendet == ["email"]
    assert sent_mails == [(user.email, "Dein Tag – Montag, 7. Dezember")]


def test_slack_fehler_werden_verstaendlich_gemeldet(app, make_user, slack):
    user = make_user(email="unbekannt@example.com")
    _event(user, "Termin", _local(MONTAG, 9), _local(MONTAG, 10))
    slack.errors["users.lookupByEmail"] = "users_not_found"
    e = daily_digest_service.send_for_user(user, MONTAG)
    assert e.gesendet == []
    assert "kein Konto mit der E-Mail-Adresse unbekannt@example.com" in e.fehler["slack"]
    # Fehlgeschlagen -> morgen bzw. beim nächsten Lauf erneut versuchen
    assert db.session.get(NotificationSetting, user.id) is None


def test_slack_ohne_token_und_netzwerkfehler(app, make_user, monkeypatch):
    user = make_user()
    assert "nicht eingerichtet" in slack_service.send_direct_message(user.email, "x")
    app.config.update(SLACK_BOT_TOKEN="xoxb-test")

    def kaputt(*_a, **_k):
        raise requests.ConnectionError("weg")

    monkeypatch.setattr(slack_service.requests, "post", kaputt)
    assert (
        slack_service.send_direct_message(user.email, "x") == "Slack ist gerade nicht erreichbar."
    )
    app.config.update(SLACK_BOT_TOKEN="")


# ------------------------------------------------------------------ Test-Knopf und CLI
def test_test_knopf_sendet_sofort(client, make_user, login, csrf, slack):
    user = make_user()
    login(user)
    r = client.post("/api/v1/settings/notifications/test", headers=csrf())
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["sent"] == ["Slack"]
    assert len(slack.messages) == 1
    # Test zählt nicht als Tagesversand
    assert db.session.get(NotificationSetting, user.id) is None

    daily_digest_service.save_settings(user, {"digest_slack": False})
    assert client.post("/api/v1/settings/notifications/test", headers=csrf()).status_code == 400


def test_test_knopf_meldet_fehler(client, make_user, login, csrf, slack):
    user = make_user()
    login(user)
    slack.errors["chat.postMessage"] = "invalid_auth"
    r = client.post("/api/v1/settings/notifications/test", headers=csrf())
    assert r.status_code == 502
    assert r.get_json()["errors"] == {"Slack": "Das Slack-Bot-Token ist ungültig."}


def test_cli_befehl(app, make_user, slack):
    ok = make_user(email="ok@example.com")
    kaputt = make_user(email="kaputt@example.com")
    for u in (ok, kaputt):
        _event(u, "Termin", _local(MONTAG, 9), _local(MONTAG, 10))
    make_user(email="inaktiv@example.com", is_active=False)

    orig = slack.post

    def post(url, **kw):
        if url.endswith("users.lookupByEmail") and kw["data"]["email"].startswith("kaputt"):
            slack.errors["users.lookupByEmail"] = "users_not_found"
            try:
                return orig(url, **kw)
            finally:
                slack.errors.clear()
        return orig(url, **kw)

    import app.services.slack_service as mod

    mod.requests.post = post  # monkeypatch aus der slack-Fixture stellt es wieder her

    result = app.test_cli_runner().invoke(args=["send-daily-digest", "--date", MONTAG.isoformat()])
    assert result.exit_code == 1
    assert "[OK] ok@example.com: slack (1 Termine)" in result.output
    assert "[FEHLER] kaputt@example.com: slack:" in result.output
    assert "inaktiv" not in result.output

    nur = app.test_cli_runner().invoke(
        args=["send-daily-digest", "--date", MONTAG.isoformat(), "--user", "OK@example.com"]
    )
    assert "übersprungen (heute schon gesendet)" in nur.output and nur.exit_code == 0


def test_anrede_und_wechselnder_gruss(app, make_user, slack):
    user = make_user(first_name="Kai")
    _event(user, "Termin", _local(MONTAG, 9), _local(MONTAG, 10))
    text = daily_digest_service.slack_nachricht(
        user, MONTAG, *daily_digest_service.termine_fuer(user, MONTAG)
    )[1][1]["text"]["text"]
    assert text.startswith("Guten Morgen Kai, heute steht bei dir Folgendes an:")
    assert text.endswith(daily_digest_service.gruss(user, MONTAG))

    leer = daily_digest_service.slack_nachricht(user, MONTAG + timedelta(days=1), [], None)
    assert "heute stehen bei dir keine Termine an." in leer[1][1]["text"]["text"]

    # fünf Tage hintereinander: jeder Spruch genau einmal, nie zweimal in Folge
    woche = [daily_digest_service.gruss(user, MONTAG + timedelta(days=i)) for i in range(5)]
    assert sorted(woche) == sorted(daily_digest_service.GRUESSE)
