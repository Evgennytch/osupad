"""Appearance, overlay and keypad speed helpers for the desktop app."""
import json
import os
from collections import deque
from pathlib import Path
import time
import tkinter as tk
from tkinter import colorchooser
import customtkinter as ctk

THEMES = {
    "Ночной": {"bg": "#151823", "panel": "#222737", "accent": "#8b83ff", "text": "#f1f0ff"},
    "Графит": {"bg": "#191b20", "panel": "#292d35", "accent": "#56b6e8", "text": "#eef2f6"},
    "Светлый": {"bg": "#e9edf5", "panel": "#ffffff", "accent": "#5058c9", "text": "#202438"},
    "Неон": {"bg": "#171023", "panel": "#291d39", "accent": "#ef58b7", "text": "#fff0fa"},
}
DEFAULTS = {
    "theme": "Ночной", "colors": {}, "overlay": False, "font": "Segoe UI",
    "font_size": 22, "opacity": 90, "metric": "KPS", "position": None,
    "game_mode": True, "refresh_ms": 1000, "count_keys": [True, True, True],
    "latency_stages": ["total"], "latency_key": "Все",
}
REFRESH_INTERVALS = (100, 250, 500, 1000, 2000)
LATENCY_STAGES = {"scan": "Интервал сканирования", "debounce": "Антидребезг",
                  "submission": "Передача в USB-стек", "total": "Общая внутри RP2040"}


def selected_count(counts, selected):
    return sum(count for count, enabled in zip(counts, selected) if enabled)


def parse_latency(line):
    """Decode firmware timing statistics in microseconds."""
    try:
        groups = [tuple(int(v) for v in group.split(",")) for group in line.removeprefix("LATENCY:").split(";")]
        if len(groups) != 4 or len(groups[0]) != 3 or any(len(g) != 7 for g in groups[1:]):
            return None
        if any(v < 0 or v > 0xffffffff for group in groups for v in group):
            return None
        return groups
    except ValueError:
        return None


def format_latency(groups, stages, key):
    lines = []
    if "scan" in stages:
        count, average, maximum = groups[0]
        lines.append(f"Сканирование · {count} интервалов\n  ср. {average / 1000:.3f} мс · макс. {maximum / 1000:.3f} мс"
                     if count else "Сканирование · пока нет данных")
    indices = range(3) if key == "Все" else [int(key[1]) - 1]
    for i in indices:
        row = groups[i + 1]
        for stage, offset in (("debounce", 1), ("submission", 3), ("total", 5)):
            if stage not in stages:
                continue
            title = f"K{i + 1} · {LATENCY_STAGES[stage]}"
            if not row[0]:
                lines.append(f"{title} · нажмите кнопку")
            else:
                lines.append(f"{title}\n  ср. {row[offset] / 1000:.3f} мс · макс. {row[offset + 1] / 1000:.3f} мс")
    return "\n".join(lines) or "Выберите этап замера."


def clamp_position(x, y, width, height, screen_width, screen_height):
    """Keep the entire overlay within the primary screen."""
    return (max(0, min(int(x), max(0, screen_width - width))),
            max(0, min(int(y), max(0, screen_height - height))))


def readable_on(color):
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return "#141414" if 0.299 * r + 0.587 * g + 0.114 * b > 155 else "#ffffff"


def theme_widgets(parent, palette):
    """Apply the selected palette to controls, including popup lists."""
    for widget in parent.winfo_children():
        if isinstance(widget, ctk.CTkOptionMenu):
            widget.configure(fg_color=palette["accent"], text_color=readable_on(palette["accent"]),
                             button_color=palette["accent"], button_hover_color=palette["panel"],
                             dropdown_fg_color=palette["panel"], dropdown_hover_color=palette["bg"],
                             dropdown_text_color=palette["text"])
        elif isinstance(widget, ctk.CTkButton):
            widget.configure(fg_color=palette["accent"], text_color=readable_on(palette["accent"]),
                             hover_color=palette["bg"])
        elif isinstance(widget, ctk.CTkLabel):
            widget.configure(text_color=palette["text"])
        elif isinstance(widget, ctk.CTkSwitch):
            widget.configure(progress_color=palette["accent"], text_color=palette["text"])
        elif isinstance(widget, ctk.CTkSlider):
            widget.configure(progress_color=palette["accent"], button_color=palette["accent"])
        elif isinstance(widget, ctk.CTkFrame) and widget.cget("fg_color") != "transparent":
            widget.configure(fg_color=palette["panel"])
        theme_widgets(widget, palette)


