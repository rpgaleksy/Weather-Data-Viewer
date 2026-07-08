from __future__ import annotations

import csv
from datetime import datetime
from io import StringIO
from pathlib import Path
import re
from typing import Sequence

from .detection import DEFAULT_DATE_FORMATS, detect_columns
from .models import ColumnMapping, ParseResult, ParseWarning, SensorMeasurement


ENCODINGS = ("utf-8-sig", "utf-8", "cp1252", "latin1")
DELIMITERS = (",", ";", "\t")


def load_sensor_csv(path: str | Path) -> ParseResult:
    csv_path = Path(path).expanduser()
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV-Datei nicht gefunden: {csv_path}")
    if not csv_path.is_file():
        raise ValueError(f"Pfad ist keine Datei: {csv_path}")

    content, encoding = _read_text(csv_path)
    delimiter = _detect_delimiter(content)
    raw_rows = _read_rows(content, delimiter)

    if not raw_rows:
        raise ValueError("CSV-Datei ist leer oder enthält nur Leerzeilen.")
    if len(raw_rows) < 2:
        raise ValueError("CSV-Datei enthält keine Datenzeilen.")

    headers = [_clean_cell(cell).lstrip("\ufeff") for cell in raw_rows[0]]
    data_rows = raw_rows[1:]
    mapping = detect_columns(headers, data_rows, DEFAULT_DATE_FORMATS)
    records, warnings = _parse_data_rows(headers, data_rows, mapping)

    return ParseResult(
        records=records,
        warnings=warnings,
        column_mapping=mapping,
        encoding=encoding,
        delimiter=delimiter,
    )


def parse_datetime(value: str, formats: Sequence[str] = DEFAULT_DATE_FORMATS) -> datetime | None:
    cleaned = _clean_cell(value)
    for date_format in formats:
        try:
            return datetime.strptime(cleaned, date_format)
        except ValueError:
            continue
    return None


def parse_float(value: str) -> float | None:
    cleaned = _clean_cell(value)
    if not cleaned:
        return None

    cleaned = cleaned.replace(",", ".")
    cleaned = re.sub(r"[^0-9.+-]", "", cleaned)
    if cleaned in {"", ".", "+", "-"}:
        return None

    try:
        return float(cleaned)
    except ValueError:
        return None


def _read_text(path: Path) -> tuple[str, str]:
    last_error: UnicodeDecodeError | None = None

    for encoding in ENCODINGS:
        try:
            return path.read_text(encoding=encoding), encoding
        except UnicodeDecodeError as exc:
            last_error = exc

    if last_error is not None:
        raise UnicodeDecodeError(
            last_error.encoding,
            last_error.object,
            last_error.start,
            last_error.end,
            f"Datei konnte mit keinem unterstützten Encoding gelesen werden: {ENCODINGS}",
        )

    raise ValueError("Datei konnte nicht gelesen werden.")


def _detect_delimiter(content: str) -> str:
    sample = "\n".join(line for line in content.splitlines()[:20] if line.strip())

    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="".join(DELIMITERS))
        if dialect.delimiter in DELIMITERS:
            return dialect.delimiter
    except csv.Error:
        pass

    first_lines = sample.splitlines()[:5]
    counts = {
        delimiter: sum(line.count(delimiter) for line in first_lines)
        for delimiter in DELIMITERS
    }
    return max(counts, key=counts.get)


def _read_rows(content: str, delimiter: str) -> list[list[str]]:
    reader = csv.reader(StringIO(content), delimiter=delimiter)
    return [
        [_clean_cell(cell) for cell in row]
        for row in reader
        if any(_clean_cell(cell) for cell in row)
    ]


def _parse_data_rows(
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    mapping: ColumnMapping,
) -> tuple[list[SensorMeasurement], list[ParseWarning]]:
    records: list[SensorMeasurement] = []
    warnings: list[ParseWarning] = []

    for offset, row in enumerate(rows, start=2):
        raw_row = _row_to_dict(headers, row)
        timestamp_raw = _cell_at(row, mapping.timestamp)
        timestamp = parse_datetime(timestamp_raw)

        if timestamp is None:
            warnings.append(
                ParseWarning(
                    row_number=offset,
                    message=f"Zeitstempel konnte nicht geparst werden: {timestamp_raw!r}",
                    raw_row=raw_row,
                )
            )
            continue

        temperature = _parse_optional_number(
            row,
            mapping.temperature,
            "Temperatur",
            offset,
            raw_row,
            warnings,
        )
        humidity = _parse_optional_number(
            row,
            mapping.humidity,
            "Luftfeuchtigkeit",
            offset,
            raw_row,
            warnings,
        )
        abnormal = _combine_abnormal_values(row, mapping.abnormal)

        records.append(
            SensorMeasurement(
                timestamp=timestamp,
                temperature_c=temperature,
                humidity_percent=humidity,
                abnormal=abnormal,
                raw_row=raw_row,
            )
        )

    return records, warnings


def _parse_optional_number(
    row: Sequence[str],
    index: int | None,
    label: str,
    row_number: int,
    raw_row: dict[str, str],
    warnings: list[ParseWarning],
) -> float | None:
    if index is None:
        return None

    raw_value = _cell_at(row, index)
    if not _clean_cell(raw_value):
        return None

    parsed = parse_float(raw_value)
    if parsed is None:
        warnings.append(
            ParseWarning(
                row_number=row_number,
                message=f"{label} konnte nicht als Zahl geparst werden: {raw_value!r}",
                raw_row=raw_row,
            )
        )
    return parsed


def _combine_abnormal_values(row: Sequence[str], indices: Sequence[int]) -> str | None:
    values = [_cell_at(row, index) for index in indices]
    values = [value for value in values if value]
    if not values:
        return None
    return " | ".join(values)


def _row_to_dict(headers: Sequence[str], row: Sequence[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for index, header in enumerate(headers):
        key = header or f"column_{index + 1}"
        if key in result:
            key = f"{key}_{index + 1}"
        result[key] = _cell_at(row, index)
    return result


def _cell_at(row: Sequence[str], index: int | None) -> str:
    if index is None or index < 0 or index >= len(row):
        return ""
    return _clean_cell(row[index])


def _clean_cell(value: str) -> str:
    return value.strip()
