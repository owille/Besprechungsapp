# MeetingUpdate AI – Besprechungsapp (MVP 0.1.0)

Android-App für **beliebige** hochgeladene Word-Vorlagen, Audioaufnahmen und Folgebesprechungen. Das Backend erstellt einen **prüfbaren Protokollentwurf** mit KI. Erst nach manueller Kontrolle wird die ursprüngliche DOCX-Datei mit einem neuen Abschnitt und aktueller Aufgabenübersicht erweitert. Alte Abschnitte bleiben erhalten.

## Was implementiert ist

- Flutter UI: Word-/Audioimport, Mikrofonaufnahme im **Vordergrund**, manuelles Transkript, Folgebesprechung aus gespeicherter DOCX, Entwurfskontrolle, manuelles Ändern von Zusammenfassung, Beschlüssen, Formularfeldern, Aufgabenstatus, Zuständigkeiten und Fristen, Export DOCX/PDF und Verlauf.
- FastAPI: Validierung und Größenlimits; `.docx` direkt und `.doc` via LibreOffice; externe Transkription und KI-Analyse; wörtliche Belege für Entscheidungen, Felder, Aufgaben; neue Aufgaben ohne Fundstelle werden verworfen. Unbesprochene alte Aufgaben bleiben unverändert, und „erledigt“ wird nur bei positiver ausdrücklicher Aussage gesetzt.
- Kein festes Word-Template nötig: erkannt werden `{{Feld}}`-Platzhalter, leere beschriftete Tabellenzellen und einfache Zeilen wie `Ort: ____`. Jede Vorlage bleibt ansonsten bestehen; ein neuer Protokollabschnitt wird **angehängt**. Das garantiert **nicht** das direkte Einfügen in jedes freie Formularfeld und erhält nicht jede komplexe Gestaltung perfekt (z. B. Textfelder, Formulare, Makros).
- Folgeprotokolle: letzten erzeugten Aufgabenstand aus dem Word-Dokument laden und bei erneutem Upload fortschreiben, alte Sitzungen bleiben als Verlauf im Dokument sichtbar.
- Sieben Python-Tests für Formularfelder, Template-Erhaltung, Statusupdates, erfundene Aufgaben, Versionen und API-Routen. Flutter-Widget-Test im CI vorgesehen.

## Lokal starten

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
pip install -r server/requirements.txt
export OPENAI_API_KEY='...'  # Windows PowerShell: $env:OPENAI_API_KEY='...'
uvicorn server.main:app --host 127.0.0.1 --port 8000
```

Für alte `.doc`-Dateien und PDF-Export LibreOffice installieren. Für einen Container: `docker build -t meetingupdate-ai -f server/Dockerfile .`.

Android SDK und Flutter lokal erforderlich:

```bash
cd mobile
flutter create --platforms=android --project-name meetingupdate_ai .
flutter pub get
flutter run
```

Android-Mikrofon- und Internetberechtigungen in `android/app/src/main/AndroidManifest.xml` setzen (`android.permission.RECORD_AUDIO`, `android.permission.INTERNET`). Im Debug-Manifest `android:usesCleartextTraffic="true"` für den Emulator aktivieren; die GitHub-Actions-Datei automatisiert das. **Release ausschließlich über HTTPS**, nicht mit unverschlüsseltem HTTP ausliefern.

Die Android-Emulatoradresse `http://10.0.2.2:8000` verbindet sich mit dem PC-Server. Auf einem echten Android-Handy muss das Backend über **HTTPS** erreichbar und abgesichert sein.

## KI und Privatsphäre

- Die App überträgt Inhalte ausschließlich nach aktiver Einwilligung in die KI-Auswertung. Vor Aufnahme ist die Zustimmung sämtlicher Gesprächsteilnehmender erforderlich.
- Der OpenAI-API-Schlüssel verbleibt im Serverprozess (`OPENAI_API_KEY`). Standard-Audiomodell: `gpt-transcribe`; Textmodell `gpt-4o-mini`, per `TRANSCRIPTION_MODEL`/`SUMMARY_MODEL` konfigurierbar.
- Der Server speichert Uploads nicht dauerhaft; LibreOffice-Zwischendateien liegen in einem temporären Verzeichnis.
- **Nicht produktionsreif für sensible Coaching-/Gesundheitsdaten.** Es fehlen Authentifizierung, TLS-Reverse-Proxy-Setup, verschlüsselte lokale Datenbank, serverseitige Zugangskontrolle, Datenschutzfolgeabschätzung, Aufbewahrungskonzept und umfassende Tests. Bei `--host 0.0.0.0` wären die Endpunkte ungeschützt erreichbar.
- Öffentliche Repositories dürfen **niemals** echte Kundendaten, Audioaufnahmen, Dokumente, `.env` oder Schlüssel enthalten.

## Testen

```bash
pip install -r server/requirements.txt
python -m pytest -q server/tests/test_protocol.py
```

Bei Github-Push oder manuellem Workflow-Start erzeugt GitHub Actions nach erfolgreichem Flutter-Build ein Debug-APK-Artefakt. **Ein erfolgreicher APK-Build und ein Test auf einem Android-Gerät sind noch nachzuweisen.**

## Bekannte Einschränkungen / nächste Entwicklung

1. Android-Build und Mikrofontest auf realem Gerät.
2. Authentifizierung, getrennte Mandanten, verschlüsselte Datenbank / Schlüsselverwaltung, HTTPS, Aufbewahrung & Löschung.
3. Besserer Feld-Mapper für beliebige DOCX-Formulare (inkl. Inhaltssteuerelemente, Tabellen-Layout, unveränderte Runs).
4. Review-Oberfläche für Entscheidungen, Fristen, Verantwortlichkeiten und Änderungen inkl. zitierter Fundstellen.
5. Lange Audiodateien: Aufteilung, Warteschlange und Verlaufsanzeige; Tests mit verschiedenen Sprachen.
6. Versionshistorie mit differenziertem Änderungsprotokoll und exakten Referenzen je Aufgabe.
7. Optionales vollständig lokales Transkriptions-/KI-Backend für vertrauliche Gespräche.
