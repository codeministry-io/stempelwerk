# Stempelwerk

Stempelwerk ist eine Frappe-App, die in [Kimai](https://www.kimai.org) erfasste Zeit aus ERPNext 16 heraus abrechnet.
Sie ruft abgeschlossene Zeiteinträge über die REST-API von Kimai ab, legt jeden als Zeiterfassung in ERPNext an und
macht daraus Rechnungsentwürfe, die ein Mensch prüft und bucht.

> **Status: im Aufbau, noch nicht einsatzfähig.** Abruf, Zuordnung, Rechnungsentwürfe, Abrechnungsläufe und die
> Exportmarkierung sind gebaut und getestet, gegen ein nachgebautes Kimai nach dem Quellcode von Kimai 2.74.0 und in
> der CI auf einer Instanz mit Frappe und ERPNext v16.61.0 und erfundenen Daten. **Gegen ein echtes Kimai und ein
> produktives ERPNext ist Stempelwerk noch nie gelaufen.** Die Abrechnungsseite ist erst teilweise fertig: Sie zeigt
> Zeitraum, Abruf und Kundenliste; Einträge, Rechnungsvorschau und das Erstellen von Entwürfen fehlen dort noch. Der
> Leistungsnachweis wird berechnet, aber noch nicht an den Entwurf angehängt. Es ist noch keine Version erschienen.
> Bitte nicht auf einer Instanz mit echten Daten installieren.

## Das Wichtigste

- **Von Kimai nach ERPNext, in eine Richtung.** Jeder beendete, abrechenbare, noch nicht exportierte Zeiteintrag ab
  dem Startdatum der Einstellungen wird genau eine Zeiterfassung im Entwurf, mit einer Zeile.
- **Nach Kimai schreibt die App nur die Exportmarkierung zurück:** gesetzt, wenn ein Mensch die Ausgangsrechnung
  bucht, zurückgenommen, wenn sie storniert wird. Sonst ändert sie in Kimai nichts.
- **Stammdaten und Preise gehören ERPNext.** Kunden, Projekte, Tätigkeiten und Benutzer aus Kimai werden über die
  Kimai-Zuordnung Kunden, Projekten, Tätigkeitsarten und Mitarbeitern in ERPNext zugeordnet. Die Sätze aus Kimai
  werden nicht verwendet; den Stundensatz trägt ERPNext in die Zeiterfassung ein.
- **Nur Entwürfe.** Die App erstellt Rechnungsentwürfe und bucht nie eine Ausgangsrechnung. Sie bucht nur die
  Zeiterfassungen, die auf einen Entwurf kommen, weil ERPNext nur gebuchte Zeiterfassungen abrechnet.
- **Im Zweifel nicht abrechnen.** Was sich nicht sicher lesen oder zuordnen lässt, wird nie abgerechnet, sondern
  gezählt und gemeldet. Ein Kunde mit einem nicht zugeordneten Eintrag oder einem Eintrag ohne Satz bekommt keinen
  Entwurf.
- **Das API-Token bleibt geheim.** Es liegt verschlüsselt in einem Passwortfeld, geht nur im Authorization-Header an
  Kimai und erscheint in keinem Protokoll und keiner Meldung.

## Weiterlesen

Die ausführliche Dokumentation ist englisch und steht in der [README.md](README.md): Ablauf, Voraussetzungen in
Kimai und ERPNext, Installation auf einer Testinstanz, erste Schritte und was das Entfernen der App löscht und was es
stehen lässt. Ein Ordner `docs/` mit allen Annahmen über die Kimai-API und ihren Quellen folgt noch. Änderungen
stehen im [CHANGELOG.md](CHANGELOG.md).

## Lizenz

Stempelwerk ist freie Software unter der [GNU Affero General Public License v3.0 oder später](LICENSE) und kommt
ohne jede Gewährleistung.
