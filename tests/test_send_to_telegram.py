"""send_to_telegram (2026-11-26): the widget's twin sends Bhanu's own Telegram chat a message through
`hermes send -t telegram`, with the text in a UTF-8 file; failures come back as "Not sent". Hermes
is faked."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'mcp_servers'))


class SendToTelegram(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import desktop
        except ImportError as exc:  # needs the twin's venv (mcp, uiautomation)
            raise unittest.SkipTest(f'desktop.py not importable here: {exc}')
        cls.d = desktop

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.calls = []
        self.code, self.err = 0, ''

        def run(args, **kw):
            self.calls.append((args, Path(args[-1]).read_text(encoding='utf-8')))
            return subprocess.CompletedProcess(args, self.code, '', self.err)
        self.patches = [patch.object(self.d, '_DATA', Path(self.tmp.name)),
                        patch.object(self.d.subprocess, 'run', run)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_sends_to_his_chat_and_cleans_up(self):
        self.assertEqual(self.d.send_to_telegram('Questions for Winston — 1. Rightkey’s next market?'),
                         "Sent to Bhanu's Telegram chat.")
        args, body = self.calls[0]
        self.assertEqual(args[1:5], ['send', '-t', 'telegram', '-q'])
        self.assertEqual(body, 'Questions for Winston — 1. Rightkey’s next market?')
        self.assertFalse(Path(args[-1]).exists())

    def test_failure_is_reported(self):
        self.code, self.err = 1, 'error: telegram not configured\n'
        self.assertEqual(self.d.send_to_telegram('hi'), 'Not sent: error: telegram not configured.')

    def test_empty_or_too_long_is_refused_without_sending(self):
        self.assertIn('empty', self.d.send_to_telegram('  '))
        self.assertIn('limit', self.d.send_to_telegram('x' * 20_001))
        self.assertEqual(self.calls, [])


if __name__ == '__main__':
    unittest.main()
