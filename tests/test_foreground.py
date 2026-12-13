"""The window in front (2026-11-11): what the voice helper says is in front, for the widget's request
rules. Windows used here are message-only windows this test makes; nothing is clicked or shown."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'widget' / 'helper'))
sys.path.insert(0, str(ROOT / 'mcp_servers'))
import voice_helper as vh  # noqa: E402


def window(title):
    """A real (message-only, never visible) window with this title."""
    return vh.user32.CreateWindowExW(0, 'STATIC', title, 0, 0, 0, 0, 0, vh.HWND_MESSAGE, None, None, None)


class Foreground(unittest.TestCase):
    def setUp(self):
        self.made = []

    def tearDown(self):
        for hwnd in self.made:
            vh.user32.DestroyWindow(hwnd)

    def info(self, title):
        hwnd = window(title)
        self.made.append(hwnd)
        return vh.foreground_info(hwnd)

    def test_title_and_program(self):
        info = self.info('Lab 3  -  Google Sheets - Google Chrome')
        self.assertEqual(info['title'], 'Lab 3 - Google Sheets - Google Chrome')  # spaces collapsed
        self.assertTrue(info['process'].lower().startswith('python'))
        self.assertFalse(info['messaging'] or info['desktop'])

    def test_messaging_title_withheld(self):
        for title in ('WhatsApp', 'Inbox (3) - bhanu@example.com - Gmail', 'Chat | Microsoft Teams'):
            info = self.info(title)
            self.assertTrue(info['messaging'], title)
            self.assertEqual(info['title'], '', title)

    def test_same_rule_as_desktop_tools(self):
        import messaging
        self.assertEqual(vh.is_messaging.__module__, 'student_twin_messaging')  # loaded from mcp_servers
        self.assertEqual(vh.is_messaging('Lab 3', 'chrome.exe'), messaging.is_messaging('Lab 3', 'chrome.exe'))

    def test_desktop(self):
        progman = vh.user32.FindWindowW('Progman', None)
        if not progman:
            self.skipTest('no desktop window in this session')
        self.assertTrue(vh.foreground_info(progman)['desktop'])

    def test_none(self):
        with patch.object(vh, '_last_other', None):
            self.assertEqual(vh.foreground_info(), {})


if __name__ == '__main__':
    unittest.main()
