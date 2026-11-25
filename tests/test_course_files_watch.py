"""The Telegram message after the course-files job saved new SPeCTRUM files (2026-11-21): grouped
by folder, new folders marked, nothing sent when nothing was saved."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'mcp_servers'))
sys.path.insert(0, str(ROOT / 'scripts'))


class NewFilesMessage(unittest.TestCase):
    def test_grouped_by_folder_and_new_folders_marked(self):
        import course_files as cf
        import course_files_watch as watch
        root = Path(tempfile.gettempdir()) / 'University Malaya'
        mm = root / 'Mathematical Methods 1'
        saved = [('SIF1017', mm / 'Chapter 4 - Matrices' / 'Part 1.pdf', True),
                 ('SIF1017', mm / 'Chapter 4 - Matrices' / 'Part 2.pdf', False),
                 ('SIF1017', mm / 'Tutorials' / 'Tutorial 1 - Answer.pdf', False)]
        with patch.object(cf, 'root', lambda: root):
            text = watch.message({'saved': saved, 'waiting': 2, 'failed': []})
            self.assertEqual(watch.message({'saved': [], 'waiting': 0, 'failed': ['x']}), '')
        self.assertEqual(text.splitlines(), [
            'New on SPeCTRUM: 3 files saved to your course folders.',
            '• Mathematical Methods 1 › Chapter 4 - Matrices (new folder): Part 1.pdf, Part 2.pdf',
            '• Mathematical Methods 1 › Tutorials: Tutorial 1 - Answer.pdf',
            '2 more wait for the next run, to keep each run under 200 MB.'])


if __name__ == '__main__':
    unittest.main()
