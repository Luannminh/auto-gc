"""pywebview desktop shell for AutoGC; the automation backend remains autoplay.py."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
import json
import os
import queue
import subprocess
import sys
import threading
import time

import emulator

ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
DRAGON_NAMES = ("green", "black", "red", "sin", "legendary", "bone", "ancient")
DUNGEON_NAMES = ("beginner", "intermediate", "expert")
CAST_GUI_SLOTS = (("archer1", "Archer 1"), ("archer2", "Archer 2"), *((f"hero{idx}", f"Hero · ô {idx}") for idx in range(1, 4)), *((f"skill{idx}", f"Skill {idx} · ô {idx + 3}") for idx in range(1, 10)))
# Settings survive a restart: the GUI restores the configuration of every
# instance it has seen and uses the last one as the default for new instances.
SETTINGS_FILENAME = ".autogc-settings.json"
SETTINGS_VERSION = 1
CONFIG_TEXT_KEYS = ("mode", "seconds", "upgrade", "upgrade_gems", "hero_slot",
                    "smith_hp_threshold", "skip_close_cast", "cast_mode",
                    "dragon", "dungeon", "salvage_every", "salvage_count")
CONFIG_FLAG_KEYS = ("tap", "captcha", "ads", "humanize", "boss_cast_enabled", "boss_only_slot9",
                    "salvage_purple")


def _as_flag(value):
    """Coerce a stored/JSON flag to bool without turning 'false' into True."""
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def clean_config(config):
    """Keep only known AutoGC keys so an older or hand-edited file stays usable."""
    if not isinstance(config, Mapping):
        return {}
    clean = {}
    for key in CONFIG_TEXT_KEYS:
        if key in config and config[key] is not None:
            clean[key] = str(config[key])
    for key in CONFIG_FLAG_KEYS:
        if key in config:
            clean[key] = _as_flag(config[key])
    boss_cast = config.get("boss_cast")
    if isinstance(boss_cast, Mapping):
        clean["boss_cast"] = {token: _as_flag(boss_cast.get(token, False)) for token, _label in CAST_GUI_SLOTS}
    cast = config.get("cast")
    if isinstance(cast, Mapping):
        slots = {}
        for token, _label in CAST_GUI_SLOTS:
            entry = cast.get(token)
            if isinstance(entry, Mapping):
                slots[token] = {"enabled": _as_flag(entry.get("enabled", False)),
                                "count": str(entry.get("count", "∞") or "∞")}
            elif isinstance(entry, bool):
                slots[token] = {"enabled": entry, "count": "∞"}
        clean["cast"] = slots
    return clean


class _Value:
    """Tiny .get() adapter lets the legacy command builder stay unchanged."""
    def __init__(self, value):
        self.value = value
    def get(self):
        return self.value


class AutoGCGui:
    """Python API exposed to the browser UI through pywebview."""
    def __init__(self, settings_path=None):
        self.conf_path = None
        self.adb_path = None
        self.player_path = None
        self.processes = {}
        self.events = queue.Queue()
        self.lock = threading.RLock()
        self._window = None  # private: prevent pywebview API introspecting the native Window object
        self.instances = []
        self.settings_path = Path(settings_path) if settings_path else (ROOT / SETTINGS_FILENAME)
        saved_player = self._read_settings().get("player_path")
        self.player_path = Path(saved_player) if saved_player else None

    def _selected_key(self):
        return ""

    # ---------------------------------------------------------------- settings
    def _settings_file(self):
        return Path(getattr(self, "settings_path", None) or (ROOT / SETTINGS_FILENAME))

    def _read_settings(self):
        """Load the saved settings document, tolerating a missing or broken file."""
        document = {}
        try:
            document = json.loads(self._settings_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            document = {}
        if not isinstance(document, Mapping):
            document = {}
        raw_instances = document.get("instances")
        instances = {}
        if isinstance(raw_instances, Mapping):
            for key, value in raw_instances.items():
                if isinstance(value, Mapping):
                    instances[str(key)] = clean_config(value)
        return {
            "version": SETTINGS_VERSION,
            "instances": instances,
            "defaults": clean_config(document.get("defaults")),
            "last_key": str(document.get("last_key") or ""),
            "player_path": str(document.get("player_path") or ""),
        }

    def _write_settings(self, document):
        """Write the settings atomically; fall back to the home folder if read-only."""
        payload = json.dumps(document, ensure_ascii=False, indent=2)
        candidates = [self._settings_file(), Path.home() / SETTINGS_FILENAME]
        last_error = None
        for path in candidates:
            temporary = path.with_name(path.name + ".tmp")
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                temporary.write_text(payload, encoding="utf-8")
                os.replace(temporary, path)
            except OSError as exc:
                last_error = exc
                try:
                    temporary.unlink()
                except OSError:
                    pass
                continue
            self.settings_path = path
            return path
        raise last_error

    def _remember_config(self, key, config):
        """Persist one instance configuration; never let a write error stop a run."""
        key = str(key or "")
        if not key:
            return
        cleaned = clean_config(config)
        try:
            with self.lock:
                document = self._read_settings()
                document["instances"][key] = cleaned
                document["defaults"] = cleaned
                document["last_key"] = key
                self._write_settings(document)
        except OSError as exc:
            self.events.put({"type": "log", "message": f"Không lưu được thiết lập: {exc}"})

    def _remember_player_path(self, path):
        """Keep the chosen HD-Player.exe so the next launch can open BlueStacks."""
        self.player_path = Path(path)
        try:
            with self.lock:
                document = self._read_settings()
                document["player_path"] = str(path)
                self._write_settings(document)
        except OSError as exc:
            self.events.put({"type": "log", "message": f"Không lưu được đường dẫn BlueStacks: {exc}"})

    def load_settings(self):
        """Return the saved per-instance configurations for the browser UI."""
        try:
            document = self._read_settings()
        except OSError as exc:  # pragma: no cover - defensive
            return {"ok": False, "error": str(exc), "instances": {}, "defaults": {}, "last_key": ""}
        return {"ok": True, **document, "path": str(self._settings_file())}

    def save_settings(self, settings):
        """Merge the configurations the UI sends into the settings file."""
        if not isinstance(settings, Mapping):
            return {"ok": False, "error": "Thiết lập không hợp lệ."}
        with self.lock:
            document = self._read_settings()
            instances = settings.get("instances")
            if isinstance(instances, Mapping):
                document["instances"] = {str(key): clean_config(value)
                                        for key, value in instances.items()
                                        if isinstance(value, Mapping)}
            if "defaults" in settings:
                document["defaults"] = clean_config(settings.get("defaults"))
            if "last_key" in settings:
                document["last_key"] = str(settings.get("last_key") or "")
            if "player_path" in settings:
                document["player_path"] = str(settings.get("player_path") or "")
                self.player_path = Path(document["player_path"]) if document["player_path"] else None
            try:
                path = self._write_settings(document)
            except OSError as exc:
                return {"ok": False, "error": f"Không lưu được thiết lập: {exc}"}
        return {"ok": True, **document, "path": str(path)}

    # Kept as a headless-testable discovery adapter; the web API uses scan_instances.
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
        if self.mode.get() == "dragon":
            if self.dragon.get() not in DRAGON_NAMES:
                raise ValueError("Loại rồng không hợp lệ.")
            try:
                salvage_every, salvage_count = int(self.salvage_every.get()), int(self.salvage_count.get())
            except ValueError:
                raise ValueError("Số lượt giữa mỗi lần rã và số đồ rã phải là số nguyên.") from None
            if salvage_every < 0 or salvage_count < 1:
                raise ValueError("Số lượt giữa mỗi lần rã phải >= 0 và số đồ rã phải >= 1.")
            command += ["--dragon", self.dragon.get(), "--salvage-every", str(salvage_every),
                        "--salvage-count", str(salvage_count)]
            if self.salvage_purple.get():
                command.append("--salvage-purple")
        elif self.mode.get() == "dungeon":
            if self.dungeon.get() not in DUNGEON_NAMES:
                raise ValueError("Loại dungeon không hợp lệ.")
            command += ["--dungeon", self.dungeon.get()]
        if self.tap_enabled.get():
            command.append("--tap")
        command.append("--auto-captcha" if self.captcha_enabled.get() else "--no-auto-captcha")
        command.append("--ads" if self.ads_enabled.get() else "--no-ads")
        command.append("--humanize" if self.humanize_enabled.get() else "--no-humanize")
        if self.upgrade.get() == "Hero":
            command += ["--upgrade-hero", str(gems), "--hero-slot", self.hero_slot.get()]
        elif self.upgrade.get() == "Tháp":
            command += ["--upgrade-tower", str(gems)]
        smith_threshold_var = getattr(self, "smith_hp_threshold", None)
        smith_hp_threshold = smith_threshold_var.get() if smith_threshold_var else "50"
        try:
            smith_hp_threshold = int(smith_hp_threshold)
        except (TypeError, ValueError):
            raise ValueError("Ngưỡng máu Smith phải là số từ 1 đến 100.") from None
        if not 1 <= smith_hp_threshold <= 100:
            raise ValueError("Ngưỡng máu Smith phải là số từ 1 đến 100.")
        command += ["--smith-hp-threshold", str(smith_hp_threshold)]
        skip_close_cast_var = getattr(self, "skip_close_cast", None)
        skip_close_cast = skip_close_cast_var.get().strip() if skip_close_cast_var else ""
        if skip_close_cast:
            if skip_close_cast not in {token for token, _label in CAST_GUI_SLOTS}:
                raise ValueError("Ô skill cast sớm sau khi đóng bảng Skip không hợp lệ.")
            command += ["--skip-close-cast", skip_close_cast]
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
        boss_enabled = getattr(self, "boss_cast_enabled", None)
        if boss_enabled and boss_enabled.get():
            boss_vars = getattr(self, "boss_cast_vars", {}) or {}
            boss_slots = [token for token, _label in CAST_GUI_SLOTS
                          if token in boss_vars and boss_vars[token].get()]
            if not boss_slots:
                raise ValueError("Đã bật ưu tiên Boss nhưng chưa chọn ô skill nào.")
            command += ["--boss-cast-slots", ",".join(boss_slots)]
        # Slot 9 (Hero slot 12) only waits for the Boss when the user asks for it
        # or picks it in the Boss grid; otherwise it casts like every other skill.
        boss_only_slot9 = getattr(self, "boss_only_slot9", None)
        if boss_only_slot9 is not None:
            command.append("--boss-only-slot9" if boss_only_slot9.get() else "--no-boss-only-slot9")
        if self.adb_path:
            command += ["--adb", str(self.adb_path)]
        if self.conf_path:
            command += ["--conf", str(self.conf_path)]
        return command

    def scan_instances(self):
        try:
            conf = emulator.find_bluestacks_conf()
            adb = emulator.find_bluestacks_adb(conf_path=conf)
            preliminary = emulator.list_bluestacks_windows()
            running_keys = [w.instance_key for w in preliminary if w.instance_key]
            parsed = emulator.parse_bluestacks_conf(conf, running_keys=running_keys) if conf else []
            windows = emulator.list_bluestacks_windows(parsed) if parsed else preliminary
            window_map = {w.instance_key: w for w in windows if w.instance_key}
            rows = []
            for inst in parsed:
                active = window_map.get(inst.key)
                rows.append({"label": f"{inst.display_name} · {inst.key}", "key": inst.key,
                             "port": inst.adb_port, "adb_enabled": inst.adb_enabled,
                             "running": bool(active), "window": active.title if active else ""})
            if not rows:
                for idx, window in enumerate(windows):
                    key = window.instance_key or str(idx)
                    rows.append({"label": f"{window.title or 'BlueStacks'} · {key}", "key": key,
                                 "port": None, "adb_enabled": False, "running": True, "window": window.title})
            self.conf_path, self.adb_path, self.instances = conf, adb, rows
            self.events.put({"type": "log", "message": f"Đã nhận diện {len(rows)} instance BlueStacks."})
            return {"ok": True, "instances": rows, "player_path": str(self.player_path or "")}
        except Exception as exc:
            return {"ok": False, "error": str(exc), "instances": []}

    def choose_player(self):
        try:
            import webview
            window = self._window or (webview.windows[0] if webview.windows else None)
            if not window:
                return {"ok": False, "error": "Cửa sổ giao diện chưa sẵn sàng."}
            selection = window.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False,
                                                  file_types=("Executable (*.exe)", "All files (*.*)"))
            if selection:
                self.player_path = Path(selection[0])
                self._remember_player_path(self.player_path)
                return {"ok": True, "path": str(self.player_path)}
            return {"ok": False, "cancelled": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _resolve_player(self):
        player = Path(self.player_path).expanduser() if self.player_path else None
        candidates = [player,
            self.adb_path.parent / "HD-Player.exe" if self.adb_path else None,
            self.conf_path.parent / "HD-Player.exe" if self.conf_path else None,
            self.conf_path.parent.parent / "HD-Player.exe" if self.conf_path else None]
        player = next((p for p in candidates if p and p.is_file()), None)
        if player is None:
            raise FileNotFoundError("Không tìm thấy HD-Player.exe. Hãy nhấn Chọn để duyệt tới file.")
        if self.adb_path is None:
            for name in ("HD-Adb.exe", "adb.exe"):
                if (player.parent / name).is_file():
                    self.adb_path = player.parent / name
                    break
        if self.conf_path is None and self.adb_path:
            self.conf_path = emulator.find_bluestacks_conf(adb_path=self.adb_path)
        return player

    def open_bluestacks(self, key):
        try:
            player = self._resolve_player()
            command = [str(player), "--instance", str(key)] if key else [str(player)]
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen(command, cwd=str(player.parent), stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
            self.events.put({"type": "log", "message": f"[{key}] Đã gửi lệnh mở BlueStacks."})
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def start_instance(self, key, config):
        key = str(key or "").strip()
        if not key:
            return {"ok": False, "error": "Thiếu mã instance."}
        with self.lock:
            current = self.processes.get(key)
            if current and current.poll() is None:
                return {"ok": False, "error": "Instance này đang chạy."}
            try:
                context = SimpleNamespace(
                    seconds=_Value(str(config.get("seconds", "0"))),
                    upgrade_gems=_Value(str(config.get("upgrade_gems", "50"))),
                    mode=_Value(str(config.get("mode", "wave"))),
                    dragon=_Value(str(config.get("dragon", "legendary"))),
                    dungeon=_Value(str(config.get("dungeon", "beginner"))),
                    salvage_every=_Value(str(config.get("salvage_every", "10"))),
                    salvage_count=_Value(str(config.get("salvage_count", "10"))),
                    salvage_purple=_Value(_as_flag(config.get("salvage_purple", False))),
                    tap_enabled=_Value(bool(config.get("tap", False))),
                    captcha_enabled=_Value(bool(config.get("captcha", True))),
                    ads_enabled=_Value(bool(config.get("ads", True))),
                    humanize_enabled=_Value(bool(config.get("humanize", True))),
                    upgrade=_Value(str(config.get("upgrade", "Không nâng cấp"))),
                    hero_slot=_Value(str(config.get("hero_slot", "3"))),
                    smith_hp_threshold=_Value(str(config.get("smith_hp_threshold", 50))),
                    skip_close_cast=_Value(str(config.get("skip_close_cast", ""))),
                    cast_mode=_Value(str(config.get("cast_mode", "auto"))),
                    boss_cast_enabled=_Value(bool(config.get("boss_cast_enabled", False))),
                    boss_only_slot9=_Value(_as_flag(config.get("boss_only_slot9", False))),
                    boss_cast_vars={token: _Value(bool((config.get("boss_cast", {}) or {}).get(token, False)))
                                    for token, _label in CAST_GUI_SLOTS},
                    cast_slot_vars={token: (_Value(bool((config.get("cast", {}) or {}).get(token, {}).get("enabled", False))),
                                            _Value(str((config.get("cast", {}) or {}).get(token, {}).get("count", "∞"))))
                                    for token, _label in CAST_GUI_SLOTS},
                    adb_path=self.adb_path, conf_path=self.conf_path,
                    _selected_key=lambda: key)
                command = AutoGCGui._build_autoplay_command(context, key)
                # Save the settings the user just ran with, so the next launch
                # starts from exactly these values.
                self._remember_config(key, config)
                env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
                process = subprocess.Popen(command, cwd=str(ROOT), stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                    bufsize=1, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                self.processes[key] = process
                self.events.put({"type": "status", "key": key, "running": True})
                self.events.put({"type": "log", "message": f"[{key}] AutoGC đã khởi chạy ({'chạm thật' if config.get('tap') else 'xem trước'})."})
                threading.Thread(target=self._read_output, args=(process, key), daemon=True).start()
                return {"ok": True}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

    def stop_instance(self, key):
        process = self.processes.get(str(key))
        if process and process.poll() is None:
            process.terminate()
            self.events.put({"type": "log", "message": f"[{key}] Đã gửi yêu cầu dừng."})
            return {"ok": True}
        return {"ok": False, "error": "Instance này không chạy."}

    def stop_all(self):
        stopped = 0
        for key, process in list(self.processes.items()):
            if process.poll() is None:
                process.terminate()
                stopped += 1
                self.events.put({"type": "log", "message": f"[{key}] Đã gửi yêu cầu dừng."})
        return {"ok": True, "stopped": stopped}

    def _read_output(self, process, key):
        if process.stdout:
            for line in process.stdout:
                self.events.put({"type": "log", "message": f"[{key}] {line.rstrip()}"})
        code = process.wait()
        self.processes.pop(key, None)
        self.events.put({"type": "status", "key": key, "running": False})
        self.events.put({"type": "log", "message": f"[{key}] AutoGC kết thúc (mã thoát {code})."})

    def poll_events(self):
        events = []
        while True:
            try:
                events.append(self.events.get_nowait())
            except queue.Empty:
                break
        running = [key for key, p in self.processes.items() if p.poll() is None]
        return {"events": events, "running": running}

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
    if sys.platform == "win32":
        import ctypes
        # Makes source-mode pythonw launches group and pin under AutoGC, not Python.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AutoGC.Desktop")
    import webview
    api = AutoGCGui()
    ui_dir = ROOT / "ui"
    if not ui_dir.is_dir() and getattr(sys, "_MEIPASS", None):
        ui_dir = Path(sys._MEIPASS) / "ui"
    window = webview.create_window("AutoGC · Liquid Glass", url=(ui_dir / "index.html").as_uri(),
        js_api=api, width=1240, height=860, min_size=(920, 680), background_color="#f4efe9")
    api._window = window
    webview.start(debug=False)


if __name__ == "__main__":
    main()
