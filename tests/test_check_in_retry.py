"""Automatic check-in after a failed submit (2026-12-07): GIG1003's submit got no answer for 20 s
and the reason was lost. check_in() now looks at SPeCTRUM before sending again, so a check-in is
never sent twice, and class_reminders keeps check_in()'s reason for Bhanu. SPeCTRUM is faked."""
from datetime import datetime, timedelta
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'mcp_servers'))
sys.path.insert(0, str(ROOT / 'scripts'))


class CheckInRetry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import portal
            from moodle import MoodleError
        except ImportError as exc:  # needs the twin's venv (mcp)
            raise unittest.SkipTest(f'portal.py not importable here: {exc}')
        cls.p, cls.MoodleError = portal, MoodleError

    def setUp(self):
        start = datetime(2026, 12, 7, 17, 0)
        self.block = SimpleNamespace(code='GIG1003', activity='LEC', location='DK1', start=start,
                                     end=start + timedelta(hours=2))
        self.now = start + timedelta(minutes=5)
        self.submits = []
        self.fail = 1           # how many submits fail
        self.recorded = False   # whether a failed submit still reached SPeCTRUM
        self.session = {'status': '', 'open': True}
        p = self.p
        test = self

        class FakeMoodle:
            def attendance_view(self, cid, cmid, sessid=None, status=None, fresh=False):
                if sessid is None:
                    return {'html': 'view'}
                test.submits.append(status)
                if len(test.submits) <= test.fail:
                    if test.recorded:
                        test.session['status'] = 'Present'
                    raise test.MoodleError("couldn't reach the portal: timed out")
                test.session['status'] = 'Present'
                return {'html': 'done'}

            def attendance_form(self, cid, cmid, sessid):
                return {'html': '<ion-radio value="1">Present'}

            def attendance(self, cid, fresh=False):
                taken = '7' if test.session['status'] else '6'
                return [{'cmid': 9, 'rows': [('Taken sessions', taken), ('Points over taken sessions', f'{taken} / 7')]}]

        acts = [{'cmid': 9, 'rows': [('Taken sessions', '6'), ('Points over taken sessions', '6 / 7')],
                 'sessions': [self.session]}]
        self.patches = [
            patch.object(p, 'match_course', lambda code: (code, {'name': 'Embrace'})),
            patch.object(p, 'course_id', lambda info: 1),
            patch.object(p, 'checked_in', lambda block: False),
            patch.object(p, '_activities', lambda code, cid, fresh=False: acts),
            patch.object(p, 'session_for', lambda block, a: test.session),
            patch.object(p, 'remembered_session', lambda code, block: None),
            patch.object(p, '_session_ids', lambda view: [838573]),
            patch.object(p, '_statuses', lambda html: [(1, 'Present'), (2, 'Absent')]),
            patch.object(p, '_form_messages', lambda html: []),
            patch.object(p, '_snapshot', lambda code, step, page: step),
            patch.object(p, '_log', lambda entry: None),
            patch.object(p, 'moodle', lambda: FakeMoodle()),
            patch.object(p.timetable, 'now', lambda: test.now),
            patch.object(p.time, 'sleep', lambda s: None),
        ]
        for x in self.patches:
            x.start()

    def tearDown(self):
        for x in self.patches:
            x.stop()

    def check_in(self):
        return self.p._check_in(self.block, self.block.start + timedelta(minutes=15))

    def test_a_failed_submit_is_sent_once_more(self):
        self.assertTrue(self.check_in().startswith('Checked in on SPeCTRUM for GIG1003'))
        self.assertEqual(self.submits, [1, 1])

    def test_a_failed_submit_that_was_recorded_is_not_sent_again(self):
        self.recorded = True
        self.assertTrue(self.check_in().startswith('Checked in on SPeCTRUM for GIG1003'))
        self.assertEqual(self.submits, [1])

    def test_two_failures_give_the_reason(self):
        self.fail = 2
        self.assertIn('timed out', self.check_in())
        self.assertEqual(self.submits, [1, 1])

    def test_no_second_submit_after_the_deadline(self):
        self.now = self.block.start + timedelta(minutes=15)
        text = self.check_in()
        self.assertIn('window has ended', text)
        self.assertEqual(self.submits, [])


class Reason(unittest.TestCase):
    def test_hints_for_the_model_are_cut(self):
        try:
            import class_reminders as cr
        except ImportError as exc:
            raise unittest.SkipTest(f'class_reminders.py not importable here: {exc}')
        self.assertEqual(cr.reason("Couldn't reach SPeCTRUM for GIG1003: timed out. Check in yourself if you can."),
                         "Couldn't reach SPeCTRUM for GIG1003: timed out.")
        self.assertEqual(cr.reason('Tried to check in for X (s), but totals didn\'t change. Call attendance_today to confirm.'),
                         "Tried to check in for X (s), but totals didn't change.")
        self.assertEqual(cr.LAST_TRY_BEFORE, timedelta(minutes=3))


if __name__ == '__main__':
    unittest.main()
