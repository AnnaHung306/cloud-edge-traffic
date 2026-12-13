import unittest

from experiments.run_experiment import Vehicle, run_fixed_signal


class LegacySignalTests(unittest.TestCase):
    def test_wait_uses_remaining_phase_time(self):
        # At t=14 seconds, east-west green begins one second later.
        result = run_fixed_signal([Vehicle("v1", 14000, "E_W", 1000)])
        self.assertEqual(result["mean_wait_ms"], 1000)
