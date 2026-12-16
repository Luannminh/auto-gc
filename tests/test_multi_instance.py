"""Headless checks for recognizing a second BlueStacks instance."""
import ast
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

from emulator import (
    BlueStacksInstance,
    RunningWindow,
    _CMDLINE_INSTANCE_RE,
    _assign_instance_keys,
    parse_bluestacks_conf,
)

ROOT = Path(__file__).parents[1]


def win(title="", key=None, pid=1):
    return RunningWindow(
        pid=pid,
        root_hwnd=100 + pid,
        viewport_hwnd=200 + pid,
        title=title,
        viewport_size=(1280, 720),
        instance_key=key,
    )


def inst(key, name=None, index=0, suffix=None, port=5555, adb=True):
    return BlueStacksInstance(
        key=key,
        display_name=name or key,
        index=index,
        suffix=suffix,
        adb_port=port,
        adb_enabled=adb,
    )


class ParseConfTests(unittest.TestCase):
    def parse(self, text, running_keys=()):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bluestacks.conf"
            path.write_text(text, encoding="utf-8")
            return parse_bluestacks_conf(path, running_keys=running_keys)

    def test_installed_images_lists_both_instances(self):
        instances = self.parse(
            "bst.installed_images = Pie64,Pie64_1\n"
            "bst.enable_adb_access = 1\n"
            "bst.instance.Pie64.status.adb_port = 5555\n"
            "bst.instance.Pie64_1.status.adb_port = 5565\n"
        )
        self.assertEqual([i.key for i in instances], ["Pie64", "Pie64_1"])
        self.assertEqual(instances[1].serial, "127.0.0.1:5565")
        self.assertEqual(instances[1].suffix, 1)

    def test_stale_installed_images_still_finds_second_instance(self):
        # The conf lists only the first image, but instance 2 has its own ADB
        # port section — it must still be recognized.
        instances = self.parse(
            "bst.installed_images = Pie64\n"
            "bst.enable_adb_access = 1\n"
            "bst.instance.Pie64.status.adb_port = 5555\n"
            "bst.instance.Pie64_1.status.adb_port = 5565\n"
            "bst.instance.Pie64_1.display_name = Phone 2\n"
        )
        self.assertEqual([i.key for i in instances], ["Pie64", "Pie64_1"])
        self.assertEqual(instances[1].display_name, "Phone 2")

    def test_running_key_not_in_conf_is_listed(self):
        instances = self.parse(
            "bst.installed_images = Pie64\n"
            "bst.instance.Pie64.status.adb_port = 5555\n",
            running_keys=["Pie64_1"],
        )
        self.assertEqual([i.key for i in instances], ["Pie64", "Pie64_1"])
        self.assertIsNone(instances[1].adb_port)


class CmdlineRegexTests(unittest.TestCase):
    def match(self, cmdline):
        m = _CMDLINE_INSTANCE_RE.search(cmdline)
        return (m.group(1) or m.group(2)) if m else None

    def test_double_dash_form(self):
        self.assertEqual(self.match('"HD-Player.exe" --instance Pie64_1'), "Pie64_1")

    def test_single_dash_form(self):
        self.assertEqual(self.match("HD-Player.exe -instance Pie64_1"), "Pie64_1")

    def test_equals_form(self):
        self.assertEqual(self.match("HD-Player.exe --instance=Pie64_1"), "Pie64_1")

    def test_quoted_display_name(self):
        self.assertEqual(
            self.match('HD-Player.exe --instance "BlueStacks App Player 1"'),
            "BlueStacks App Player 1",
        )

    def test_similar_flags_do_not_match(self):
        self.assertIsNone(self.match("HD-Player.exe --instances 2"))
        self.assertIsNone(self.match("HD-Player.exe foo-instance bar"))


