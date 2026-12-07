# Kalendersystem der Bellmann Engineering GmbH

Kalender- und Einsatzplanung für **Bellmann Engineering**: Termine anlegen und Mitarbeitern verbindlich zuweisen, Kalender einzelner Mitarbeiter für Planer, Kunden mit Logo (erscheint am Termin, wenn z. B. „(GFN)“ im Titel steht), Benachrichtigung bei neuen Google-Terminen, Anbindung an die Google-Kalender der Mitarbeiter (Termine anzeigen und übertragen), Rollen- und Teamrechte sowie ein lückenloses Audit-Log.

> **⚠️ Wichtiger Hinweis (24.09.2026): Der Git-Verlauf wurde bereinigt.**
> Alte Commits enthielten Zugangsdaten (`.env`, Passwörter in `setup.sh`). Der Verlauf wurde neu geschrieben und alle betroffenen Secrets wurden rotiert.
> Wer das Repository vor diesem Datum geklont hat, muss es **neu klonen** oder im Projektordner ausführen:
> ```bash
> git stash            # nur falls lokale, nicht committete Änderungen vorhanden sind
> git fetch && git reset --hard origin/main
> git stash pop        # lokale Änderungen zurückholen (falls vorher gestasht)
> ```
> Bitte **nicht** den alten Stand pushen – sonst landen die alten Commits wieder auf GitHub.

---

> 📘 **Wissensdatenbank:** Ausführliche Erklärungen zu Architektur, Datenbank, Sicherheit, Betrieb und Qualität – mit Diagrammen, Wissensfragen und Quellen – findest du in [`docs/kb/index.html`](docs/kb/index.html). Datei einfach im Browser öffnen (funktioniert offline; unter WSL: `explorer.exe docs/kb/index.html`).

---

## Inhalt

