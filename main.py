from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import sys
from typing import Iterable

from sensor_data import load_sensor_csv


def main() -> int:
    parser = argparse.ArgumentParser(
        description="CSV-Dateien aus Sensor-Exporten einlesen und normalisieren."
    )
    parser.add_argument(
        "csv_path",
        nargs="?",
        type=Path,
        default=Path.cwd(),
        help="Pfad zur Sensor-CSV-Datei oder zu einem Ordner mit CSV-Dateien",
    )
    args = parser.parse_args()
    csv_path = _resolve_csv_path(args.csv_path)

    if csv_path is None:
        print("no data found")
        _wait_for_any_key()
        return 0

    try:
        result = load_sensor_csv(csv_path)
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


def _resolve_csv_path(path: Path) -> Path | None:
    path = path.expanduser()

    if path.is_file():
        return path

    if not path.exists():
        return None

    if not path.is_dir():
        return None

    csv_files = sorted(
        candidate
        for candidate in path.iterdir()
        if candidate.is_file() and candidate.suffix.lower() == ".csv"
    )
    if not csv_files:
        return None
    return csv_files[0]


def _wait_for_any_key() -> None:
    print("Press any key to exit...")

    if not sys.stdin.isatty():
        return

    if sys.platform.startswith("win"):
        import msvcrt

        msvcrt.getch()
        return

    try:
        import termios
        import tty

        fd = sys.stdin.fileno()
        old_settings = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            sys.stdin.read(1)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
    except (EOFError, OSError):
        return
    except Exception:
        try:
            input()
        except EOFError:
            return


if __name__ == "__main__":
    raise SystemExit(main())
