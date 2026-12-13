import unittest

from shared.conflicts import movements_conflict, zones_for


class ConflictModelTests(unittest.TestCase):
    def test_crossing_straight_movements_conflict(self):
        self.assertTrue(movements_conflict("N_S", "E_W"))

    def test_non_overlapping_right_turns_can_run_in_parallel(self):
        self.assertFalse(movements_conflict("N_E", "S_W"))

    def test_unknown_movement_is_rejected(self):
        with self.assertRaises(ValueError):
            zones_for("UP_DOWN")


if __name__ == "__main__":
    unittest.main()
