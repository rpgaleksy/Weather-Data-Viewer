from __future__ import annotations

from calendar import monthrange
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import math
import os
from pathlib import Path
import re
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd

os.environ.setdefault("MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "sensor_data_viewer_matplotlib"))
os.environ.setdefault("XDG_CACHE_HOME", str(Path(tempfile.gettempdir()) / "sensor_data_viewer_cache"))

try:
    from astral import Observer
    from astral.sun import sun
except ImportError:  # Keep the fixed-time fallback usable without optional dependencies.
    Observer = None
    sun = None

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.collections import LineCollection, PatchCollection
from matplotlib.dates import AutoDateFormatter, AutoDateLocator, DateFormatter, date2num
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle

from sensor_data import ParseResult, SensorMeasurement, load_sensor_csv
from sensor_data.themes import (
    DEFAULT_SHOW_DAY_NIGHT_BACKGROUND,
    DEFAULT_USE_TEMPERATURE_COLORS,
    TemperatureScale,
    get_theme,
)


TimeMode = str
DataMode = str
DisplayMode = str
AggregationMode = str

TIME_MODES: tuple[tuple[TimeMode, str], ...] = (
    ("day", "Tag"),
    ("week", "Woche"),
    ("month", "Monat"),
    ("year", "Jahr"),
    ("all", "Alle"),
)

DATA_MODES: tuple[tuple[DataMode, str], ...] = (
    ("temperature", "Temperatur"),
    ("humidity", "Feuchtigkeit"),
    ("both", "Beide"),
)

DISPLAY_MODES: tuple[tuple[DisplayMode, str], ...] = (
    ("detailed", "Detailliert"),
    ("minmax", "Min/Max"),
    ("average", "Durchschnitt"),
    ("percentile", "Median+"),
    ("minmax_median", "Min/Max + Median+"),
)

HUMIDITY_DISPLAY_MODES: tuple[tuple[DisplayMode, str], ...] = (
    ("same_as_temperature", "wie Temperatur"),
    *DISPLAY_MODES,
)

AGGREGATION_MODES: tuple[tuple[AggregationMode, str], ...] = (
    ("day", "Tag"),
    ("week", "Woche"),
    ("month", "Monat"),
)

GERMAN_MONTHS = (
    "",
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
)


@dataclass(frozen=True)
class Location:
    name: str
    latitude: float
    longitude: float
    timezone: str


@dataclass(frozen=True)
class SunWindows:
    dawn: datetime
    sunrise: datetime
    sunset: datetime
    dusk: datetime
    source: str


KNOWN_LOCATIONS: dict[str, Location] = {
    "berlin": Location("Berlin", 52.5200, 13.4050, "Europe/Berlin"),
    "berlin, germany": Location("Berlin", 52.5200, 13.4050, "Europe/Berlin"),
    "hamburg": Location("Hamburg", 53.5511, 9.9937, "Europe/Berlin"),
    "hamburg, germany": Location("Hamburg", 53.5511, 9.9937, "Europe/Berlin"),
    "münchen": Location("München", 48.1351, 11.5820, "Europe/Berlin"),
    "munich": Location("München", 48.1351, 11.5820, "Europe/Berlin"),
    "london": Location("London", 51.5072, -0.1276, "Europe/London"),
    "london, uk": Location("London", 51.5072, -0.1276, "Europe/London"),
    "tokyo": Location("Tokyo", 35.6762, 139.6503, "Asia/Tokyo"),
    "new york": Location("New York", 40.7128, -74.0060, "America/New_York"),
    "new york, usa": Location("New York", 40.7128, -74.0060, "America/New_York"),
}

COORDINATE_PATTERN = re.compile(
    r"^\s*([+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+))\s*(?:,|\s+)\s*"
    r"([+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+))\s*$"
)


def interpolate_color(color_a: str, color_b: str, t: float) -> str:
    """Return a clamped linear interpolation between two six-digit hex colors."""
    ratio = min(1.0, max(0.0, t))
    rgb_a = tuple(int(color_a[index:index + 2], 16) for index in (1, 3, 5))
    rgb_b = tuple(int(color_b[index:index + 2], 16) for index in (1, 3, 5))
    rgb = tuple(round(start + (end - start) * ratio) for start, end in zip(rgb_a, rgb_b))
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def lighten_color(color: str, amount: float = 0.32) -> str:
    """Lighten a series color without turning its marker outline pure white."""
    ratio = min(1.0, max(0.0, amount))
    rgb = tuple(int(color[index:index + 2], 16) for index in (1, 3, 5))
    lighter_rgb = tuple(round(value + (255 - value) * ratio) for value in rgb)
    return "#{:02X}{:02X}{:02X}".format(*lighter_rgb)


def temperature_to_color(temp_c: float, scale: TemperatureScale) -> str:
    """Map a temperature to the configured color scale, clamped at both ends."""
    if temp_c <= scale[0][0]:
        return scale[0][1]
    if temp_c >= scale[-1][0]:
        return scale[-1][1]

    for (lower_temp, lower_color), (upper_temp, upper_color) in zip(scale, scale[1:]):
        if lower_temp <= temp_c <= upper_temp:
            ratio = (temp_c - lower_temp) / (upper_temp - lower_temp)
            return interpolate_color(lower_color, upper_color, ratio)

    return scale[-1][1]


def downsample_for_plot(df: pd.DataFrame, max_points: int) -> pd.DataFrame:
    """Evenly sample a time-sorted frame while preserving both time-range endpoints."""
    if len(df) <= max_points or max_points < 2:
        return df

    last_index = len(df) - 1
    positions = {
        round(step * last_index / (max_points - 1))
        for step in range(max_points)
    }
    return df.iloc[sorted(positions)]


class DarkControlButton(tk.Frame):
    def __init__(
        self,
        parent: tk.Widget,
        text: str,
        command,
        *,
        width: int = 9,
        padx: int = 12,
        pady: int = 8,
        font: tuple[str, int] | tuple[str, int, str] = ("Arial", 12),
        colors: dict[str, str],
    ) -> None:
        super().__init__(
            parent,
            bg=colors["border"],
            highlightthickness=0,
            bd=0,
            takefocus=True,
            cursor="hand2",
        )
        self.command = command
        self.colors = colors
        self.selected = False
        self.enabled = True
        self.hovered = False
        self.pressed = False

        self.label = tk.Label(
            self,
            text=text,
            width=width,
            padx=padx,
            pady=pady,
            font=font,
            bg=colors["inactive"],
            fg=colors["text"],
            bd=0,
            highlightthickness=0,
            cursor="hand2",
        )
        self.label.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

        for widget in (self, self.label):
            widget.bind("<Enter>", self._on_enter)
            widget.bind("<Leave>", self._on_leave)
            widget.bind("<ButtonPress-1>", self._on_press)
            widget.bind("<ButtonRelease-1>", self._on_release)
            widget.bind("<FocusIn>", self._on_focus_in)
            widget.bind("<FocusOut>", self._on_focus_out)
            widget.bind("<Key-space>", self._on_keyboard_activate)
            widget.bind("<Key-Return>", self._on_keyboard_activate)

        self._apply_colors()

    def set_selected(self, selected: bool) -> None:
        self.selected = selected
        self._apply_colors()

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        self.hovered = False
        self.pressed = False
        self.configure(cursor="hand2" if enabled else "arrow")
        self.label.configure(cursor="hand2" if enabled else "arrow")
        self._apply_colors()

    def _on_enter(self, _event: tk.Event) -> None:
        if not self.enabled:
            return
        self.hovered = True
        self._apply_colors()

    def _on_leave(self, _event: tk.Event) -> None:
        self.hovered = False
        self.pressed = False
        self._apply_colors()

    def _on_press(self, _event: tk.Event) -> None:
        if not self.enabled:
            return
        self.focus_set()
        self.pressed = True
        self._apply_colors()

    def _on_release(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        should_run = self.pressed and self._contains_pointer(event.x_root, event.y_root)
        self.pressed = False
        self._apply_colors()
        if should_run and self.command is not None:
            self.command()

    def _on_focus_in(self, _event: tk.Event) -> None:
        self._apply_colors()

    def _on_focus_out(self, _event: tk.Event) -> None:
        self._apply_colors()

    def _on_keyboard_activate(self, _event: tk.Event) -> str:
        if self.enabled and self.command is not None:
            self.command()
        return "break"

    def _contains_pointer(self, x_root: int, y_root: int) -> bool:
        left = self.winfo_rootx()
        top = self.winfo_rooty()
        right = left + self.winfo_width()
        bottom = top + self.winfo_height()
        return left <= x_root <= right and top <= y_root <= bottom

    def _apply_colors(self) -> None:
        if not self.enabled:
            bg = self.colors["disabled"]
            fg = self.colors["disabled_text"]
            border = self.colors["border"]
        elif self.pressed:
            bg = self.colors["pressed_selected"] if self.selected else self.colors["pressed"]
            fg = self.colors["selected_text"] if self.selected else self.colors["text"]
            border = self.colors["active"] if self.selected else self.colors["hover"]
        elif self.selected:
            bg = self.colors["active"]
            fg = self.colors["selected_text"]
            border = self.colors["active"]
        elif self.hovered:
            bg = self.colors["hover"]
            fg = self.colors["text"]
            border = self.colors["hover_border"]
        else:
            bg = self.colors["inactive"]
            fg = self.colors["text"]
            border = self.colors["border"]

        if self == self.focus_get() or self.label == self.focus_get():
            border = self.colors["active"]

        self.configure(bg=border)
        self.label.configure(bg=bg, fg=fg)


class DarkDropdown(tk.Frame):
    _active_dropdown: "DarkDropdown | None" = None

    def __init__(
        self,
        parent: tk.Widget,
        options: tuple[tuple[str, str], ...],
        selected: str,
        command,
        *,
        colors: dict[str, str],
        width: int = 13,
    ) -> None:
        super().__init__(parent, bg=colors["border"], highlightthickness=0, bd=0, cursor="hand2")
        self.options = options
        self.selected = selected
        self.command = command
        self.colors = colors
        self.popup: tk.Toplevel | None = None

        self.label = tk.Label(
            self,
            text=self._label_for(selected),
            width=width,
            padx=10,
            pady=9,
            bg=colors["inactive"],
            fg=colors["text"],
            font=("Arial", 12),
            cursor="hand2",
        )
        self.label.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(1, 0), pady=1)

        self.chevron = tk.Label(
            self,
            text="⌄",
            width=2,
            padx=4,
            pady=9,
            bg=colors["inactive"],
            fg=colors["text"],
            font=("Arial", 12),
            cursor="hand2",
        )
        self.chevron.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 1), pady=1)

        for widget in (self, self.label, self.chevron):
            widget.bind("<ButtonRelease-1>", self._toggle_popup)
            widget.bind("<Enter>", lambda _event: self._set_bg(colors["hover"]))
            widget.bind("<Leave>", lambda _event: self._set_bg(colors["inactive"]))

    def set_selected(self, selected: str) -> None:
        self.selected = selected
        self.label.configure(text=self._label_for(selected))

    def set_options(self, options: tuple[tuple[str, str], ...], selected: str) -> None:
        self.options = options
        self.set_selected(selected)
        self._close_popup()

    def _toggle_popup(self, _event: tk.Event | None = None) -> None:
        if self.popup is not None and self.popup.winfo_exists():
            self._close_popup()
            return

        DarkDropdown.close_all_popups()
        self._open_dropdown()

    @classmethod
    def close_all_popups(cls) -> None:
        if cls._active_dropdown is not None:
            cls._active_dropdown._close_popup(restore_focus=False)

    def _open_dropdown(self) -> None:
        self.update_idletasks()
        root = self.winfo_toplevel()
        root.update_idletasks()

        popup = tk.Toplevel(root)
        popup.withdraw()
        popup.overrideredirect(True)
        popup.transient(root)
        popup.configure(bg=self.colors["border"])
        self.popup = popup
        DarkDropdown._active_dropdown = self

        body = tk.Frame(popup, bg=self.colors["border"])
        body.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)
        canvas = tk.Canvas(
            body,
            bg=self.colors["inactive"],
            highlightthickness=0,
            bd=0,
            yscrollincrement=1,
        )
        scrollbar = tk.Scrollbar(
            body,
            orient=tk.VERTICAL,
            command=canvas.yview,
            bg=self.colors["inactive"],
            activebackground=self.colors["hover"],
            troughcolor=self.colors["border"],
            highlightthickness=0,
            bd=0,
        )
        options_frame = tk.Frame(canvas, bg=self.colors["inactive"])
        canvas_window = canvas.create_window((0, 0), window=options_frame, anchor=tk.NW)

        for value, label in self.options:
            item = tk.Label(
                options_frame,
                text=label,
                anchor=tk.W,
                padx=12,
                pady=8,
                bg=self.colors["active"] if value == self.selected else self.colors["inactive"],
                fg=self.colors["selected_text"] if value == self.selected else self.colors["text"],
                font=("Arial", 12),
                cursor="hand2",
            )
            item.pack(fill=tk.X, padx=1, pady=(1, 0))
            item.bind("<Enter>", lambda _event, widget=item: widget.configure(bg=self.colors["hover"]))
            item.bind("<Leave>", lambda _event, widget=item, item_value=value: widget.configure(
                bg=self.colors["active"] if item_value == self.selected else self.colors["inactive"]
            ))
            item.bind("<ButtonRelease-1>", lambda _event, item_value=value: self._select(item_value))

        def sync_scroll_region(_event: tk.Event | None = None) -> None:
            canvas.configure(scrollregion=canvas.bbox(tk.ALL))

        def fit_options_frame(event: tk.Event) -> None:
            canvas.itemconfigure(canvas_window, width=event.width)

        def scroll_options(event: tk.Event) -> str:
            if event.delta:
                canvas.yview_scroll(int(-event.delta / 120), "units")
            return "break"

        options_frame.bind("<Configure>", sync_scroll_region)
        canvas.bind("<Configure>", fit_options_frame)
        canvas.bind("<MouseWheel>", scroll_options)
        canvas.bind("<Button-4>", lambda _event: canvas.yview_scroll(-1, "units"))
        canvas.bind("<Button-5>", lambda _event: canvas.yview_scroll(1, "units"))

        popup.update_idletasks()
        item_height = max(1, options_frame.winfo_reqheight() // max(1, len(self.options)))
        content_height = options_frame.winfo_reqheight()
        popup_width = max(self.winfo_width(), options_frame.winfo_reqwidth())

        popup_x, popup_y, popup_width, popup_height = self.safe_popup_geometry(
            popup_width,
            content_height,
            item_height,
        )
        needs_scroll = content_height > popup_height
        scrollbar_width = scrollbar.winfo_reqwidth() if needs_scroll else 0
        canvas.configure(width=max(1, popup_width - scrollbar_width), height=popup_height)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        if needs_scroll:
            scrollbar.configure(command=canvas.yview)
            canvas.configure(yscrollcommand=scrollbar.set)
            scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        popup.geometry(f"{popup_width}x{popup_height}+{popup_x}+{popup_y}")
        popup.bind("<FocusOut>", lambda _event: popup.after_idle(self._close_if_focus_lost))
        popup.bind("<Escape>", self._on_popup_escape)
        popup.protocol("WM_DELETE_WINDOW", self._close_popup)
        popup.deiconify()
        popup.lift()
        popup.focus_set()

    def safe_popup_geometry(
        self,
        popup_width: int,
        content_height: int,
        item_height: int,
    ) -> tuple[int, int, int, int]:
        """Place a dropdown in the owning app window, including virtual desktops."""
        root_left, root_top, root_width, root_height = self.get_parent_window_screen_rect()
        anchor_left, anchor_top, _anchor_width, anchor_height = self.get_widget_screen_rect(self)
        prefer_up = anchor_top + anchor_height / 2 >= root_top + root_height * 0.6
        return self.calculate_dropdown_position(
            anchor_left,
            anchor_top,
            anchor_height,
            root_left,
            root_top,
            root_width,
            root_height,
            popup_width,
            content_height,
            item_height,
            prefer_up=prefer_up,
        )

    def get_widget_screen_rect(self, widget: tk.Widget) -> tuple[int, int, int, int]:
        """Return a widget rectangle in Tk's virtual desktop coordinate system."""
        widget.update_idletasks()
        return (
            widget.winfo_rootx(),
            widget.winfo_rooty(),
            max(1, widget.winfo_width()),
            max(1, widget.winfo_height()),
        )

    def get_parent_window_screen_rect(self) -> tuple[int, int, int, int]:
        """Return the owning Toplevel rectangle without assuming a primary monitor."""
        root = self.winfo_toplevel()
        root.update_idletasks()
        return (
            root.winfo_rootx(),
            root.winfo_rooty(),
            max(1, root.winfo_width()),
            max(1, root.winfo_height()),
        )

    def calculate_dropdown_position(
        self,
        anchor_left: int,
        anchor_top: int,
        anchor_height: int,
        parent_left: int,
        parent_top: int,
        parent_width: int,
        parent_height: int,
        popup_width: int,
        content_height: int,
        item_height: int,
        *,
        prefer_up: bool,
    ) -> tuple[int, int, int, int]:
        """Choose a drop-down or drop-up position relative to the anchor widget."""
        margin = 4
        parent_right = parent_left + parent_width
        parent_bottom = parent_top + parent_height
        popup_width = max(1, min(popup_width, max(1, parent_width - margin * 2)))

        anchor_bottom = anchor_top + anchor_height
        available_below = max(0, parent_bottom - anchor_bottom - margin)
        available_above = max(0, anchor_top - parent_top - margin)
        minimum_height = min(content_height, max(1, item_height))

        if prefer_up and available_above >= minimum_height:
            open_upward = True
            available_height = available_above
        elif content_height <= available_below:
            open_upward = False
            available_height = available_below
        elif content_height <= available_above:
            open_upward = True
            available_height = available_above
        else:
            open_upward = available_above > available_below
            available_height = max(available_above, available_below)

        popup_height = max(1, min(content_height, max(minimum_height, available_height)))
        popup_x = min(max(anchor_left, parent_left + margin), parent_right - popup_width - margin)
        popup_y = anchor_top - popup_height - margin if open_upward else anchor_bottom + margin
        popup_y = min(max(popup_y, parent_top + margin), parent_bottom - popup_height - margin)
        return int(popup_x), int(popup_y), popup_width, popup_height

    def _on_popup_escape(self, _event: tk.Event) -> str:
        self._close_popup()
        return "break"

    def _close_if_focus_lost(self) -> None:
        if self.popup is None or not self.popup.winfo_exists():
            return
        focused_widget = self.popup.focus_displayof()
        if focused_widget is None or focused_widget.winfo_toplevel() is not self.popup:
            self._close_popup()

    def _select(self, value: str) -> None:
        self.set_selected(value)
        self._close_popup(restore_focus=False)
        root = self.winfo_toplevel()
        root.focus_set()
        root.after_idle(self._apply_selection, value)

    def _apply_selection(self, value: str) -> None:
        self.command(value)
        self.winfo_toplevel().update_idletasks()

    def _close_popup(self, restore_focus: bool = True) -> None:
        if self.popup is not None and self.popup.winfo_exists():
            self.popup.destroy()
        self.popup = None
        if DarkDropdown._active_dropdown is self:
            DarkDropdown._active_dropdown = None
        if restore_focus:
            self.winfo_toplevel().after_idle(self.winfo_toplevel().focus_set)

    def _set_bg(self, color: str) -> None:
        self.label.configure(bg=color)
        self.chevron.configure(bg=color)

    def _label_for(self, selected: str) -> str:
        return next((label for value, label in self.options if value == selected), selected)


class DarkMenuToggle(tk.Frame):
    """Theme-controlled checkbox replacement for menu popovers on macOS."""

    def __init__(
        self,
        parent: tk.Widget,
        text: str,
        variable: tk.BooleanVar,
        command,
        *,
        colors: dict[str, str],
    ) -> None:
        super().__init__(parent, bg=colors["inactive"], highlightthickness=0, cursor="hand2")
        self.variable = variable
        self.command = command
        self.colors = colors
        self.hovered = False

        self.indicator = tk.Label(
            self,
            width=2,
            bg=colors["inactive"],
            fg=colors["text"],
            font=("Arial", 12, "bold"),
            anchor=tk.CENTER,
            cursor="hand2",
        )
        self.indicator.pack(side=tk.LEFT, padx=(10, 6), pady=8)
        self.label = tk.Label(
            self,
            text=text,
            bg=colors["inactive"],
            fg=colors["text"],
            font=("Arial", 11),
            anchor=tk.W,
            cursor="hand2",
        )
        self.label.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 14), pady=8)

        for widget in (self, self.indicator, self.label):
            widget.bind("<ButtonRelease-1>", self._toggle)
            widget.bind("<Enter>", self._on_enter)
            widget.bind("<Leave>", self._on_leave)

        self._render()

    def _toggle(self, _event: tk.Event | None = None) -> None:
        self.variable.set(not self.variable.get())
        self._render()
        self.command()

    def _on_enter(self, _event: tk.Event) -> None:
        self.hovered = True
        self._render()

    def _on_leave(self, _event: tk.Event) -> None:
        self.hovered = False
        self._render()

    def _render(self) -> None:
        selected = self.variable.get()
        if selected:
            background = self.colors["active"]
            foreground = self.colors["selected_text"]
        elif self.hovered:
            background = self.colors["hover"]
            foreground = self.colors["text"]
        else:
            background = self.colors["inactive"]
            foreground = self.colors["text"]

        self.configure(bg=background)
        self.indicator.configure(
            text="✓" if selected else "",
            bg=background,
            fg=foreground,
        )
        self.label.configure(bg=background, fg=foreground)


