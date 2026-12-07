"""
Tests für die Abend-Vorschau um 17:30 ("Guten Abend …, morgen steht bei dir Folgendes an"):
Zieltag (freitags Montag), Texte, getrennter Doppelversand-Schutz, Schalter, Test-Knopf, CLI.
"""

from datetime import date, timedelta

from app import db
from app.models import NotificationSetting
from app.services import daily_digest_service
from tests.test_daily_digest import MONTAG, SAMSTAG, _event, _local, slack  # noqa: F401

FREITAG = date(2026, 12, 11)
DIENSTAG = MONTAG + timedelta(days=1)


def test_zieltag():
    z = daily_digest_service.zieltag
    assert z(MONTAG, "morgens", False) == MONTAG
    assert z(MONTAG, "abends", False) == DIENSTAG
    assert z(FREITAG, "abends", False) == date(2026, 12, 14)  # Montag
    assert z(FREITAG, "abends", True) == SAMSTAG


def test_abendvorschau_zeigt_morgen(app, make_user, slack):  # noqa: F811
    user = make_user(first_name="Kai")
    _event(user, "Workshop", _local(DIENSTAG, 9), _local(DIENSTAG, 12))
    _event(user, "Heute", _local(MONTAG, 9), _local(MONTAG, 10))  # gehört nicht in die Vorschau

    e = daily_digest_service.send_for_user(user, MONTAG, art="abends")
    assert e.gesendet == ["slack"] and e.anzahl_termine == 1
    blocks = slack.messages[-1]["blocks"]
    assert blocks[0]["text"]["text"] == "Vorschau – Dienstag, 8. Dezember"
    text = blocks[1]["text"]["text"]
    assert text.startswith("Guten Abend Kai, morgen steht bei dir Folgendes an:")
    assert "Workshop" in text and "Heute" not in text
    assert text.splitlines()[-1] in daily_digest_service.ABENDGRUESSE

    row = db.session.get(NotificationSetting, user.id)
    assert row.last_preview_on == MONTAG and row.last_digest_on is None


def test_abend_und_morgen_getrennt_gegen_doppelversand(app, make_user, slack):  # noqa: F811
    user = make_user()
    _event(user, "Heute", _local(MONTAG, 9), _local(MONTAG, 10))
    _event(user, "Morgen", _local(DIENSTAG, 9), _local(DIENSTAG, 10))
    assert daily_digest_service.send_for_user(user, MONTAG).gesendet == ["slack"]
    assert daily_digest_service.send_for_user(user, MONTAG, art="abends").gesendet == ["slack"]
    zweiter = daily_digest_service.send_for_user(user, MONTAG, art="abends")
    assert zweiter.uebersprungen == "heute schon gesendet"
    assert len(slack.messages) == 2


def test_freitag_vorschau_auf_montag_und_wochenende(app, make_user, slack):  # noqa: F811
    user = make_user(first_name="Kai")
    montag2 = date(2026, 12, 14)
    _event(user, "Kickoff", _local(montag2, 10), _local(montag2, 11))
    assert daily_digest_service.send_for_user(user, FREITAG, art="abends").gesendet == ["slack"]
    text = slack.messages[-1]["blocks"][1]["text"]["text"]
    assert text.startswith("Guten Abend Kai, am Montag steht bei dir Folgendes an:")
    assert "Kickoff" in text and text.endswith("Schönes Wochenende!")

    assert (
        daily_digest_service.send_for_user(user, SAMSTAG, art="abends").uebersprungen
        == "Wochenende"
    )
    daily_digest_service.save_settings(user, {"evening_preview": False})
    aus = daily_digest_service.send_for_user(user, DIENSTAG, art="abends")
    assert aus.uebersprungen == "ausgeschaltet"


def test_abend_leer_und_email(app, make_user, slack, sent_mails):  # noqa: F811
    user = make_user(first_name="Kai")
    daily_digest_service.save_settings(
        user, {"digest_empty_days": True, "digest_email": True, "digest_slack": False}
    )
    e = daily_digest_service.send_for_user(user, MONTAG, art="abends")
    assert e.gesendet == ["email"]
    assert sent_mails == [(user.email, "Vorschau – Dienstag, 8. Dezember")]
    leer = daily_digest_service.anrede(user, [], "abends", MONTAG, DIENSTAG)
    assert leer == "Guten Abend Kai, morgen stehen bei dir keine Termine an."


def test_abend_testknopf_und_cli(client, app, make_user, login, csrf, slack):  # noqa: F811
    user = make_user(email="kai@example.com")
    login(user)
    url = "/api/v1/settings/notifications/test"
    r = client.post(url, json={"art": "abends"}, headers=csrf())
    assert r.status_code == 200 and r.get_json()["sent"] == ["Slack"]
    assert slack.messages[-1]["blocks"][0]["text"]["text"].startswith("Vorschau – ")
    assert client.post(url, json={"art": "mittags"}, headers=csrf()).status_code == 400

    _event(user, "Termin", _local(DIENSTAG, 9), _local(DIENSTAG, 10))
    result = app.test_cli_runner().invoke(
        args=["send-daily-digest", "--art", "abends", "--date", MONTAG.isoformat()]
    )
    assert result.exit_code == 0
    assert "[OK] kai@example.com: slack (1 Termine)" in result.output
