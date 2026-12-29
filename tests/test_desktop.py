"""Keep the classroom server attached to the right window even when Edge relaunches."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import desktop


class WindowLifetime(unittest.TestCase):
    def check(self, observations):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            marker = data / "window.pid"
            clock = Mock()
            clock.monotonic.return_value = 0.0
            steps = iter(observations)
            seen = []

            def owner(profile):
                self.assertEqual(profile, data / "classroom-profile")
                self.assertLess(clock.monotonic.return_value, 35.0, "window watch did not exit")
                return next(steps, None)

            def tick(delta):
                if marker.exists():
                    seen.append(int(marker.read_text()))
                clock.monotonic.return_value += delta

            clock.sleep.side_effect = tick
            proc = Mock(pid=10)
            proc.poll.return_value = 0
            with patch.object(desktop, "_profile_owner", owner), patch.object(desktop, "time", clock), \
                    patch.object(desktop, "foreground", side_effect=lambda pid, activate: not activate):
                success = desktop._watch_window(proc, data)
            self.assertFalse(marker.exists())
            return success, seen

    def test_edge_handoff_and_window_recreation(self):
        success, seen = self.check([None, None, 12, 12, None, None, 14, 14])
        self.assertTrue(success)
        self.assertEqual(set(seen), {12, 14})
        self.assertEqual(seen[-1], 14)

    def test_browser_did_not_start(self):
        self.assertEqual(self.check([]), (False, []))
