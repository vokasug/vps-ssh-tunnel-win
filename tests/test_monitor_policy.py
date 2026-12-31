from __future__ import annotations

import unittest

from vps_ssh_tunnel.monitor_policy import MonitorPolicy


class MonitorPolicyTests(unittest.TestCase):
    def test_matches_upstream_policy_sequence(self) -> None:
        policy = MonitorPolicy()
        self.assertTrue(policy.restart_needed(False, False))
        self.assertEqual(policy.consecutive_failures, 0)
        self.assertFalse(policy.restart_needed(False, True))
        self.assertEqual(policy.consecutive_failures, 1)
        self.assertFalse(policy.restart_needed(False, True))
        self.assertEqual(policy.consecutive_failures, 2)
        self.assertTrue(policy.restart_needed(False, True))
        self.assertEqual(policy.consecutive_failures, 0)
        self.assertFalse(policy.restart_needed(False, True))
        self.assertFalse(policy.restart_needed(True, True))
        self.assertFalse(policy.restart_needed(False, True))
        self.assertEqual(policy.consecutive_failures, 1)
        self.assertTrue(policy.restart_needed(False, False))
        self.assertFalse(policy.restart_needed(False, True))
        self.assertEqual(policy.consecutive_failures, 1)
        policy.reset()
        self.assertEqual(policy.consecutive_failures, 0)
        self.assertFalse(policy.restart_needed(True, True))

    def test_missing_process_resets_failure_counter(self) -> None:
        policy = MonitorPolicy()
        self.assertFalse(policy.restart_needed(False, True))
        self.assertFalse(policy.restart_needed(False, True))
        self.assertEqual(policy.consecutive_failures, 2)
        self.assertTrue(policy.restart_needed(False, False))
        self.assertEqual(policy.consecutive_failures, 0)


if __name__ == "__main__":
    unittest.main()