class Preferences:
    def __init__(self):
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "osupad"
        self.path = base / "preferences.json"
        self.data = {**DEFAULTS, "colors": {}}
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                self.data.update({k: v for k, v in saved.items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass
        if self.data["theme"] not in THEMES:
            self.data["theme"] = "Ночной"
        if not isinstance(self.data["colors"], dict):
            self.data["colors"] = {}
        if self.data["refresh_ms"] not in REFRESH_INTERVALS:
            self.data["refresh_ms"] = 1000
        keys = self.data["count_keys"]
        if not isinstance(keys, list) or len(keys) != 3 or not all(isinstance(k, bool) for k in keys):
            self.data["count_keys"] = [True, True, True]
        stages = self.data["latency_stages"]
        if not isinstance(stages, list) or any(s not in LATENCY_STAGES for s in stages):
            self.data["latency_stages"] = ["total"]
        if self.data["latency_key"] not in ("Все", "K1", "K2", "K3"):
            self.data["latency_key"] = "Все"

    def palette(self):
        result = THEMES[self.data["theme"]].copy()
        for key, value in self.data["colors"].items():
            if key in result and isinstance(value, str) and len(value) == 7:
                try:
                    int(value[1:], 16)
                    if value[0] == "#":
                        result[key] = value
                except ValueError:
                    pass
        return result

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            return False
        return True


class SpeedMeter:
    """Rate from cumulative device counts over a rolling five-second window."""
    def __init__(self):
        self.samples = deque()
        self.rate = 0.0

    def update(self, count, now=None):
        now = time.monotonic() if now is None else now
        if self.samples and count < self.samples[-1][1]:
            self.samples.clear()
        self.samples.append((now, count))
        while len(self.samples) > 2 and self.samples[1][0] <= now - 5:
            self.samples.popleft()
        start, first = self.samples[0]
        self.rate = (count - first) / (now - start) if now > start else 0.0

    def reset(self):
        self.samples.clear()
        self.rate = 0.0

    def display(self, metric):
        return f"{self.rate * 12:.0f} WPM" if metric == "WPM" else f"{self.rate:.1f} KPS"


class SpeedOverlay:
    def __init__(self, app):
        self.app = app
        self.window = None
        self.label = None
        self.style = None
        self.text = None
        self.screen_size = None

    def refresh(self):
        prefs = self.app.prefs.data
        if not prefs["overlay"]:
            if self.window:
                self.window.destroy()
                self.window = None
                self.style = None
                self.text = None
                self.screen_size = None
            return
        if self.window is None:
            self.window = tk.Toplevel(self.app)
            self.window.overrideredirect(True)
            self.window.attributes("-topmost", True)
            self.label = tk.Label(self.window, padx=16, pady=8)
            self.label.pack()
            for widget in (self.window, self.label):
                widget.bind("<ButtonPress-1>", self.start_drag)
                widget.bind("<B1-Motion>", self.drag)
                widget.bind("<ButtonRelease-1>", self.finish_drag)
            pos = prefs.get("position")
            try:
                self.position = tuple(map(int, pos)) if isinstance(pos, list) and len(pos) == 2 else (30, 30)
            except (TypeError, ValueError):
                self.position = (30, 30)
        palette = self.app.prefs.palette()
        style = (palette["panel"], palette["text"], prefs["font"], prefs["font_size"], prefs["opacity"])
        needs_place = False
        if style != self.style:
            self.window.attributes("-alpha", max(0.3, min(1.0, int(prefs["opacity"]) / 100)))
            self.label.configure(bg=palette["panel"], fg=palette["text"],
                                 font=(prefs["font"], max(10, min(64, int(prefs["font_size"]))), "bold"))
            self.style = style
            needs_place = True
        text = self.app.speed_text()
        if text != self.text:
            self.label.configure(text=text)
            self.text = text
            needs_place = True
        screen_size = (self.window.winfo_screenwidth(), self.window.winfo_screenheight())
        if needs_place or screen_size != self.screen_size:
            self.screen_size = screen_size
            self.place_inside_screen(*self.position)

    def place_inside_screen(self, x, y):
        if not self.window:
            return
        self.window.update_idletasks()
        self.position = clamp_position(x, y, self.window.winfo_reqwidth(), self.window.winfo_reqheight(),
                                       self.window.winfo_screenwidth(), self.window.winfo_screenheight())
        self.window.geometry(f"+{self.position[0]}+{self.position[1]}")

    def reset_position(self):
        self.app.prefs.data["position"] = None
        self.app.prefs.save()
        if self.window:
            self.place_inside_screen(30, 30)

    def start_drag(self, event):
        self.offset = (event.x_root - self.window.winfo_x(), event.y_root - self.window.winfo_y())

    def drag(self, event):
        x, y = self.offset
        self.place_inside_screen(event.x_root - x, event.y_root - y)

    def finish_drag(self, event):
        self.app.prefs.data["position"] = list(self.position)
        self.app.prefs.save()


def open_settings(app):
    if getattr(app, "settings_window", None) and app.settings_window.winfo_exists():
        app.settings_window.lift()
        return
    win = app.settings_window = ctk.CTkToplevel(app)
    win.title("Настройки")
    win.geometry("440x620")
    win.transient(app)
    body = ctk.CTkScrollableFrame(win)
    body.pack(fill="both", expand=True, padx=14, pady=14)
    data = app.prefs.data
    ctk.CTkLabel(body, text="Оформление", font=ctk.CTkFont(size=22, weight="bold")).pack(pady=8)

    def apply():
        app.prefs.save()
        app.apply_appearance()
        app.overlay.refresh()
        style_settings()

    def style_settings():
        palette = app.prefs.palette()
        win.configure(fg_color=palette["bg"])
        body.configure(fg_color=palette["panel"])
        theme_widgets(body, palette)

    def change_theme(value):
        data["theme"] = value
        data["colors"] = {}
        apply()

    ctk.CTkOptionMenu(body, values=list(THEMES), command=change_theme).pack(fill="x", padx=8, pady=5)
    # Set the selected theme on the option menu.
    body.winfo_children()[-1].set(data["theme"])
    for key, title in (("bg", "Фон"), ("panel", "Панели"), ("accent", "Акцент"), ("text", "Текст")):
        def choose(k=key):
            color = colorchooser.askcolor(color=app.prefs.palette()[k], parent=win)[1]
            if color:
                data["colors"][k] = color
                apply()
        ctk.CTkButton(body, text=f"Свой цвет · {title}", command=choose).pack(fill="x", padx=8, pady=3)

    ctk.CTkLabel(body, text="Скорость и оверлей", font=ctk.CTkFont(size=20, weight="bold")).pack(pady=(16, 5))
    def toggle_overlay(value):
        data["overlay"] = bool(value)
        apply()
    overlay_var = tk.BooleanVar(value=data["overlay"])
    ctk.CTkSwitch(body, text="Показывать оверлей", variable=overlay_var,
                  command=lambda: toggle_overlay(overlay_var.get())).pack(anchor="w", padx=8, pady=5)
    metric = ctk.CTkOptionMenu(body, values=["KPS", "WPM"], command=lambda v: (data.update(metric=v), apply()))
    metric.set(data["metric"])
    metric.pack(fill="x", padx=8, pady=5)
    ctk.CTkLabel(body, text="Интервал обновления скорости").pack(anchor="w", padx=8)
    def change_interval(value):
        data["refresh_ms"] = int(value.split()[0])
        app.last_count_request = 0.0
        app.meter.reset()
        apply()
    interval = ctk.CTkOptionMenu(body, values=[f"{n} мс" for n in REFRESH_INTERVALS], command=change_interval)
    interval.set(f'{data["refresh_ms"]} мс')
    interval.pack(fill="x", padx=8, pady=5)
    ctk.CTkLabel(body, text="Кнопки для подсчёта KPS / WPM").pack(anchor="w", padx=8)
    keys_row = ctk.CTkFrame(body, fg_color="transparent")
    keys_row.pack(fill="x", padx=8, pady=5)
    def change_keys():
        app.meter.reset()
        apply()
    for i in range(3):
        variable = tk.BooleanVar(value=data["count_keys"][i])
        def toggle_key(index=i, var=variable):
            data["count_keys"][index] = var.get()
            change_keys()
        ctk.CTkCheckBox(keys_row, text=f"K{i + 1}", variable=variable,
                        command=toggle_key).pack(side="left", padx=6)
    font_menu = ctk.CTkOptionMenu(body, values=["Segoe UI", "Arial", "Consolas", "Tahoma", "Verdana"],
                                command=lambda v: (data.update(font=v), apply()))
    font_menu.set(data["font"])
    font_menu.pack(fill="x", padx=8, pady=5)
    for key, title, low, high in (("font_size", "Размер шрифта", 10, 64), ("opacity", "Прозрачность / непрозрачность, %", 30, 100)):
        ctk.CTkLabel(body, text=title).pack(anchor="w", padx=8)
        def slide(v, k=key):
            data[k] = round(v)
            app.overlay.refresh()
        def save_slider(_event):
            app.prefs.save()
        slider = ctk.CTkSlider(body, from_=low, to=high, command=slide)
        slider.set(data[key])
        slider.pack(fill="x", padx=8, pady=5)
        slider.bind("<ButtonRelease-1>", save_slider)
    ctk.CTkLabel(body, text="Перетащите оверлей мышью для смены позиции.", wraplength=350).pack(padx=8, pady=5)
    ctk.CTkButton(body, text="Сбросить положение оверлея",
                  command=app.overlay.reset_position).pack(fill="x", padx=8, pady=5)
    game_var = tk.BooleanVar(value=data["game_mode"])
    def toggle_game():
        data["game_mode"] = game_var.get()
        apply()
    ctk.CTkSwitch(body, text="Экономный режим в трее", variable=game_var,
                  command=toggle_game).pack(anchor="w", padx=8, pady=8)
    ctk.CTkLabel(body, text="Монитор задержки", font=ctk.CTkFont(size=20, weight="bold")).pack(pady=(16, 5))
    result = ctk.CTkLabel(body, text="", justify="left", anchor="w", wraplength=350)
    def render_latency():
        if app.latency_data is not None:
            result.configure(text=format_latency(app.latency_data, data["latency_stages"], data["latency_key"]))
        else:
            result.configure(text=app.latency_message)
    app.latency_render = render_latency
    for stage, title in LATENCY_STAGES.items():
        var = tk.BooleanVar(value=stage in data["latency_stages"])
        def toggle_stage(s=stage, v=var):
            stages = set(data["latency_stages"])
            if v.get():
                stages.add(s)
            else:
                stages.discard(s)
            data["latency_stages"] = [name for name in LATENCY_STAGES if name in stages]
            app.prefs.save()
            render_latency()
        ctk.CTkCheckBox(body, text=title, variable=var, command=toggle_stage).pack(anchor="w", padx=8, pady=3)
    def change_latency_key(value):
        data["latency_key"] = value
        app.prefs.save()
        render_latency()
    key_menu = ctk.CTkOptionMenu(body, values=["Все", "K1", "K2", "K3"], command=change_latency_key)
    key_menu.set(data["latency_key"])
    key_menu.pack(fill="x", padx=8, pady=5)
    ctk.CTkButton(body, text="Начать / сбросить замер",
                  command=lambda: app.set_latency_monitor(True)).pack(fill="x", padx=8, pady=3)
    ctk.CTkButton(body, text="Остановить замер",
                  command=lambda: app.set_latency_monitor(False)).pack(fill="x", padx=8, pady=3)
    result.pack(fill="x", padx=8, pady=8)
    ctk.CTkLabel(body, text="Замер начинается при последней смене уровня GPIO и заканчивается при принятии отчёта USB-стеком. Задержка ПК и игры сюда не входит.",
                 wraplength=350, justify="left").pack(padx=8, pady=5)
    def close_settings():
        app.set_latency_monitor(False)
        app.latency_render = None
        win.destroy()
    win.protocol("WM_DELETE_WINDOW", close_settings)
    render_latency()
    style_settings()