class AssignInstanceKeysTests(unittest.TestCase):
    def test_cmdline_key_is_kept(self):
        windows = [win(title="Whatever", key="Pie64_1")]
        instances = [inst("Pie64"), inst("Pie64_1", index=1, suffix=1, port=5565)]
        self.assertEqual(_assign_instance_keys(windows, instances)[0].instance_key, "Pie64_1")

    def test_title_matches_display_name_of_second_instance(self):
        windows = [win(title="Phone 2"), win(title="Phone 1", key="Pie64")]
        instances = [
            inst("Pie64", name="Phone 1"),
            inst("Pie64_1", name="Phone 2", index=1, suffix=1, port=5565),
        ]
        paired = _assign_instance_keys(windows, instances)
        self.assertEqual(paired[0].instance_key, "Pie64_1")

    def test_title_suffix_matches_instance_suffix(self):
        windows = [win(title="BlueStacks App Player 1"), win(title="BlueStacks App Player", key="Pie64")]
        instances = [inst("Pie64"), inst("Pie64_1", index=1, suffix=1, port=5565)]
        paired = _assign_instance_keys(windows, instances)
        self.assertEqual(paired[0].instance_key, "Pie64_1")

    def test_single_leftover_window_pairs_with_single_free_instance(self):
        # Window 2 was launched without --instance and its title does not
        # match either display name; with one window and one instance left
        # the pairing is unambiguous.
        windows = [win(title="BlueStacks App Player", key="Pie64"), win(title="")]
        instances = [inst("Pie64"), inst("Pie64_1", index=1, suffix=1, port=5565)]
        paired = _assign_instance_keys(windows, instances)
        self.assertEqual(paired[1].instance_key, "Pie64_1")

    def test_two_leftover_windows_stay_unassigned(self):
        windows = [win(title=""), win(title="")]
        instances = [inst("Pie64"), inst("Pie64_1", index=1, suffix=1, port=5565)]
        paired = _assign_instance_keys(windows, instances)
        self.assertEqual([w.instance_key for w in paired], [None, None])

    def test_no_instances_returns_windows_unchanged(self):
        windows = [win(title="")]
        self.assertEqual(_assign_instance_keys(windows, []), windows)

    def test_windows_unchanged_when_already_keyed(self):
        windows = [win(title="", key="Pie64")]
        instances = [inst("Pie64")]
        paired = _assign_instance_keys(windows, instances)
        self.assertEqual(paired[0].instance_key, "Pie64")


class DiscoverWorkerTests(unittest.TestCase):
    """Exec gui._discover_worker with a stub emulator module."""

    def run_worker(self, instances, prelim_windows, matched_windows, conf=Path("/fake/b.conf")):
        tree = ast.parse((ROOT / "gui.py").read_text(encoding="utf-8"))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "AutoGCGui")
        method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "_discover_worker")
        list_calls = []

        class StubEmulator:
            @staticmethod
            def find_bluestacks_conf():
                return conf

            @staticmethod
            def find_bluestacks_adb(conf_path=None):
                return Path("/fake/HD-Adb.exe")

            @staticmethod
            def list_bluestacks_windows(instances=()):
                list_calls.append(list(instances))
                return prelim_windows if len(list_calls) == 1 else matched_windows

            @staticmethod
            def parse_bluestacks_conf(path, running_keys=()):
                return instances

        namespace = {"emulator": StubEmulator}
        exec(compile(ast.Module(body=[method], type_ignores=[]), "gui.py", "exec"), namespace)
        events = []
        controller = SimpleNamespace(events=SimpleNamespace(put=events.append))
        namespace["_discover_worker"](controller)
        return list_calls, events

    def test_second_pass_receives_instances(self):
        instances = [inst("Pie64"), inst("Pie64_1", index=1, suffix=1, port=5565)]
        prelim = [win(title="BlueStacks App Player", key=None, pid=1), win(title="", key="Pie64_1", pid=2)]
        matched = [win(title="BlueStacks App Player", key="Pie64", pid=1), win(title="", key="Pie64_1", pid=2)]
        list_calls, events = self.run_worker(instances, prelim, matched)
        self.assertEqual(len(list_calls), 2)
        self.assertEqual(list_calls[0], [])
        self.assertEqual(list_calls[1], instances)
        _, payload = events[0]
        conf, adb, rows, error = payload
        self.assertIsNone(error)
        self.assertEqual([row[1] for row in rows], ["Pie64", "Pie64_1"])
        self.assertTrue(all("đang mở" in row[0] for row in rows))

    def test_without_instances_only_one_list_call(self):
        list_calls, events = self.run_worker([], [win(title="Solo")], [])
        self.assertEqual(len(list_calls), 1)
        _, (_, _, rows, error) = events[0]
        self.assertIsNone(error)
        self.assertEqual(len(rows), 1)


if __name__ == "__main__":
    unittest.main()
