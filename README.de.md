# <img src="stempelwerk/public/images/stempelwerk-logo.svg" alt="Stempelwerk" height="32">

Stempelwerk ist eine Frappe-App, die in [Kimai](https://www.kimai.org) erfasste Zeit nach ERPNext 16 holt. Sie ruft
abgeschlossene Zeiteinträge über die REST-API von Kimai ab, legt jeden als Zeiterfassung (Timesheet) in ERPNext an,
markiert ihn in Kimai als exportiert und zeigt auf einer eigenen Seite, was importiert wurde. Abgerechnet wird mit
den Bordmitteln von ERPNext.

> **Status: im Aufbau, noch nicht einsatzfähig.** Abruf, Zuordnung, die Exportmarkierung nach dem Import samt Rücknahme
> beim Löschen einer Zeiterfassung und die Importübersicht sind gebaut und getestet, gegen ein nachgebautes Kimai
> nach dem Quellcode von Kimai 2.74.0 und in der CI auf einer Instanz mit Frappe und ERPNext v16.61.0 und
> erfundenen Daten. Die Seite „Importübersicht“ läuft im Browser auf einem nachgebauten Desk mit dem Stylesheet des
> echten, in drei Breiten, hell und dunkel und allein mit der Tastatur; in einem laufenden Desk hat sie noch
> niemand benutzt. **Gegen ein echtes Kimai und ein produktives ERPNext ist Stempelwerk noch nie gelaufen.** Es ist
> noch keine Version erschienen. Bitte nicht auf einer Instanz mit echten Daten installieren.

## Das Wichtigste

- **Von Kimai nach ERPNext, in eine Richtung.** Jeder beendete, abrechenbare, noch nicht exportierte Zeiteintrag ab
  dem Startdatum der Einstellungen wird genau eine Zeiterfassung im Entwurf, mit einer Zeile. Über die Kimai-ID
  findet der nächste Abruf sie wieder, kein Eintrag wird doppelt angelegt.
- **Nach Kimai schreibt die App nur die Exportmarkierung zurück:** gesetzt, sobald die Zeiterfassung eines Eintrags
  gespeichert ist, zurückgenommen, wenn diese Zeiterfassung gelöscht wird. Beides lässt sich in den Einstellungen
  abschalten; ist die Exportmarkierung abgeschaltet, ändert die App in Kimai gar nichts.
- **Stammdaten und Preise gehören ERPNext.** Kunden, Projekte, Tätigkeiten und Benutzer aus Kimai werden über die
  Kimai-Zuordnung Kunden, Projekten, Tätigkeitsarten und Mitarbeitern in ERPNext zugeordnet. Die Sätze aus Kimai
  werden nicht verwendet; den Stundensatz trägt ERPNext in die Zeiterfassung ein.
- **Die App erstellt keine Rechnung.** Sie legt keine Ausgangsrechnung an, ändert, bucht und liest keine. Ein Mensch
  bucht die Zeiterfassung und rechnet sie mit „Ausgangsrechnung erstellen“ von ERPNext ab.
- **Nichts wird geraten, nichts geht verloren.** Ein Eintrag, dem eine Zuordnung fehlt, wird trotzdem importiert:
  als „nicht zugeordnet“, mit dem fehlenden Teil als Grund, bis die Zuordnung da ist. Ein Eintrag, der sich nicht
  sicher lesen lässt, wird nicht importiert, sondern gezählt und im Abrufprotokoll genannt.
- **Die Importübersicht** zeigt für einen Zeitraum und auf Wunsch einen Kunden die importierten Einträge, gezählt je
  Stand (zugeordnet, nicht zugeordnet, Markierung gesetzt, Markierung offen) und als Liste, und lässt fehlende Zuordnungen an
  Ort und Stelle nachtragen.
- **Das API-Token bleibt geheim.** Es liegt verschlüsselt in einem Passwortfeld, geht nur im Authorization-Header an
  Kimai und erscheint in keinem Protokoll und keiner Meldung.

## Weiterlesen

Die ausführliche Dokumentation ist englisch und steht in der [README.md](README.md): Ablauf, Voraussetzungen in
Kimai und ERPNext, Installation auf einer Testinstanz, erste Schritte und was das Entfernen der App löscht und was es
stehen lässt. Im Ordner `docs/`, ebenfalls englisch:

- [docs/app.md](docs/app.md): Installation, Einstellungen mit den beiden Schaltern für Kimai, Token, Zeitplan,
  Exportmarkierung, Löschen einer Zeiterfassung, Abrufprotokoll, Zuordnung, Rollen, Entfernen der App und was sich für
  eine Instanz mit Version 0.1.0 ändert.
- [docs/overview.md](docs/overview.md): die Importübersicht, ihre Stände und Filter, welche Rolle lesen, abrufen
  und zuordnen darf, und der Weg von der Zeiterfassung zur Rechnung mit den Bordmitteln von ERPNext.
- [docs/kimai.md](docs/kimai.md): jede Annahme über die Kimai-API mit ihrer Quelle in Kimai 2.74.0; noch keine ist
  gegen ein laufendes Kimai bestätigt.
- [docs/development.md](docs/development.md): Schichten, Prüfungen und das nachgebaute Kimai der Tests.

Änderungen stehen im [CHANGELOG.md](CHANGELOG.md).

## Lizenz

Stempelwerk ist freie Software unter der [GNU Affero General Public License v3.0 oder später](LICENSE) und kommt
ohne jede Gewährleistung.
