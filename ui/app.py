from __future__ import annotations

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


class SensorDataViewerApp:
    def __init__(self, initial_path: Path | None = None) -> None:
        self.root = tk.Tk()
        self.root.title("Sensor Data Viewer")
        self.root.geometry("1100x700")
        self.root.minsize(820, 520)

        self.bg = "#121418"
        self.panel_bg = "#1b1f26"
        self.text = "#e6e8eb"
        self.muted = "#9aa4b2"
        self.temperature_color = "#f97316"
        self.humidity_color = "#38bdf8"

        self.current_file: Path | None = None
        self.current_result: ParseResult | None = None
        self.status_var = tk.StringVar(value="Keine Datei geladen")

        self._configure_style()
        self._build_layout()
        self._draw_empty_plot()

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
        style.configure("Toolbar.TFrame", background=self.panel_bg)
        style.configure(
            "TButton",
            background="#2b3340",
            foreground=self.text,
            borderwidth=0,
            focusthickness=0,
            padding=(14, 8),
        )
        style.map("TButton", background=[("active", "#394353")])
        style.configure(
            "Status.TLabel",
            background=self.panel_bg,
            foreground=self.muted,
            padding=(10, 7),
        )

    def _build_layout(self) -> None:
        self.toolbar_frame = ttk.Frame(self.root, style="Toolbar.TFrame")
        self.toolbar_frame.pack(side=tk.TOP, fill=tk.X)

        open_button = ttk.Button(
            self.toolbar_frame,
            text="CSV öffnen",
            command=self._choose_csv,
        )
        open_button.pack(side=tk.LEFT, padx=10, pady=10)

        self.plot_frame = ttk.Frame(self.root)
        self.plot_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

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
        self._plot_records(result.records)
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
            legend.get_frame().set_edgecolor("#2b3340")
            for text in legend.get_texts():
                text.set_color(self.text)

            self.axis_temperature.set_xlim(min(timestamps), max(timestamps))

        self.figure.tight_layout()
        self.canvas.draw_idle()

    def _draw_empty_plot(self) -> None:
        self.axis_temperature.clear()
        self.axis_humidity.clear()
        self._style_axes()
        self.axis_temperature.text(
            0.5,
            0.5,
            "CSV öffnen",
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

        self.axis_temperature.set_title("Sensordaten", color=self.text, pad=14)
        self.axis_temperature.set_xlabel("Zeit", color=self.text)
        self.axis_temperature.set_ylabel("Temperatur (°C)", color=self.temperature_color)
        self.axis_humidity.set_ylabel("Luftfeuchtigkeit (%)", color=self.humidity_color)

        locator = AutoDateLocator()
        formatter = AutoDateFormatter(locator)
        self.axis_temperature.xaxis.set_major_locator(locator)
        self.axis_temperature.xaxis.set_major_formatter(formatter)

        for axis in (self.axis_temperature, self.axis_humidity):
            axis.tick_params(colors=self.text)
            for spine in axis.spines.values():
                spine.set_color("#303744")

        self.axis_temperature.tick_params(axis="y", colors=self.temperature_color)
        self.axis_humidity.tick_params(axis="y", colors=self.humidity_color)
        self.axis_temperature.grid(True, color="#2a303a", linewidth=0.8, alpha=0.7)

    def _style_navigation_toolbar(self) -> None:
        self.nav_toolbar.configure(background=self.panel_bg)
        for child in self.nav_toolbar.winfo_children():
            try:
                child.configure(background=self.panel_bg)
            except tk.TclError:
                pass

    def _format_status(self, path: Path, result: ParseResult) -> str:
        records = result.records
        if not records:
            return f"{path.name} | 0 Messpunkte"

        timestamps = [record.timestamp for record in records]
        start = min(timestamps).strftime("%Y-%m-%d %H:%M:%S")
        end = max(timestamps).strftime("%Y-%m-%d %H:%M:%S")
        return f"{path.name} | {len(records)} Messpunkte | Start: {start} | Ende: {end}"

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