1. [Architektur](#architektur)
2. [Schnellstart (Docker)](#schnellstart-docker)
3. [Updates einspielen](#updates-einspielen)
4. [Konfiguration (.env)](#konfiguration-env)
5. [E-Mail-Versand (SMTP)](#e-mail-versand-smtp)
   - [Google-Kalender anbinden](#google-kalender-anbinden)
   - [Tägliche Übersicht (Slack/E-Mail)](#tägliche-übersicht-slackemail)
6. [Server-Betrieb (Traefik + Authelia)](#server-betrieb-traefik--authelia)
   - [Schnittstelle für andere Apps (Urlaubsanträge)](#schnittstelle-für-andere-apps-urlaubsanträge)
   - [HTTPS und Zertifikate (lokal)](#https-und-zertifikate-lokal)
7. [Datensicherung und Wiederherstellung](#datensicherung-und-wiederherstellung)
8. [Lokale Entwicklung](#lokale-entwicklung)
   - [Frontend: Designsystem und Build (CSS/JS)](#frontend-designsystem-und-build-cssjs)
9. [Tests und Code-Qualität](#tests-und-code-qualität)
10. [Datenbank-Migrationen](#datenbank-migrationen)
11. [Rollen und Berechtigungen](#rollen-und-berechtigungen)
12. [Sicherheit](#sicherheit)
13. [Projektregeln](#projektregeln)
14. [Fehlerbehebung](#fehlerbehebung)

---

## Architektur

```
Server:  Browser ──https://intern.bellmann-engineering.com/kalender──> Traefik ──> Authelia (Firmen-Login)
                               └──:5000──> Gunicorn (gthread) ──> Flask-App ──> PostgreSQL 16
Lokal:   Browser ──https:8443──> Nginx ──:5000──┘                   ├──> SMTP (E-Mails, nach dem Commit)
                                                                    └──> Google Calendar API (optional)
```

Web-App und Datenbank laufen als Docker-Container (`docker-compose.yml`). Auf dem Server stellt der vorhandene Traefik-Stack die App bereit, Authelia schützt sie ([Server-Betrieb](#server-betrieb-traefik--authelia)). Lokal kommt über `docker-compose.override.yml` ein Nginx mit selbstsigniertem Zertifikat dazu. Die Datenbank ist in beiden Fällen nur im internen Docker-Netzwerk erreichbar. Sicherheits-Header (CSP, HSTS …) setzt die App selbst (`app/utils/security_headers.py`).

| Schicht | Ordner | Aufgabe |
|---|---|---|
| Routen | `app/routes/` | HTTP rein/raus, JSON, `@jwt_required`, `@role_required` |
| Services | `app/services/` | Geschäftsregeln, Validierung, Transaktionen |
| Models | `app/models/` | Tabellen (SQLAlchemy), Beziehungen, Indizes |
| Frontend | `app/templates/`, `app/static/js/`, `frontend/` | Jinja2-Seiten, Seiten-Skripte, Tailwind-Designsystem, FullCalendar – spricht nur mit `/api/v1/...` |
| Migrationen | `migrations/` | Alembic – **einzige** Quelle für Schemaänderungen |
| Infrastruktur | `Dockerfile`, `docker-compose*.yml`, `gunicorn.conf.py`, `nginx/`, `scripts/`, `package.json` | Image (inkl. Frontend-Build), WSGI-Server, Reverse Proxy, Betriebsskripte |

**Sitzung:** JWT in HttpOnly-Cookies (Access 30 min, Refresh 8 h) mit CSRF-Double-Submit. JavaScript kann das Token nicht lesen.

---

## Schnellstart (Docker)

**Voraussetzungen:** Git, Docker Desktop (inkl. Compose; unter Windows mit aktivierter WSL-Integration).

```bash
git clone https://github.com/bellmann-engineering/be-calendar.git
cd be-calendar
chmod +x setup.sh scripts/*.sh
./setup.sh
```

Das Skript
1. erzeugt eine `.env` mit **zufälligen** Secrets (falls noch keine existiert),
2. kopiert `docker-compose.override.example.yml` nach `docker-compose.override.yml` (lokaler Nginx, kein Authelia),
3. erzeugt ein selbstsigniertes TLS-Zertifikat (`scripts/generate_dev_cert.sh`),
4. baut und startet die Container – die Datenbank-Migrationen laufen dabei automatisch,
5. legt die Rollen und einen CEO-Zugang an.

Danach im Browser öffnen: **https://localhost:8443**
Die Zertifikatswarnung des Browsers einmalig bestätigen (selbstsigniertes Zertifikat, siehe [HTTPS](#https-und-zertifikate)).
Login-Daten: `DEV_USER_EMAIL` / `DEV_USER_PASSWORD` aus der `.env` – das Passwort nach dem ersten Login ändern.

Optional Google Kalender: siehe [Google-Kalender anbinden](#google-kalender-anbinden).

---

## Updates einspielen

```bash
git pull
./scripts/backup_db.sh vor-update      # Sicherung der Datenbank (siehe unten)
docker compose up -d --build           # neues Image bauen, Container neu starten
docker compose restart nginx           # nur lokal: übernimmt Änderungen an nginx/nginx.conf
docker compose ps                      # "web" muss nach kurzer Zeit "healthy" sein
```

Neue Migrationen werden beim Start des Web-Containers automatisch angewendet (`docker-entrypoint.sh`).

---

## Konfiguration (.env)

Alle Einstellungen kommen aus der Datei `.env` (nicht in Git). Die Vorlage mit Erklärung jeder Variable ist **`.env.example`**; die Auswertung passiert in `app/config.py`.

| Variable | Bedeutung |
|---|---|
| `SECRET_KEY`, `JWT_SECRET_KEY` | Pflicht, je mind. 32 Zeichen. Ohne sie startet die App in Produktion nicht. |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Zugang zur Datenbank |
| `APP_BASE_URL` | Öffentliche Adresse (für Links in E-Mails), z. B. `https://localhost:8443` |
| `APP_HOST`, `APP_URL_PREFIX` | Nur Server: Host und Pfad der App (Standard `intern.bellmann-engineering.com` + `/kalender`); `docker-compose.yml` baut daraus auch `APP_BASE_URL` |
| `AUTHELIA_SSO` | `1` = Anmeldung über den Authelia-Header `Remote-Email` (Server-Standard), lokal `0` |
| `INTEGRATION_API_KEY` | Schlüssel für die [Schnittstelle für andere Apps](#schnittstelle-für-andere-apps-urlaubsanträge). Leer = Schnittstelle aus. |
| `URLAUBSPLANER_HOLIDAYS_URL`, `URLAUBSPLANER_API_KEY` | Feiertage aus dem Urlaubsplaner ([Feiertage aus dem Urlaubsplaner](#feiertage-aus-dem-urlaubsplaner)). Leer = keine Feiertage. |
| `AUTHELIA_LOGOUT_URL` | Optional: Ziel nach „Abmelden“, damit auch die Authelia-Sitzung endet |
| `COOKIE_SECURE` | `1` = Cookies nur über HTTPS (Standard). Nur für `python run.py` ohne TLS auf `0`. |
| `HTTP_PORT`, `HTTPS_PORT` | Öffentliche Ports des lokalen Nginx (Standard 8080 / 8443) |
| `SMTP_*`, `MAIL_DEFAULT_SENDER` | E-Mail-Versand, siehe unten |
| `DEV_USER_EMAIL`, `DEV_USER_PASSWORD` | Erster CEO-Zugang (`seed_dev.py`) |
| `GUNICORN_WORKERS`, `GUNICORN_THREADS` | Dimensionierung des WSGI-Servers (`gunicorn.conf.py`) |
| `GOOGLE_WATCH_INTERVAL_SECONDS` | Wie oft je Mitarbeiter höchstens auf neue Google-Termine geprüft wird (Glocke), Standard 180 |

Neues Secret erzeugen: `python -c "import secrets; print(secrets.token_urlsafe(48))"`

---

## E-Mail-Versand (SMTP)

Ohne SMTP-Konfiguration läuft die App normal, verschickt aber **keine E-Mails**. Betroffen sind:
- „Passwort vergessen“ (Link zum Zurücksetzen),
- Einladungen nach dem CSV-Import (Link zum Festlegen des Passworts),
- Benachrichtigungen bei Terminzuweisung und -ablehnung.

In der `.env` eintragen und danach `docker compose up -d` ausführen:
```
SMTP_SERVER=smtp.beispiel.de
SMTP_PORT=587
SMTP_USER=kalender@bellmann-engineering.com
SMTP_PASSWORD=...
MAIL_DEFAULT_SENDER=kalender@bellmann-engineering.com
```
Der Versand erfolgt per STARTTLS, im Hintergrund und erst **nach** dem erfolgreichen Speichern in der Datenbank. Fehler stehen im Log: `docker compose logs web | grep -i mail`.

---

### Google-Kalender anbinden

Ein CEO/Admin verbindet **einmalig sein Google-Konto**. Danach stehen alle Kalender, die dieses Konto in Google Kalender sieht, zur Zuordnung an Mitarbeiter bereit.

**Was die Anbindung macht**

| Funktion | Voraussetzung (Freigabe des Mitarbeiter-Kalenders für das verbundene Konto) |
|---|---|
| Termine des zugeordneten Google-Kalenders im Kalender und in der Vergleichsansicht anzeigen – mit Titel, auch ganztägige und mehrere gleichzeitige (Klick öffnet den Termin in Google) | mind. „Alle Termindetails sehen“ |
| Termine automatisch übertragen: anlegen, verschieben, bei Wechsel des Mitarbeiters umziehen, beim Löschen entfernen | „Änderungen an Terminen vornehmen“ |

Es gibt **keine Kollisionsprüfung**: Termine dürfen sich überschneiden, ein Mitarbeiter kann am selben Tag mehrere ganztägige und stundenweise Termine haben – der Kalender zeigt alle nebeneinander. Termine, die die App selbst in Google überträgt, erscheinen nicht doppelt.

**Einrichtung (einmalig, ca. 10 Minuten – durch den Inhaber des Google-Kontos)**

1. [Google Cloud Console](https://console.cloud.google.com/) öffnen → neues Projekt anlegen, z. B. „Bellmann Eng. Kalender“.
2. *APIs & Dienste → Bibliothek* → **Google Calendar API** aktivieren.
3. *Google Auth Platform → Branding*: App-Name „Bellmann Engineering GmbH“ und Support-E-Mail eintragen. *Zielgruppe*: Nutzertyp **Extern**, danach Veröffentlichungsstatus auf **„In Produktion“** setzen.
   > Im Status „Test“ laufen die Zugänge nach **7 Tagen** ab und müssten ständig neu verbunden werden. Beim Verbinden zeigt Google für nicht geprüfte Apps einen Warnhinweis – über „Erweitert → Weiter zu Bellmann Engineering GmbH“ bestätigen. Für die interne Nutzung ist keine Google-Prüfung nötig.
4. *Clients → Client erstellen*: Typ **Webanwendung**, unter *Autorisierte Weiterleitungs-URIs* exakt eintragen:
   `https://localhost:8443/api/v1/google/oauth/callback`
   (auf dem Server zusätzlich `https://intern.bellmann-engineering.com/kalender/api/v1/google/oauth/callback`).
5. Client-ID und Clientschlüssel in die `.env` eintragen und neu starten:
   ```
   GOOGLE_OAUTH_CLIENT_ID=123456-abc.apps.googleusercontent.com
   GOOGLE_OAUTH_CLIENT_SECRET=GOCSPX-xxxxxxxxxxxx
   ```
   ```bash
   docker compose up -d
   ```
6. In der App als CEO/Admin: **Mitarbeiter → „Mit Google verbinden“** → Google-Konto auswählen → Zugriff erlauben.
7. Pro Mitarbeiter: **Bearbeiten → Google-Kalender** auswählen → **„Verbindung prüfen“** → speichern.

**Sicherheit:** Das Refresh-Token wird verschlüsselt in der Datenbank gespeichert (Schlüssel abgeleitet aus `SECRET_KEY`) und beim Trennen bei Google widerrufen. Wird `SECRET_KEY` rotiert, muss die Verbindung einmal neu hergestellt werden. Weitere Details: [Wissensdatenbank → Google-Calendar-Anbindung](docs/kb/index.html#a-google).

**Hinweis:** Wird einem Mitarbeiter ein anderer Kalender zugeordnet, ziehen bereits übertragene Termine erst bei ihrer nächsten Änderung in den neuen Kalender um.

### Tägliche Übersicht (Slack/E-Mail)

Jeder aktive Mitarbeiter bekommt seine Termine (eigene App-Termine plus Google-Kalender) automatisch als Nachricht:

- **08:00** – „Guten Morgen …, heute steht bei dir Folgendes an:“ (Abschluss wechselt täglich: „Hab einen schönen Tag!“, „Hau rein!“ …)
- **17:30** – „Guten Abend …, morgen steht bei dir Folgendes an:“; freitags schon die Vorschau auf Montag („… am Montag …“, „Schönes Wochenende!“)

Einstellbar unter **Benutzermenü → Einstellungen → Benachrichtigungen** (beide Varianten einzeln). Standard: **beide an, Slack an, E-Mail aus**, nicht am Wochenende, nicht an Tagen ohne Termine.

**Slack-App einrichten (einmalig):**
1. <https://api.slack.com/apps> → *Create New App* → *From scratch*, Name z. B. „Kalender“, Workspace wählen.
2. *OAuth & Permissions* → *Bot Token Scopes*: `chat:write`, `users:read`, `users:read.email`.
3. *App Home* → *Messages Tab* einschalten (damit die Direktnachrichten im Bot-Chat erscheinen).
4. *Install to Workspace* → den **Bot User OAuth Token** (`xoxb-…`) als `SLACK_BOT_TOKEN` in die `.env`, dann `docker compose up -d`.

Die Nachricht geht als Direktnachricht vom Bot; der Mitarbeiter wird über seine **E-Mail-Adresse** in Slack gefunden (muss mit der im Kalender übereinstimmen). Mit „Morgen-Nachricht testen“ bzw. „Abend-Nachricht testen“ in den Einstellungen lässt sich das sofort ausprobieren.

**Versand per Cron** (Host, Zeitzone des Servers):
```bash
0 8 * * *   docker exec bellmann_web flask send-daily-digest 2>&1 | logger -t kalender-digest
30 17 * * * docker exec bellmann_web flask send-daily-digest --art abends 2>&1 | logger -t kalender-digest
```
Ein zweiter Lauf am selben Tag verschickt nichts doppelt (je Variante). Optionen: `--art morgens|abends`, `--user <E-Mail>` (nur eine Person), `--date JJJJ-MM-TT` (Versandtag). Exit-Code 1, wenn ein Kanal fehlgeschlagen ist.

---

## Server-Betrieb (Traefik + Authelia)

Die App läuft auf dem Server unter **https://intern.bellmann-engineering.com/kalender** – der ganze Host ist durch Authelia geschützt. Es gilt **nur** `docker-compose.yml` (dort darf keine `docker-compose.override.yml` liegen). Voraussetzung: Der Traefik-Stack mit dem Netzwerk `traefik_network`, dem Entrypoint `websecure`, dem Zertifikats-Resolver `myresolver` und Authelia (`http://authelia:9091`) läuft bereits.

1. `.env` mit Secrets anlegen (Vorlage `.env.example`), `COOKIE_SECURE=1`. Optional:
   ```
   # anderer Host/Pfad als intern.bellmann-engineering.com/kalender
   APP_HOST=intern.bellmann-engineering.com
   APP_URL_PREFIX=/kalender
   # Nach "Abmelden" auch die Authelia-Sitzung beenden
   AUTHELIA_LOGOUT_URL=https://auth.bellmann-engineering.com/logout
   ```
   `APP_BASE_URL` (Links in E-Mails, Google-Callback) setzt `docker-compose.yml` automatisch auf `https://<APP_HOST><APP_URL_PREFIX>`.
2. `docker compose up -d --build`, danach einmalig `docker compose exec web python seed.py` (Rollen) und `docker compose exec web python seed_dev.py` (erster CEO).
3. Google-Kalender: in der Google Cloud Console `https://intern.bellmann-engineering.com/kalender/api/v1/google/oauth/callback` als Weiterleitungs-URI eintragen.

**Pfad-Präfix:** Traefik leitet `/kalender/...` **ohne** StripPrefix weiter, damit Authelia den vollen Pfad prüft. Die App entfernt den Präfix selbst (`app/utils/url_prefix.py`), erzeugt Links, Redirects und API-Aufrufe mit ihm und beschränkt ihre Cookies auf `/kalender` – andere Dienste auf demselben Host sehen sie nicht. Lokal ist der Präfix leer.

**Anmeldung:** Authelia prüft Benutzer und Passwort (bzw. 2FA) und gibt die E-Mail im Header `Remote-Email` weiter (Traefik-Middleware `authResponseHeaders`). Gibt es in der App einen **aktiven** Mitarbeiter mit derselben E-Mail (Groß-/Kleinschreibung egal), überspringt `/login` die Anmeldemaske. Ohne passenden Mitarbeiter erscheint die normale Maske mit einem Hinweis. Meldet sich im selben Browser eine andere Person bei Authelia an, wird die alte App-Sitzung verworfen.

> Sicherheit: `AUTHELIA_SSO=1` vertraut dem Header `Remote-Email`. Das ist nur sicher, weil die App ausschließlich über Traefik + Authelia erreichbar ist (Traefik überschreibt den Header mit Authelias Antwort). In Authelias `access_control` darf für `/kalender` daher **keine** `bypass`-Regel stehen. Lokal ist SSO aus, und Nginx verwirft `Remote-*`-Header vom Browser.

### Schnittstelle für andere Apps (Urlaubsanträge)

Eine App in einem anderen Container (z. B. für Urlaubsanträge) kann Termine einer Person prüfen und Urlaub eintragen. Der Aufruf geht **direkt von Container zu Container** (beide hängen im `traefik_network`) und umgeht damit Traefik/Authelia – stattdessen schützt ein gemeinsamer Schlüssel:

1. Schlüssel erzeugen: `python -c "import secrets; print(secrets.token_urlsafe(48))"`, in der `.env` dieser App als `INTEGRATION_API_KEY` eintragen und `docker compose up -d`. Dieselbe Zeichenkette bekommt die andere App.
2. Die andere App sendet ihn im Header `X-API-Key` (oder `Authorization: Bearer <Schlüssel>`) an `http://bellmann_web:5000/api/v1/integration/...` (Containername `bellmann_web`, kein `/kalender` nötig). Ohne Schlüssel in der `.env` antwortet die Schnittstelle mit 404.

`start` und `end` sind Kalendertage (`JJJJ-MM-TT`), **beide inklusive**. Personen werden über ihre E-Mail gefunden (Groß-/Kleinschreibung egal, nur aktive Mitarbeiter, sonst 404).

**Überschneidungen prüfen** – `GET /api/v1/integration/availability?email=max@firma.de&start=2026-10-12&end=2026-10-16`

```json
{
  "email": "max@firma.de", "start": "2026-10-12", "end": "2026-10-16",
  "conflicts": [
    {"date": "2026-10-13", "events": [
      {"title": "Schulung GFN", "start_time": "2026-10-13T07:00:00+00:00",
       "end_time": "2026-10-13T15:00:00+00:00", "is_all_day": false, "source": "calendar"}
    ]}
  ]
}
```

`conflicts` ist leer (`[]`), wenn die Person im Zeitraum nichts hat. Mehrtägige Termine erscheinen an jedem betroffenen Tag. `source` ist `calendar` (Termin der App) oder `google` (aus dem verbundenen Google-Kalender der Person). Zeiten sind UTC mit Offset.

**Urlaub eintragen** – `POST /api/v1/integration/vacations`

```json
{"email": "max@firma.de", "start": "2026-10-12", "end": "2026-10-16", "title": "Urlaub", "description": "Antrag #42"}
```

`title` (Standard „Urlaub“) und `description` sind optional. Es entsteht ein **ganztägiger** Termin der Person (Audit-Log `CREATE_EVENT`, Spiegelung in ihren Google-Kalender) – antwortet mit `201` und dem Termin. Der Aufruf prüft keine Überschneidungen; das macht die andere App vorher mit `availability`.

Die vollständige Beschreibung als OpenAPI-Datei: [`docs/integration-api.yaml`](docs/integration-api.yaml) (z. B. in editor.swagger.io öffnen).

Fehler kommen als `{"error": "..."}` mit `400` (ungültige Eingabe), `401` (Schlüssel), `404` (Person unbekannt).

### Feiertage aus dem Urlaubsplaner

Der Kalender zeigt dieselben Feiertage wie der Urlaubsplaner (gesetzlich Bayern + betriebliche freie Tage): Der Tag wird hellblau hinterlegt und unten mit dem Namen beschriftet. Einzige Quelle ist der Urlaubsplaner – betriebliche Feiertage werden nur dort gepflegt.

1. Im Urlaubsplaner einen Schlüssel als `HOLIDAY_API_KEY` in die `.env` eintragen (erzeugen wie oben).
2. Hier in der `.env`: `URLAUBSPLANER_HOLIDAYS_URL=http://urlaubsplaner:5000/api/v1/holidays` und denselben Schlüssel als `URLAUBSPLANER_API_KEY`, dann `docker compose up -d`.

Der Kalender fragt je Kalenderjahr einmal ab und merkt sich das Ergebnis `HOLIDAY_CACHE_SECONDS` lang (Standard eine Stunde) – Änderungen im Urlaubsplaner erscheinen also spätestens nach einer Stunde. Ist der Urlaubsplaner nicht erreichbar, gilt der letzte bekannte Stand weiter. Das Frontend liest die Tage über `GET /api/v1/holidays?start=…&end=…` (angemeldete Benutzer).

### HTTPS und Zertifikate (lokal)

Nginx liefert die Anwendung ausschließlich über HTTPS aus (TLS 1.2/1.3). Aufrufe über `http://…:8080` werden dauerhaft auf `https://…:8443` umgeleitet.

- **Lokal / Intranet:** `scripts/generate_dev_cert.sh` erzeugt ein selbstsigniertes Zertifikat unter `nginx/certs/` (nicht in Git). Für den Zugriff über eine IP-Adresse im Büronetz:
  `./scripts/generate_dev_cert.sh --force 192.168.1.50`
- **Server:** Zertifikate holt Traefik (`myresolver`). HSTS sendet die App automatisch für echte Domains (für `localhost` bewusst nicht).

---

## Datensicherung und Wiederherstellung

```bash
./scripts/backup_db.sh [kennzeichnung]
```
Sicherungen landen in `~/bellmann-backups/` (bewusst außerhalb des Projekts, Rechte 600). Die letzten 20 werden behalten.

**Wiederherstellen** (überschreibt die aktuelle Datenbank!):
```bash
docker exec -i bellmann_db sh -c 'pg_restore --clean --if-exists -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < ~/bellmann-backups/DATEI.dump
```

---

## Lokale Entwicklung

```bash
python3.12 -m venv venv && source venv/bin/activate
pip install -r requirements-dev.txt
pre-commit install                    # ruff + black vor jedem Commit
npm ci && npm run build               # Frontend-Assets bauen (Node.js ≥ 20), siehe unten
cp .env.example .env                  # Werte anpassen, für run.py ohne TLS: COOKIE_SECURE=0
flask db upgrade && python seed.py && python seed_dev.py
python run.py                         # http://127.0.0.1:5000
```

> Ohne `npm run build` fehlt `app/static/dist/` – die Seiten laden dann ohne Design und ohne Kalender.

Für den Zugriff auf die Docker-Datenbank vom eigenen Rechner (z. B. mit DBeaver) in der lokalen `docker-compose.override.yml` (wird von Git ignoriert) den Block `db: ports: ["127.0.0.1:5432:5432"]` einkommentieren.

### Frontend: Designsystem und Build (CSS/JS)

Die Oberfläche nutzt **Tailwind CSS v4**, das **beim Build** kompiliert wird (kein Play-CDN mehr). Dabei landen nur die Klassen im CSS, die in Templates und JS-Dateien tatsächlich vorkommen (~50 KB, gzip ~10 KB).

| Datei / Ordner | Inhalt |
|---|---|
| `frontend/app.css` | Quelle **und** Konfiguration des Designsystems: Farb-Tokens (hell + dunkel), Schrift, Komponenten (`.btn`, `.card`, `.input`, `.badge`, `.dialog`, `.toast` …), FullCalendar-Theme |
| `frontend/copy-vendor.mjs` | kopiert FullCalendar (fest gepinnt) und die Schrift „Inter“ aus `node_modules/` nach `app/static/dist/` |
| `package.json`, `package-lock.json` | exakt gepinnte Versionen (Tailwind, FullCalendar, Inter) – **beide committen** |
| `app/static/js/ui.js` | DOM-Baukasten `h()` (sicher statt `innerHTML`), Icons, Toasts, Bestätigungsdialog, Dropdowns |
| `app/static/js/app.js` | `apiFetch` (Cookies + CSRF + Refresh), Sitzung, Kopfzeile, Benachrichtigungen |
| `app/static/js/pages/*.js` | Logik je Seite (Login, Kalender, Mitarbeiter, Kunden, Audit-Log, Vergleich, Passwort-Reset) |
| `app/templates/_icons.html`, `_macros.html` | SVG-Icon-Sprite und Jinja-Makros |
| `app/static/dist/` | **Build-Ergebnis** – nicht in Git (`.gitignore`), wird lokal bzw. im Docker-Build erzeugt |

**Befehle** (im Projektordner, Node.js ≥ 20):
```bash
npm ci                 # Abhängigkeiten exakt laut package-lock.json installieren
npm run build          # alles bauen: Vendor-Dateien kopieren + CSS kompilieren
npm run build:css      # nur das CSS neu bauen (nach Änderungen an Templates/Klassen)
npm run watch:css      # CSS bei jeder Änderung automatisch neu bauen (Entwicklung)
```

**Im Docker-Image** passiert das automatisch: Die erste Stufe des `Dockerfile` (Node) führt `npm ci && npm run build` aus und kopiert nur `app/static/dist/` ins Laufzeit-Image. Node.js und `node_modules` landen **nicht** im fertigen Image.

**Cache-Busting:** Templates binden statische Dateien über `asset_url('…')` ein (`app/utils/assets.py`). Die URL enthält einen Hash des Dateiinhalts (`app.css?v=3fa2c1d0`), deshalb darf der Browser die Datei ein Jahr lang cachen (`Cache-Control: immutable`) – nach einem Update gibt es automatisch eine neue URL. Nginx komprimiert CSS/JS/JSON per gzip.

**Regeln für neuen Frontend-Code:**
- **Kein Inline-JavaScript** (`<script>…</script>`, `onclick="…"`) und keine `style="…"`-Attribute – die CSP verbietet beides. Neues Skript = neue Datei unter `app/static/js/pages/`, eingebunden per `<script src="{{ asset_url('js/pages/…') }}" defer>`. Ein Test (`tests/test_platform.py`) prüft das für alle Seiten.
- Daten aus der API **nie** per `innerHTML` einfügen, sondern mit `h()` bzw. `textContent`. Farben vorher mit `isValidHexColor()` prüfen und über `element.style` setzen.
- Farben nur über die semantischen Tokens (`bg-surface`, `text-fg`, `text-fg-muted`, `border-line`, `bg-primary` …) – dann funktioniert der Dunkelmodus automatisch.
- Alle Texte und Kommentare auf Deutsch; Dialoge als natives `<dialog>` (`openDialog()`), Rückmeldungen per `toast()`, Rückfragen per `confirmDialog()`.

**Browser:** aktuelle Versionen von Chrome/Edge (≥ 111), Firefox (≥ 128) und Safari (≥ 16.4). Der Dunkelmodus folgt der Systemeinstellung.

---

## Tests und Code-Qualität

Die Tests benötigen eine **eigene** PostgreSQL-Datenbank, die bei jedem Lauf geleert wird. Am einfachsten per Docker:
```bash
docker run -d --rm --name bellmann_test_pg -e POSTGRES_PASSWORD=test -e POSTGRES_DB=bellmann_test \
  -p 127.0.0.1:55433:5432 --tmpfs /var/lib/postgresql/data postgres:16-alpine
export TEST_DATABASE_URL=postgresql+psycopg://postgres:test@127.0.0.1:55433/bellmann_test
pytest --cov                          # baut das Schema über alle Migrationen auf und testet die API
ruff check . && black --check .
docker rm -f bellmann_test_pg         # Test-Datenbank wieder entfernen
```

Es gibt keine CI: Tests und Linting vor dem Commit bzw. Push lokal ausführen (Befehle oben). Die Testabdeckung soll mindestens 70 % betragen (`pytest --cov --cov-fail-under=70`). Commit-Nachrichten folgen den [Conventional Commits](https://www.conventionalcommits.org/de/) (`feat: …`, `fix: …`, `docs: …`).

---

## Datenbank-Migrationen

```bash
flask db migrate -m "beschreibung"   # neue Migration aus den Model-Änderungen erzeugen – danach prüfen!
flask db upgrade                     # anwenden (im Container automatisch beim Start)
flask db check                       # prüft, ob Models und Datenbank übereinstimmen
```
Im Container: `docker exec bellmann_web flask db check`.

**Bestehende Installation, deren `alembic_version` auf eine gelöschte Skills-Migration zeigt** (z. B. `e1f2a3b4c5d6` oder `b0287b7f27b8`): vorher sichern, dann einmalig `flask db stamp bcf52e20a906` und danach `flask db upgrade`. Die Migration `a7c9e2d4f6b8` ist idempotent und ergänzt nur, was fehlt.

---

## Rollen und Berechtigungen

| Rolle | Darf |
|---|---|
| **CEO** | alles, inkl. Anlegen von Admins; Kalender aller Mitarbeiter über Tabs |
| **ADMIN** | Benutzer (nur TRAINER/TEAM_LEADER), Kunden, alle Termine, Audit-Log |
| **TEAM_LEADER** | Termine für Mitglieder des **eigenen** Teams anlegen, ändern, Mitarbeiter wechseln; deren Kalender über Tabs |
| **TRAINER** | eigene Termine sehen (Termine werden verbindlich zugewiesen, keine Zu- oder Absage) |

Die Regeln stehen zentral in `app/services/authorization_service.py`. Rechteänderungen und Deaktivierungen wirken **sofort**, weil die Rolle bei jedem Request aus der Datenbank gelesen wird.

---

## Sicherheit

- Tokens nur in HttpOnly/Secure/SameSite=Strict-Cookies, CSRF-Schutz für alle schreibenden Anfragen.
- Alle Benutzereingaben werden im Frontend als Text eingefügt (`h()` / `textContent`, nie `innerHTML`).
- Strikte Content-Security-Policy (gesetzt von der App, `app/utils/security_headers.py`): `script-src 'self'` (kein Inline-JS, keine CDNs). `style-src` erlaubt zusätzlich nur den Hash des **leeren** Strings – FullCalendar legt ein leeres `<style>` an und befüllt es über die CSSOM-API; `'unsafe-inline'` wird nicht benötigt.
- Brute-Force-Schutz für Login und Passwort-Reset (Flask-Limiter, lokal zusätzlich Nginx `limit_req`; auf dem Server sitzt Authelia mit eigener Sperre davor).
- Passwort-Reset nur über signierte Einmal-Links; es werden nie Passwörter per E-Mail verschickt.
- Keine Fehlerdetails (SQL, Stacktraces) an den Client; vollständige Fehler stehen im JSON-Log.
- Container laufen ohne Root-Rechte; die Datenbank ist von außen nicht erreichbar.
- Alle Frontend-Bibliotheken und die Schrift werden selbst gehostet (keine Anfragen an Drittanbieter).

---

## Projektregeln

- **Sprache:** Code-Kommentare, Meldungen und Dokumentation auf **Deutsch** (Fachbegriffe dürfen Englisch sein).
- **Zeitangaben:** niemals `datetime.utcnow()`, immer `datetime.now(timezone.utc)` bzw. `app.utils.time.utc_now()`. In der Datenbank wird `timestamptz` (UTC) gespeichert.
- **Schemaänderungen:** ausschließlich über Alembic-Migrationen, niemals `db.create_all()`.
- **Zugangsdaten:** nur in der `.env` (nie im Code, in `docker-compose.yml` oder in Git).
- **Commits:** Conventional Commits (`feat:`, `fix:`, `docs:`, `build:`, `test:`, `ci:`, `chore:`), Stil und Linting prüft `pre-commit` automatisch.

---

## Fehlerbehebung

| Problem | Lösung |
|---|---|
| Server: Login-Maske erscheint trotz Authelia | Gibt es einen **aktiven** Mitarbeiter mit genau der E-Mail aus Authelia? Hinweis auf der Login-Seite beachten. |
| Server: Seite ohne Design / 404 auf `/static/...` | Stimmt `APP_URL_PREFIX` mit dem Traefik-Pfad überein? Beide kommen aus derselben Variable in `docker-compose.yml`. |
| Login klappt nicht, man landet wieder auf `/login` | Aufruf über `https://…:8443`? Bei Zugriff ohne HTTPS muss `COOKIE_SECURE=0` gesetzt sein. |
| Browser meldet „Verbindung nicht sicher“ | Erwartet beim selbstsignierten Zertifikat – einmalig bestätigen oder echtes Zertifikat einbinden. |
| Container `web` wird nicht „healthy“ | `docker compose logs --tail 50 web` – meist fehlende/kurze Secrets in der `.env` oder eine Migration. |
| `Can't locate revision ...` beim Start | siehe [Datenbank-Migrationen](#datenbank-migrationen) (`flask db stamp`). |
| Keine E-Mails | SMTP in der `.env` konfigurieren, siehe [E-Mail-Versand](#e-mail-versand-smtp). |
| Seite ohne Design / Kalender fehlt (lokal) | `npm ci && npm run build` ausführen (erzeugt `app/static/dist/`). |
| Eigene CSS-Klasse wirkt nicht | `npm run build:css` – Tailwind erzeugt nur Klassen, die in `app/templates/` oder `app/static/js/` vorkommen. |
| Seite zeigt alten Stand | Dank Cache-Busting normalerweise nicht nötig; sonst `Strg+F5`. |

**Betrieb auf einen Blick**

| Thema | Ort |
|---|---|
| Worker/Threads, Timeouts | `gunicorn.conf.py` |
| Security-Header, CSP | `app/utils/security_headers.py` |
| Traefik-Routing, Authelia (Server) | `docker-compose.yml` (Labels) |
| gzip, Rate-Limit, TLS (lokal) | `nginx/nginx.conf`, `docker-compose.override.example.yml` |
| Designsystem, Frontend-Build | `frontend/app.css`, `package.json` |
| Alle Einstellungen | `app/config.py`, Vorlage `.env.example` |
| Logs (JSON) | `docker compose logs -f web` |
| Health-Check | `GET /health` (prüft auch die Datenbank) |
| Backup / Zertifikat | `scripts/backup_db.sh`, `scripts/generate_dev_cert.sh` |
