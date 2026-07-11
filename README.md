# Weather Data Viewer

Der Weather Data Viewer ist eine desktopbasierte Anwendung zur übersichtlichen Visualisierung von Temperatur- und Luftfeuchtigkeitsdaten aus Sensor-CSV-Dateien.

Die Ursprungsidee entstand aus einer Einschränkung der TP-Link-Tapo-App: Ältere Messdaten lassen sich dort nicht flexibel genug anzeigen. Für Temperatur-Nachweise innerhalb und außerhalb der Wohnung wurde deshalb eine aussagekräftige, hübsche und leicht nutzbare Visualisierung benötigt.

Idee und Design stammen von `rpgaleksy`. Der Code wurde mithilfe von Codex 5.5 / 5.6 Terra generiert und weiterentwickelt.

## Funktionen

- CSV-Dateien automatisch oder über `CSV öffnen` laden
- Robuster Import mit automatischer Erkennung von Trennzeichen und Encoding
- Automatische Erkennung von Zeit-, Temperatur-, Feuchte- und Statusspalten
- Normalisiertes internes Datenmodell mit `timestamp`, `temperature_c`, `humidity_percent` und `abnormal`
- Dunkle, native-unabhängige Custom-Controls für macOS und andere Plattformen
- Gemeinsamer Temperatur-/Feuchteplot mit zwei Y-Achsen
- Zeitfenster:
  - Tag
  - Woche
  - Monat
  - Jahr
  - Alle
- Navigation zwischen Zeitfenstern mit automatischer Deaktivierung leerer Nachbarfenster
- Darstellungsmodi:
  - Detaillierte Messpunkte und Linien
  - Tages- oder Wochen-Min/Max-Bereiche
  - Tages- oder Wochen-Durchschnitt
  - Median
  - AVG+MED
- Temperaturabhängige Farbskala für Linien, Punkte und Min/Max-Balken
- Optionale Tag-/Dämmerungs-/Nacht-Hintergründe
- Standortbasierte Sonnenzeiten mit Astral
- Offline-Ortsauflösung für ausgewählte Beispielorte sowie direkte Koordinateneingabe
- Einstellungsfenster für Temperaturfarben und Tag-/Nacht-Hintergrund
- Manuelle oder automatische Achsenlimits
- Responsive Control-Bars für kleinere Fenster und unterschiedliche Bildschirmgrößen
- Performance-Optimierungen für große Datensätze:
  - sortierter pandas `DatetimeIndex`
  - effiziente `.loc`-Zeitfensterfilterung
  - Daily-/Weekly-/Monthly-Voraggregationen
  - Aggregations-Cache
  - Debounced Plot-Updates
  - Downsampling der Detailansicht auf eine begrenzte Punktzahl

## Installation

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Unter Windows kann die virtuelle Umgebung beispielsweise so aktiviert werden:

```powershell
.venv\Scripts\Activate.ps1
```

## Start

```bash
python main.py
```

Ohne Argument sucht die Anwendung im aktuellen Arbeitsordner nach einer CSV-Datei. Wird keine Datei gefunden, erscheint `no data found` und das Programm wartet auf eine Eingabe.

Eine Datei oder ein Ordner kann auch direkt übergeben werden:

```bash
python main.py beispiel.csv
python main.py /pfad/zum/csv-ordner
```

## Bedienung

Oben rechts befinden sich Standortfeld und Einstellungen. Unterstützte Standortangaben sind beispielsweise:

```text
52.5200, 13.4050
52.5200 13.4050
Berlin
Hamburg, Germany
Tokyo
```

Astral berechnet lokale zivile Dämmerung, Sonnenaufgang und Sonnenuntergang ohne Online-API. Wenn kein Standort gesetzt ist oder Astral nicht verfügbar ist, verwendet die Anwendung den Fallback `07:00-08:00`, `08:00-20:00` und `20:00-21:00`.

Über das Einstellungsfenster können Temperaturfarben und der Tag-/Nacht-Hintergrund unabhängig aktiviert werden. Die oberen und unteren Dropdowns öffnen sich bei Bedarf nach oben und bleiben innerhalb des sichtbaren Anwendungsfensters.

## Temperaturfarbskala

Die Temperaturfarbskala liegt zentral in `sensor_data/themes.py`:

```python
DEFAULT_TEMPERATURE_SCALE = (
    (-15.0, "#3B0066"),
    (-5.0, "#5A3FD1"),
    (0.0, "#0057B8"),
    (10.0, "#22B8CF"),
    (18.0, "#2FB344"),
    (22.0, "#A3D900"),
    (26.0, "#FFD43B"),
    (30.0, "#F76707"),
    (35.0, "#E03131"),
    (40.0, "#C2255C"),
)
```

## Themes

Alle zentralen UI- und Plot-Farben werden in `sensor_data/themes.py` verwaltet. Das aktive Theme wird dort geändert:

```python
ACTIVE_THEME = "dark_default"
```

Aktuell sind `dark_default` und `dark_blue` vorbereitet. Ein eigenes Theme kann durch Kopieren eines bestehenden Themes oder mit `dataclasses.replace` ergänzt werden:

```python
from dataclasses import replace

THEMES["my_theme"] = replace(
    THEMES["dark_default"],
    name="my_theme",
    button_active="#16a34a",
)
```

## Internes Datenformat

Jede Messung wird als `SensorMeasurement` gespeichert:

```python
SensorMeasurement(
    timestamp=datetime(...),
    temperature_c=23.4,
    humidity_percent=45.0,
    abnormal=None,
    raw_row={...},
)
```

Ein `ParseResult` kann zusätzlich als pandas DataFrame mit diesen standardisierten Spalten ausgegeben werden:

- `timestamp`
- `temperature_c`
- `humidity_percent`
- `abnormal`

## CSV-Struktur

Der Parser unterstützt das Referenzformat des Sensors, unter anderem:

```csv
2026/07/01 00:00:00 - 2026/07/09 00:00:00,Temperatur(℃),Abnormal,Luftfeuchtigkeit(%),Abnormal
2026/07/02 14:30:00,28.6,*,44,
```

Unterstützte Aliasgruppen sind:

- Zeit: `Time`, `Timestamp`, `Datum`, `Date`, `DateTime`, `Zeit`
- Temperatur: `Temperatur`, `Temperatur(°C)`, `Temperature`, `Temperature(°C)`, `Temp`
- Luftfeuchtigkeit: `Luftfeuchtigkeit`, `Luftfeuchtigkeit(%)`, `Humidity`, `Humidity(%)`, `RH`
- Status: `Abnormal`, `Status`, `Flag`

Unterstützte Datumsformate umfassen:

- `yyyy/mm/dd hh:mm:ss`
- `yyyy-mm-dd hh:mm:ss`
- `dd.mm.yyyy hh:mm:ss`
- `dd-mm-yyyy hh-mm-ss`
- `dd/mm/yyyy hh:mm:ss`

Der Import erkennt Komma, Semikolon und Tab als Trennzeichen und versucht die Encodings `utf-8-sig`, `utf-8`, `cp1252` und `latin1`. Leere oder ungültige Zeilen werden als Warnungen gesammelt, ohne den gesamten Import abzubrechen.

## Projektstruktur

```text
main.py
sensor_data/
  __init__.py
  detection.py
  models.py
  parser.py
  themes.py
ui/
  __init__.py
  app.py
requirements.txt
README.md
```

Es ist bewusst keine GUI mit Plot-Export, kein Online-Geocoder und keine automatische Cloud-Synchronisierung Bestandteil des Projekts.
