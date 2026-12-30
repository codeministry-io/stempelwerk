# <img src="stempelwerk/public/images/stempelwerk-logo.svg" alt="Stempelwerk" height="32">

Stempelwerk ist eine Frappe-App, die in [Kimai](https://www.kimai.org) erfasste Zeit nach ERPNext 16 holt. Sie ruft
abgeschlossene Zeiteinträge über die REST-API von Kimai ab, legt jeden als Zeiterfassung (Timesheet) in ERPNext an,
markiert ihn in Kimai als exportiert und zeigt auf einer eigenen Seite, was importiert wurde. Abgerechnet wird mit
den Bordmitteln von ERPNext. Jedes Unternehmen in ERPNext hat seine eigene Kimai-Verbindung; mehrere dürfen dasselbe
Kimai nutzen. Ist er eingeschaltet, hält der Stammdaten-Sync außerdem die freigegebenen Kunden, Projekte und
Tätigkeitsarten in Kimai aktuell, damit die dort gebuchte Zeit zugeordnet ankommt.

> **Status: jung und noch wenig erprobt.** Abruf, Zuordnung, die Exportmarkierung nach dem Import samt Rücknahme
> beim Löschen einer Zeiterfassung und die Importübersicht sind gebaut und getestet, gegen ein nachgebautes Kimai,
> dessen Annahmen am Quellcode von Kimai 2.78.0 geprüft sind, und in der CI auf einer Instanz mit Frappe v16.68.0,
> ERPNext v16.64.1 und erfundenen Daten, einschließlich der Umstellung von Version 0.3.0. Die Seite „Importübersicht“
> läuft im Browser auf einem nachgebauten Desk mit dem Stylesheet des echten, in drei Breiten, hell und dunkel und
> allein mit der Tastatur. Der Stammdaten-Sync und sein Abgleich sind auf dieselbe Weise gebaut und getestet; ihre
> Dialoge prüfen die Tests nicht im Browser. **Mit Version 0.4.0 lief Stempelwerk zum ersten Mal gegen ein echtes
> Kimai, 2.78.0, auf einer einzigen produktiven Instanz.** Version 0.4.1 wurde an
> der Kopie einer Instanz mit einem Kimai 2.78.0 und erfundenen Einträgen erprobt: Umstellung, Abruf, Exportmarkierung
> sowie Zeitraum und Stundenkontingent eines Projekts. Auch Version 0.4.2 wurde an einer Kopie erprobt, mit
> Aktualisierung, Abruf, Zeitraum und Stundenkontingent eines Projekts, einem Rechnungsentwurf und dem Rückweg auf
> 0.4.1, und läuft auf dieser produktiven Instanz. Die Nummern eines Projekts, zwei Verbindungen und der Umzug auf eine
> neue Kimai-Adresse sind so noch nicht erprobt. Probieren Sie die App auf einer Testinstanz aus, bevor Sie sie an echte
> Daten lassen.

## Das Wichtigste

- **Zeit von Kimai nach ERPNext, in eine Richtung.** Jeder beendete, abrechenbare, noch nicht exportierte
  Zeiteintrag ab dem Startdatum der Verbindung wird genau eine Zeiterfassung im Entwurf, mit einer Zeile. Der nächste
  Abruf findet sie wieder, kein Eintrag wird doppelt angelegt.
- **Eine Verbindung je Unternehmen, sauber getrennt.** Jede Kimai-Verbindung hat ihre eigene Adresse, ihr eigenes Token,
  ihren Zeitplan, ihre Zuordnungen und Protokolle. Eine Zeiterfassung gehört immer dem Unternehmen ihrer Verbindung; ein
  Projekt oder ein Mitarbeiter eines anderen Unternehmens bleibt „nicht zugeordnet“, ebenso ein Kunde, den ERPNext auf
  andere Unternehmen beschränkt. Wer über eine Benutzerberechtigung
  nur ein Unternehmen sehen darf, sieht und startet auch hier nur dessen Verbindung.
- **Mehrere Unternehmen in einem Kimai.** Führen zwei Verbindungen in dasselbe Kimai, legen Sie in jeder fest, welche
  Kimai-Kunden zu ihrem Unternehmen gehören. Jeder Kunde steht in höchstens einer Verbindung. Einträge eines Kunden, der
  in keiner steht, werden im Abrufprotokoll gemeldet und bleiben unberührt in Kimai.
- **An einem Zeiteintrag schreibt die App nur die Exportmarkierung nach Kimai zurück:** gesetzt, sobald die
  Zeiterfassung eines Eintrags gespeichert ist, zurückgenommen, wenn diese Zeiterfassung gelöscht wird. Beides lässt
  sich je Verbindung abschalten; ist die Exportmarkierung abgeschaltet, ändert die App in Kimai keinen Zeiteintrag.
- **Stammdaten und Preise gehören ERPNext.** Kunden, Projekte, Tätigkeiten und Benutzer aus Kimai werden über die
  Kimai-Zuordnung Kunden, Projekten, Tätigkeitsarten und Mitarbeitern in ERPNext zugeordnet. Die Sätze aus Kimai
  werden nicht verwendet; den Stundensatz trägt ERPNext in die Zeiterfassung ein.
- **Der Stammdaten-Sync bringt Stammdaten von ERPNext nach Kimai, wenn er eingeschaltet ist.** Ausgeliefert ist er
  ausgeschaltet. Nach Kimai geht nur, was Sie für eine Verbindung freigeben: einzeln am Datensatz oder viele auf
  einmal in der Liste, über „Für Kimai freigeben“ unter Aktionen. Ein freigegebener Kunde, ein Projekt oder eine
  Tätigkeitsart wird in Kimai angelegt oder umbenannt und zugeordnet. Ein Projekt gibt seinen Kunden nicht mit frei,
  sondern wartet, bis auch dieser freigegeben ist. Nehmen Sie die Freigabe zurück, wird der Datensatz in Kimai
  ausgeblendet, ebenso, wenn er in ERPNext deaktiviert oder gelöscht oder ein Projekt abgeschlossen oder abgebrochen
  wird. Gesendet werden der Name, die Sichtbarkeit und beim Projekt der Kunde. Zeitraum, Stundenkontingent und Nummern
  eines Projekts schalten Sie einzeln dazu; vorher sehen Sie, was sich in Kimai ändert. Danach gilt, was in ERPNext
  steht: Ein leeres Feld wird auch in Kimai geleert. Das Kontingent tragen Sie am Projekt ein, in „Stundenkontingent“
  und „Je Monat“; Nummer und Datum der Bestellung kommen aus dem verknüpften Auftrag. Drei Schalter legen fest, ob der
  Sync in Kimai anlegen, ändern sowie aus- und einblenden darf. In Kimai wird nie etwas gelöscht, und kein Speichern
  in ERPNext wartet auf Kimai: Gespeichert wird nur eine Vormerkung, gesendet wird danach in einem Hintergrundlauf und
  alle 15 Minuten nach Zeitplan.
- **Der Abgleich ordnet zu, was Kimai schon hat.** „Stammdaten mit Kimai abgleichen“ in der Kimai-Verbindung vergleicht
  die Namen der freigegebenen Datensätze mit denen in Kimai genau (nur Leerzeichen am Rand zählen nicht), zeigt je Art,
  was zugeordnet, was in Kimai angelegt und was offen gelassen würde, und schreibt erst nach der Bestätigung.
  Mehrdeutige Namen bleiben offen und werden nicht geraten. Abgleich und „Stammdaten jetzt syncen“ sind dem System
  Manager vorbehalten.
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
- **Die Importübersicht** zeigt für einen Zeitraum und auf Wunsch ein Unternehmen und einen Kunden die importierten
  Einträge, gezählt je Stand (zugeordnet, nicht zugeordnet, Markierung gesetzt, Markierung offen, veraltet) und als
  Liste, und lässt fehlende Zuordnungen an Ort und Stelle nachtragen.
- **Das API-Token bleibt geheim.** Es liegt verschlüsselt in einem Passwortfeld, geht nur im Authorization-Header an
  Kimai und erscheint in keinem Protokoll und keiner Meldung.

## So sieht es aus

Version 0.4.1 in ERPNext 16, mit englischer Oberfläche; die App gibt es auch auf Deutsch. Unternehmen, Kunden, Personen
und Einträge sind erfunden.

Das Dashboard zeigt, ob der Import läuft und was offen ist:

![Das Dashboard: letzter Abruf zweier Unternehmen, Stunden und Einträge des Monats, nicht zugeordnete Einträge und offene Markierungen](docs/screenshots/dashboard.png)

Die Importübersicht führt jeden importierten Eintrag mit seinem Stand auf und sagt, was ihm noch fehlt:

![Die Importübersicht: die Einträge eines Monats je Stand gezählt, ein Hinweis auf zwei Einträge ohne Zuordnung und die Liste mit Kunde, Projekt, Tätigkeit, Person und Dauer](docs/screenshots/import-overview.png)

Bevor Sie Zeitraum, Stunden oder Nummern der Projekte einschalten, sehen Sie, was sich in Kimai ändert. Ein später
freigegebenes Projekt bekommt seine Werte ohne diese Vorschau:

![Der Dialog, bevor der Zeitraum der Projekte nach Kimai geht: jedes Datum in Kimai neben dem aus ERPNext](docs/screenshots/project-fields.png)

## Weiterlesen

Die ausführliche Dokumentation ist englisch und steht in der [README.md](README.md): Ablauf, Voraussetzungen in
Kimai und ERPNext, Installation auf einer Testinstanz, erste Schritte und was das Entfernen der App löscht und was es
stehen lässt. Die ganze Dokumentation mit den interaktiven Diagrammen steht als eine Seite unter
**[codeministry-io.github.io/stempelwerk](https://codeministry-io.github.io/stempelwerk/)**. Im Ordner `docs/`, ebenfalls englisch:

- [docs/app.md](docs/app.md): Installation, die Kimai-Verbindung mit allen Einstellungen, mehrere Unternehmen in einem
  Kimai, Token, Zeitplan, Exportmarkierung, Löschen einer Zeiterfassung, Abrufprotokoll, Zuordnung, Rollen, Entfernen
  der App und die Umstellung von Version 0.3.0.
- [docs/sync.md](docs/sync.md): der Stammdaten-Sync von ERPNext nach Kimai: was er tut und nie tut, Freigaben und
  Schalter, der Weg vom Speichern bis Kimai, die gesendeten Felder, Aus- und Einblenden, der Abgleich, das
  Sync-Protokoll, jeder Grund mit seiner Bedeutung und die bekannten Grenzen.
- [docs/overview.md](docs/overview.md): die Importübersicht, ihre Stände und Filter, welche Rolle lesen, abrufen
  und zuordnen darf, und der Weg von der Zeiterfassung zur Rechnung mit den Bordmitteln von ERPNext.
- [docs/kimai.md](docs/kimai.md): jede Annahme über die Kimai-API mit ihrer Quelle in Kimai 2.78.0 und die Rechte,
  die der Kimai-Benutzer des Tokens für den Import und für den Stammdaten-Sync braucht; einzeln gegen ein laufendes
  Kimai bestätigt ist noch keine.
- [docs/development.md](docs/development.md): Schichten, Prüfungen und das nachgebaute Kimai der Tests.

## Aktualisierung von Version 0.4.0 oder 0.4.1

Führen Sie `bench --site <site> migrate` und `bench build --app stempelwerk` aus. Von 0.4.0 aus geht nichts
Neues nach Kimai, bis Sie es einschalten. Von 0.4.1 aus bleiben Zeitraum, Stunden und Nummern der Projekte ein- oder
ausgeschaltet, wie sie sind. Sind die Nummern eingeschaltet, sendet der Sync eine Projektnummer, die bisher wartete, weil
ein anderes Projekt in Kimai sie hat, jetzt einmal, und Kimai entscheidet, ob es sie annimmt.

## Umstellung von Version 0.3.0

Aus den bisherigen Einstellungen wird die Kimai-Verbindung eines Unternehmens. Sichern Sie die Instanz vorher, halten
Sie Zeitplan und Hintergrundläufe an und führen Sie dann `bench --site <site> migrate` und `bench build --app
stempelwerk` aus. Zurück geht es nur über die Sicherung. Den Betrieb „Alle“ gibt es nicht mehr: Was schon in Kimai ist,
wird bei der Umstellung freigegeben, neue Datensätze geben Sie selbst frei. Was übernommen und was gemeldet wird, steht
in [docs/app.md](docs/app.md#coming-from-version-030).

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
