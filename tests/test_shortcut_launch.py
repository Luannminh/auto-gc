"""Headless checks for terminal-free GUI launches (pythonw shortcut)."""
import ast
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).parents[1]


class RedirectTests(unittest.TestCase):
    def redirect(self, root, stdout, stderr):
        tree = ast.parse((ROOT / 'gui.py').read_text(encoding='utf-8'))
        function = next(
            n for n in tree.body
            if isinstance(n, ast.FunctionDef) and n.name == '_redirect_stdio_to_log'
        )
        namespace = {
            'ROOT': root,
            'sys': SimpleNamespace(stdout=stdout, stderr=stderr),
        }
        exec(compile(ast.Module(body=[function], type_ignores=[]), 'gui.py', 'exec'), namespace)
        namespace['_redirect_stdio_to_log']()
        return namespace['sys']

    def test_console_streams_are_left_alone(self):
        sentinel_out, sentinel_err = object(), object()
        result = self.redirect(ROOT, sentinel_out, sentinel_err)
        self.assertIs(result.stdout, sentinel_out)
        self.assertIs(result.stderr, sentinel_err)

    def test_missing_streams_open_gui_log(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            result = self.redirect(root, None, None)
            self.assertIsNotNone(result.stdout)
            self.assertIsNotNone(result.stderr)
            self.assertIs(result.stdout, result.stderr)
            self.assertEqual(Path(result.stdout.name), root / 'logs' / 'gui.log')
            result.stdout.write('boom\n')
            result.stdout.close()
            self.assertIn('boom', (root / 'logs' / 'gui.log').read_text(encoding='utf-8'))

    def test_unwritable_log_keeps_streams_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            blocker = Path(directory) / 'logs'
            blocker.write_text('not a directory', encoding='utf-8')
            result = self.redirect(Path(directory), None, None)
            self.assertIsNone(result.stdout)
            self.assertIsNone(result.stderr)


class ShortcutScriptTests(unittest.TestCase):
    def test_script_targets_windowless_pythonw(self):
        script = (ROOT / 'scripts' / 'create-shortcut.ps1').read_text(encoding='utf-8')
        self.assertIn('pythonw.exe', script)
        self.assertIn("Arguments = 'gui.py'", script)
        self.assertIn('WorkingDirectory', script)
        self.assertIn('AutoGC.lnk', script)

    def test_bat_wrapper_runs_the_ps1(self):
        wrapper = (ROOT / 'scripts' / 'create-shortcut.bat').read_text(encoding='utf-8')
        self.assertIn('create-shortcut.ps1', wrapper)
        self.assertIn('-ExecutionPolicy Bypass', wrapper)


if __name__ == '__main__':
    unittest.main()
