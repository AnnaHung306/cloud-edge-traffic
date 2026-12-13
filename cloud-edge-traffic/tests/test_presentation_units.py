import unittest

from experiments.presentation_units import speed_number, speed_text


class PresentationUnitTests(unittest.TestCase):
    def test_exact_conversions_and_stop_threshold(self):
        self.assertEqual(speed_number("10.8"), "38.88")
        self.assertEqual(speed_number("11.084"), "39.9024")
        self.assertEqual(speed_number("0.01"), "0.036")
        self.assertEqual(speed_text("0.028至9.387m/s"), "0.1008至33.7932 km/hr")

    def test_ranges_restart_and_acceleration_dimensions(self):
        self.assertEqual(speed_text("0.01 → 1.502 m/s"), "0.036 → 5.4072 km/hr")
        self.assertEqual(speed_text("1.8 m/s²；4 m/s²"), "1.8 m/s²；4 m/s²")
        self.assertEqual(speed_text("距離／1.4m/s"), "距離（公尺）×3.6／5.04（km/hr）")

    def test_natural_language_and_idempotence(self):
        sample = "每秒10.8公尺，速度上限11.084公尺每秒；道路50 km/h"
        converted = "38.88 km/hr，速度上限39.9024 km/hr；道路50 km/hr"
        self.assertEqual(speed_text(sample), converted)
        self.assertEqual(speed_text(converted), converted)
        self.assertEqual(speed_text("0.1m/s的停車"), "0.36 km/hr的停車")
