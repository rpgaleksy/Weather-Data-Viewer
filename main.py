from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
from typing import Iterable

from sensor_data import load_sensor_csv


def main() -> int:
    parser = argparse.ArgumentParser(
        description="CSV-Dateien aus Sensor-Exporten einlesen und normalisieren."
    )
    parser.add_argument("csv_path", type=Path, help="Pfad zur Sensor-CSV-Datei")
    args = parser.parse_args()

    try:
        result = load_sensor_csv(args.csv_path)
    except Exception as exc:
        print(f"Fehler: {exc}")
        return 1

    records = result.records
    timestamps = [record.timestamp for record in records]
    temperatures = [record.temperature_c for record in records if record.temperature_c is not None]
    humidities = [record.humidity_percent for record in records if record.humidity_percent is not None]

    print("Import abgeschlossen")
    print(f"Encoding: {result.encoding}")
    print(f"Trennzeichen: {_format_delimiter(result.delimiter)}")
    print("Erkannte Spalten:")
    for target, source in result.column_mapping.as_names().items():
        print(f"  {target}: {source}")
    print(f"Anzahl gültiger Messpunkte: {len(records)}")
    print(f"Anzahl übersprungener/fehlerhafter Zeilen: {result.skipped_rows}")
    print(f"Frühester Zeitstempel: {_format_datetime(min(timestamps) if timestamps else None)}")
    print(f"Spätester Zeitstempel: {_format_datetime(max(timestamps) if timestamps else None)}")
    print(f"Temperatur-Min/Max: {_format_min_max(temperatures, '°C')}")
    print(f"Feuchte-Min/Max: {_format_min_max(humidities, '%')}")

    if result.warnings:
        print("\nWarnungen:")
        for warning in result.warnings[:10]:
            print(f"  - {warning}")
        if len(result.warnings) > 10:
            print(f"  ... {len(result.warnings) - 10} weitere Warnungen")

    print("\nErste 5 normalisierte Zeilen:")
    for record in records[:5]:
        print(f"  {record.to_dict()}")

    return 0


def _format_delimiter(delimiter: str) -> str:
    if delimiter == "\t":
        return "Tab"
    return repr(delimiter)


def _format_datetime(value: datetime | None) -> str:
    if value is None:
        return "-"
    return value.isoformat(sep=" ")


def _format_min_max(values: Iterable[float], unit: str) -> str:
    values = list(values)
    if not values:
        return "-"
    return f"{min(values):.2f} {unit} / {max(values):.2f} {unit}"


if __name__ == "__main__":
    raise SystemExit(main())