class SensorDataViewerApp:
    def __init__(self, initial_path: Path | None = None) -> None:
        self.root = tk.Tk()
        self.root.title("Sensor Data Viewer")
        self.root.geometry("1280x860")
        self.root.minsize(960, 720)

        self.theme = get_theme()
        self.bg = self.theme.app_background
        self.panel_bg = self.theme.panel_background
        self.panel_border = self.theme.border
        self.control_bg = self.theme.card_background
        self.plot_frame_color = self.theme.plot_frame
        self.button_bg = self.theme.button_background
        self.button_active = self.theme.button_active
        self.button_hover = self.theme.button_hover
        self.button_pressed = self.theme.button_pressed
        self.button_pressed_active = self.theme.button_active_pressed
        self.button_disabled = self.theme.button_disabled
        self.disabled_text = self.theme.button_disabled_text
        self.text = self.theme.text_primary
        self.muted = self.theme.text_secondary
        self.status_text = self.theme.status_text
        self.plot_night_color = self.theme.night_background
        self.plot_twilight_color = self.theme.twilight_background
        self.plot_day_color = self.theme.day_background
        self.default_location_timezone = "Europe/Berlin"
        self.temperature_color = self.theme.temperature
        self.temperature_median_color = self.theme.temperature_alt
        self.humidity_color = self.theme.humidity
        self.humidity_median_color = self.theme.humidity_alt
        self.humidity_alt_for_temperature_scale = self.theme.humidity_alt_for_temperature_scale
        self.button_colors = {
            "active": self.button_active,
            "inactive": self.button_bg,
            "hover": self.button_hover,
            "pressed": self.button_pressed,
            "pressed_selected": self.button_pressed_active,
            "disabled": self.button_disabled,
            "text": self.theme.button_text,
            "selected_text": self.theme.button_active_text,
            "disabled_text": self.disabled_text,
            "border": self.panel_border,
            "hover_border": self.theme.button_hover_border,
        }

        self.current_file: Path | None = None
        self.current_result: ParseResult | None = None
        self.all_records: list[SensorMeasurement] = []
        self.filtered_records: list[SensorMeasurement] = []
        self.records_frame = pd.DataFrame()
        self.summary_frames: dict[AggregationMode, pd.DataFrame] = {}
        self.aggregate_cache: dict[tuple[object, ...], list[dict[str, object]]] = {}
        self.dataset_version = 0
        self._plot_update_after_id: str | None = None
        self._plot_update_delay_ms = 50
        self.selected_date: date | None = None
        self.current_location: Location | None = None
        self.time_mode: TimeMode = "all"
        self.data_mode: DataMode = "both"
        self.temperature_display_mode: DisplayMode = "detailed"
        self.humidity_display_mode: DisplayMode = "same_as_temperature"
        self.aggregation_mode: AggregationMode = "day"
        self._last_sun_debug_message = ""

        self.status_var = tk.StringVar(value="Keine Datei geladen")
        self.use_temperature_colors_var = tk.BooleanVar(value=DEFAULT_USE_TEMPERATURE_COLORS)
        self.show_day_night_background_var = tk.BooleanVar(
            value=DEFAULT_SHOW_DAY_NIGHT_BACKGROUND
        )
        self.location_input_var = tk.StringVar()
        self.location_display_var = tk.StringVar(value="Standort: Fallback")
        self.window_label_var = tk.StringVar(value="Alle")
        self.time_range_chip_var = tk.StringVar(value="Keine Daten")
        self.temperature_chip_var = tk.StringVar(value="Temp Keine Daten")
        self.humidity_chip_var = tk.StringVar(value="Feuchte Keine Daten")
        self.mode_buttons: dict[TimeMode, DarkControlButton] = {}
        self.data_mode_buttons: dict[DataMode, DarkControlButton] = {}
        self.axis_limit_vars = {
            "temp_min": tk.StringVar(value="auto"),
            "temp_max": tk.StringVar(value="auto"),
            "humidity_min": tk.StringVar(value="auto"),
            "humidity_max": tk.StringVar(value="auto"),
        }
        self.axis_limit_entries: dict[str, tk.Entry] = {}
        self.location_entry: tk.Entry | None = None
        self.settings_window: tk.Toplevel | None = None
        self._settings_redraw_pending = False
        self.temperature_display_dropdown: DarkDropdown | None = None
        self.humidity_display_dropdown: DarkDropdown | None = None
        self.aggregation_dropdown: DarkDropdown | None = None
        self.chip_widgets: list[tk.Frame] = []
        self._control_layout: str | None = None
        self._bottom_layout: str | None = None

        self._configure_style()
        self._build_layout()
        self.update_plot()

        if initial_path is not None:
            csv_path = self._resolve_csv_path(initial_path)
            if csv_path is not None:
                self._load_csv(csv_path)
            else:
                self.status_var.set("no data found")

    def run(self) -> None:
        self.root.mainloop()

    def _configure_style(self) -> None:
        self.root.configure(bg=self.bg)

        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background=self.bg)
        style.configure("TopBar.TFrame", background=self.bg)
        style.configure("Plot.TFrame", background=self.bg)
        style.configure(
            "Status.TLabel",
            background=self.panel_bg,
            foreground=self.status_text,
            padding=(10, 7),
        )

    def _build_layout(self) -> None:
        self.top_bar = ttk.Frame(self.root, style="TopBar.TFrame")
        self.top_bar.pack(side=tk.TOP, fill=tk.X, padx=18, pady=(14, 8))

        open_button = DarkControlButton(
            self.top_bar,
            text="CSV öffnen",
            command=self._choose_csv,
            width=11,
            padx=10,
            pady=8,
            font=("Arial", 12),
            colors=self.button_colors,
        )
        open_button.pack(side=tk.LEFT)
        self.create_location_control()

        self.create_time_control_bar()

        self.plot_frame = ttk.Frame(self.root, style="Plot.TFrame")
        self.plot_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=18, pady=(6, 12))

        self.figure = Figure(figsize=(10, 5.2), dpi=100, facecolor=self.plot_frame_color)
        self.figure.subplots_adjust(left=0.095, right=0.905, bottom=0.15, top=0.96)
        self.axis_temperature = self.figure.add_subplot(111)
        self.axis_humidity = self.axis_temperature.twinx()

        self.canvas = FigureCanvasTkAgg(self.figure, master=self.plot_frame)
        self.canvas.get_tk_widget().pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        self.create_bottom_control_bar()

        self.status_label = ttk.Label(
            self.root,
            textvariable=self.status_var,
            style="Status.TLabel",
            anchor=tk.W,
        )
        self.status_label.pack(side=tk.BOTTOM, fill=tk.X)

    def create_location_control(self) -> None:
        location_frame = tk.Frame(self.top_bar, bg=self.bg)
        location_frame.pack(side=tk.RIGHT)

        tk.Label(
            location_frame,
            textvariable=self.location_display_var,
            bg=self.bg,
            fg=self.muted,
            font=("Arial", 10),
        ).pack(side=tk.LEFT, padx=(0, 10))

        self.location_entry = tk.Entry(
            location_frame,
            textvariable=self.location_input_var,
            width=22,
            bg=self.control_bg,
            fg=self.text,
            insertbackground=self.text,
            relief=tk.FLAT,
            borderwidth=0,
            highlightthickness=1,
            highlightbackground=self.panel_border,
            highlightcolor=self.button_active,
            font=("Arial", 11),
        )
        self.location_entry.pack(side=tk.LEFT, ipady=8, padx=(0, 8))
        self.location_entry.bind("<Return>", self._on_location_submitted)

        set_button = DarkControlButton(
            location_frame,
            text="Setzen",
            command=self.set_location,
            width=6,
            padx=8,
            pady=8,
            font=("Arial", 11),
            colors=self.button_colors,
        )
        set_button.pack(side=tk.LEFT)

        self.config_button = DarkControlButton(
            location_frame,
            text="⚙",
            command=self.open_settings_window,
            width=3,
            padx=7,
            pady=7,
            font=("Arial", 15),
            colors=self.button_colors,
        )
        self.config_button.pack(side=tk.LEFT, padx=(8, 0))

    def open_settings_window(self) -> None:
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self.settings_window.deiconify()
            self.settings_window.lift()
            self.settings_window.focus_set()
            return

        self.create_settings_window()

    def create_settings_window(self) -> None:
        window = tk.Toplevel(self.root)
        window.title("Einstellungen")
        window.configure(bg=self.bg)
        window.withdraw()
        window.geometry("460x390")
        window.minsize(420, 350)
        window.resizable(False, False)
        window.transient(self.root)
        window.protocol("WM_DELETE_WINDOW", self._close_settings_window)
        self.settings_window = window

        panel = tk.Frame(
            window,
            bg=self.panel_bg,
            highlightthickness=1,
            highlightbackground=self.panel_border,
        )
        panel.pack(fill=tk.BOTH, expand=True, padx=14, pady=14)
        tk.Label(
            panel,
            text="Anzeige",
            bg=self.panel_bg,
            fg=self.muted,
            font=("Arial", 11, "bold"),
            anchor=tk.W,
        ).pack(fill=tk.X, padx=12, pady=(12, 6))
        DarkMenuToggle(
            panel,
            "Temperaturfarben verwenden",
            self.use_temperature_colors_var,
            self.on_setting_changed,
            colors=self.button_colors,
        ).pack(fill=tk.X, padx=8, pady=(0, 4))
        DarkMenuToggle(
            panel,
            "Tag/Nacht-Hintergrund",
            self.show_day_night_background_var,
            self.on_setting_changed,
            colors=self.button_colors,
        ).pack(fill=tk.X, padx=8, pady=(0, 8))

        tk.Label(
            panel,
            text="Achsenskalierung",
            bg=self.panel_bg,
            fg=self.muted,
            font=("Arial", 11, "bold"),
            anchor=tk.W,
        ).pack(fill=tk.X, padx=12, pady=(10, 6))
        self._create_axis_limit_controls(panel)

        self.root.update_idletasks()
        window.update_idletasks()
        root_x = self.root.winfo_rootx()
        root_y = self.root.winfo_rooty()
        root_width = self.root.winfo_width()
        root_height = self.root.winfo_height()
        window_width = max(460, window.winfo_width())
        window_height = max(390, window.winfo_height())
        settings_x = root_x + max(0, (root_width - window_width) // 2)
        settings_y = root_y + max(0, (root_height - window_height) // 2)
        window.geometry(f"{window_width}x{window_height}+{settings_x}+{settings_y}")
        window.deiconify()
        window.lift()
        window.focus_set()

    def _close_settings_window(self) -> None:
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self.settings_window.destroy()
        self.settings_window = None
        self.axis_limit_entries.clear()

    def _create_axis_limit_controls(self, parent: tk.Widget) -> None:
        """Create the persistent axis-scale inputs inside the Settings window."""
        self.axis_limit_entries.clear()
        controls = tk.Frame(parent, bg=self.panel_bg)
        controls.pack(fill=tk.X, padx=12, pady=(0, 12))
        controls.columnconfigure(0, weight=1)
        controls.columnconfigure(1, weight=1)

        axis_controls = (
            ("Temp min", "temp_min"),
            ("Temp max", "temp_max"),
            ("Feuchte min", "humidity_min"),
            ("Feuchte max", "humidity_max"),
        )
        for index, (label, key) in enumerate(axis_controls):
            row, column = divmod(index, 2)
            pair = tk.Frame(controls, bg=self.panel_bg)
            pair.grid(row=row, column=column, sticky="ew", padx=(0, 12) if column == 0 else (12, 0), pady=(0, 8))
            tk.Label(
                pair,
                text=label,
                bg=self.panel_bg,
                fg=self.muted,
                font=("Arial", 10),
            ).pack(side=tk.LEFT, padx=(0, 8))
            entry = tk.Entry(
                pair,
                textvariable=self.axis_limit_vars[key],
                width=8,
                bg=self.control_bg,
                fg=self.text,
                insertbackground=self.text,
                disabledforeground=self.disabled_text,
                relief=tk.FLAT,
                borderwidth=0,
                highlightthickness=1,
                highlightbackground=self.panel_border,
                highlightcolor=self.button_active,
                justify=tk.CENTER,
                font=("Arial", 11),
            )
            entry.pack(side=tk.RIGHT, ipady=7)
            entry.bind("<KeyRelease>", self._on_axis_limit_changed)
            entry.bind("<Return>", self._on_axis_limit_changed)
            entry.bind("<FocusOut>", self._on_axis_limit_changed)
            self.axis_limit_entries[key] = entry

    def on_setting_changed(self) -> None:
        if self._settings_redraw_pending:
            return
        self._settings_redraw_pending = True
        self.root.after_idle(self._redraw_after_setting_change)

    def _redraw_after_setting_change(self) -> None:
        self._settings_redraw_pending = False
        self.schedule_plot_update()

    def create_time_control_bar(self) -> None:
        self.time_control_frame = tk.Frame(
            self.root,
            bg=self.panel_bg,
            highlightthickness=1,
            highlightbackground=self.panel_border,
            highlightcolor=self.panel_border,
        )
        self.time_control_frame.pack(side=tk.TOP, fill=tk.X, padx=18, pady=(8, 12))
        self.time_control_frame.columnconfigure(1, weight=1)

        self.left_frame = tk.Frame(self.time_control_frame, bg=self.panel_bg)
        self.left_frame.grid(row=0, column=0, sticky="w", padx=18, pady=18)

        segment_frame = tk.Frame(
            self.left_frame,
            bg=self.control_bg,
            highlightthickness=1,
            highlightbackground=self.panel_border,
        )
        segment_frame.pack(anchor="w")

        for column, (mode, label) in enumerate(TIME_MODES):
            segment_frame.columnconfigure(column, weight=1, uniform="time_segments")
            button = DarkControlButton(
                segment_frame,
                text=label,
                command=lambda selected_mode=mode: self.set_time_mode(selected_mode),
                width=7,
                padx=8,
                pady=9,
                font=("Arial", 12),
                colors=self.button_colors,
            )
            button.grid(row=0, column=column, sticky="nsew")
            self.mode_buttons[mode] = button

        self.center_frame = tk.Frame(self.time_control_frame, bg=self.panel_bg)
        self.center_frame.grid(row=0, column=1, sticky="nsew", padx=12, pady=18)
        self.center_frame.columnconfigure(1, weight=1)

        self.prev_button = self._create_roundish_button(
            self.center_frame,
            "←",
            lambda: self.shift_time_window(-1),
        )
        self.prev_button.grid(row=0, column=0, padx=(0, 12), pady=0)

        self.window_label = tk.Label(
            self.center_frame,
            textvariable=self.window_label_var,
            bg=self.panel_bg,
            fg=self.text,
            font=("Arial", 22, "bold"),
        )
        self.window_label.grid(row=0, column=1, sticky="ew", pady=0)

        self.next_button = self._create_roundish_button(
            self.center_frame,
            "→",
            lambda: self.shift_time_window(1),
        )
        self.next_button.grid(row=0, column=2, padx=(12, 0), pady=0)

        self.chips_frame = tk.Frame(self.time_control_frame, bg=self.panel_bg)
        self.chips_frame.grid(row=0, column=2, sticky="e", padx=18, pady=18)

        self.chip_widgets = [
            self._create_chip(self.chips_frame, "◷", self.time_range_chip_var),
            self._create_chip(self.chips_frame, "♨", self.temperature_chip_var),
            self._create_chip(self.chips_frame, "♢", self.humidity_chip_var),
        ]
        self._layout_chips(compact=False)
        self.time_control_frame.bind("<Configure>", self._update_time_control_layout)

        self.update_time_display()

    def create_bottom_control_bar(self) -> None:
        self.bottom_control_frame = tk.Frame(
            self.root,
            bg=self.panel_bg,
            highlightthickness=1,
            highlightbackground=self.panel_border,
            highlightcolor=self.panel_border,
        )
        self.bottom_control_frame.pack(side=tk.TOP, fill=tk.X, padx=18, pady=(0, 12))
        self.bottom_control_frame.columnconfigure(1, weight=1)

        self.bottom_title_label = tk.Label(
            self.bottom_control_frame,
            text="Darstellungsoptionen",
            bg=self.panel_bg,
            fg=self.muted,
            font=("Arial", 10, "bold"),
            anchor=tk.W,
        )

        self.data_mode_frame = tk.Frame(
            self.bottom_control_frame,
            bg=self.control_bg,
            highlightthickness=1,
            highlightbackground=self.panel_border,
        )
        self.data_mode_frame.grid(row=0, column=0, sticky="w", padx=18, pady=16)

        for column, (mode, label) in enumerate(DATA_MODES):
            self.data_mode_frame.columnconfigure(column, weight=1, uniform="data_segments")
            button = DarkControlButton(
                self.data_mode_frame,
                text=label,
                command=lambda selected_mode=mode: self.set_data_mode(selected_mode),
                width=11,
                padx=8,
                pady=9,
                font=("Arial", 12),
                colors=self.button_colors,
            )
            button.grid(row=0, column=column, sticky="nsew")
            self.data_mode_buttons[mode] = button

        self.display_controls_frame = tk.Frame(self.bottom_control_frame, bg=self.panel_bg)
        tk.Label(
            self.display_controls_frame,
            text="Temp:",
            bg=self.panel_bg,
            fg=self.muted,
            font=("Arial", 10),
        ).pack(side=tk.LEFT, padx=(0, 6))
        self.temperature_display_dropdown = DarkDropdown(
            self.display_controls_frame,
            DISPLAY_MODES,
            self.temperature_display_mode,
            self.set_temperature_display_mode,
            colors=self.button_colors,
            width=11,
        )
        self.temperature_display_dropdown.pack(side=tk.LEFT)
        tk.Label(
            self.display_controls_frame,
            text="Feuchte:",
            bg=self.panel_bg,
            fg=self.muted,
            font=("Arial", 10),
        ).pack(side=tk.LEFT, padx=(14, 6))
        self.humidity_display_dropdown = DarkDropdown(
            self.display_controls_frame,
            HUMIDITY_DISPLAY_MODES,
            self.humidity_display_mode,
            self.set_humidity_display_mode,
            colors=self.button_colors,
            width=16,
        )
        self.humidity_display_dropdown.pack(side=tk.LEFT)
        self.display_controls_frame.grid(row=0, column=1, sticky="w", padx=(0, 18), pady=16)

        self.aggregation_dropdown = DarkDropdown(
            self.bottom_control_frame,
            (("day", "Tag"),),
            self.aggregation_mode,
            self.set_aggregation_mode,
            colors=self.button_colors,
            width=9,
        )
        self.aggregation_dropdown.grid(row=0, column=2, sticky="w", padx=(0, 18), pady=16)

        self._style_data_mode_buttons()
        self._sync_aggregation_mode_availability()
        self.bottom_control_frame.bind("<Configure>", self._update_bottom_control_layout)
        self._update_bottom_control_layout()

    def _update_time_control_layout(self, event: tk.Event | None = None) -> None:
        width = event.width if event is not None else self.time_control_frame.winfo_width()
        if width < 760:
            layout = "narrow"
        elif width < 1080:
            layout = "compact"
        else:
            layout = "wide"

        if layout == self._control_layout:
            return
        self._control_layout = layout

        for widget in (self.left_frame, self.center_frame, self.chips_frame):
            widget.grid_forget()

        for column in range(3):
            self.time_control_frame.columnconfigure(column, weight=0)
        for row in range(3):
            self.time_control_frame.rowconfigure(row, weight=0)

        if layout == "wide":
            self.time_control_frame.columnconfigure(1, weight=1)
            self.left_frame.grid(row=0, column=0, sticky="w", padx=18, pady=18)
            self.center_frame.grid(row=0, column=1, sticky="ew", padx=12, pady=18)
            self.chips_frame.grid(row=0, column=2, sticky="e", padx=18, pady=18)
            self._layout_chips(compact=False)
        elif layout == "compact":
            self.time_control_frame.columnconfigure(1, weight=1)
            self.left_frame.grid(row=0, column=0, sticky="w", padx=16, pady=(16, 8))
            self.center_frame.grid(row=0, column=1, sticky="ew", padx=12, pady=(16, 8))
            self.chips_frame.grid(row=1, column=0, columnspan=2, sticky="ew", padx=16, pady=(0, 14))
            self._layout_chips(compact=False)
        else:
            self.time_control_frame.columnconfigure(0, weight=1)
            self.left_frame.grid(row=0, column=0, sticky="w", padx=14, pady=(14, 8))
            self.center_frame.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 8))
            self.chips_frame.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 14))
            self._layout_chips(compact=True)

    def _update_bottom_control_layout(self, event: tk.Event | None = None) -> None:
        width = event.width if event is not None else self.bottom_control_frame.winfo_width()
        layout = "compact" if width < 1100 else "wide"

        if layout == self._bottom_layout:
            return
        self._bottom_layout = layout

        self.bottom_title_label.grid_forget()
        self.data_mode_frame.grid_forget()
        self.display_controls_frame.grid_forget()
        if self.aggregation_dropdown is not None:
            self.aggregation_dropdown.grid_forget()
        for column in range(3):
            self.bottom_control_frame.columnconfigure(column, weight=0)
        for row in range(3):
            self.bottom_control_frame.rowconfigure(row, weight=0)

        if layout == "wide":
            self.bottom_control_frame.columnconfigure(1, weight=1)
            self.bottom_title_label.grid(row=0, column=0, columnspan=3, sticky="w", padx=18, pady=(12, 4))
            self.data_mode_frame.grid(row=1, column=0, sticky="w", padx=18, pady=(0, 14))
            self.display_controls_frame.grid(row=1, column=1, sticky="w", padx=(0, 18), pady=(0, 14))
            if self._should_show_aggregation_dropdown() and self.aggregation_dropdown is not None:
                self.aggregation_dropdown.grid(row=1, column=2, sticky="w", padx=(0, 18), pady=(0, 14))
        else:
            self.bottom_control_frame.columnconfigure(0, weight=1)
            self.bottom_title_label.grid(row=0, column=0, columnspan=2, sticky="w", padx=16, pady=(12, 4))
            self.data_mode_frame.grid(row=1, column=0, columnspan=2, sticky="w", padx=16, pady=(0, 8))
            self.display_controls_frame.grid(row=2, column=0, sticky="w", padx=16, pady=(0, 14))
            if self._should_show_aggregation_dropdown() and self.aggregation_dropdown is not None:
                self.aggregation_dropdown.grid(row=2, column=1, sticky="w", padx=(0, 16), pady=(0, 14))

    def _layout_chips(self, compact: bool) -> None:
        for chip in self.chip_widgets:
            chip.grid_forget()

        for column in range(3):
            self.chips_frame.columnconfigure(column, weight=0)

        if compact:
            self.chips_frame.columnconfigure(0, weight=1)
            for row, chip in enumerate(self.chip_widgets):
                chip.grid(row=row, column=0, sticky="ew", padx=0, pady=(0, 6))
        else:
            for column, chip in enumerate(self.chip_widgets):
                self.chips_frame.columnconfigure(column, weight=1)
                chip.grid(row=0, column=column, sticky="ew", padx=(0, 8 if column < 2 else 0))

    def set_time_mode(self, mode: TimeMode) -> None:
        self.time_mode = mode
        self._sync_display_mode_availability()
        self._sync_aggregation_mode_availability()
        self._bottom_layout = None
        self._update_bottom_control_layout()
        self.update_time_display()
        self.update_info_chips()
        self.schedule_plot_update()

    def set_data_mode(self, mode: DataMode) -> None:
        self.data_mode = mode
        self._style_data_mode_buttons()
        self.schedule_plot_update()

    def set_temperature_display_mode(self, mode: DisplayMode) -> None:
        if mode not in {value for value, _label in self._available_temperature_display_modes()}:
            return
        self.temperature_display_mode = mode
        if self.temperature_display_dropdown is not None:
            self.temperature_display_dropdown.set_selected(mode)
        self._sync_aggregation_mode_availability()
        self._bottom_layout = None
        self._update_bottom_control_layout()
        self.schedule_plot_update()

    def set_humidity_display_mode(self, mode: DisplayMode) -> None:
        if mode not in {value for value, _label in self._available_humidity_display_modes()}:
            return
        self.humidity_display_mode = mode
        if self.humidity_display_dropdown is not None:
            self.humidity_display_dropdown.set_selected(mode)
        self._sync_aggregation_mode_availability()
        self._bottom_layout = None
        self._update_bottom_control_layout()
        self.schedule_plot_update()

    def _effective_humidity_display_mode(self) -> DisplayMode:
        if self.humidity_display_mode == "same_as_temperature":
            return self.temperature_display_mode
        return self.humidity_display_mode

    def _active_display_modes(self) -> set[DisplayMode]:
        modes: set[DisplayMode] = set()
        if self.data_mode in {"temperature", "both"}:
            modes.add(self.temperature_display_mode)
        if self.data_mode in {"humidity", "both"}:
            modes.add(self._effective_humidity_display_mode())
        return modes or {self.temperature_display_mode}

    def set_aggregation_mode(self, mode: AggregationMode) -> None:
        if mode not in {value for value, _label in self._available_aggregation_modes()}:
            return
        self.aggregation_mode = mode
        if self.aggregation_dropdown is not None:
            self.aggregation_dropdown.set_selected(mode)
        self.schedule_plot_update()

    def _on_axis_limit_changed(self, _event: tk.Event | None = None) -> None:
        self.schedule_plot_update()

    def shift_time_window(self, direction: int) -> None:
        adjacent_window = self.get_adjacent_time_window(direction)
        if (
            self.selected_date is None
            or adjacent_window is None
            or not self.time_window_has_data(*adjacent_window)
        ):
            return

        self.selected_date = self._shift_anchor_date(self.selected_date, direction)
        self.update_time_display()
        self.update_info_chips()
        self.schedule_plot_update()

    def _shift_anchor_date(self, value: date, direction: int) -> date:
        if self.time_mode == "day":
            return value + timedelta(days=direction)
        if self.time_mode == "week":
            return value + timedelta(weeks=direction)
        if self.time_mode == "month":
            return self._shift_month(value, direction)
        if self.time_mode == "year":
            return self._shift_year(value, direction)
        return value

    def _time_window_for_date(
        self,
        anchor_date: date,
    ) -> tuple[datetime, datetime] | None:
        if self.time_mode == "day":
            start_date = anchor_date
            end_date = start_date + timedelta(days=1)
        elif self.time_mode == "week":
            start_date = anchor_date - timedelta(days=anchor_date.weekday())
            end_date = start_date + timedelta(days=7)
        elif self.time_mode == "month":
            start_date = anchor_date.replace(day=1)
            end_date = self._shift_month(start_date, 1)
        elif self.time_mode == "year":
            start_date = anchor_date.replace(month=1, day=1)
            end_date = start_date.replace(year=start_date.year + 1)
        else:
            return None

        return datetime.combine(start_date, time.min), datetime.combine(end_date, time.min)

    def get_current_time_window(self) -> tuple[datetime | None, datetime | None]:
        if self.time_mode == "all" or self.selected_date is None:
            return None, None

        return self._time_window_for_date(self.selected_date)

    def get_adjacent_time_window(self, direction: int) -> tuple[datetime, datetime] | None:
        if self.time_mode == "all" or self.selected_date is None or direction not in {-1, 1}:
            return None
        return self._time_window_for_date(self._shift_anchor_date(self.selected_date, direction))

    def time_window_has_data(self, start: datetime, end: datetime) -> bool:
        if self.records_frame.empty:
            return False
        end_inclusive = pd.Timestamp(end) - pd.Timedelta(nanoseconds=1)
        return not self.records_frame.loc[pd.Timestamp(start):end_inclusive].empty

    def update_time_display(self) -> None:
        self._sync_display_mode_availability()
        self._sync_aggregation_mode_availability()
        self._style_mode_buttons()
        self.update_navigation_button_states()

        if self.time_mode == "all":
            self.window_label_var.set("Alle")
            return

        if self.selected_date is None:
            self.window_label_var.set("Keine Daten")
            return

        if self.time_mode == "day":
            self.window_label_var.set(self.selected_date.strftime("%d.%m.%Y"))
        elif self.time_mode == "week":
            self.window_label_var.set(f"KW {self.selected_date.isocalendar().week:02d}")
        elif self.time_mode == "month":
            self.window_label_var.set(f"{GERMAN_MONTHS[self.selected_date.month]} {self.selected_date.year}")
        elif self.time_mode == "year":
            self.window_label_var.set(str(self.selected_date.year))

    def update_info_chips(self) -> None:
        records = self._filtered_records()
        self.filtered_records = records
        self.time_range_chip_var.set(self._format_time_range_chip())

        if not records:
            self.temperature_chip_var.set("Temp Keine Daten")
            self.humidity_chip_var.set("Feuchte Keine Daten")
            return

        temperatures = [record.temperature_c for record in records if record.temperature_c is not None]
        humidities = [record.humidity_percent for record in records if record.humidity_percent is not None]

        self.temperature_chip_var.set(self._format_min_max_chip("Temp", temperatures, "°C", decimals=1))
        self.humidity_chip_var.set(self._format_min_max_chip("Feuchte", humidities, "%", decimals=0))

    def update_plot(self) -> None:
        self.update_info_chips()
        self._plot_records(self.filtered_records)

    def schedule_plot_update(self, delay_ms: int | None = None) -> None:
        """Coalesce rapid UI changes into one inexpensive deferred redraw."""
        if self._plot_update_after_id is not None:
            try:
                self.root.after_cancel(self._plot_update_after_id)
            except tk.TclError:
                pass

        delay = self._plot_update_delay_ms if delay_ms is None else delay_ms
        self._plot_update_after_id = self.root.after(delay, self._run_scheduled_plot_update)

    def _run_scheduled_plot_update(self) -> None:
        self._plot_update_after_id = None
        self.update_plot()

    def _on_location_submitted(self, _event: tk.Event | None = None) -> str:
        self.set_location()
        return "break"

    def set_location(self) -> None:
        text = self.location_input_var.get()
        try:
            location = self.resolve_location(text)
        except ValueError as exc:
            if self.location_entry is not None:
                self.location_entry.configure(
                    highlightbackground=self.theme.error,
                    highlightcolor=self.theme.error,
                )
            self.status_var.set(f"Ungültiger Standort: {exc}")
            messagebox.showerror("Standort konnte nicht gesetzt werden", str(exc))
            return

        self.current_location = location
        self.location_display_var.set(f"Standort: {location.name}")
        if self.location_entry is not None:
            self.location_entry.configure(
                highlightbackground=self.panel_border,
                highlightcolor=self.button_active,
            )
        debug_date = self._sun_debug_date()
        windows = self.get_sun_windows(debug_date, location)
        self.status_var.set(self._format_sun_debug(debug_date, location, windows))
        self._log_sun_debug(debug_date, location, windows)
        self.schedule_plot_update()

    def parse_location_input(self, text: str) -> Location | None:
        """Parse a latitude/longitude pair while leaving place names for resolution."""
        match = COORDINATE_PATTERN.fullmatch(text)
        if match is None:
            return None

        latitude = float(match.group(1).replace(",", "."))
        longitude = float(match.group(2).replace(",", "."))
        if not -90 <= latitude <= 90:
            raise ValueError("Der Breitengrad muss zwischen -90 und 90 liegen.")
        if not -180 <= longitude <= 180:
            raise ValueError("Der Längengrad muss zwischen -180 und 180 liegen.")

        return Location(
            name=f"{latitude:.4f}, {longitude:.4f}",
            latitude=latitude,
            longitude=longitude,
            timezone=self.default_location_timezone,
        )

    def resolve_location(self, text: str) -> Location:
        """Resolve direct coordinates or an entry in the offline location table."""
        cleaned = " ".join(text.strip().split())
        if not cleaned:
            raise ValueError("Bitte Koordinaten oder einen Ortsnamen eingeben.")

        coordinates = self.parse_location_input(cleaned)
        if coordinates is not None:
            return coordinates

        location = KNOWN_LOCATIONS.get(cleaned.casefold())
        if location is not None:
            return location

        supported_locations = "Berlin, Hamburg, München, London, Tokyo oder New York"
        raise ValueError(
            "Ort nicht bekannt. Unterstützt werden aktuell "
            f"{supported_locations}; alternativ Koordinaten wie 52.5200, 13.4050 verwenden."
        )

    def _choose_csv(self) -> None:
        filename = filedialog.askopenfilename(
            title="CSV öffnen",
            filetypes=(("CSV-Dateien", "*.csv"), ("Alle Dateien", "*.*")),
        )
        if not filename:
            return
        self._load_csv(Path(filename))

    def _load_csv(self, path: Path) -> None:
        try:
            result = load_sensor_csv(path)
        except Exception as exc:
            messagebox.showerror("CSV konnte nicht geladen werden", str(exc))
            self.status_var.set(f"Fehler beim Laden: {path.name}")
            return

        self.current_file = path
        self.current_result = result
        self.all_records = sorted(result.records, key=lambda record: record.timestamp)
        self.records_frame = self._build_records_frame(self.all_records)
        self.dataset_version += 1
        self.aggregate_cache.clear()
        self.summary_frames = self._build_summary_frames()
        self.filtered_records = self.all_records
        self.selected_date = self._initial_selected_date(self.all_records)

        self.update_time_display()
        self.schedule_plot_update(delay_ms=0)
        self.status_var.set(self._format_status(path, result))

    def _build_records_frame(self, records: list[SensorMeasurement]) -> pd.DataFrame:
        frame = pd.DataFrame(
            {
                "timestamp": [record.timestamp for record in records],
                "temperature_c": [record.temperature_c for record in records],
                "humidity_percent": [record.humidity_percent for record in records],
                "record": records,
            }
        )
        if frame.empty:
            frame.index = pd.DatetimeIndex([], name="timestamp")
            return frame

        frame["timestamp"] = pd.to_datetime(frame["timestamp"])
        return frame.set_index("timestamp", drop=False).sort_index()

    def _build_summary_frames(self) -> dict[AggregationMode, pd.DataFrame]:
        if self.records_frame.empty:
            return {}

        source = self.records_frame[["temperature_c", "humidity_percent", "record"]]
        index = self.records_frame.index
        buckets: dict[AggregationMode, pd.DatetimeIndex] = {
            "day": index.normalize(),
            "week": index.normalize() - pd.to_timedelta(index.weekday, unit="D"),
            "month": index.to_period("M").to_timestamp(),
        }
        summaries: dict[AggregationMode, pd.DataFrame] = {}
        for mode, bucket in buckets.items():
            summary = (
                source.assign(bucket=bucket)
                .groupby("bucket", sort=True)
                .agg(
                    temperature_min=("temperature_c", "min"),
                    temperature_max=("temperature_c", "max"),
                    temperature_mean=("temperature_c", "mean"),
                    temperature_median=("temperature_c", "median"),
                    temperature_p50=("temperature_c", "median"),
                    temperature_p10=("temperature_c", lambda values: values.quantile(0.10)),
                    temperature_p90=("temperature_c", lambda values: values.quantile(0.90)),
                    humidity_min=("humidity_percent", "min"),
                    humidity_max=("humidity_percent", "max"),
                    humidity_mean=("humidity_percent", "mean"),
                    humidity_median=("humidity_percent", "median"),
                    humidity_p50=("humidity_percent", "median"),
                    humidity_p10=("humidity_percent", lambda values: values.quantile(0.10)),
                    humidity_p90=("humidity_percent", lambda values: values.quantile(0.90)),
                    count=("record", "count"),
                )
            )
            summaries[mode] = summary
        return summaries

    def _plot_records(self, records: list[SensorMeasurement]) -> None:
        self._reset_plot_axes()
        self._style_axes()
        self._configure_value_axes()

        if records:
            # Set the datetime transform before deriving screen-relative marker sizes.
            self._apply_x_limits(records)
            temperature_mode = self.temperature_display_mode
            humidity_mode = self._effective_humidity_display_mode()
            active_modes = self._active_display_modes()
            aggregates = (
                self._aggregates_for_current_mode(records)
                if any(mode != "detailed" for mode in active_modes)
                else None
            )

            if self.data_mode in {"temperature", "both"}:
                self._plot_temperature_display(temperature_mode, records, aggregates)
            if self.data_mode in {"humidity", "both"}:
                self._plot_humidity_display(humidity_mode, records, aggregates)

            self._apply_axis_limits()
            self._configure_x_axis_for_display()
            self._add_day_night_background_for_records(records)
        else:
            self.axis_temperature.text(
                0.5,
                0.5,
                "Keine Daten",
                transform=self.axis_temperature.transAxes,
                ha="center",
                va="center",
                color=self.muted,
                fontsize=16,
            )

        self.canvas.draw_idle()

    def _uses_temperature_colors(self) -> bool:
        return self.use_temperature_colors_var.get()

    def _humidity_plot_color(self, *, alternate: bool = False) -> str:
        if self._uses_temperature_colors():
            return self.humidity_alt_for_temperature_scale
        return self.humidity_median_color if alternate else self.humidity_color

    def _temperature_color(self, value: float) -> str:
        return temperature_to_color(value, self.theme.temperature_scale)

    def plot_colored_line(
        self,
        axis,
        timestamps: list[datetime],
        values: list[float | None],
        *,
        linewidth: float,
        markersize: float,
        linestyle: str = "-",
    ) -> None:
        """Plot a temperature line with color-interpolated segments and points."""
        segments: list[list[tuple[float, float]]] = []
        segment_colors: list[str] = []
        point_times: list[datetime] = []
        point_values: list[float] = []
        previous: tuple[datetime, float] | None = None

        for timestamp, value in zip(timestamps, values):
            if value is None or not math.isfinite(value):
                previous = None
                continue

            point_times.append(timestamp)
            point_values.append(value)
            if previous is not None:
                previous_time, previous_value = previous
                segments.append(
                    [
                        (date2num(previous_time), previous_value),
                        (date2num(timestamp), value),
                    ]
                )
                segment_colors.append(self._temperature_color((previous_value + value) / 2))
            previous = (timestamp, value)

        if segments:
            axis.add_collection(
                LineCollection(
                    segments,
                    colors=segment_colors,
                    linewidths=linewidth,
                    linestyles=linestyle,
                    zorder=2,
                )
            )
        if point_times:
            axis.scatter(
                point_times,
                point_values,
                c=[self._temperature_color(value) for value in point_values],
                s=markersize ** 2,
                linewidths=0,
                zorder=3,
            )

    def plot_gradient_range_bars(
        self,
        axis,
        points: list[tuple[datetime, float, float]],
        width_days: float,
        *,
        alpha: float = 1.0,
    ) -> None:
        """Draw Min/Max bars from scale-colored temperature segments."""
        patches: list[Rectangle] = []
        colors: list[str] = []
        single_positions: list[datetime] = []
        single_values: list[float] = []
        single_colors: list[str] = []
        if len(points) <= 24:
            segment_count = 50
        elif len(points) <= 90:
            segment_count = 25
        else:
            segment_count = 15

        for position, minimum, maximum in points:
            x_position = date2num(position)
            if minimum == maximum:
                single_positions.append(position)
                single_values.append(minimum)
                single_colors.append(self._temperature_color(minimum))
                continue

            segment_height = (maximum - minimum) / segment_count
            for index in range(segment_count):
                segment_start = minimum + index * segment_height
                segment_end = segment_start + segment_height
                segment_temperature = (segment_start + segment_end) / 2
                patches.append(
                    Rectangle(
                        (x_position - width_days / 2, segment_start),
                        width_days,
                        segment_height,
                    )
                )
                colors.append(self._temperature_color(segment_temperature))

        if patches:
            axis.add_collection(
                PatchCollection(
                    patches,
                    facecolor=colors,
                    edgecolor="none",
                    linewidth=0,
                    alpha=alpha,
                    zorder=2,
                )
            )
        if single_positions:
            axis.scatter(
                single_positions,
                single_values,
                c=single_colors,
                marker="s",
                s=width_days * 600,
                linewidths=0,
                alpha=alpha,
                zorder=3,
            )

    def _plot_temperature_display(
        self,
        mode: DisplayMode,
        records: list[SensorMeasurement],
        aggregates: list[dict[str, object]] | None,
    ) -> None:
        if mode == "detailed":
            self._plot_temperature_detailed(records)
            return
        assert aggregates is not None
        if mode == "minmax":
            self._plot_temperature_range(aggregates, "temperature_min", "temperature_max")
        elif mode == "average":
            self._plot_temperature_series(aggregates, "temperature_mean")
        elif mode == "percentile":
            self._plot_temperature_range(
                aggregates,
                "temperature_p10",
                "temperature_p90",
                median_key="temperature_median",
                alpha=self.theme.percentile_band_alpha,
                width_scale=0.9,
            )
        elif mode == "minmax_median":
            self._plot_temperature_minmax_median(aggregates)

    def _plot_humidity_display(
        self,
        mode: DisplayMode,
        records: list[SensorMeasurement],
        aggregates: list[dict[str, object]] | None,
    ) -> None:
        if mode == "detailed":
            self._plot_humidity_detailed(records)
            return
        assert aggregates is not None
        if mode == "minmax":
            self._plot_humidity_range(aggregates, "humidity_min", "humidity_max")
        elif mode == "average":
            self._plot_humidity_series(aggregates, "humidity_mean")
        elif mode == "percentile":
            self._plot_humidity_range(
                aggregates,
                "humidity_p10",
                "humidity_p90",
                median_key="humidity_median",
                alpha=self.theme.percentile_band_alpha,
                width_scale=0.9,
            )
        elif mode == "minmax_median":
            self._plot_humidity_minmax_median(aggregates)

    def _plot_temperature_detailed(self, records: list[SensorMeasurement]) -> None:
        frame = self._detail_frame_for_plot(records)
        timestamps = [self._to_location_datetime(timestamp) for timestamp in frame.index]
        values = frame["temperature_c"].tolist()
        if self._uses_temperature_colors():
            self.plot_colored_line(
                self.axis_temperature,
                timestamps,
                values,
                linewidth=1.4,
                markersize=3,
            )
        else:
            self.axis_temperature.plot(
                timestamps,
                values,
                color=self.temperature_color,
                linewidth=1.4,
                marker=".",
                markersize=3,
            )

    def _plot_humidity_detailed(self, records: list[SensorMeasurement]) -> None:
        frame = self._detail_frame_for_plot(records)
        timestamps = [self._to_location_datetime(timestamp) for timestamp in frame.index]
        self.axis_humidity.plot(
            timestamps,
            frame["humidity_percent"].tolist(),
            color=self._humidity_plot_color(),
            linewidth=1.4,
            marker=".",
            markersize=3,
        )

    def _plot_temperature_series(
        self,
        aggregates: list[dict[str, object]],
        value_key: str,
        *,
        alternate: bool = False,
        linestyle: str = "-",
    ) -> None:
        dates = [self._to_location_datetime(item["position"]) for item in aggregates]
        values = [item[value_key] for item in aggregates]
        if self._uses_temperature_colors():
            self.plot_colored_line(
                self.axis_temperature,
                dates,
                values,
                linewidth=1.4 if alternate else 1.6,
                markersize=4,
                linestyle=linestyle,
            )
            return
        self.axis_temperature.plot(
            dates,
            values,
            color=self.temperature_median_color if alternate else self.temperature_color,
            linewidth=1.4 if alternate else 1.6,
            marker=".",
            markersize=4,
            linestyle=linestyle,
        )

    def _plot_humidity_series(
        self,
        aggregates: list[dict[str, object]],
        value_key: str,
        *,
        alternate: bool = False,
        linestyle: str = "-",
    ) -> None:
        self.axis_humidity.plot(
            [self._to_location_datetime(item["position"]) for item in aggregates],
            [item[value_key] for item in aggregates],
            color=self._humidity_plot_color(alternate=alternate),
            linewidth=1.4 if alternate else 1.6,
            marker=".",
            markersize=4,
            linestyle=linestyle,
        )

    def _plot_temperature_range(
        self,
        aggregates: list[dict[str, object]],
        low_key: str,
        high_key: str,
        *,
        median_key: str | None = None,
        alpha: float = 0.95,
        width_scale: float = 1.0,
    ) -> None:
        geometry = self._range_bar_geometry(aggregates)
        points = [
            (
                self._to_location_datetime(item["position"]) + geometry["temperature_offset"],
                item[low_key],
                item[high_key],
            )
            for item in aggregates
            if item[low_key] is not None and item[high_key] is not None
        ]
        if self._uses_temperature_colors():
            self.plot_gradient_range_bars(
                self.axis_temperature,
                points,
                geometry["bar_width_days"] * width_scale,
                alpha=alpha,
            )
        else:
            self._plot_range_bars(
                self.axis_temperature,
                points,
                self.temperature_color,
                geometry["bar_width_days"] * width_scale,
                alpha=alpha,
            )
        if median_key is not None:
            self._plot_range_medians(
                self.axis_temperature,
                aggregates,
                median_key,
                geometry["temperature_offset"],
                self.temperature_color,
                geometry["bar_width_days"] * width_scale,
                temperature_colored=self._uses_temperature_colors(),
            )

    def _plot_humidity_range(
        self,
        aggregates: list[dict[str, object]],
        low_key: str,
        high_key: str,
        *,
        median_key: str | None = None,
        alpha: float = 0.95,
        width_scale: float = 1.0,
    ) -> None:
        geometry = self._range_bar_geometry(aggregates)
        points = [
            (
                self._to_location_datetime(item["position"]) + geometry["humidity_offset"],
                item[low_key],
                item[high_key],
            )
            for item in aggregates
            if item[low_key] is not None and item[high_key] is not None
        ]
        color = self._humidity_plot_color()
        self._plot_range_bars(
            self.axis_humidity,
            points,
            color,
            geometry["bar_width_days"] * width_scale,
            alpha=alpha,
        )
        if median_key is not None:
            self._plot_range_medians(
                self.axis_humidity,
                aggregates,
                median_key,
                geometry["humidity_offset"],
                color,
                geometry["bar_width_days"] * width_scale,
            )

    def _plot_temperature_minmax_median(self, aggregates: list[dict[str, object]]) -> None:
        """Draw the typical range first, then extrema markers and the median point."""
        geometry = self._range_bar_geometry(aggregates)
        bar_width = geometry["bar_width_days"] * 0.9
        self._plot_temperature_range(
            aggregates,
            "temperature_p10",
            "temperature_p90",
            alpha=self.theme.percentile_band_alpha,
            width_scale=0.9,
        )
        self._plot_range_extrema_markers(
            self.axis_temperature,
            aggregates,
            "temperature_min",
            "temperature_max",
            geometry["temperature_offset"],
            bar_width,
            self.temperature_color,
            temperature_colored=self._uses_temperature_colors(),
        )
        self._plot_range_medians(
            self.axis_temperature,
            aggregates,
            "temperature_median",
            geometry["temperature_offset"],
            self.temperature_color,
            bar_width,
            temperature_colored=self._uses_temperature_colors(),
        )

    def _plot_humidity_minmax_median(self, aggregates: list[dict[str, object]]) -> None:
        """Draw the humidity P10/P90 band with extrema strokes and a median point."""
        geometry = self._range_bar_geometry(aggregates)
        bar_width = geometry["bar_width_days"] * 0.9
        color = self._humidity_plot_color()
        self._plot_humidity_range(
            aggregates,
            "humidity_p10",
            "humidity_p90",
            alpha=self.theme.percentile_band_alpha,
            width_scale=0.9,
        )
        self._plot_range_extrema_markers(
            self.axis_humidity,
            aggregates,
            "humidity_min",
            "humidity_max",
            geometry["humidity_offset"],
            bar_width,
            color,
        )
        self._plot_range_medians(
            self.axis_humidity,
            aggregates,
            "humidity_median",
            geometry["humidity_offset"],
            color,
            bar_width,
        )

    def _plot_range_extrema_markers(
        self,
        axis,
        aggregates: list[dict[str, object]],
        minimum_key: str,
        maximum_key: str,
        offset: timedelta,
        bar_width_days: float,
        color: str,
        *,
        temperature_colored: bool = False,
    ) -> None:
        """Add compact horizontal minimum and maximum strokes outside a range band."""
        segments: list[list[tuple[float, float]]] = []
        colors: list[str] = []
        half_marker_width = bar_width_days * 0.62

        for item in aggregates:
            minimum = item[minimum_key]
            maximum = item[maximum_key]
            if minimum is None or maximum is None:
                continue

            x_position = date2num(self._to_location_datetime(item["position"]) + offset)
            for value in (float(minimum), float(maximum)):
                segments.append(
                    [
                        (x_position - half_marker_width, value),
                        (x_position + half_marker_width, value),
                    ]
                )
                colors.append(self._temperature_color(value) if temperature_colored else color)

        if segments:
            axis.add_collection(
                LineCollection(
                    segments,
                    colors=colors,
                    linewidths=1.9,
                    capstyle="round",
                    zorder=3,
                )
            )

    def _plot_range_medians(
        self,
        axis,
        aggregates: list[dict[str, object]],
        median_key: str,
        offset: timedelta,
        color: str,
        bar_width_days: float,
        *,
        temperature_colored: bool = False,
    ) -> None:
        points = [
            (self._to_location_datetime(item["position"]) + offset, item[median_key])
            for item in aggregates
            if item[median_key] is not None
        ]
        if not points:
            return
        face_colors = (
            [self._temperature_color(value) for _position, value in points]
            if temperature_colored
            else [color] * len(points)
        )
        axis.scatter(
            [position for position, _value in points],
            [value for _position, value in points],
            c=face_colors,
            marker=self.theme.percentile_median_marker,
            s=self.bar_width_to_marker_size(axis, bar_width_days),
            edgecolors=[lighten_color(face_color) for face_color in face_colors],
            linewidths=0.9,
            zorder=4,
        )

    def data_width_to_pixels(self, axis, width_days: float) -> float:
        """Convert a datetime-axis width in days to its current display width."""
        if width_days <= 0:
            return 0.0

        x_minimum, x_maximum = axis.get_xlim()
        center = (x_minimum + x_maximum) / 2
        left = axis.transData.transform((center - width_days / 2, 0))[0]
        right = axis.transData.transform((center + width_days / 2, 0))[0]
        return abs(float(right - left))

    def bar_width_to_marker_size(self, axis, bar_width_days: float) -> float:
        """Return a scatter area scaled to the rendered width of a range bar."""
        width_pixels = self.data_width_to_pixels(axis, bar_width_days)
        diameter_pixels = min(18.0, max(4.5, width_pixels * 0.56))
        diameter_points = diameter_pixels * 72.0 / axis.figure.dpi
        return diameter_points ** 2

    def _plot_detailed(self, records: list[SensorMeasurement]) -> None:
        frame = self._detail_frame_for_plot(records)
        timestamps = [self._to_location_datetime(timestamp) for timestamp in frame.index]
        temperatures = frame["temperature_c"].tolist()
        humidities = frame["humidity_percent"].tolist()

        if self.data_mode in {"temperature", "both"}:
            if self._uses_temperature_colors():
                self.plot_colored_line(
                    self.axis_temperature,
                    timestamps,
                    temperatures,
                    linewidth=1.4,
                    markersize=3,
                )
            else:
                self.axis_temperature.plot(
                    timestamps,
                    temperatures,
                    color=self.temperature_color,
                    linewidth=1.4,
                    marker=".",
                    markersize=3,
                )

        if self.data_mode in {"humidity", "both"}:
            self.axis_humidity.plot(
                timestamps,
                humidities,
                color=self._humidity_plot_color(),
                linewidth=1.4,
                marker=".",
                markersize=3,
            )

    def _plot_minmax(self, records: list[SensorMeasurement]) -> None:
        aggregates = self._aggregates_for_current_mode(records)
        geometry = self._range_bar_geometry(aggregates)

        if self.data_mode in {"temperature", "both"}:
            points = [
                (
                    self._to_location_datetime(item["position"]) + geometry["temperature_offset"],
                    item["temperature_min"],
                    item["temperature_max"],
                )
                for item in aggregates
                if item["temperature_min"] is not None and item["temperature_max"] is not None
            ]
            if self._uses_temperature_colors():
                self.plot_gradient_range_bars(
                    self.axis_temperature,
                    points,
                    geometry["bar_width_days"],
                )
            else:
                self._plot_range_bars(
                    self.axis_temperature,
                    points,
                    self.temperature_color,
                    geometry["bar_width_days"],
                )

        if self.data_mode in {"humidity", "both"}:
            points = [
                (
                    self._to_location_datetime(item["position"]) + geometry["humidity_offset"],
                    item["humidity_min"],
                    item["humidity_max"],
                )
                for item in aggregates
                if item["humidity_min"] is not None and item["humidity_max"] is not None
            ]
            self._plot_range_bars(
                self.axis_humidity,
                points,
                self._humidity_plot_color(),
                geometry["bar_width_days"],
            )

    def _plot_average(self, records: list[SensorMeasurement]) -> None:
        aggregates = self._aggregates_for_current_mode(records)
        dates = [self._to_location_datetime(item["position"]) for item in aggregates]

        if self.data_mode in {"temperature", "both"}:
            values = [item["temperature_mean"] for item in aggregates]
            if self._uses_temperature_colors():
                self.plot_colored_line(
                    self.axis_temperature,
                    dates,
                    values,
                    linewidth=1.6,
                    markersize=4,
                )
            else:
                self.axis_temperature.plot(
                    dates,
                    values,
                    color=self.temperature_color,
                    linewidth=1.6,
                    marker=".",
                    markersize=4,
                )

        if self.data_mode in {"humidity", "both"}:
            values = [item["humidity_mean"] for item in aggregates]
            self.axis_humidity.plot(
                dates,
                values,
                color=self._humidity_plot_color(),
                linewidth=1.6,
                marker=".",
                markersize=4,
            )

    def _plot_median(self, records: list[SensorMeasurement]) -> None:
        aggregates = self._aggregates_for_current_mode(records)
        dates = [self._to_location_datetime(item["position"]) for item in aggregates]

        if self.data_mode in {"temperature", "both"}:
            values = [item["temperature_median"] for item in aggregates]
            if self._uses_temperature_colors():
                self.plot_colored_line(
                    self.axis_temperature,
                    dates,
                    values,
                    linewidth=1.6,
                    markersize=4,
                )
            else:
                self.axis_temperature.plot(
                    dates,
                    values,
                    color=self.temperature_median_color,
                    linewidth=1.6,
                    marker=".",
                    markersize=4,
                )

        if self.data_mode in {"humidity", "both"}:
            values = [item["humidity_median"] for item in aggregates]
            self.axis_humidity.plot(
                dates,
                values,
                color=self._humidity_plot_color(alternate=True),
                linewidth=1.6,
                marker=".",
                markersize=4,
            )

    def _plot_range_bars(
        self,
        axis,
        points: list[tuple[datetime, float, float]],
        color: str,
        width_days: float,
        *,
        alpha: float = 0.95,
    ) -> None:
        if not points:
            return

        xs = [date2num(point[0]) for point in points]
        lows = [point[1] for point in points]
        heights = [point[2] - point[1] for point in points]
        axis.bar(
            xs,
            heights,
            bottom=lows,
            width=width_days,
            align="center",
            color=color,
            alpha=alpha,
            linewidth=0,
        )

    def _aggregates_for_current_mode(self, records: list[SensorMeasurement]) -> list[dict[str, object]]:
        cache_key = self._aggregate_cache_key()
        cached = self.aggregate_cache.get(cache_key)
        if cached is not None:
            return cached

        summary = self._summary_for_current_window()
        if summary is not None:
            aggregates = self._summary_to_aggregates(summary)
            self.aggregate_cache[cache_key] = aggregates
            return aggregates

        grouped: dict[date, dict[str, list[float]]] = defaultdict(lambda: {
            "temperature": [],
            "humidity": [],
        })

        for record in records:
            bucket_key = self._aggregation_bucket(record.timestamp)
            bucket = grouped[bucket_key]
            if record.temperature_c is not None:
                bucket["temperature"].append(record.temperature_c)
            if record.humidity_percent is not None:
                bucket["humidity"].append(record.humidity_percent)

        aggregates: list[dict[str, object]] = []
        for day in sorted(grouped):
            temperatures = grouped[day]["temperature"]
            humidities = grouped[day]["humidity"]
            aggregates.append(
                {
                    "date": day,
                    "position": self._aggregation_position(day),
                    "temperature_min": min(temperatures) if temperatures else None,
                    "temperature_max": max(temperatures) if temperatures else None,
                    "temperature_mean": sum(temperatures) / len(temperatures) if temperatures else None,
                    "temperature_median": self._median(temperatures),
                    "temperature_p50": self._median(temperatures),
                    "temperature_p10": self._percentile(temperatures, 0.10),
                    "temperature_p90": self._percentile(temperatures, 0.90),
                    "humidity_min": min(humidities) if humidities else None,
                    "humidity_max": max(humidities) if humidities else None,
                    "humidity_mean": sum(humidities) / len(humidities) if humidities else None,
                    "humidity_median": self._median(humidities),
                    "humidity_p50": self._median(humidities),
                    "humidity_p10": self._percentile(humidities, 0.10),
                    "humidity_p90": self._percentile(humidities, 0.90),
                    "count": max(len(temperatures), len(humidities)),
                }
            )
        self.aggregate_cache[cache_key] = aggregates
        return aggregates

    def _aggregate_cache_key(self) -> tuple[object, ...]:
        start, end = self.get_current_time_window()
        return (
            self.dataset_version,
            start,
            end,
            self.time_mode,
            self.aggregation_mode,
            self.temperature_display_mode,
            self.humidity_display_mode,
            self._effective_humidity_display_mode(),
        )

    def _summary_for_current_window(self) -> pd.DataFrame | None:
        summary = self.summary_frames.get(self.aggregation_mode)
        if summary is None:
            return None
        if self.time_mode == "all":
            return summary

        # Daily buckets always align with the UI windows. Monthly summaries align in year view.
        # Other partial boundary buckets stay on the cached raw-data aggregation path for accuracy.
        can_use_summary = self.aggregation_mode == "day" or (
            self.time_mode == "year" and self.aggregation_mode == "month"
        )
        if not can_use_summary:
            return None

        start, end = self.get_current_time_window()
        if start is None or end is None:
            return None
        end_inclusive = pd.Timestamp(end) - pd.Timedelta(nanoseconds=1)
        return summary.loc[pd.Timestamp(start):end_inclusive]

    def _summary_to_aggregates(self, summary: pd.DataFrame) -> list[dict[str, object]]:
        aggregates: list[dict[str, object]] = []
        for bucket, values in summary.iterrows():
            bucket_date = pd.Timestamp(bucket).date()
            aggregates.append(
                {
                    "date": bucket_date,
                    "position": self._aggregation_position(bucket_date),
                    "temperature_min": self._optional_float(values["temperature_min"]),
                    "temperature_max": self._optional_float(values["temperature_max"]),
                    "temperature_mean": self._optional_float(values["temperature_mean"]),
                    "temperature_median": self._optional_float(values["temperature_median"]),
                    "temperature_p50": self._optional_float(values["temperature_p50"]),
                    "temperature_p10": self._optional_float(values["temperature_p10"]),
                    "temperature_p90": self._optional_float(values["temperature_p90"]),
                    "humidity_min": self._optional_float(values["humidity_min"]),
                    "humidity_max": self._optional_float(values["humidity_max"]),
                    "humidity_mean": self._optional_float(values["humidity_mean"]),
                    "humidity_median": self._optional_float(values["humidity_median"]),
                    "humidity_p50": self._optional_float(values["humidity_p50"]),
                    "humidity_p10": self._optional_float(values["humidity_p10"]),
                    "humidity_p90": self._optional_float(values["humidity_p90"]),
                    "count": int(values["count"]),
                }
            )
        return aggregates

    def _optional_float(self, value: object) -> float | None:
        return None if pd.isna(value) else float(value)

    def _median(self, values: list[float]) -> float | None:
        if not values:
            return None
        sorted_values = sorted(values)
        middle = len(sorted_values) // 2
        if len(sorted_values) % 2:
            return sorted_values[middle]
        return (sorted_values[middle - 1] + sorted_values[middle]) / 2

    def _percentile(self, values: list[float], quantile: float) -> float | None:
        if not values:
            return None
        return float(pd.Series(values).quantile(quantile))

    def _range_bar_geometry(self, aggregates: list[dict[str, object]]) -> dict[str, object]:
        bucket_days = self._bucket_width_days(aggregates)
        combined_width = bucket_days * 0.5
        bar_width = combined_width / 2
        offset = timedelta(days=bar_width / 2)
        return {
            "bar_width_days": bar_width * 0.96,
            "temperature_offset": -offset,
            "humidity_offset": offset,
        }

    def _bucket_width_days(self, aggregates: list[dict[str, object]]) -> float:
        positions = [self._to_location_datetime(item["position"]) for item in aggregates]
        if len(positions) > 1:
            distances = [
                date2num(positions[index + 1]) - date2num(positions[index])
                for index in range(len(positions) - 1)
            ]
            distances = [distance for distance in distances if distance > 0]
            if distances:
                return min(distances)

        if self.aggregation_mode == "week":
            return 7.0
        if self.aggregation_mode == "month":
            return 30.0
        return 1.0

    def _aggregation_bucket(self, timestamp: datetime) -> date:
        day = timestamp.date()
        if self.aggregation_mode == "week":
            return day - timedelta(days=day.weekday())
        if self.aggregation_mode == "month":
            return day.replace(day=1)
        return day

    def _aggregation_position(self, bucket: date) -> datetime:
        if self.aggregation_mode == "week":
            return datetime.combine(bucket + timedelta(days=3), time(hour=12))
        if self.aggregation_mode == "month":
            last_day = monthrange(bucket.year, bucket.month)[1]
            return datetime.combine(bucket.replace(day=min(15, last_day)), time(hour=12))
        return datetime.combine(bucket, time(hour=12))

    def _apply_x_limits(self, records: list[SensorMeasurement]) -> None:
        start, end = self.get_current_time_window()
        if start is not None and end is not None:
            self.axis_temperature.set_xlim(
                self._to_location_datetime(start),
                self._to_location_datetime(end),
            )
            return

        timestamps = [self._to_location_datetime(record.timestamp) for record in records]
        if min(timestamps) != max(timestamps):
            padding = (
                timedelta(hours=12)
                if all(mode != "detailed" for mode in self._active_display_modes())
                else timedelta(0)
            )
            self.axis_temperature.set_xlim(min(timestamps) - padding, max(timestamps) + padding)

    def _location_timezone(self, location: Location | None = None) -> ZoneInfo:
        selected_location = location or self.current_location
        timezone_name = (
            selected_location.timezone
            if selected_location is not None
            else self.default_location_timezone
        )
        try:
            return ZoneInfo(timezone_name)
        except ZoneInfoNotFoundError:
            return ZoneInfo(self.default_location_timezone)

    def _to_location_datetime(self, value: datetime) -> datetime:
        """Treat naive sensor timestamps as local time at the selected location."""
        timezone = self._location_timezone()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone)
        return value.astimezone(timezone)

    def _sun_debug_date(self) -> date:
        start, _end = self.get_current_time_window()
        if start is not None:
            return start.date()
        if self.filtered_records:
            return min(record.timestamp for record in self.filtered_records).date()
        return date.today()

    def _format_sun_debug(
        self,
        current_date: date,
        location: Location | None,
        windows: SunWindows,
    ) -> str:
        location_name = location.name if location is not None else "Fallback"
        timezone_name = self._location_timezone(location).key
        return (
            f"Sonne [{windows.source}] {location_name} | {timezone_name} | {current_date:%d.%m.%Y} | "
            f"Dawn {windows.dawn:%H:%M}, Sunrise {windows.sunrise:%H:%M}, "
            f"Sunset {windows.sunset:%H:%M}, Dusk {windows.dusk:%H:%M}"
        )

    def _log_sun_debug(
        self,
        current_date: date,
        location: Location | None,
        windows: SunWindows,
    ) -> None:
        message = self._format_sun_debug(current_date, location, windows)
        if message != self._last_sun_debug_message:
            print(message)
            self._last_sun_debug_message = message

    def get_sun_windows(self, current_date: date, location: Location | None) -> SunWindows:
        """Calculate civil twilight and daylight, with a fixed local-time fallback."""
        timezone = self._location_timezone(location)
        fallback = SunWindows(
            dawn=datetime.combine(current_date, time(hour=7), tzinfo=timezone),
            sunrise=datetime.combine(current_date, time(hour=8), tzinfo=timezone),
            sunset=datetime.combine(current_date, time(hour=20), tzinfo=timezone),
            dusk=datetime.combine(current_date, time(hour=21), tzinfo=timezone),
            source="Fallback",
        )
        if location is None or Observer is None or sun is None:
            return fallback

        try:
            solar_times = sun(
                Observer(latitude=location.latitude, longitude=location.longitude),
                date=current_date,
                tzinfo=timezone,
            )
            return SunWindows(
                dawn=solar_times["dawn"].astimezone(timezone),
                sunrise=solar_times["sunrise"].astimezone(timezone),
                sunset=solar_times["sunset"].astimezone(timezone),
                dusk=solar_times["dusk"].astimezone(timezone),
                source="Astral",
            )
        except Exception:
            # Polar days, invalid timezone data, or optional-library failures use the safe fallback.
            return fallback

    def add_daylight_background(
        self,
        axis,
        start_dt: datetime,
        end_dt: datetime,
    ) -> None:
        """Add twilight/day spans while keeping the existing axis limits unchanged."""
        start_dt = self._to_location_datetime(start_dt)
        end_dt = self._to_location_datetime(end_dt)
        if end_dt <= start_dt:
            return

        original_limits = axis.get_xlim()
        current_date = start_dt.date()
        final_date = (end_dt - timedelta(microseconds=1)).date()
        logged_debug = False
        while current_date <= final_date:
            windows = self.get_sun_windows(current_date, self.current_location)
            if not logged_debug:
                self._log_sun_debug(current_date, self.current_location, windows)
                logged_debug = True
            spans = (
                (windows.dawn, windows.sunrise, self.plot_twilight_color),
                (windows.sunrise, windows.sunset, self.plot_day_color),
                (windows.sunset, windows.dusk, self.plot_twilight_color),
            )
            for span_start, span_end, color in spans:
                visible_start = max(start_dt, span_start)
                visible_end = min(end_dt, span_end)
                if visible_start < visible_end:
                    axis.axvspan(
                        visible_start,
                        visible_end,
                        color=color,
                        alpha=1.0,
                        linewidth=0,
                        zorder=0.1,
                    )
            current_date += timedelta(days=1)
        axis.set_xlim(original_limits)

    def _add_day_night_background_for_records(self, records: list[SensorMeasurement]) -> None:
        if (
            not self.show_day_night_background_var.get()
            or "detailed" not in self._active_display_modes()
            or not records
        ):
            return

        start_dt, end_dt = self.get_current_time_window()
        if start_dt is None or end_dt is None:
            timestamps = [self._to_location_datetime(record.timestamp) for record in records]
            start_dt = min(timestamps)
            end_dt = max(timestamps)

        self.add_daylight_background(self.axis_temperature, start_dt, end_dt)

    def _configure_x_axis_for_display(self) -> None:
        if all(mode == "detailed" for mode in self._active_display_modes()):
            return
        if self.aggregation_mode == "week":
            self.axis_temperature.xaxis.set_major_formatter(
                DateFormatter("KW %V", tz=self._location_timezone())
            )
        elif self.aggregation_mode == "month":
            self.axis_temperature.xaxis.set_major_formatter(
                DateFormatter("%b %Y", tz=self._location_timezone())
            )

    def _reset_plot_axes(self) -> None:
        self.figure.clear()
        self.figure.subplots_adjust(left=0.095, right=0.905, bottom=0.15, top=0.96)
        self.axis_temperature = self.figure.add_subplot(111)
        self.axis_humidity = self.axis_temperature.twinx()

    def _style_axes(self) -> None:
        self.figure.patch.set_facecolor(self.plot_frame_color)
        background = (
            self.plot_night_color
            if self.show_day_night_background_var.get()
            else self.theme.plot_background
        )
        self.axis_temperature.set_facecolor(background)
        self.axis_humidity.patch.set_visible(False)

        self.axis_temperature.set_xlabel("")
        self.axis_temperature.set_ylabel("Temperatur (°C)", color=self.temperature_color)
        self.axis_humidity.set_ylabel(
            "Luftfeuchtigkeit (%)",
            color=self._humidity_plot_color(),
        )

        timezone = self._location_timezone()
        locator = AutoDateLocator(tz=timezone)
        formatter = AutoDateFormatter(locator, tz=timezone)
        self.axis_temperature.xaxis.set_major_locator(locator)
        self.axis_temperature.xaxis.set_major_formatter(formatter)

        for axis in (self.axis_temperature, self.axis_humidity):
            axis.tick_params(colors=self.theme.tick_text)
            for spine in axis.spines.values():
                spine.set_color(self.theme.axis)

        self.axis_temperature.tick_params(axis="y", colors=self.temperature_color)
        self.axis_humidity.tick_params(axis="y", colors=self._humidity_plot_color())
        self.axis_temperature.set_axisbelow(True)
        self.axis_temperature.grid(
            True,
            color=self.theme.grid,
            linestyle="--",
            linewidth=0.8,
            alpha=0.7,
        )

    def _configure_value_axes(self) -> None:
        show_temperature = self.data_mode in {"temperature", "both"}
        show_humidity = self.data_mode in {"humidity", "both"}

        self.axis_temperature.yaxis.set_visible(show_temperature)
        self.axis_temperature.spines["left"].set_visible(True)
        self.axis_temperature.spines["right"].set_visible(True)
        self.axis_temperature.spines["top"].set_visible(True)
        self.axis_temperature.spines["bottom"].set_visible(True)
        self.axis_temperature.set_ylabel(
            "Temperatur (°C)" if show_temperature else "",
            color=self.temperature_color,
        )

        self.axis_humidity.yaxis.set_visible(show_humidity)
        self.axis_humidity.spines["right"].set_visible(show_humidity)
        self.axis_humidity.spines["left"].set_visible(False)
        self.axis_humidity.spines["top"].set_visible(False)
        self.axis_humidity.spines["bottom"].set_visible(False)
        self.axis_humidity.set_ylabel(
            "Luftfeuchtigkeit (%)" if show_humidity else "",
            color=self._humidity_plot_color(),
        )

        if self.data_mode == "humidity":
            self.axis_temperature.tick_params(axis="y", left=False, labelleft=False)
        else:
            self.axis_temperature.tick_params(axis="y", left=True, labelleft=True)

        if not show_humidity:
            self.axis_humidity.tick_params(axis="y", right=False, labelright=False)
        else:
            self.axis_humidity.tick_params(
                axis="y",
                right=True,
                labelright=True,
                colors=self._humidity_plot_color(),
            )

    def _apply_axis_limits(self) -> None:
        temperature_values = [
            record.temperature_c
            for record in self.filtered_records
            if record.temperature_c is not None
        ]
        humidity_values = [
            record.humidity_percent
            for record in self.filtered_records
            if record.humidity_percent is not None
        ]

        if self.data_mode in {"temperature", "both"}:
            bounds = self._resolve_axis_bounds(
                "temp_min",
                "temp_max",
                temperature_values,
                "Temperatur",
            )
            if bounds is not None:
                self.axis_temperature.set_ylim(*bounds)

        if self.data_mode in {"humidity", "both"}:
            bounds = self._resolve_axis_bounds(
                "humidity_min",
                "humidity_max",
                humidity_values,
                "Feuchte",
            )
            if bounds is not None:
                self.axis_humidity.set_ylim(*bounds)

    def _resolve_axis_bounds(
        self,
        min_key: str,
        max_key: str,
        values: list[float],
        label: str,
    ) -> tuple[float, float] | None:
        minimum = self._parse_axis_limit(min_key)
        maximum = self._parse_axis_limit(max_key)

        if minimum is not None and maximum is not None and minimum >= maximum:
            self._mark_axis_limit_invalid(min_key)
            self._mark_axis_limit_invalid(max_key)
            self.status_var.set(f"{label}: min muss kleiner als max sein")
            minimum = None
            maximum = None

        auto_bounds = self._raw_axis_bounds(values)
        if minimum is None and auto_bounds is not None:
            minimum = auto_bounds[0]
        if maximum is None and auto_bounds is not None:
            maximum = auto_bounds[1]

        if minimum is None and maximum is None:
            return None
        if minimum is None:
            minimum = maximum - 1.0
        if maximum is None:
            maximum = minimum + 1.0
        if minimum == maximum:
            padding = max(abs(minimum) * 0.05, 1.0)
            minimum -= padding
            maximum += padding
        return minimum, maximum

    def _raw_axis_bounds(self, values: list[float]) -> tuple[float, float] | None:
        if not values:
            return None

        minimum = min(values)
        maximum = max(values)
        if minimum == maximum:
            padding = max(abs(minimum) * 0.05, 1.0)
        else:
            padding = (maximum - minimum) * 0.08
        return minimum - padding, maximum + padding

    def _parse_axis_limit(self, key: str) -> float | None:
        value = self.axis_limit_vars[key].get().strip()
        entry = self.axis_limit_entries.get(key)

        if value == "" or value.lower() == "auto":
            if entry is not None and entry.winfo_exists():
                entry.configure(highlightbackground=self.panel_border, highlightcolor=self.button_active)
            return None

        try:
            parsed = float(value.replace(",", "."))
        except ValueError:
            self._mark_axis_limit_invalid(key)
            self.status_var.set(f"Ungültiges Achsenlimit ignoriert: {value}")
            return None

        if entry is not None and entry.winfo_exists():
            entry.configure(highlightbackground=self.panel_border, highlightcolor=self.button_active)
        return parsed

    def _mark_axis_limit_invalid(self, key: str) -> None:
        entry = self.axis_limit_entries.get(key)
        if entry is not None and entry.winfo_exists():
            entry.configure(
                highlightbackground=self.theme.error,
                highlightcolor=self.theme.error,
            )

    def _style_mode_buttons(self) -> None:
        for mode, button in self.mode_buttons.items():
            button.set_selected(mode == self.time_mode)

    def _style_data_mode_buttons(self) -> None:
        for mode, button in self.data_mode_buttons.items():
            button.set_selected(mode == self.data_mode)

    def _sync_display_mode_availability(self) -> None:
        temperature_options = self._available_temperature_display_modes()
        temperature_values = {value for value, _label in temperature_options}
        if self.temperature_display_mode not in temperature_values:
            self.temperature_display_mode = "minmax" if self.time_mode == "year" else "detailed"

        humidity_options = self._available_humidity_display_modes()
        humidity_values = {value for value, _label in humidity_options}
        if self.humidity_display_mode not in humidity_values:
            self.humidity_display_mode = "same_as_temperature"

        if self.temperature_display_dropdown is not None:
            self.temperature_display_dropdown.set_options(
                temperature_options,
                self.temperature_display_mode,
            )
        if self.humidity_display_dropdown is not None:
            self.humidity_display_dropdown.set_options(
                humidity_options,
                self.humidity_display_mode,
            )

    def _available_temperature_display_modes(self) -> tuple[tuple[DisplayMode, str], ...]:
        if self.time_mode == "day":
            return (("detailed", "Detailliert"),)
        return DISPLAY_MODES

    def _available_humidity_display_modes(self) -> tuple[tuple[DisplayMode, str], ...]:
        return (("same_as_temperature", "wie Temperatur"), *self._available_temperature_display_modes())

    def _sync_aggregation_mode_availability(self) -> None:
        available = self._available_aggregation_modes()
        available_values = {value for value, _label in available}

        if self.aggregation_mode not in available_values:
            self.aggregation_mode = available[0][0]

        if self.aggregation_dropdown is not None:
            self.aggregation_dropdown.set_options(available, self.aggregation_mode)

    def _available_aggregation_modes(self) -> tuple[tuple[AggregationMode, str], ...]:
        if self.time_mode == "month":
            return (
                ("day", "Tag"),
                ("week", "Woche"),
            )
        if self.time_mode == "year":
            return (
                ("week", "Woche"),
                ("month", "Monat"),
            )
        if self.time_mode == "all":
            return AGGREGATION_MODES
        return (("day", "Tag"),)

    def _should_show_aggregation_dropdown(self) -> bool:
        return any(mode != "detailed" for mode in self._active_display_modes()) and len(
            self._available_aggregation_modes()
        ) > 1

    def update_navigation_button_states(self) -> None:
        previous_window = self.get_adjacent_time_window(-1)
        next_window = self.get_adjacent_time_window(1)
        self.prev_button.set_enabled(
            previous_window is not None and self.time_window_has_data(*previous_window)
        )
        self.next_button.set_enabled(
            next_window is not None and self.time_window_has_data(*next_window)
        )

    def _create_roundish_button(self, parent: tk.Widget, text: str, command) -> DarkControlButton:
        return DarkControlButton(
            parent,
            text=text,
            command=command,
            width=3,
            padx=9,
            pady=8,
            font=("Arial", 17),
            colors=self.button_colors,
        )

    def _create_chip(self, parent: tk.Widget, icon: str, variable: tk.StringVar) -> tk.Frame:
        chip = tk.Frame(
            parent,
            bg=self.control_bg,
            highlightthickness=1,
            highlightbackground=self.panel_border,
        )
        tk.Label(
            chip,
            text=icon,
            bg=self.control_bg,
            fg=self.text,
            font=("Arial", 12),
        ).pack(side=tk.LEFT, padx=(10, 6), pady=8)
        tk.Label(
            chip,
            textvariable=variable,
            bg=self.control_bg,
            fg=self.text,
            font=("Arial", 10),
        ).pack(side=tk.LEFT, padx=(0, 10), pady=8)
        return chip

    def _current_records_frame(self) -> pd.DataFrame:
        if self.time_mode == "all":
            return self.records_frame

        start, end = self.get_current_time_window()
        if start is None or end is None or self.records_frame.empty:
            return self.records_frame.iloc[0:0]

        end_inclusive = pd.Timestamp(end) - pd.Timedelta(nanoseconds=1)
        return self.records_frame.loc[pd.Timestamp(start):end_inclusive]

    def _detail_max_points(self) -> int:
        canvas_width = max(1, self.canvas.get_tk_widget().winfo_width())
        width_based_limit = min(5000, max(3000, canvas_width * 3))
        if self.time_mode in {"day", "week"}:
            return max(4500, width_based_limit)
        return width_based_limit

    def _detail_frame_for_plot(self, records: list[SensorMeasurement]) -> pd.DataFrame:
        if not self.records_frame.empty:
            frame = self._current_records_frame()
        else:
            frame = self._build_records_frame(records)
        return downsample_for_plot(frame, self._detail_max_points())

    def _filtered_records(self) -> list[SensorMeasurement]:
        if self.records_frame.empty:
            return self.all_records if self.time_mode == "all" else []
        return self._current_records_frame()["record"].tolist()

    def _format_time_range_chip(self) -> str:
        if self.time_mode == "all":
            if not self.all_records:
                return "Keine Daten"
            timestamps = [record.timestamp for record in self.all_records]
            return f"{min(timestamps):%d.%m.%Y}–{max(timestamps):%d.%m.%Y}"

        start, end = self.get_current_time_window()
        if start is None or end is None:
            return "Keine Daten"

        if self.time_mode == "day":
            return "00:00–24:00"

        inclusive_end = end - timedelta(days=1)
        return f"{start:%d.%m.%Y}–{inclusive_end:%d.%m.%Y}"

    def _format_min_max_chip(
        self,
        label: str,
        values: list[float],
        unit: str,
        decimals: int,
    ) -> str:
        if not values:
            return f"{label} Keine Daten"

        minimum = self._format_number(min(values), decimals)
        maximum = self._format_number(max(values), decimals)
        return f"{label} {minimum}–{maximum} {unit}"

    def _format_status(self, path: Path, result: ParseResult) -> str:
        records = result.records
        if not records:
            return f"{path.name} | 0 Messpunkte"

        timestamps = [record.timestamp for record in records]
        start = min(timestamps).strftime("%Y-%m-%d %H:%M:%S")
        end = max(timestamps).strftime("%Y-%m-%d %H:%M:%S")
        return f"{path.name} | {len(records)} Messpunkte | Start: {start} | Ende: {end}"

    def _initial_selected_date(self, records: list[SensorMeasurement]) -> date | None:
        if not records:
            return None
        return min(record.timestamp for record in records).date()

    def _shift_month(self, value: date, direction: int) -> date:
        month_index = value.year * 12 + value.month - 1 + direction
        year = month_index // 12
        month = month_index % 12 + 1
        day = min(value.day, monthrange(year, month)[1])
        return value.replace(year=year, month=month, day=day)

    def _shift_year(self, value: date, direction: int) -> date:
        year = value.year + direction
        day = min(value.day, monthrange(year, value.month)[1])
        return value.replace(year=year, day=day)

    def _format_number(self, value: float, decimals: int) -> str:
        if decimals == 0:
            return str(round(value))
        return f"{value:.{decimals}f}"

    def _resolve_csv_path(self, path: Path) -> Path | None:
        path = path.expanduser()

        if path.is_file():
            return path

        if not path.exists() or not path.is_dir():
            return None

        csv_files = sorted(
            candidate
            for candidate in path.iterdir()
            if candidate.is_file() and candidate.suffix.lower() == ".csv"
        )
        if not csv_files:
            return None
        return csv_files[0]
