# <img src="stempelwerk/public/images/stempelwerk-logo.svg" alt="Stempelwerk" height="32">

Stempelwerk ist eine Frappe-App, die in [Kimai](https://www.kimai.org) erfasste Zeit nach ERPNext 16 holt. Sie ruft
abgeschlossene Zeiteinträge über die REST-API von Kimai ab, legt jeden als Zeiterfassung (Timesheet) in ERPNext an,
markiert ihn in Kimai als exportiert und zeigt auf einer eigenen Seite, was importiert wurde. Abgerechnet wird mit
den Bordmitteln von ERPNext. Ist er eingeschaltet, hält der Stammdaten-Sync außerdem die Kunden, Projekte und
Tätigkeitsarten aus ERPNext in Kimai aktuell, damit die dort gebuchte Zeit zugeordnet ankommt.

> **Status: im Aufbau, noch nicht einsatzfähig.** Abruf, Zuordnung, die Exportmarkierung nach dem Import samt Rücknahme
> beim Löschen einer Zeiterfassung und die Importübersicht sind gebaut und getestet, gegen ein nachgebautes Kimai
> nach dem Quellcode von Kimai 2.74.0 und in der CI auf einer Instanz mit Frappe und ERPNext v16.61.0 und
> erfundenen Daten. Die Seite „Importübersicht“ läuft im Browser auf einem nachgebauten Desk mit dem Stylesheet des
> echten, in drei Breiten, hell und dunkel und allein mit der Tastatur; in einem laufenden Desk hat sie noch
> niemand benutzt. Der Stammdaten-Sync und sein Abgleich sind auf dieselbe Weise gebaut und getestet; der Dialog
> des Abgleichs wurde nicht im Browser geprüft. **Gegen ein echtes Kimai und ein produktives ERPNext ist
> Stempelwerk noch nie gelaufen.** Es ist noch keine Version erschienen. Bitte nicht auf einer Instanz mit echten
> Daten installieren.

## Das Wichtigste

- **Zeit von Kimai nach ERPNext, in eine Richtung.** Jeder beendete, abrechenbare, noch nicht exportierte
  Zeiteintrag ab dem Startdatum der Einstellungen wird genau eine Zeiterfassung im Entwurf, mit einer Zeile. Über
  die Kimai-ID findet der nächste Abruf sie wieder, kein Eintrag wird doppelt angelegt.
- **An einem Zeiteintrag schreibt die App nur die Exportmarkierung nach Kimai zurück:** gesetzt, sobald die
  Zeiterfassung eines Eintrags gespeichert ist, zurückgenommen, wenn diese Zeiterfassung gelöscht wird. Beides
  lässt sich in den Einstellungen abschalten; ist die Exportmarkierung abgeschaltet, ändert die App in Kimai keinen
  Zeiteintrag.
- **Stammdaten und Preise gehören ERPNext.** Kunden, Projekte, Tätigkeiten und Benutzer aus Kimai werden über die
  Kimai-Zuordnung Kunden, Projekten, Tätigkeitsarten und Mitarbeitern in ERPNext zugeordnet. Die Sätze aus Kimai
  werden nicht verwendet; den Stundensatz trägt ERPNext in die Zeiterfassung ein.
- **Der Stammdaten-Sync bringt Stammdaten von ERPNext nach Kimai, wenn er eingeschaltet ist.** Ausgeliefert ist er
  ausgeschaltet. Je Art (Kunden, Projekte, Tätigkeitsarten) gehen keine, nur die freigeschalteten (Feld „Nach Kimai
  syncen“ am Datensatz) oder alle Datensätze nach Kimai. Ein in ERPNext angelegter oder umbenannter Kunde, ein
  Projekt oder eine Tätigkeitsart wird in Kimai angelegt oder umbenannt und zugeordnet; wird der Datensatz in
  ERPNext deaktiviert oder gelöscht oder ein Projekt abgeschlossen oder abgebrochen, wird er in Kimai
  ausgeblendet. Gesendet werden nur der Name, die Sichtbarkeit und beim Projekt der Kunde. Drei Schalter legen
  fest, ob der Sync in Kimai anlegen, ändern sowie aus- und einblenden darf. In Kimai wird nie etwas gelöscht, und
  kein Speichern in ERPNext wartet auf Kimai: Gespeichert wird nur eine Vormerkung, gesendet wird danach in einem
  Hintergrundlauf und alle 15 Minuten nach Zeitplan.
- **Der Abgleich ordnet zu, was Kimai schon hat.** „Mit Kimai abgleichen“ in den Einstellungen vergleicht die
  Namen beider Systeme genau (nur Leerzeichen am Rand zählen nicht), zeigt je Art, was zugeordnet, was in Kimai
  angelegt und was offen gelassen würde, und schreibt erst nach der Bestätigung. Mehrdeutige Namen bleiben offen
  und werden nicht geraten. Abgleich und „Jetzt syncen“ sind dem System Manager vorbehalten.
- **Das Kimai-Sync-Protokoll** hält je Lauf fest, was angelegt, geändert, ausgeblendet und zugeordnet wurde, was
  gescheitert ist und warum, und wie viele Datensätze noch offen sind. Es wird 90 Tage aufbewahrt und ist nur für
  den System Manager lesbar.
- **Die App erstellt keine Rechnung.** Sie legt keine Ausgangsrechnung an, ändert, bucht und liest keine. Ein Mensch
  bucht die Zeiterfassung und rechnet sie mit „Ausgangsrechnung erstellen“ von ERPNext ab.
- **Nichts wird geraten, nichts geht verloren.** Ein Eintrag, dem eine Zuordnung fehlt, wird trotzdem importiert:
  als „nicht zugeordnet“, mit dem fehlenden Teil als Grund, bis die Zuordnung da ist. Ein Eintrag, der sich nicht
  sicher lesen lässt, wird nicht importiert, sondern gezählt und im Abrufprotokoll genannt.
- **Das Dashboard** ist die erste Seite der App: ob der Import läuft, wie viel da ist und was offen ist. Solange noch
  nichts abgerufen wurde, führt es durch die ersten Schritte.
- **Die Importübersicht** zeigt für einen Zeitraum und auf Wunsch einen Kunden die importierten Einträge, gezählt je
  Stand (zugeordnet, nicht zugeordnet, Markierung gesetzt, Markierung offen, veraltet) und als Liste, und lässt fehlende Zuordnungen an
  Ort und Stelle nachtragen.
- **Das API-Token bleibt geheim.** Es liegt verschlüsselt in einem Passwortfeld, geht nur im Authorization-Header an
  Kimai und erscheint in keinem Protokoll und keiner Meldung.

## Weiterlesen

Die ausführliche Dokumentation ist englisch und steht in der [README.md](README.md): Ablauf, Voraussetzungen in
Kimai und ERPNext, Installation auf einer Testinstanz, erste Schritte und was das Entfernen der App löscht und was es
stehen lässt. Die ganze Dokumentation mit den interaktiven Diagrammen steht als eine Seite unter
**[codeministry-io.github.io/stempelwerk](https://codeministry-io.github.io/stempelwerk/)**. Im Ordner `docs/`, ebenfalls englisch:

- [docs/app.md](docs/app.md): Installation, Einstellungen mit den Schaltern für Kimai, Token, Zeitplan,
  Exportmarkierung, Löschen einer Zeiterfassung, Abrufprotokoll, Zuordnung, Rollen, Entfernen der App und was sich für
  eine Instanz mit Version 0.1.0 ändert.
- [docs/sync.md](docs/sync.md): der Stammdaten-Sync von ERPNext nach Kimai: was er tut und nie tut, Modi und
  Schalter, der Weg vom Speichern bis Kimai, die gesendeten Felder, Aus- und Einblenden, der Abgleich, das
  Sync-Protokoll, jeder Grund mit seiner Bedeutung und die bekannten Grenzen.
- [docs/overview.md](docs/overview.md): die Importübersicht, ihre Stände und Filter, welche Rolle lesen, abrufen
  und zuordnen darf, und der Weg von der Zeiterfassung zur Rechnung mit den Bordmitteln von ERPNext.
- [docs/kimai.md](docs/kimai.md): jede Annahme über die Kimai-API mit ihrer Quelle in Kimai 2.74.0 und die Rechte,
  die der Kimai-Benutzer des Tokens für den Import und für den Stammdaten-Sync braucht; noch keine ist gegen ein
  laufendes Kimai bestätigt.
- [docs/development.md](docs/development.md): Schichten, Prüfungen und das nachgebaute Kimai der Tests.

Wer die App schon installiert hatte, bekommt den Stammdaten-Sync mit `bench migrate`: Das legt die neuen DocTypes
und Felder an. Bis in den Einstellungen eine Art eingeschaltet wird, geht nichts nach Kimai.

Änderungen stehen im [CHANGELOG.md](CHANGELOG.md).

## Haftungsausschluss

Stempelwerk wird in der Hoffnung weitergegeben, dass es nützlich ist, aber ohne jede Gewährleistung, auch ohne die
stillschweigende Gewährleistung der Marktgängigkeit oder der Eignung für einen bestimmten Zweck. Es legt
Zeiterfassungen aus Daten an, die ein anderes System liefert; sie zu prüfen, bevor sie gebucht und abgerechnet
werden, bleibt Aufgabe dessen, der das tut. Kimai, Frappe und ERPNext sind eigenständige Projekte; Stempelwerk gehört
zu keinem von ihnen.

## Lizenz

Stempelwerk ist freie Software unter der [GNU Affero General Public License v3.0 oder später](LICENSE) und kommt
ohne jede Gewährleistung.
