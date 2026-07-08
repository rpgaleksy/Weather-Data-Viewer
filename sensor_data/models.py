from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class SensorMeasurement:
    timestamp: datetime
    temperature_c: float | None
    humidity_percent: float | None
    abnormal: str | None = None
    raw_row: dict[str, str] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "temperature_c": self.temperature_c,
            "humidity_percent": self.humidity_percent,
            "abnormal": self.abnormal,
        }


@dataclass(frozen=True)
class ColumnMapping:
    headers: tuple[str, ...]
    timestamp: int
    temperature: int | None
    humidity: int | None
    abnormal: tuple[int, ...] = ()

    def name_for(self, index: int | None) -> str | None:
        if index is None or index < 0 or index >= len(self.headers):
            return None
        return self.headers[index]

    def as_names(self) -> dict[str, str | list[str] | None]:
        return {
            "timestamp": self.name_for(self.timestamp),
            "temperature_c": self.name_for(self.temperature),
            "humidity_percent": self.name_for(self.humidity),
            "abnormal": [self.headers[index] for index in self.abnormal],
        }


@dataclass(frozen=True)
class ParseWarning:
    row_number: int | None
    message: str
    raw_row: dict[str, str] | list[str] | None = None

    def __str__(self) -> str:
        prefix = f"Zeile {self.row_number}: " if self.row_number is not None else ""
        return f"{prefix}{self.message}"


@dataclass
class ParseResult:
    records: list[SensorMeasurement]
    warnings: list[ParseWarning]
    column_mapping: ColumnMapping
    encoding: str
    delimiter: str

    @property
    def skipped_rows(self) -> int:
        return len({warning.row_number for warning in self.warnings if warning.row_number is not None})

    def to_rows(self) -> list[dict[str, Any]]:
        return [record.to_dict() for record in self.records]

    def to_dataframe(self):
        import pandas as pd

        return pd.DataFrame(self.to_rows())
