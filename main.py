from __future__ import annotations

import argparse
from pathlib import Path

from ui.app import SensorDataViewerApp


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Sensor Data Viewer mit CSV-Import und Zeitreihen-Plot."
    )
    parser.add_argument(
        "csv_path",
        nargs="?",
        type=Path,
        default=Path.cwd(),
        help="Optionaler Pfad zu einer Sensor-CSV-Datei oder zu einem Ordner mit CSV-Dateien",
    )
    args = parser.parse_args()

    app = SensorDataViewerApp(initial_path=args.csv_path)
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
