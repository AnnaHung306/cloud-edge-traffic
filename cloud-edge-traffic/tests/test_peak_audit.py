import copy
import unittest

from experiments.peak_audit import canonical
from experiments.peak_study import check_dispatch_counts


class PeakAuditTests(unittest.TestCase):
    def test_dispatch_counters_follow_actual_endpoint_family(self):
        cloud = {
            "control_location": "cloud",
            "control_requests": 10,
            "control_failures": 0,
            "cloud_requests": 12,
        }
        check_dispatch_counts(cloud)
        with self.assertRaises(KeyError):
            check_dispatch_counts({**cloud, "control_location": "edge"})
        with self.assertRaises(AssertionError):
            check_dispatch_counts({**cloud, "control_failures": 1})
        with self.assertRaises(AssertionError):
            check_dispatch_counts({**cloud, "region_requests": 1})

    def test_run_identity_is_separate_from_actual_reservation_behavior(self):
        first = {"J08": {"ticket": "case-A:J08:7:v0", "slot": {"start_ms": 500}, "speed": 5}}
        second = {"J08": {"ticket": "case-B:J08:7:v0", "slot": {"start_ms": 500}, "speed": 5}}
        self.assertEqual(canonical(first, "case-A"), canonical(second, "case-B"))
        changed = copy.deepcopy(second)
        changed["J08"]["slot"]["start_ms"] = 600
        self.assertNotEqual(canonical(first, "case-A"), canonical(changed, "case-B"))
        changed = copy.deepcopy(second)
        changed["J08"]["ticket"] = "case-B:J08:7:v1"
        self.assertNotEqual(canonical(first, "case-A"), canonical(changed, "case-B"))
        changed = copy.deepcopy(second)
        changed["J08"]["speed"] = 4
        self.assertNotEqual(canonical(first, "case-A"), canonical(changed, "case-B"))


if __name__ == "__main__":
    unittest.main()
