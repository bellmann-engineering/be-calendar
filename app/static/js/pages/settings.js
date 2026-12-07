/**
 * =====================================================================
 * Datei: app/static/js/pages/settings.js
 * ---------------------------------------------------------------------
 * Zweck:
 *   Seite "Einstellungen" (settings.html). Tab "Benachrichtigungen":
 *   tägliche Übersicht um 8 Uhr – an/aus, Kanäle (Slack, E-Mail),
 *   Wochenende, Tage ohne Termine. Jede Änderung wird sofort gespeichert.
 *
 * Mit welchem Backend-Endpunkt spricht diese Datei?
 *   GET  /api/v1/settings/notifications
 *        → {settings:{daily_digest, digest_slack, digest_email, digest_weekends,
 *           digest_empty_days}, digest_time, email, available:{slack, email}}
 *   PUT  /api/v1/settings/notifications       (Teil-Objekt mit Booleans)
 *   POST /api/v1/settings/notifications/test  → {sent:[…], errors:{Kanal: Text}}
 *
 * Abhängigkeiten: app.js (apiFetch, readJson), ui.js (toast, setBusy,
 *   showFormError, hideFormError).
 * =====================================================================
 */

const SETTING_KEYS = ["daily_digest", "digest_slack", "digest_email", "digest_weekends", "digest_empty_days"];

/** Zuletzt vom Server bestätigter Stand (bei Fehler wird darauf zurückgesetzt). */
let saved = {};

function field(key) {
    return document.getElementById(`s-${key}`);
}

/** Formular aus dem Serverstand füllen und abhängige Felder (de)aktivieren. */
function render(data) {
    saved = { ...data.settings };
    SETTING_KEYS.forEach(key => { field(key).checked = Boolean(saved[key]); });
    document.getElementById("digest-time").textContent = data.digest_time || "08:00";
    document.getElementById("digest-email-address").textContent = data.email || "";
    document.getElementById("slack-unavailable").hidden = Boolean(data.available?.slack);
    document.getElementById("email-unavailable").hidden = Boolean(data.available?.email);
    updateEnabled();
}

function updateEnabled() {
    const on = field("daily_digest").checked;
    SETTING_KEYS.forEach(key => { field(key).disabled = key !== "daily_digest" && !on; });
    field("daily_digest").disabled = false;
    document.getElementById("digest-details").classList.toggle("opacity-55", !on);
    const anyChannel = field("digest_slack").checked || field("digest_email").checked;
    document.getElementById("btn-test-digest").disabled = !anyChannel;
}

async function save(key) {
    const value = field(key).checked;
    hideFormError("settings-error");
    updateEnabled();
    try {
        const res = await apiFetch("/api/v1/settings/notifications", { method: "PUT", body: { [key]: value } });
        const data = await readJson(res);
        if (!res.ok) throw new Error(data.error || "Speichern fehlgeschlagen.");
        saved = { ...data.settings };
        if (key === "digest_slack" || key === "digest_email") {
            if (!field("digest_slack").checked && !field("digest_email").checked && field("daily_digest").checked) {
                toast("Gespeichert – ohne Kanal kommt keine Übersicht an.", "warning");
                return;
            }
        }
        toast("Gespeichert");
    } catch (err) {
        field(key).checked = Boolean(saved[key]);
        updateEnabled();
        showFormError("settings-error", err.message || "Netzwerkfehler – nicht gespeichert.");
    }
}

async function sendTest() {
    const btn = document.getElementById("btn-test-digest");
    hideFormError("settings-error");
    setBusy(btn, true, "Wird gesendet …");
    try {
        const res = await apiFetch("/api/v1/settings/notifications/test", { method: "POST" });
        const data = await readJson(res);
        const errors = Object.entries(data.errors || {}).map(([k, v]) => `${k}: ${v}`);
        if (data.sent?.length) {
            toast(`Gesendet über ${data.sent.join(" und ")}.`);
        }
        if (errors.length) {
            showFormError("settings-error", errors.join(" · "));
        } else if (!res.ok) {
            showFormError("settings-error", data.error || "Senden fehlgeschlagen.");
        }
    } catch (err) {
        showFormError("settings-error", "Netzwerkfehler – nicht gesendet.");
    } finally {
        setBusy(btn, false);
        updateEnabled();
    }
}

/** Tabs: aktiven Tab per #hash merken (später weitere Tabs möglich). */
function setupTabs() {
    const tabs = Array.from(document.querySelectorAll('[role="tablist"] [role="tab"]'));
    const select = tab => {
        tabs.forEach(t => {
            const active = t === tab;
            t.setAttribute("aria-selected", String(active));
            t.tabIndex = active ? 0 : -1;
            document.getElementById(t.getAttribute("aria-controls")).hidden = !active;
        });
        if (tab.dataset.hash) history.replaceState(null, "", `#${tab.dataset.hash}`);
    };
    tabs.forEach(t => t.addEventListener("click", () => select(t)));
    const fromHash = tabs.find(t => `#${t.dataset.hash}` === location.hash);
    select(fromHash || tabs[0]);
}

document.addEventListener("DOMContentLoaded", async () => {
    setupTabs();
    const form = document.getElementById("digest-form");
    try {
        const res = await apiFetch("/api/v1/settings/notifications");
        const data = await readJson(res);
        if (!res.ok) throw new Error(data.error || "Einstellungen konnten nicht geladen werden.");
        render(data);
    } catch (err) {
        showFormError("settings-error", err.message || "Netzwerkfehler – Einstellungen nicht geladen.");
        return;
    } finally {
        form.removeAttribute("aria-busy");
    }
    SETTING_KEYS.forEach(key => field(key).addEventListener("change", () => save(key)));
    document.getElementById("btn-test-digest").addEventListener("click", sendTest);
});
