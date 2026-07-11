"""Central color themes for the Sensor Data Viewer."""

from __future__ import annotations

from dataclasses import dataclass


TemperatureScale = tuple[tuple[float, str], ...]

DEFAULT_TEMPERATURE_SCALE: TemperatureScale = (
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


@dataclass(frozen=True)
class Theme:
    name: str

    # App and UI
    app_background: str
    panel_background: str
    card_background: str
    border: str
    text_primary: str
    text_secondary: str
    status_text: str

    # Buttons
    button_background: str
    button_hover: str
    button_pressed: str
    button_active: str
    button_active_text: str
    button_text: str
    button_disabled: str
    button_disabled_text: str
    button_active_pressed: str
    button_hover_border: str

    # Plot
    plot_background: str
    grid: str
    axis: str
    tick_text: str
    plot_frame: str
    night_background: str
    twilight_background: str
    day_background: str

    # Data series
    temperature: str
    temperature_alt: str
    humidity: str
    humidity_alt: str
    humidity_alt_for_temperature_scale: str
    temperature_scale: TemperatureScale
    percentile_band_alpha: float
    percentile_median_marker: str

    # Feedback
    error: str
    warning: str
    success: str


THEMES: dict[str, Theme] = {
    "dark_default": Theme(
        name="dark_default",
        app_background="#0b1118",
        panel_background="#111a24",
        card_background="#0f1722",
        border="#243244",
        text_primary="#eef2f7",
        text_secondary="#a8b2c1",
        status_text="#a8b2c1",
        button_background="#18212c",
        button_hover="#222c3a",
        button_pressed="#101923",
        button_active="#1f7aff",
        button_active_text="#fafafa",
        button_text="#f3f4f6",
        button_disabled="#111827",
        button_disabled_text="#6b7280",
        button_active_pressed="#1769d9",
        button_hover_border="#334155",
        plot_background="#0b1118",
        grid="#7F7F7F",
        axis="#455366",
        tick_text="#eef2f7",
        plot_frame="#0b1118",
        night_background="#08131f",
        twilight_background="#131c27",
        day_background="#28374e",
        temperature="#f59e0b",
        temperature_alt="#fcd34d",
        humidity="#2489ff",
        humidity_alt="#7afeff",
        humidity_alt_for_temperature_scale="#7bb8ff",
        temperature_scale=DEFAULT_TEMPERATURE_SCALE,
        percentile_band_alpha=0.55,
        percentile_median_marker="o",
        error="#ef4444",
        warning="#f59e0b",
        success="#22c55e",
    ),
    "dark_blue": Theme(
        name="dark_blue",
        app_background="#07111f",
        panel_background="#0d1c2d",
        card_background="#10243a",
        border="#2b4a68",
        text_primary="#f1f7ff",
        text_secondary="#b1c4d8",
        status_text="#b1c4d8",
        button_background="#15304a",
        button_hover="#1d4265",
        button_pressed="#0e2338",
        button_active="#1684ff",
        button_active_text="#ffffff",
        button_text="#f1f7ff",
        button_disabled="#102030",
        button_disabled_text="#7890a8",
        button_active_pressed="#0868d0",
        button_hover_border="#3b6389",
        plot_background="#07111f",
        grid="#29445e",
        axis="#59748f",
        tick_text="#f1f7ff",
        plot_frame="#07111f",
        night_background="#08131f",
        twilight_background="#18314a",
        day_background="#3f6288",
        temperature="#ffad33",
        temperature_alt="#ffe08a",
        humidity="#39a6ff",
        humidity_alt="#7cddff",
        humidity_alt_for_temperature_scale="#7cddff",
        temperature_scale=DEFAULT_TEMPERATURE_SCALE,
        percentile_band_alpha=0.55,
        percentile_median_marker="o",
        error="#ff5d68",
        warning="#ffba4c",
        success="#4ade80",
    ),
}

# Change this single value to switch the application theme.
ACTIVE_THEME = "dark_default"

# Defaults for display options that are intentionally kept out of the main UI.
DEFAULT_USE_TEMPERATURE_COLORS = False
DEFAULT_SHOW_DAY_NIGHT_BACKGROUND = False


def get_theme(name: str | None = None) -> Theme:
    """Return the active theme or a named theme with a clear error for unknown names."""
    selected_name = name or ACTIVE_THEME
    try:
        return THEMES[selected_name]
    except KeyError as exc:
        available = ", ".join(THEMES)
        raise ValueError(f"Unbekanntes Theme: {selected_name}. Verfügbar: {available}") from exc
