"""Keeping snips (2026-12-11): with "Keep my snips" on, the voice helper saves each snip as a PNG in a
folder per month, and desktop.py refuses that folder to every file tool, so the twin can't open or list
them. Everything happens in a temporary folder; no real clipboard or screen is used."""
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'widget' / 'helper'))
sys.path.insert(0, str(ROOT / 'mcp_servers'))
import voice_helper as vh


class Keeper(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / 'Student Twin Snips'
        self.image = Image.new('RGB', (40, 30), 'red')
        self.keeper = vh.SnipKeeper()
        self.when = time.strptime('2026-12-11 09:30:12', '%Y-%m-%d %H:%M:%S')

    def tearDown(self):
        vh.snip.enabled = True
        self.tmp.cleanup()

    def test_saved_as_png_in_a_folder_per_month(self):
        path = self.keeper._save(self.image, str(self.folder), self.when)
        self.assertEqual(path.parent, self.folder / '2026-12')
        self.assertTrue(path.name.startswith('2026-12-11_09-30-12_'))
        self.assertEqual(path.read_bytes()[:8], b'\x89PNG\r\n\x1a\n')

    def test_two_in_the_same_second_both_kept(self):
        first = self.keeper._save(self.image, str(self.folder), self.when)
        second = self.keeper._save(self.image, str(self.folder), self.when)
        self.assertNotEqual(first, second)
        self.assertEqual(second.stem, f'{first.stem}-2')

    def test_nothing_kept_while_off_or_snips_off(self):
        with patch.object(vh.threading, 'Thread') as thread:
            self.keeper.keep(self.image)  # no folder: the setting is off
            self.keeper.folder = str(self.folder)
            self.keeper.keep(None)  # no image read
            vh.snip.enabled = False
            self.keeper.keep(self.image)  # "Snips go to the twin" off
            thread.assert_not_called()
            vh.snip.enabled = True
            self.keeper.keep(self.image)
            thread.assert_called_once()

    def test_a_failed_save_is_logged_not_raised(self):
        blocker = Path(self.tmp.name) / 'a file'
        blocker.write_text('x')
        with patch.object(vh, 'emit') as emit:
            self.assertIsNone(self.keeper._save(self.image, str(blocker), self.when))
        self.assertIn('snip not kept', emit.call_args.kwargs['message'])


class TwinCantOpenThem(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import desktop
        except ImportError as exc:  # needs the twin's venv (mcp, uiautomation)
            raise unittest.SkipTest(f'desktop.py not importable here: {exc}')
        cls.d = desktop

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name).resolve()
        self.snips = self.home / 'Student Twin Snips'
        (self.snips / '2026-12').mkdir(parents=True)
        (self.snips / '2026-12' / 'a.png').write_bytes(b'x')
        self.patches = [patch.dict(os.environ, {'OneDrive': str(self.home)}),
                        patch.object(self.d, '_allowed_roots', lambda: [self.home]),
                        patch.object(self.d, '_config', lambda: {})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def test_the_default_folder_is_protected(self):
        self.assertIn(self.snips, self.d._protected())

    def test_file_tools_refuse_it(self):
        for folder in (str(self.snips), str(self.snips / '2026-12')):
            self.assertIn('protected folder', self.d._resolve_folder(folder))
        self.assertIn('protected folder', self.d.list_files(str(self.snips)))
        self.assertNotIn('a.png', self.d.list_files(str(self.home), recursive=True))

    def test_not_found_by_its_spoken_name(self):
        self.assertEqual(self.d._find_named_folder('Student Twin Snips', [self.home]), [])

    def test_a_configured_folder_is_protected_and_fails_closed(self):
        other = self.home / 'Elsewhere'
        with patch.object(self.d, '_config', lambda: {'snips_folder': str(other)}):
            self.assertIn(other, self.d._protected())
        with patch.object(self.d, '_config', lambda: {'snips_folder': '%NO_SUCH_VAR%\\Snips'}):
            with self.assertRaises(ValueError):
                self.d._protected()

    def test_no_onedrive_leaves_the_other_tools_working(self):
        def no_onedrive(text):
            raise ValueError('no OneDrive')
        with patch.object(self.d, '_expand_path', no_onedrive):
            self.assertIsNone(self.d._snips_folder())


if __name__ == '__main__':
    unittest.main()
