"""Simple Windows desktop launcher and control panel for AutoGC."""
from __future__ import annotations

from pathlib import Path
import queue
import os
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import emulator

ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent

# Battle cast slots offered in custom cast mode, in battle order. Hero skill
# numbers follow the battle log names; the home-grid Hero slot is shown too
# (skill1 is Hero slot 4, skill9 is Hero slot 12).
CAST_GUI_SLOTS = (
    ("archer1", "Archer 1"),
    ("archer2", "Archer 2"),
    *((f"skill{idx}", f"Skill {idx} · ô {idx + 3}") for idx in range(1, 10)),
)


class AutoGCGui:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("AutoGC · Grow Castle Assistant")
        self.root.geometry("1100x800")
        self.root.minsize(900, 680)
        self.root.configure(bg="#d8d4d5")
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.instances: dict[str, str] = {}
        self.bot_process: subprocess.Popen | None = None  # kept for legacy single-process status
        self.bot_processes: dict[str, subprocess.Popen] = {}
        self.instance_labels: list[str] = []
        self.conf_path: Path | None = None
        self.adb_path: Path | None = None

        self.mode = tk.StringVar(value="wave")
        self.instance_choice = tk.StringVar()
        self.player_path = tk.StringVar()
        self.seconds = tk.StringVar(value="0")
        self.tap_enabled = tk.BooleanVar(value=False)
        self.captcha_enabled = tk.BooleanVar(value=True)
        self.ads_enabled = tk.BooleanVar(value=True)
        self.humanize_enabled = tk.BooleanVar(value=True)
        self.upgrade = tk.StringVar(value="Không nâng cấp")
        self.upgrade_gems = tk.StringVar(value="50")
        self.hero_slot = tk.StringVar(value="3")
        self.cast_mode = tk.StringVar(value="auto")
        self.cast_slot_vars = {}
        self._cast_controls = []

        self._style()
        self._build()
        self.root.after(120, self._drain_events)
        self.root.after(350, self.refresh_instances)
        self.root.protocol("WM_DELETE_WINDOW", self._close)

    def _style(self):
        style = ttk.Style()
        style.theme_use("clam")
        # Soft-focus liquid-glass palette: warm frosted panes, pearl surfaces,
        # and vivid violet/aqua controls inspired by the supplied reference.
        style.configure("TFrame", background="#eee9e9")
        style.configure("Panel.TFrame", background="#eee9e9")
        style.configure("Card.TFrame", background="#f7f4f5", relief="solid", borderwidth=1)
        style.configure("TLabel", background="#eee9e9", foreground="#24212b", font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background="#f7f4f5", foreground="#77717e", font=("Segoe UI", 9))
        style.configure("Title.TLabel", background="#eee9e9", font=("Segoe UI", 25, "bold"), foreground="#24212b")
        style.configure("Section.TLabel", background="#f7f4f5", font=("Segoe UI", 12, "bold"), foreground="#292333")
        style.configure("TButton", font=("Segoe UI", 10, "bold"), padding=(12, 8), background="#e5e0e9", foreground="#393044", borderwidth=0)
        style.map("TButton", background=[("active", "#eee9f3"), ("disabled", "#ddd9df")])
        style.configure("Accent.TButton", background="#7555e8", foreground="white", borderwidth=1, relief="raised")
        style.map("Accent.TButton", background=[("active", "#896ff0"), ("pressed", "#6244d2")])
        style.configure("Mint.TButton", background="#45d4b0", foreground="#123d42", borderwidth=1, relief="raised")
        style.map("Mint.TButton", background=[("active", "#6be2c5"), ("pressed", "#32bd9e")])
        style.configure("Stop.TButton", background="#e4e0e6", foreground="#a44758")
        style.map("Stop.TButton", background=[("active", "#f2e5ea")])
        style.configure("TCheckbutton", background="#f7f4f5", foreground="#3f3947", font=("Segoe UI", 9))
        style.map("TCheckbutton", background=[("active", "#f7f4f5")])
        style.configure("TRadiobutton", background="#f7f4f5", foreground="#3f3947", font=("Segoe UI", 9))
        style.configure("TCombobox", padding=7, fieldbackground="#fbf9fa", background="#fbf9fa", foreground="#302b38", arrowcolor="#7555e8")
        style.configure("TEntry", padding=7, fieldbackground="#fbf9fa", foreground="#302b38")

    @staticmethod
    def _blend_color(start: str, end: str, amount: float) -> str:
        """Interpolate two hex colors for lightweight Canvas gradients."""
        a = tuple(int(start[i:i + 2], 16) for i in (1, 3, 5))
        b = tuple(int(end[i:i + 2], 16) for i in (1, 3, 5))
        return "#" + "".join(f"{round(x + (y - x) * amount):02x}" for x, y in zip(a, b))

    def _paint_backdrop(self, _event=None):
        if not hasattr(self, "backdrop"):
            return
        canvas = self.backdrop
        width, height = max(canvas.winfo_width(), 2), max(canvas.winfo_height(), 2)
        canvas.delete("ambient")
        # Warm daylight fading into a cool slate tint, plus broad pastel halos.
        strips = min(width, 180)
        for i in range(strips):
            x0, x1 = i * width / strips, (i + 1) * width / strips + 1
            color = self._blend_color("#f6eee8", "#cfd9e3", i / max(strips - 1, 1))
            canvas.create_rectangle(x0, 0, x1, height, fill=color, outline=color, tags="ambient")
        for cx, cy, radius, tint in (
            (width * .84, height * .72, min(width, height) * .34, "#55dfce"),
            (width * .20, height * .12, min(width, height) * .29, "#b79afa"),
            (width * .54, height * .93, min(width, height) * .25, "#f3b8ca"),
        ):
            for ring in range(18, 0, -1):
                scale = ring / 18
                r = radius * scale
                color = self._blend_color("#e5e0e0", tint, (1 - scale) * .30)
                canvas.create_oval(cx-r, cy-r, cx+r, cy+r, fill=color, outline="", tags="ambient")
        # Soft shadow and fine highlight framing the main glass panel.
        canvas.create_rectangle(24, 30, width-20, height-20, fill="#b8b5bb", outline="", tags="ambient")
        canvas.create_rectangle(20, 22, width-26, height-28, fill="#eee9e9", outline="#ffffff", width=2, tags="ambient")
        canvas.tag_lower("ambient")
        if hasattr(self, "shell_window"):
            canvas.coords(self.shell_window, 32, 34)
            canvas.itemconfigure(self.shell_window, width=max(1, width-64), height=max(1, height-68))

    def _build(self):
        # Tk has no CSS backdrop-filter; recreate the material with a softly
        # lit canvas backdrop, diffuse colored glows, and a raised pearl panel.
        self.backdrop = tk.Canvas(self.root, highlightthickness=0, bd=0)
        self.backdrop.pack(fill="both", expand=True)
        self.backdrop.bind("<Configure>", self._paint_backdrop)
        shell = ttk.Frame(self.backdrop, style="Panel.TFrame")
        self.shell_window = self.backdrop.create_window(28, 28, window=shell, anchor="nw", tags="panel")
        self._paint_backdrop()
        shell.pack_propagate(False)
        top = ttk.Frame(shell)
        top.pack(fill="x", pady=(0, 16))
        title_area = ttk.Frame(top)
        title_area.pack(side="left", fill="x", expand=True)
        ttk.Label(title_area, text="AutoGC", style="Title.TLabel").pack(anchor="w")
        ttk.Label(title_area, text="Bảng điều khiển Grow Castle · BlueStacks 5", style="Muted.TLabel").pack(anchor="w", pady=(2, 0))
        self.status = tk.Label(top, text="●  Sẵn sàng", bg="#d8d4d5", fg="#39a995", font=("Segoe UI", 10, "bold"))
        self.status.pack(side="right", padx=6)

        tap_bar = ttk.Frame(shell, style="Card.TFrame", padding=(12, 8))
        tap_bar.pack(fill="x", pady=(0, 12))
        ttk.Checkbutton(tap_bar, text="Gửi thao tác chạm thật (--tap)", variable=self.tap_enabled).pack(anchor="w")
        ttk.Label(tap_bar, text="Mặc định chỉ xem trước. Muốn bấm vào game: tích ô trên rồi nhấn CHẠY AUTOGC.", style="Muted.TLabel", wraplength=700).pack(anchor="w", pady=(4, 0))

        body = ttk.Frame(shell)
        body.pack(fill="both", expand=True)
        sidebar = ttk.Frame(body)
        sidebar.pack(side="left", fill="y", padx=(0, 14))
        settings_canvas = tk.Canvas(sidebar, width=390, bg="#d8d4d5", highlightthickness=0)
        settings_scroll = ttk.Scrollbar(sidebar, orient="vertical", command=settings_canvas.yview)
        settings_canvas.configure(yscrollcommand=settings_scroll.set)
        settings_scroll.pack(side="right", fill="y")
        settings_canvas.pack(side="left", fill="both", expand=True)
        left = ttk.Frame(settings_canvas)
        settings_window = settings_canvas.create_window((0, 0), window=left, anchor="nw")
        left.bind("<Configure>", lambda event: settings_canvas.configure(scrollregion=settings_canvas.bbox("all")))
        settings_canvas.bind("<Configure>", lambda event: settings_canvas.itemconfigure(settings_window, width=event.width))
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)

        emu_card = self._card(left, "GIẢ LẬP")
        emu_card.pack(fill="x", pady=(0, 12))
        ttk.Label(emu_card, text="Instance BlueStacks", style="Muted.TLabel").pack(anchor="w", pady=(10, 5))
        row = ttk.Frame(emu_card, style="Card.TFrame")
        row.pack(fill="x")
        self.instance_box = ttk.Combobox(row, textvariable=self.instance_choice, width=28)
        self.instance_box.pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="↻", width=3, command=self.refresh_instances).pack(side="left", padx=(6, 0))
        ttk.Label(emu_card, text="Điều khiển độc lập từng instance", style="Muted.TLabel").pack(anchor="w", pady=(8, 4))
        self.instance_rows = ttk.Frame(emu_card, style="Card.TFrame")
        self.instance_rows.pack(fill="x")
        self.instance_controls = {}
        self.instance_hint = ttk.Label(emu_card, text="Đang tìm BlueStacks...", style="Muted.TLabel", wraplength=310)
        self.instance_hint.pack(anchor="w", pady=(6, 10))
        ttk.Label(emu_card, text="Đường dẫn HD-Player.exe (nếu cần)", style="Muted.TLabel").pack(anchor="w", pady=(0, 5))
        path_row = ttk.Frame(emu_card, style="Card.TFrame")
        path_row.pack(fill="x", pady=(0, 10))
        ttk.Entry(path_row, textvariable=self.player_path, width=28).pack(side="left", fill="x", expand=True)
        ttk.Button(path_row, text="Chọn", command=self._browse_player).pack(side="left", padx=(6, 0))
        ttk.Button(emu_card, text="MỞ BLUESTACKS", style="Mint.TButton", command=self.open_bluestacks).pack(fill="x", pady=(0, 10))

        run_card = self._card(left, "CẤU HÌNH AUTO")
        run_card.pack(fill="x", pady=(0, 12))
        ttk.Label(run_card, text="Chế độ chơi", style="Muted.TLabel").pack(anchor="w", pady=(10, 5))
        ttk.Combobox(run_card, textvariable=self.mode, state="readonly", values=("wave", "replay", "skip", "skip10", "skip20", "skip30")).pack(fill="x")
        ttk.Label(run_card, text="Giới hạn thời gian (giây, 0 = không giới hạn)", style="Muted.TLabel", wraplength=310).pack(anchor="w", pady=(12, 5))
        ttk.Entry(run_card, textvariable=self.seconds).pack(fill="x")
        ttk.Label(run_card, text="Nâng cấp tự động", style="Muted.TLabel").pack(anchor="w", pady=(12, 5))
        ttk.Combobox(run_card, textvariable=self.upgrade, state="readonly", values=("Không nâng cấp", "Hero", "Tháp")).pack(fill="x")
        upgrade_row = ttk.Frame(run_card, style="Card.TFrame")
        upgrade_row.pack(fill="x", pady=(7, 0))
        ttk.Label(upgrade_row, text="Ngưỡng kim cương", style="Muted.TLabel").pack(side="left")
        ttk.Entry(upgrade_row, textvariable=self.upgrade_gems, width=7).pack(side="right")
        hero_row = ttk.Frame(run_card, style="Card.TFrame")
        hero_row.pack(fill="x", pady=(7, 10))
        ttk.Label(hero_row, text="Ô Hero (1–12)", style="Muted.TLabel").pack(side="left")
        ttk.Combobox(hero_row, textvariable=self.hero_slot, state="readonly", values=tuple(str(n) for n in range(1, 13)), width=5).pack(side="right")

        cast_card = self._card(left, "CAST SKILL TÙY CHỈNH")
        cast_card.pack(fill="x", pady=(0, 12))
        ttk.Label(cast_card, text="Chế độ cast skill", style="Muted.TLabel").pack(anchor="w", pady=(10, 5))
        ttk.Radiobutton(cast_card, text="Tự động (như cũ)", variable=self.cast_mode, value="auto", command=self._sync_cast_controls).pack(anchor="w")
        ttk.Radiobutton(cast_card, text="Tùy chỉnh theo ô", variable=self.cast_mode, value="custom", command=self._sync_cast_controls).pack(anchor="w", pady=(3, 6))
        ttk.Label(cast_card, text="Tùy chỉnh: chỉ cast các ô đã chọn, tối đa số lần mỗi trận (nhập ∞ = không giới hạn). Smith khi máu < 50% vẫn như cũ. Nếu chọn Skill 9 (ô Hero 12) thì ô này cast cả ở trận thường.", style="Muted.TLabel", wraplength=310).pack(anchor="w", pady=(0, 8))
        cast_grid = ttk.Frame(cast_card, style="Card.TFrame")
        cast_grid.pack(fill="x", pady=(0, 8))
        for position, (token, label) in enumerate(CAST_GUI_SLOTS):
            enabled = tk.BooleanVar(value=False)
            count = tk.StringVar(value="∞")
            self.cast_slot_vars[token] = (enabled, count)
            cell = ttk.Frame(cast_grid, style="Card.TFrame")
            cell.grid(row=position // 2, column=position % 2, sticky="w", padx=(0, 8), pady=2)
            check = ttk.Checkbutton(cell, text=label, variable=enabled)
            check.pack(side="left")
            entry = ttk.Entry(cell, textvariable=count, width=5)
            entry.pack(side="left", padx=(4, 0))
            self._cast_controls.extend((check, entry))
        cast_buttons = ttk.Frame(cast_card, style="Card.TFrame")
        cast_buttons.pack(fill="x", pady=(0, 10))
        select_all = ttk.Button(cast_buttons, text="Chọn tất cả ∞", command=self._select_all_cast_slots)
        select_all.pack(side="left")
        clear = ttk.Button(cast_buttons, text="Bỏ chọn hết", command=self._clear_cast_slots)
        clear.pack(side="left", padx=(6, 0))
        self._cast_controls.extend((select_all, clear))
        self._sync_cast_controls()

        option_card = self._card(left, "TÙY CHỌN")
        option_card.pack(fill="x")
        ttk.Checkbutton(option_card, text="Bật tự giải CAPTCHA", variable=self.captcha_enabled).pack(anchor="w", pady=(10, 4))
        ttk.Checkbutton(option_card, text="Tự xem quảng cáo nhận vàng", variable=self.ads_enabled).pack(anchor="w", pady=4)
        ttk.Checkbutton(option_card, text="Humanize thao tác", variable=self.humanize_enabled).pack(anchor="w", pady=4)
        warning = tk.Label(option_card, text="Mặc định chỉ xem trước. Bật chạm thật sẽ điều khiển game.", bg="#f2eff0", fg="#aa78d5", font=("Segoe UI", 8), wraplength=300, justify="left")
        warning.pack(anchor="w", pady=(0, 10))

        logs_card = self._card(right, "NHẬT KÝ HOẠT ĐỘNG")
        logs_card.pack(fill="both", expand=True)
        log_header = ttk.Frame(logs_card, style="Card.TFrame")
        log_header.pack(fill="x", pady=(8, 7))
        ttk.Label(log_header, text="Thông tin từ AutoGC sẽ xuất hiện ở đây", style="Muted.TLabel").pack(side="left")
        ttk.Button(log_header, text="Xóa", command=self._clear_log).pack(side="right")
        logbox = ttk.Frame(logs_card, style="Card.TFrame")
        logbox.pack(fill="both", expand=True, pady=(0, 10))
        self.log = tk.Text(logbox, bg="#fbf9fa", fg="#393044", insertbackground="#7555e8", relief="flat", wrap="word", font=("Consolas", 9), padx=12, pady=10, state="disabled")
        scroll = ttk.Scrollbar(logbox, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        self.log.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        buttons = ttk.Frame(right)
        buttons.pack(fill="x", pady=(12, 0))
        self.start_button = ttk.Button(buttons, text="▶  CHẠY AUTOGC", style="Accent.TButton", command=self.start_bot)
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(buttons, text="■  DỪNG", style="Stop.TButton", command=self.stop_bot, state="disabled")
        self.stop_button.pack(side="left", padx=8)
        ttk.Label(buttons, text="Dừng tool không đóng BlueStacks.", style="Muted.TLabel").pack(side="right")
        ttk.Label(shell, text="AutoGC · chạy trên Windows với BlueStacks 5 · Dữ liệu nhật ký không gửi ra ngoài", style="Muted.TLabel").pack(anchor="w", pady=(12, 0))

    def _card(self, parent, heading):
        frame = ttk.Frame(parent, style="Card.TFrame", padding=(14, 12))
        ttk.Label(frame, text=heading, style="Section.TLabel").pack(anchor="w")
        return frame

    def _sync_cast_controls(self):
        state = "normal" if self.cast_mode.get() == "custom" else "disabled"
        for widget in self._cast_controls:
            widget.configure(state=state)

    def _select_all_cast_slots(self):
        for enabled, count in self.cast_slot_vars.values():
            enabled.set(True)
            count.set("∞")

    def _clear_cast_slots(self):
        for enabled, _count in self.cast_slot_vars.values():
            enabled.set(False)

    def refresh_instances(self):
        self.status.configure(text="●  Đang dò giả lập...", fg="#aa78d5")
        threading.Thread(target=self._discover_worker, daemon=True).start()

    def _discover_worker(self):
        try:
            conf = emulator.find_bluestacks_conf()
            adb = emulator.find_bluestacks_adb(conf_path=conf)
            windows_prelim = emulator.list_bluestacks_windows()
            keys = [window.instance_key for window in windows_prelim if window.instance_key]
            instances = emulator.parse_bluestacks_conf(conf, running_keys=keys) if conf else []
            windows = emulator.list_bluestacks_windows(instances) if instances else windows_prelim
            status_by_key = {window.instance_key: window for window in windows if window.instance_key}
            rows = []
            for inst in instances:
                window = status_by_key.get(inst.key)
                label = f"{inst.display_name}  ·  {inst.key}"
                label += "  ·  đang mở" if window else "  ·  đã tắt"
                rows.append((label, inst.key, inst.adb_port, inst.adb_enabled))
            if not rows:
                for idx, window in enumerate(windows):
                    key = window.instance_key or str(idx)
                    rows.append((f"{window.title or 'BlueStacks'}  ·  {key}  ·  đang mở", key, None, False))
            self.events.put(("instances", (conf, adb, rows, None)))
        except Exception as exc:
            self.events.put(("instances", (None, None, [], str(exc))))

    def _drain_events(self):
        try:
            while True:
                event, payload = self.events.get_nowait()
                if event == "instances":
                    self._apply_instances(payload)
                elif event == "log":
                    self._append_log(str(payload))
                elif event == "bot_exit":
                    key, code = payload
                    self._bot_finished(key, code)
        except queue.Empty:
            pass
        self.root.after(120, self._drain_events)

    def _apply_instances(self, payload):
        conf, adb, rows, error = payload
        self.conf_path, self.adb_path = conf, adb
        previous = self.instance_choice.get()
        self.instances = {label: key for label, key, _, _ in rows}
        labels = list(self.instances)
        self.instance_labels = labels
        self.instance_box.configure(values=labels)
        for child in self.instance_rows.winfo_children():
            child.destroy()
        self.instance_controls.clear()
        for label in labels:
            key = self.instances[label]
            row = ttk.Frame(self.instance_rows, style="Card.TFrame")
            row.pack(fill="x", pady=2)
            ttk.Label(row, text=label, style="Muted.TLabel", wraplength=210).pack(side="left", fill="x", expand=True)
            start = ttk.Button(row, text="▶ Chạy", style="Accent.TButton", command=lambda instance=key: self.start_instance(instance))
            start.pack(side="left", padx=(4, 2))
            stop = ttk.Button(row, text="■ Dừng", style="Stop.TButton", command=lambda instance=key: self.stop_instance(instance), state="disabled")
            stop.pack(side="left", padx=(2, 0))
            self.instance_controls[key] = (start, stop)
            process = self.bot_processes.get(key)
            if process is not None and process.poll() is None:
                start.configure(state="disabled")
                stop.configure(state="normal")
        if previous in labels:
            self.instance_choice.set(previous)
        elif labels:
            self.instance_choice.set(labels[0])
        if error and not rows:
            self.instance_hint.configure(text=f"Không dò được tự động: {error}\nBạn có thể chọn HD-Player.exe ở trên.")
            self.status.configure(text="●  Chưa tìm thấy BlueStacks", fg="#aa78d5")
        elif rows:
            running = sum("đang mở" in row[0] for row in rows)
            self.instance_hint.configure(text=f"{len(rows)} instance · {running} đang mở" + (f"\nConfig: {conf}" if conf else ""))
            self.status.configure(text="●  Sẵn sàng", fg="#39a995")
            self._append_log(f"Đã nhận diện {len(rows)} instance BlueStacks.")
        else:
            self.instance_hint.configure(text="Không tìm thấy instance. Hãy kiểm tra BlueStacks đã cài đặt hoặc chọn file HD-Player.exe.")
            self.status.configure(text="●  Chưa có instance", fg="#aa78d5")

    def _browse_player(self):
        path = filedialog.askopenfilename(title="Chọn BlueStacks HD-Player.exe", filetypes=(("HD-Player.exe", "HD-Player.exe"), ("Executable", "*.exe")))
        if path:
            self.player_path.set(path)

    def _selected_key(self):
        choice = self.instance_choice.get().strip()
        return self.instances.get(choice, choice)

    def _resolve_player(self):
        raw = self.player_path.get().strip()
        player = None
        if raw:
            player = Path(raw).expanduser()
            if player.is_dir():
                player /= "HD-Player.exe"
            if not player.is_file():
                raise FileNotFoundError(f"Không tìm thấy HD-Player.exe tại: {player}")
        else:
            for candidate in (
                (self.adb_path.parent / "HD-Player.exe") if self.adb_path else None,
                (self.conf_path.parent / "HD-Player.exe") if self.conf_path else None,
                (self.conf_path.parent.parent / "HD-Player.exe") if self.conf_path else None,
            ):
                if candidate and candidate.is_file():
                    player = candidate
                    break
            if player is None:
                adb = emulator.find_bluestacks_adb(conf_path=self.conf_path)
                candidate = adb.parent / "HD-Player.exe"
                if candidate.is_file():
                    player = candidate
        if player is None:
            raise FileNotFoundError("Không tìm thấy HD-Player.exe. Hãy dùng nút Chọn để duyệt tới file này.")

        if self.adb_path is None:
            for name in ("HD-Adb.exe", "adb.exe"):
                candidate = player.parent / name
                if candidate.is_file():
                    self.adb_path = candidate
                    break
        if self.conf_path is None and self.adb_path is not None:
            self.conf_path = emulator.find_bluestacks_conf(adb_path=self.adb_path)
        return player

    def open_bluestacks(self):
        try:
            player = self._resolve_player()
            key = self._selected_key()
            command = [str(player)]
            if key:
                command.extend(("--instance", key))
            creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen(command, cwd=str(player.parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=creationflags)
            self.status.configure(text="●  Đang mở BlueStacks", fg="#39a995")
            self._append_log(f"Đã gửi lệnh mở BlueStacks: {' '.join(command)}")
        except Exception as exc:
            messagebox.showerror("Không mở được BlueStacks", str(exc), parent=self.root)
            self._append_log(f"LỖI mở BlueStacks: {exc}")

    def _build_autoplay_command(self, key=None):
        seconds_text = self.seconds.get().strip()
        try:
            seconds = float(seconds_text)
            gems = int(self.upgrade_gems.get().strip())
        except ValueError as exc:
            raise ValueError("Thời gian và ngưỡng kim cương phải là số hợp lệ.") from exc
        if seconds < 0 or gems < 1:
            raise ValueError("Thời gian phải >= 0 và ngưỡng kim cương phải >= 1.")
        key = key or self._selected_key()
        if not key:
            raise ValueError("Chưa có instance BlueStacks. Hãy làm mới danh sách hoặc nhập mã instance.")
        if getattr(sys, "frozen", False):
            worker = ROOT / "AutoGC-worker.exe"
            if not worker.is_file():
                raise FileNotFoundError("Thiếu AutoGC-worker.exe. Hãy giải nén toàn bộ thư mục AutoGC.")
            command = [str(worker)]
        else:
            executable = sys.executable
            name = Path(executable).name
            if name.lower().startswith("pythonw"):
                # Shortcut launches run the GUI under pythonw.exe (no console);
                # switch the worker to the console interpreter so its log output
                # reaches the GUI through the pipe (CREATE_NO_WINDOW hides it).
                console_python = Path(executable).with_name("python" + name[7:])
                if console_python.is_file():
                    executable = str(console_python)
            command = [executable, "-u", str(ROOT / "autoplay.py")]
        command += ["--instance", key, "--mode", self.mode.get(), "--seconds", str(seconds)]
        if self.tap_enabled.get():
            command.append("--tap")
        command.append("--auto-captcha" if self.captcha_enabled.get() else "--no-auto-captcha")
        command.append("--ads" if self.ads_enabled.get() else "--no-ads")
        command.append("--humanize" if self.humanize_enabled.get() else "--no-humanize")
        if self.upgrade.get() == "Hero":
            command += ["--upgrade-hero", str(gems), "--hero-slot", self.hero_slot.get()]
        elif self.upgrade.get() == "Tháp":
            command += ["--upgrade-tower", str(gems)]
        cast_mode = self.cast_mode.get() if getattr(self, "cast_mode", None) else "auto"
        if cast_mode not in ("auto", "custom"):
            raise ValueError("Chế độ cast skill phải là Tự động hoặc Tùy chỉnh.")
        if cast_mode == "custom":
            parts = []
            for token, (enabled, count) in (getattr(self, "cast_slot_vars", None) or {}).items():
                if not enabled.get():
                    continue
                text = str(count.get()).strip().lower()
                if text in ("∞", "inf", "infinity", "unlimited", "*"):
                    parts.append(f"{token}=inf")
                    continue
                try:
                    limit = int(text)
                except ValueError:
                    raise ValueError(f"Số lần cast cho {token} phải là số >= 1 hoặc ∞ (hiện nhập: {count.get()!r}).") from None
                if limit < 1:
                    raise ValueError(f"Số lần cast cho {token} phải là số >= 1 hoặc ∞.")
                parts.append(f"{token}={limit}")
            if not parts:
                raise ValueError("Chế độ cast tùy chỉnh: hãy chọn ít nhất 1 ô skill để cast.")
            command += ["--cast-mode", "custom", "--cast-plan", ",".join(parts)]
        if self.adb_path:
            command += ["--adb", str(self.adb_path)]
        if self.conf_path:
            command += ["--conf", str(self.conf_path)]
        return command

    def start_bot(self):
        # The main action remains a shortcut for the currently selected instance.
        key = self._selected_key()
        if not key:
            messagebox.showerror("Kiểm tra cấu hình", "Chọn instance BlueStacks.", parent=self.root)
            return
        self.start_instance(key)

    def start_instance(self, key):
        existing = self.bot_processes.get(key)
        if existing is not None and existing.poll() is None:
            self._append_log(f"[{key}] Đã chạy; hãy dùng nút Dừng riêng.")
            return
        try:
            command = self._build_autoplay_command(key)
        except Exception as exc:
            messagebox.showerror("Kiểm tra cấu hình", str(exc), parent=self.root)
            return
        if self.tap_enabled.get() and not messagebox.askyesno("Xác nhận điều khiển game", f"AutoGC sẽ gửi thao tác chạm thật vào instance {key}. Bạn đã mở Grow Castle trên instance này?", parent=self.root):
            return
        mode = "CHẠM THẬT" if self.tap_enabled.get() else "XEM TRƯỚC (không bấm)"
        self._append_log(f"[{key}] Khởi chạy ({mode}): {' '.join(command)}")
        try:
            process = subprocess.Popen(command, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1, env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as exc:
            messagebox.showerror("Không khởi chạy được AutoGC", str(exc), parent=self.root)
            return
        self.bot_processes[key] = process
        self.bot_process = process
        if key in self.instance_controls:
            self.instance_controls[key][0].configure(state="disabled")
            self.instance_controls[key][1].configure(state="normal")
        self.stop_button.configure(state="normal")
        threading.Thread(target=self._read_bot_output, args=(process, key), daemon=True).start()
        self._update_running_status()

    def _read_bot_output(self, process, key):
        if process.stdout:
            for line in process.stdout:
                self.events.put(("log", f"[{key}] {line.rstrip()}"))
        code = process.wait()
        self.events.put(("bot_exit", (key, code)))

    def stop_instance(self, key):
        process = self.bot_processes.get(key)
        if process and process.poll() is None:
            process.terminate()
            self._append_log(f"[{key}] Đã gửi yêu cầu dừng AutoGC.")
        else:
            self._append_log(f"[{key}] Không chạy.")

    def stop_bot(self):
        # Legacy global stop button stops all active sessions.
        for key, process in list(self.bot_processes.items()):
            if process.poll() is None:
                process.terminate()
                self._append_log(f"[{key}] Đã gửi yêu cầu dừng AutoGC.")

    def _bot_finished(self, key, code):
        self._append_log(f"[{key}] AutoGC kết thúc (mã thoát {code}).")
        process = self.bot_processes.get(key)
        if process is not None and process.poll() is not None:
            self.bot_processes.pop(key, None)
        running = sum(p.poll() is None for p in self.bot_processes.values())
        controls = self.instance_controls.get(key)
        if controls:
            controls[0].configure(state="normal")
            controls[1].configure(state="disabled")
        self.bot_process = next((p for p in self.bot_processes.values() if p.poll() is None), None)
        self._update_running_status()

    def _update_running_status(self):
        running = sum(p.poll() is None for p in self.bot_processes.values())
        self.start_button.configure(state="normal")
        self.stop_button.configure(state="normal" if running else "disabled")
        self.status.configure(text=f"●  {running} instance đang chạy" if running else "●  Sẵn sàng", fg="#53bdb7" if running else "#164a73")

    def _append_log(self, line):
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _close(self):
        running = [p for p in self.bot_processes.values() if p.poll() is None]
        if running:
            if not messagebox.askyesno("Thoát giao diện", f"Có {len(running)} AutoGC đang chạy. Dừng tất cả và đóng giao diện?", parent=self.root):
                return
            for process in running:
                process.terminate()
        self.root.destroy()


def _redirect_stdio_to_log():
    """Keep shortcut (pythonw.exe) launches debuggable without a terminal."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        log_dir = ROOT / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        stream = open(log_dir / "gui.log", "a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        return
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


def main():
    _redirect_stdio_to_log()
    if sys.platform != "win32":
        print("Giao diện AutoGC và điều khiển BlueStacks được thiết kế để chạy trên Windows.", file=sys.stderr)
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AutoGC.Desktop")
    root = tk.Tk()
    AutoGCGui(root)
    root.mainloop()


if __name__ == "__main__":
    main()
