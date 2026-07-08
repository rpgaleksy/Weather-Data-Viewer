from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
import re

from .models import ColumnMapping


TIMESTAMP_ALIASES = (
    "Time",
    "Timestamp",
    "Datum",
    "Date",
    "DateTime",
    "Zeit",
)

TEMPERATURE_ALIASES = (
    "Temperatur",
    "Temperatur(°C)",
    "Temperatur(℃)",
    "Temperature",
    "Temperature(°C)",
    "Temperature(℃)",
    "Temp",
)

HUMIDITY_ALIASES = (
    "Luftfeuchtigkeit",
    "Luftfeuchtigkeit(%)",
    "Humidity",
    "Humidity(%)",
    "RH",
)

ABNORMAL_ALIASES = (
    "Abnormal",
    "Status",
    "Flag",
)

DEFAULT_DATE_FORMATS = (
    "%Y/%m/%d %H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%d.%m.%Y %H:%M:%S",
    "%d-%m-%Y %H-%M-%S",
    "%d/%m/%Y %H:%M:%S",
)


def normalize_header(value: str) -> str:
    value = value.strip().lstrip("\ufeff").lower()
    value = value.replace("℃", "c").replace("°", "")
    return re.sub(r"[^a-z0-9äöüß%]+", "", value)


def detect_columns(
    headers: Sequence[str],
    sample_rows: Sequence[Sequence[str]],
    date_formats: Sequence[str] = DEFAULT_DATE_FORMATS,
) -> ColumnMapping:
    if not headers:
        raise ValueError("CSV enthält keine Kopfzeile.")

    normalized_headers = [normalize_header(header) for header in headers]
    timestamp_aliases = _normalized_set(TIMESTAMP_ALIASES)
    temperature_aliases = _normalized_set(TEMPERATURE_ALIASES)
    humidity_aliases = _normalized_set(HUMIDITY_ALIASES)
    abnormal_aliases = _normalized_set(ABNORMAL_ALIASES)

    abnormal = tuple(
        index
        for index, header in enumerate(normalized_headers)
        if header in abnormal_aliases
    )

    timestamp = _best_column(
        headers,
        sample_rows,
        normalized_headers,
        timestamp_aliases,
        lambda value: _can_parse_datetime(value, date_formats),
        excluded=abnormal,
    )
    if timestamp is None:
        raise ValueError("Keine Zeitspalte erkannt.")

    temperature = _best_column(
        headers,
        sample_rows,
        normalized_headers,
        temperature_aliases,
        _looks_numeric,
        excluded=(timestamp, *abnormal),
    )

    humidity = _best_column(
        headers,
        sample_rows,
        normalized_headers,
        humidity_aliases,
        _looks_numeric,
        excluded=tuple(index for index in (timestamp, temperature, *abnormal) if index is not None),
    )

    return ColumnMapping(
        headers=tuple(headers),
        timestamp=timestamp,
        temperature=temperature,
        humidity=humidity,
        abnormal=abnormal,
    )


def _normalized_set(values: Sequence[str]) -> set[str]:
    return {normalize_header(value) for value in values}


def _best_column(
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    normalized_headers: Sequence[str],
    aliases: set[str],
    value_checker,
    excluded: Sequence[int] = (),
) -> int | None:
    excluded_set = set(excluded)
    scored: list[tuple[float, int]] = []

    for index in range(len(headers)):
        if index in excluded_set:
            continue

        alias_score = 20.0 if normalized_headers[index] in aliases else 0.0
        value_score = _value_match_ratio(rows, index, value_checker) * 10.0
        score = alias_score + value_score

        if score > 0:
            scored.append((score, index))

    if not scored:
        return None

    scored.sort(key=lambda item: (item[0], -item[1]), reverse=True)
    return scored[0][1]


def _value_match_ratio(rows: Sequence[Sequence[str]], index: int, value_checker) -> float:
    checked = 0
    matched = 0

    for row in rows[:50]:
        if index >= len(row):
            continue
        value = row[index].strip()
        if not value:
            continue
        checked += 1
        if value_checker(value):
            matched += 1

    if checked == 0:
        return 0.0
    return matched / checked


def _can_parse_datetime(value: str, date_formats: Sequence[str]) -> bool:
    for date_format in date_formats:
        try:
            datetime.strptime(value.strip(), date_format)
            return True
        except ValueError:
            continue
    return False


def _looks_numeric(value: str) -> bool:
    value = value.strip()
    if not value:
        return False
    value = value.replace(",", ".")
    value = re.sub(r"[^0-9.+-]", "", value)
    if value in {"", ".", "+", "-"}:
        return False
    try:
        float(value)
        return True
    except ValueError:
        return False
