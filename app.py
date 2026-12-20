"""Desktop configurator for the osu! RP2040 keypad.

Install dependencies once:
    py -m pip install customtkinter pyserial pystray pillow
Run on Windows:
    py app.py
"""

import re
import threading
import time
import queue
from desktop_features import Preferences, SpeedMeter, SpeedOverlay, open_settings, theme_widgets, selected_count, parse_latency
from startup_update import refresh_startup
import tkinter as tk
from tkinter import messagebox

import customtkinter as ctk
import serial
from serial.tools import list_ports
import pystray
from PIL import Image, ImageDraw


POLL_RATES = ("125", "250", "500", "750", "1000")
CONFIG_PATTERN = re.compile(
    r"^CFG:K1=(\d+),K2=(\d+),K3=(\d+),HZ=(\d+),DEB=(\d+),RGB=(\d+),(\d+),(\d+)$"
)


class KeypadApplication(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("osu! keypad")
        self.geometry("500x520")
        self.minsize(500, 520)
        self.protocol("WM_DELETE_WINDOW", self.hide_to_tray)

        self.connected_name = None
        self.last_search = 0.0
        self.tray_icon = None
        self.is_exiting = False
        self.hidden_in_tray = False
        self.prefs = Preferences()
        self.meter = SpeedMeter()
        self.overlay = SpeedOverlay(self)
        self.last_count_request = 0.0
        self.count_supported = None
        self.count_protocol = "counts"
        self.latency_active = False
        self.latency_started = False
        self.latency_data = None
        self.latency_render = None
        self.latency_message = "Выберите этапы и начните замер."
        self.last_latency_request = 0.0
        self.io_queue = queue.Queue()
        self.rx_queue = queue.Queue()
        self.io_thread = threading.Thread(target=self.serial_worker, daemon=True)
        self.io_thread.start()
        self.selected_device = None
        self.tx_queue = queue.Queue()
        self.connect_request = None
        self.port_snapshot = []

        ctk.set_appearance_mode("system")
        self.key_values = ["z", "x", "c"]
        self.key_labels = []
        self.poll_rate = ctk.StringVar(value="1000")
        self.debounce = ctk.IntVar(value=0)
        self.rgb = [ctk.IntVar(value=0), ctk.IntVar(value=80), ctk.IntVar(value=255)]
        self.port_value = ctk.StringVar(value="Автопоиск")
        self.status = ctk.StringVar(value="Поиск RP2040-Zero…")

        self._build_ui()
        self.apply_appearance()
        self.overlay.refresh()
        self.bind("<Unmap>", self.on_unmap, add="+")
        self._start_tray()
        self.after(200, self.connection_tick)

    def _build_ui(self):
        frame = self.main_frame = ctk.CTkFrame(self)
        frame.pack(fill="both", expand=True, padx=16, pady=16)
        header = ctk.CTkFrame(frame, fg_color="transparent")
        header.pack(fill="x", padx=18, pady=(14, 4))
        ctk.CTkLabel(header, text="osu! keypad", font=ctk.CTkFont(size=24, weight="bold")).pack(side="left")
        ctk.CTkButton(header, text="Настройки", width=100, command=lambda: open_settings(self)).pack(side="right")
        self.speed_label = ctk.CTkLabel(frame, text="Скорость · —", font=ctk.CTkFont(size=18, weight="bold"))
        self.speed_label.pack(pady=(0, 6))

        port_row = ctk.CTkFrame(frame, fg_color="transparent")
        port_row.pack(fill="x", padx=18, pady=5)
        ctk.CTkLabel(port_row, text="COM-порт", width=100, anchor="w").pack(side="left")
        self.port_menu = ctk.CTkOptionMenu(port_row, variable=self.port_value, values=["Автопоиск"], command=lambda _: self.connect_selected())
        self.port_menu.pack(side="left", fill="x", expand=True, padx=(5, 8))
        ctk.CTkButton(port_row, text="Обновить", width=82, command=self.refresh_ports).pack(side="right")

        keys_frame = ctk.CTkFrame(frame)
        keys_frame.pack(fill="x", padx=18, pady=8)
        ctk.CTkLabel(keys_frame, text="Назначение кнопок (нажмите и выберите символ)").pack(pady=(8, 4))
        buttons_row = ctk.CTkFrame(keys_frame, fg_color="transparent")
        buttons_row.pack(pady=(0, 9))
        for index in range(3):
            button = ctk.CTkButton(buttons_row, text=f"K{index + 1}: {self.key_values[index]}", width=130,
                                   command=lambda i=index: self.capture_key(i))
            button.grid(row=0, column=index, padx=4)
            self.key_labels.append(button)

        rate_row = ctk.CTkFrame(frame, fg_color="transparent")
        rate_row.pack(fill="x", padx=18, pady=8)
        ctk.CTkLabel(rate_row, text="Частота опроса", width=120, anchor="w").pack(side="left")
        ctk.CTkOptionMenu(rate_row, variable=self.poll_rate, values=list(POLL_RATES), width=140).pack(side="left", padx=6)
        ctk.CTkLabel(rate_row, text="Гц").pack(side="left")

        debounce_row = ctk.CTkFrame(frame, fg_color="transparent")
        debounce_row.pack(fill="x", padx=18, pady=8)
        self.debounce_label = ctk.CTkLabel(debounce_row, text="Антидребезг: 0 мс (выключен)", width=220, anchor="w")
        self.debounce_label.pack(side="left")
        ctk.CTkSlider(debounce_row, from_=0, to=10, number_of_steps=10, variable=self.debounce,
                      command=lambda _: self.update_labels()).pack(side="left", fill="x", expand=True)

        colors = ctk.CTkFrame(frame)
        colors.pack(fill="x", padx=18, pady=8)
        self.color_preview = ctk.CTkLabel(colors, text="   ", width=42, height=42, corner_radius=8)
        self.color_preview.grid(row=0, column=0, rowspan=3, padx=10, pady=10)
        for index, name in enumerate(("R", "G", "B")):
            ctk.CTkLabel(colors, text=name, width=20).grid(row=index, column=1, padx=(0, 4))
            ctk.CTkSlider(colors, from_=0, to=255, number_of_steps=255, variable=self.rgb[index],
                          command=lambda _: self.update_labels()).grid(row=index, column=2, sticky="ew", padx=4, pady=3)
            ctk.CTkLabel(colors, textvariable=self.rgb[index], width=30).grid(row=index, column=3, padx=(4, 10))
        colors.grid_columnconfigure(2, weight=1)

        ctk.CTkButton(frame, text="Применить и сохранить", height=40, command=self.apply_config).pack(fill="x", padx=18, pady=(8, 6))
        ctk.CTkLabel(frame, textvariable=self.status, text_color=("#555555", "#bbbbbb")).pack(pady=(2, 10))
        self.update_labels()

    def speed_text(self):
        legacy_subset = self.count_protocol == "count" and not all(self.prefs.data["count_keys"])
        if not self.connected_name or self.count_supported is False or legacy_subset:
            return "— " + self.prefs.data["metric"]
        return self.meter.display(self.prefs.data["metric"])

    def render_latency(self):
        if self.latency_render:
            self.latency_render()

    def set_latency_monitor(self, enabled):
        if enabled:
            self.latency_data = None
        if enabled and self.connected_name:
            self.latency_active = True
            self.latency_started = False
            self.latency_message = "Запуск замера…"
            self.io_queue.put(("write", "START_LATENCY"))
        else:
            if self.latency_active and self.connected_name:
                self.io_queue.put(("write", "STOP_LATENCY"))
            self.latency_active = False
            self.latency_started = False
            self.latency_message = "Подключите кейпад." if enabled else "Замер остановлен."
        self.render_latency()

    def apply_appearance(self):
        palette = self.prefs.palette()
        self.configure(fg_color=palette["bg"])
        self.main_frame.configure(fg_color=palette["panel"])
        theme_widgets(self.main_frame, palette)
        self.speed_label.configure(text="Скорость · " + self.speed_text())

    def on_unmap(self, event):
        if event.widget is self and not self.is_exiting:
            self.after_idle(self.minimize_to_tray)

    def minimize_to_tray(self):
        if self.state() == "iconic":
            self.hide_to_tray()

    def update_labels(self):
        value = self.debounce.get()
        self.debounce_label.configure(text=f"Антидребезг: {value} мс" + (" (выключен)" if value == 0 else ""))
        red, green, blue = (item.get() for item in self.rgb)
        self.color_preview.configure(fg_color=f"#{red:02x}{green:02x}{blue:02x}")

    def capture_key(self, index):
        dialog = ctk.CTkToplevel(self)
        dialog.title("Назначить клавишу")
        dialog.geometry("350x130")
        dialog.transient(self)
        dialog.grab_set()
        ctk.CTkLabel(dialog, text="Нажмите любую печатную ASCII-клавишу\n(букву, цифру или символ)", font=ctk.CTkFont(size=15)).pack(expand=True)

        def on_key(event):
            # event.char is intentionally used: the firmware maps printable US ASCII.
            if len(event.char) == 1 and 32 <= ord(event.char) <= 126:
                self.key_values[index] = event.char
                self.key_labels[index].configure(text=f"K{index + 1}: {event.char}")
                dialog.destroy()
            else:
                self.status.set("Поддерживаются печатные ASCII-символы.")

        dialog.bind("<KeyPress>", on_key)
        dialog.after(100, dialog.focus_force)

    @staticmethod
    def is_likely_keypad(port):
        text = " ".join(filter(None, [port.manufacturer, port.description, port.product])).lower()
        # 2E8A is Raspberry Pi's USB vendor ID.  Text fallback supports custom builds.
        return port.vid == 0x2E8A or "rp2040" in text or "tinyusb" in text or "waveshare" in text

    def refresh_ports(self):
        self.io_queue.put(("list_ports", None))

    def desired_device(self):
        selected = self.port_value.get()
        if selected != "Автопоиск":
            return selected.split(" — ", 1)[0]
        candidates = [p.device for p in self.port_snapshot if self.is_likely_keypad(p)]
        return candidates[0] if candidates else None

    def close_port(self):
        self.io_queue.put(("disconnect", None))
        self.connected_name = None

    def connect_selected(self):
        device = self.desired_device()
        if not device:
            self.connect_request = None
            self.status.set("RP2040-Zero не найден.")
            return
        if self.connected_name == device:
            return
        if self.connect_request != device:
            self.connect_request = device
            self.io_queue.put(("connect", device))
            self.status.set(f"Подключение: {device}…")

    def send_line(self, line):
        if not self.connected_name:
            raise serial.SerialException("Устройство не подключено")
        self.io_queue.put(("write", line))

    def apply_config(self):
        self.connect_selected()
        try:
            values = [ord(key) for key in self.key_values]
            red, green, blue = (item.get() for item in self.rgb)
            command = (f"SET:K1={values[0]},K2={values[1]},K3={values[2]},HZ={self.poll_rate.get()},"
                       f"DEB={self.debounce.get()},RGB={red},{green},{blue}")
            self.send_line(command)
            self.status.set("Команда отправлена; ожидаю подтверждение контроллера…")
        except (serial.SerialException, OSError) as error:
            self.close_port()
            self.status.set(f"Ошибка связи: {error}")

    def read_serial(self):
        while True:
            try:
                kind, payload = self.rx_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "connected":
                self.status.set(f"Проверка устройства: {payload}…")
            elif kind == "ports":
                self.port_snapshot = payload
                names = ["Автопоиск"] + [f"{p.device} — {p.description}" for p in payload]
                self.port_menu.configure(values=names)
                if self.port_value.get() not in names:
                    self.port_value.set("Автопоиск")
                self.connect_selected()
            elif kind == "identified":
                self.connected_name = payload
                self.meter.reset()
                self.count_supported = None
                self.count_protocol = "counts"
                self.last_count_request = 0.0
                self.connect_request = payload
                self.status.set(f"Подключено: {payload}")
                self.io_queue.put(("write", "GET_CONFIG"))
            elif kind == "disconnected":
                self.connected_name = None
                self.meter.reset()
                self.set_latency_monitor(False)
                self.connect_request = None
                self.status.set(f"Соединение потеряно: {payload}")
            elif kind == "error":
                self.connected_name = None
                self.connect_request = None
                self.status.set(f"Ошибка Serial: {payload}")
            elif kind == "line":
                line = payload
                if line == "LATENCY_STARTED":
                    if self.latency_active:
                        self.latency_started = True
                        self.last_latency_request = 0.0
                        self.latency_message = "Нажмите кнопки кейпада."
                        self.render_latency()
                    continue
                if line.startswith("LATENCY:"):
                    if self.latency_active:
                        data = parse_latency(line)
                        if data:
                            self.latency_data = data
                            self.render_latency()
                    continue
                if line == "LATENCY_STOPPED" and self.latency_active:
                    self.set_latency_monitor(False)
                    self.latency_message = "Замер прерван. Запустите его снова."
                    self.render_latency()
                    continue
                if line == "ERR:UNKNOWN_COMMAND" and self.latency_active and not self.latency_started and self.count_supported is not None:
                    self.latency_active = False
                    self.latency_message = "Обновите прошивку для монитора задержки."
                    self.render_latency()
                    continue
                if line.startswith("COUNTS:"):
                    try:
                        counts = [int(value) for value in line[7:].split(",")]
                        if len(counts) == 3 and all(0 <= value <= 0xffffffff for value in counts):
                            self.count_supported = True
                            self.count_protocol = "counts"
                            self.meter.update(selected_count(counts, self.prefs.data["count_keys"]))
                    except ValueError:
                        pass
                    continue
                if line.startswith("COUNT:"):
                    try:
                        count = int(line[6:])
                        if 0 <= count <= 0xffffffff:
                            self.count_supported = True
                            if all(self.prefs.data["count_keys"]):
                                self.meter.update(count)
                    except ValueError:
                        pass
                    continue
                if line == "ERR:UNKNOWN_COMMAND" and self.count_supported is None and self.connected_name:
                    if self.count_protocol == "counts":
                        self.count_protocol = "count"
                        self.io_queue.put(("write", "GET_COUNT"))
                    else:
                        self.count_supported = False
                    continue
                match = CONFIG_PATTERN.match(line)
                if match:
                    data = [int(value) for value in match.groups()]
                    if data[0] not in range(32, 127) or data[1] not in range(32, 127) or data[2] not in range(32, 127) or data[3] not in map(int, POLL_RATES) or data[4] > 10 or any(v > 255 for v in data[5:]):
                        self.status.set("Контроллер прислал настройки вне допустимого диапазона.")
                        continue
                    self.key_values = [chr(value) for value in data[:3]]
                    for index, key in enumerate(self.key_values):
                        self.key_labels[index].configure(text=f"K{index + 1}: {key}")
                    self.poll_rate.set(str(data[3]))
                    self.debounce.set(data[4])
                    for index in range(3): self.rgb[index].set(data[5 + index])
                    self.update_labels()
                    self.status.set(f"Настройки контроллера прочитаны: {self.connected_name}")
                elif line == "OK":
                    self.status.set("Настройки сохранены во Flash.")
                elif line.startswith("ERR:"):
                    self.status.set("Контроллер: " + line)

    def serial_worker(self):
        port = None
        active_device = None
        awaiting_identity = False
        pending = bytearray()
        while not self.is_exiting:
            try:
                try:
                    idle_timeout = 0.2 if self.hidden_in_tray and self.prefs.data["game_mode"] else 0.05
                    action, payload = self.io_queue.get(timeout=min(idle_timeout, self.prefs.data["refresh_ms"] / 4000))
                    if action == "connect":
                        if port:
                            port.close()
                            port = None
                        active_device = payload
                        awaiting_identity = True
                        pending.clear()
                        port = serial.Serial(payload, 115200, timeout=0.02, write_timeout=0.2)
                        self.rx_queue.put(("connected", payload))
                        port.write(b"PING\n")
                    elif action == "list_ports":
                        self.rx_queue.put(("ports", list(list_ports.comports())))
                    elif action == "disconnect":
                        if port:
                            port.close()
                            port = None
                        active_device = None
                    elif action == "stop":
                        if port:
                            port.close()
                        return
                    elif action == "write" and port and port.is_open:
                        port.write((payload + "\n").encode("ascii"))
                except queue.Empty:
                    pass
                if port and port.is_open:
                    data = port.read(port.in_waiting) if port.in_waiting else b""
                    if data:
                        pending.extend(data)
                        while b"\n" in pending:
                            raw, _, rest = pending.partition(b"\n")
                            pending = bytearray(rest)
                            line = raw.decode("ascii", errors="replace").strip()
                            if awaiting_identity:
                                if line == "PONG":
                                    awaiting_identity = False
                                    self.rx_queue.put(("identified", active_device))
                                elif line.startswith("ERR:"):
                                    port.close()
                                    port = None
                                    self.rx_queue.put(("error", "порт не подтвердил протокол keypad"))
                                continue
                            self.rx_queue.put(("line", line))
            except (serial.SerialException, OSError) as error:
                if port:
                    try: port.close()
                    except (serial.SerialException, OSError): pass
                port = None
                awaiting_identity = False
                self.rx_queue.put(("disconnected", str(error)))
                active_device = None
                awaiting_identity = False

    def connection_tick(self):
        self.read_serial()
        now = time.monotonic()
        economical = self.hidden_in_tray and self.prefs.data["game_mode"]
        if now - self.last_search > (8 if economical else 2):
            self.last_search = now
            if not self.connected_name and not self.connect_request:
                self.refresh_ports()
        interval = self.prefs.data["refresh_ms"] / 1000
        if self.connected_name and self.count_supported is not False and now - self.last_count_request >= interval:
            self.last_count_request = now
            self.io_queue.put(("write", "GET_COUNTS" if self.count_protocol == "counts" else "GET_COUNT"))
        if self.connected_name and self.latency_active and self.latency_started and now - self.last_latency_request >= 1:
            self.last_latency_request = now
            self.io_queue.put(("write", "GET_LATENCY"))
        speed = "Скорость · " + self.speed_text()
        if not economical and self.speed_label.cget("text") != speed:
            self.speed_label.configure(text=speed)
        if self.prefs.data["overlay"]:
            self.overlay.refresh()
        if not self.is_exiting:
            self.after(min(500 if economical else 100, self.prefs.data["refresh_ms"] // 2), self.connection_tick)

    def _make_tray_image(self):
        image = Image.new("RGB", (64, 64), (30, 30, 35))
        draw = ImageDraw.Draw(image)
        for x, color in ((10, (255, 80, 90)), (26, (80, 210, 255)), (42, (120, 255, 130))):
            draw.rounded_rectangle((x, 18, x + 12, 46), radius=3, fill=color)
        return image

    def _start_tray(self):
        menu = pystray.Menu(
            pystray.MenuItem("Открыть", lambda: self.after(0, self.show_window), default=True),
            pystray.MenuItem("Выход", lambda: self.after(0, self.exit_application)),
        )
        self.tray_icon = pystray.Icon("osu_keypad", self._make_tray_image(), "osu! keypad", menu)
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def hide_to_tray(self):
        self.hidden_in_tray = True
        self.withdraw()

    def show_window(self):
        self.hidden_in_tray = False
        self.speed_label.configure(text="Скорость · " + self.speed_text())
        self.deiconify()
        self.lift()
        self.attributes("-topmost", True)
        self.after(150, lambda: self.attributes("-topmost", False))
        self.focus_force()

    def exit_application(self):
        if self.latency_active:
            self.io_queue.put(("write", "STOP_LATENCY"))
        self.is_exiting = True
        self.io_queue.put(("stop", None))
        if self.tray_icon:
            self.tray_icon.stop()
        self.io_thread.join(timeout=0.5)
        self.destroy()


if __name__ == "__main__":
    refresh_startup()
    KeypadApplication().mainloop()
