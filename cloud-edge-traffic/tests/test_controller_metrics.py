import unittest

from simulation.reservation_adapter import ReservationAdapter


class ControllerMetricsTests(unittest.TestCase):
    def test_idle_energy_saving_does_not_erase_cumulative_controller_counters(self):
        adapter = object.__new__(ReservationAdapter)
        adapter.controller_metrics = {}
        adapter.apply(0, {"vehicle_commands": [], "metrics": {"committed": 5}})
        idle = {"vehicle_commands": [], "metrics": {}, "source": "idle-energy-saving"}
        adapter.apply(1, idle)
        self.assertEqual(adapter.last, idle)
        self.assertEqual(adapter.controller_metrics, {"committed": 5})
        adapter.apply(2, {"vehicle_commands": [], "metrics": {"committed": 7}})
        self.assertEqual(adapter.controller_metrics, {"committed": 7})
