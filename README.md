# Sensor Data Viewer

Grundgerüst für einen Sensor Data Viewer. Der aktuelle Stand enthält einen robusten Daten-Layer zum Einlesen und Normalisieren von CSV-Exporten sowie einen ersten einfachen Tkinter-Prototyp mit Matplotlib-Plot.

## Installation

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Start

```bash
python main.py
```

Beim Start sucht die App im aktuellen Arbeitsordner nach der ersten `.csv`-Datei und lädt sie automatisch, wenn eine vorhanden ist. Über den Button `CSV öffnen` kann jederzeit eine andere Datei geladen werden.

Optional kann ein Pfad zu einer Datei oder einem Ordner übergeben werden:

```bash
python main.py beispiel.csv
python main.py /pfad/zum/csv-ordner
```

Die Oberfläche zeigt Temperatur und Luftfeuchtigkeit gemeinsam über die gesamte Zeit. Temperatur und Feuchtigkeit verwenden zwei getrennte Y-Achsen.

## Themes

Alle UI- und Plot-Farben liegen zentral in `sensor_data/themes.py`. Das aktive Theme wird dort über eine einzelne Variable gewählt:

```python
ACTIVE_THEME = "dark_default"
```

Neben `dark_default` steht `dark_blue` als zweites Beispiel bereit. Für ein neues Theme kann ein bestehendes Theme kopiert oder gezielt abgewandelt werden:

```python
from dataclasses import replace

THEMES["my_theme"] = replace(
    THEMES["dark_default"],
    name="my_theme",
    button_active="#16a34a",
)
```

Danach `ACTIVE_THEME = "my_theme"` setzen. Die Dateneinlesung und Plotlogik werden dadurch nicht beeinflusst.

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

Zusätzlich kann ein Importergebnis per `ParseResult.to_dataframe()` in einen pandas DataFrame mit diesen Spalten umgewandelt werden:

- `timestamp`
- `temperature_c`
- `humidity_percent`
- `abnormal`

## Erwartete CSV-Struktur

Der Parser unterstützt aktuell zuverlässig das Referenzformat des Sensors:

```csv
2026/07/01 00:00:00 - 2026/07/09 00:00:00,Temperatur(℃),Abnormal,Luftfeuchtigkeit(%),Abnormal
2026/07/02 14:30:00,28.6,*,44,
```

Die erste Spalte wird auch dann als Zeitspalte erkannt, wenn die Kopfzeile ein Datumsbereich statt eines Namens ist. Mehrere `Abnormal`-Spalten werden zusammengeführt.

## Erweiterbarkeit

Spaltennamen werden über Alias-Listen in `sensor_data/detection.py` erkannt:

- Zeit: `Time`, `Timestamp`, `Datum`, `Date`, `DateTime`, `Zeit`
- Temperatur: `Temperatur`, `Temperatur(°C)`, `Temperature`, `Temperature(°C)`, `Temp`
- Luftfeuchtigkeit: `Luftfeuchtigkeit`, `Luftfeuchtigkeit(%)`, `Humidity`, `Humidity(%)`, `RH`
- Abnormal: `Abnormal`, `Status`, `Flag`

Datumsformate sind ebenfalls zentral erweiterbar. Aktuell enthalten:

- `yyyy/mm/dd hh:mm:ss`
- `yyyy-mm-dd hh:mm:ss`
- `dd.mm.yyyy hh:mm:ss`
- `dd-mm-yyyy hh-mm-ss`
- `dd/mm/yyyy hh:mm:ss`

Der CSV-Import erkennt Komma, Semikolon und Tab als Trennzeichen und versucht die Encodings `utf-8-sig`, `utf-8`, `cp1252` und `latin1`.
