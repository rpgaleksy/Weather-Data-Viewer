from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, time, timedelta
import os
from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

os.environ.setdefault("MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "sensor_data_viewer_matplotlib"))
os.environ.setdefault("XDG_CACHE_HOME", str(Path(tempfile.gettempdir()) / "sensor_data_viewer_cache"))

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.dates import AutoDateFormatter, AutoDateLocator
from matplotlib.figure import Figure

from sensor_data import ParseResult, SensorMeasurement, load_sensor_csv


TimeMode = str

TIME_MODES: tuple[tuple[TimeMode, str], ...] = (
    ("day", "Tag"),
    ("week", "Woche"),
    ("month", "Monat"),
    ("year", "Jahr"),
    ("all", "Alle"),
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


class SensorDataViewerApp:
    def __init__(self, initial_path: Path | None = None) -> None:
        self.root = tk.Tk()
        self.root.title("Sensor Data Viewer")
        self.root.geometry("1180x760")
        self.root.minsize(940, 560)

        self.bg = "#0b1118"
        self.panel_bg = "#111a24"
        self.panel_border = "#243244"
        self.control_bg = "#0f1722"
        self.button_bg = "#121c28"
        self.button_active = "#1976f3"
        self.button_hover = "#1d2a3a"
        self.text = "#eef2f7"
        self.muted = "#a8b2c1"
        self.temperature_color = "#f59e0b"
        self.humidity_color = "#2489ff"

        self.current_file: Path | None = None
        self.current_result: ParseResult | None = None
        self.all_records: list[SensorMeasurement] = []
        self.filtered_records: list[SensorMeasurement] = []
        self.selected_date: date | None = None
        self.time_mode: TimeMode = "all"

        self.status_var = tk.StringVar(value="Keine Datei geladen")
        self.window_label_var = tk.StringVar(value="Alle")
        self.time_range_chip_var = tk.StringVar(value="Keine Daten")
        self.temperature_chip_var = tk.StringVar(value="Temp Keine Daten")
        self.humidity_chip_var = tk.StringVar(value="Feuchte Keine Daten")
        self.mode_buttons: dict[TimeMode, tk.Button] = {}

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
            "TButton",
            background=self.button_bg,
            foreground=self.text,
            borderwidth=0,
            focusthickness=0,
            padding=(14, 8),
        )
        style.map("TButton", background=[("active", self.button_hover)])
        style.configure(
            "Status.TLabel",
            background=self.panel_bg,
            foreground=self.muted,
            padding=(10, 7),
        )

    def _build_layout(self) -> None:
        self.top_bar = ttk.Frame(self.root, style="TopBar.TFrame")
        self.top_bar.pack(side=tk.TOP, fill=tk.X, padx=18, pady=(14, 8))

        open_button = ttk.Button(
            self.top_bar,
            text="CSV öffnen",
            command=self._choose_csv,
        )
        open_button.pack(side=tk.LEFT)

        self.create_time_control_bar()

        self.plot_frame = ttk.Frame(self.root, style="Plot.TFrame")
        self.plot_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=18, pady=(8, 12))

        self.figure = Figure(figsize=(10, 6), dpi=100, facecolor=self.bg)
        self.axis_temperature = self.figure.add_subplot(111)
        self.axis_humidity = self.axis_temperature.twinx()

        self.canvas = FigureCanvasTkAgg(self.figure, master=self.plot_frame)
        self.canvas.get_tk_widget().pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        self.nav_toolbar = NavigationToolbar2Tk(self.canvas, self.plot_frame, pack_toolbar=False)
        self.nav_toolbar.update()
        self._style_navigation_toolbar()
        self.nav_toolbar.pack(side=tk.TOP, fill=tk.X)

        self.status_label = ttk.Label(
            self.root,
            textvariable=self.status_var,
            style="Status.TLabel",
            anchor=tk.W,
        )
        self.status_label.pack(side=tk.BOTTOM, fill=tk.X)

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

        left_frame = tk.Frame(self.time_control_frame, bg=self.panel_bg)
        left_frame.grid(row=0, column=0, sticky="w", padx=22, pady=16)

        tk.Label(
            left_frame,
            text="Zeitraum",
            bg=self.panel_bg,
            fg=self.muted,
            font=("Arial", 11),
        ).pack(anchor="w", pady=(0, 8))

        segment_frame = tk.Frame(
            left_frame,
            bg=self.control_bg,
            highlightthickness=1,
            highlightbackground=self.panel_border,
        )
        segment_frame.pack(anchor="w")

        for mode, label in TIME_MODES:
            button = tk.Button(
                segment_frame,
                text=label,
                command=lambda selected_mode=mode: self.set_time_mode(selected_mode),
                bg=self.button_bg,
                fg=self.text,
                activebackground=self.button_hover,
                activeforeground=self.text,
                relief=tk.FLAT,
                borderwidth=0,
                padx=22,
                pady=10,
                font=("Arial", 12),
                cursor="hand2",
            )
            button.pack(side=tk.LEFT)
            self.mode_buttons[mode] = button

        center_frame = tk.Frame(self.time_control_frame, bg=self.panel_bg)
        center_frame.grid(row=0, column=1, sticky="nsew", padx=16, pady=16)
        center_frame.columnconfigure(1, weight=1)

        self.prev_button = self._create_roundish_button(
            center_frame,
            "←",
            lambda: self.shift_time_window(-1),
        )
        self.prev_button.grid(row=0, column=0, padx=(0, 16), pady=(25, 0))

        self.window_label = tk.Label(
            center_frame,
            textvariable=self.window_label_var,
            bg=self.panel_bg,
            fg=self.text,
            font=("Arial", 24, "bold"),
        )
        self.window_label.grid(row=0, column=1, sticky="ew", pady=(25, 0))

        self.next_button = self._create_roundish_button(
            center_frame,
            "→",
            lambda: self.shift_time_window(1),
        )
        self.next_button.grid(row=0, column=2, padx=(16, 0), pady=(25, 0))

        chips_frame = tk.Frame(self.time_control_frame, bg=self.panel_bg)
        chips_frame.grid(row=0, column=2, sticky="e", padx=18, pady=16)

        self._create_chip(chips_frame, "◷", self.time_range_chip_var).pack(side=tk.LEFT, padx=(0, 8))
        self._create_chip(chips_frame, "♨", self.temperature_chip_var).pack(side=tk.LEFT, padx=(0, 8))
        self._create_chip(chips_frame, "♢", self.humidity_chip_var).pack(side=tk.LEFT)

        self.update_time_display()

    def set_time_mode(self, mode: TimeMode) -> None:
        self.time_mode = mode
        self.update_time_display()
        self.update_info_chips()
        self.update_plot()

    def shift_time_window(self, direction: int) -> None:
        if self.time_mode == "all" or self.selected_date is None:
            return

        if self.time_mode == "day":
            self.selected_date += timedelta(days=direction)
        elif self.time_mode == "week":
            self.selected_date += timedelta(weeks=direction)
        elif self.time_mode == "month":
            self.selected_date = self._shift_month(self.selected_date, direction)
        elif self.time_mode == "year":
            self.selected_date = self._shift_year(self.selected_date, direction)

        self.update_time_display()
        self.update_info_chips()
        self.update_plot()

    def get_current_time_window(self) -> tuple[datetime | None, datetime | None]:
        if self.time_mode == "all" or self.selected_date is None:
            return None, None

        if self.time_mode == "day":
            start_date = self.selected_date
            end_date = start_date + timedelta(days=1)
        elif self.time_mode == "week":
            start_date = self.selected_date - timedelta(days=self.selected_date.weekday())
            end_date = start_date + timedelta(days=7)
        elif self.time_mode == "month":
            start_date = self.selected_date.replace(day=1)
            end_date = self._shift_month(start_date, 1)
        elif self.time_mode == "year":
            start_date = self.selected_date.replace(month=1, day=1)
            end_date = start_date.replace(year=start_date.year + 1)
        else:
            return None, None

        return datetime.combine(start_date, time.min), datetime.combine(end_date, time.min)

    def update_time_display(self) -> None:
        self._style_mode_buttons()
        self._update_navigation_state()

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
        self.all_records = result.records
        self.filtered_records = result.records
        self.selected_date = self._initial_selected_date(result.records)

        self.update_time_display()
        self.update_plot()
        self.status_var.set(self._format_status(path, result))

    def _plot_records(self, records: list[SensorMeasurement]) -> None:
        self.axis_temperature.clear()
        self.axis_humidity.clear()
        self._style_axes()

        timestamps = [record.timestamp for record in records]
        temperatures = [
            record.temperature_c if record.temperature_c is not None else float("nan")
            for record in records
        ]
        humidities = [
            record.humidity_percent if record.humidity_percent is not None else float("nan")
            for record in records
        ]

        if timestamps:
            temp_line = self.axis_temperature.plot(
                timestamps,
                temperatures,
                color=self.temperature_color,
                linewidth=1.4,
                marker=".",
                markersize=3,
                label="Temperatur (°C)",
            )
            humidity_line = self.axis_humidity.plot(
                timestamps,
                humidities,
                color=self.humidity_color,
                linewidth=1.4,
                marker=".",
                markersize=3,
                label="Luftfeuchtigkeit (%)",
            )

            lines = temp_line + humidity_line
            labels = [line.get_label() for line in lines]
            legend = self.axis_temperature.legend(lines, labels, loc="upper left")
            legend.get_frame().set_facecolor(self.panel_bg)
            legend.get_frame().set_edgecolor(self.panel_border)
            for text in legend.get_texts():
                text.set_color(self.text)

            start, end = self.get_current_time_window()
            if start is not None and end is not None:
                self.axis_temperature.set_xlim(start, end)
            elif min(timestamps) != max(timestamps):
                self.axis_temperature.set_xlim(min(timestamps), max(timestamps))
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

        self.figure.tight_layout()
        self.canvas.draw_idle()

    def _style_axes(self) -> None:
        self.figure.patch.set_facecolor(self.bg)
        self.axis_temperature.set_facecolor(self.bg)
        self.axis_humidity.set_facecolor(self.bg)

        self.axis_temperature.set_title("Temperatur und Luftfeuchtigkeit", color=self.text, pad=14)
        self.axis_temperature.set_xlabel("Zeit", color=self.muted)
        self.axis_temperature.set_ylabel("Temperatur (°C)", color=self.temperature_color)
        self.axis_humidity.set_ylabel("Luftfeuchtigkeit (%)", color=self.humidity_color)

        locator = AutoDateLocator()
        formatter = AutoDateFormatter(locator)
        self.axis_temperature.xaxis.set_major_locator(locator)
        self.axis_temperature.xaxis.set_major_formatter(formatter)

        for axis in (self.axis_temperature, self.axis_humidity):
            axis.tick_params(colors=self.text)
            for spine in axis.spines.values():
                spine.set_color("#455366")

        self.axis_temperature.tick_params(axis="y", colors=self.temperature_color)
        self.axis_humidity.tick_params(axis="y", colors=self.humidity_color)
        self.axis_temperature.grid(True, color="#2a3442", linestyle="--", linewidth=0.8, alpha=0.7)

    def _style_navigation_toolbar(self) -> None:
        self.nav_toolbar.configure(background=self.panel_bg)
        for child in self.nav_toolbar.winfo_children():
            try:
                child.configure(background=self.panel_bg)
            except tk.TclError:
                pass

    def _style_mode_buttons(self) -> None:
        for mode, button in self.mode_buttons.items():
            is_active = mode == self.time_mode
            button.configure(
                bg=self.button_active if is_active else self.button_bg,
                activebackground=self.button_active if is_active else self.button_hover,
                fg="#ffffff" if is_active else self.text,
            )

    def _update_navigation_state(self) -> None:
        state = tk.DISABLED if self.time_mode == "all" or self.selected_date is None else tk.NORMAL
        disabled_bg = "#0d1520"
        for button in (self.prev_button, self.next_button):
            button.configure(
                state=state,
                bg=disabled_bg if state == tk.DISABLED else self.button_bg,
                disabledforeground="#526070",
            )

    def _create_roundish_button(self, parent: tk.Widget, text: str, command) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=self.button_bg,
            fg=self.text,
            activebackground=self.button_hover,
            activeforeground=self.text,
            relief=tk.FLAT,
            borderwidth=0,
            padx=16,
            pady=10,
            font=("Arial", 18),
            cursor="hand2",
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
            font=("Arial", 13),
        ).pack(side=tk.LEFT, padx=(12, 6), pady=10)
        tk.Label(
            chip,
            textvariable=variable,
            bg=self.control_bg,
            fg=self.text,
            font=("Arial", 11),
        ).pack(side=tk.LEFT, padx=(0, 12), pady=10)
        return chip

    def _filtered_records(self) -> list[SensorMeasurement]:
        if self.time_mode == "all":
            return list(self.all_records)

        start, end = self.get_current_time_window()
        if start is None or end is None:
            return []

        return [
            record
            for record in self.all_records
            if start <= record.timestamp < end
        ]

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
