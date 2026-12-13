import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from runtime.app import ResearchApp


class ExperimentOptionsTests(unittest.TestCase):
    def test_four_default_reports_the_actual_legacy_policy(self):
        app = self.app()
        with patch("runtime.app.Thread"):
            accepted = app.start({"network": "four", "incident_mode": "off"})
        self.assertEqual(accepted["config"]["reservation_policy"], "legacy")
        self.assertEqual(accepted["config"]["receiving_policy"], "quota")

    def app(self):
        return ResearchApp(SimpleNamespace(cloud_url="http://127.0.0.1:8000", external_cloud=False))

    def test_four_junctions_reject_city_only_options_before_launch(self):
        app = self.app()
        for option in (
            {"demand_profile": "commute_day"},
            {"control_location": "cloud"},
            {"scheduling": "demand_aware"},
        ):
            with self.assertRaisesRegex(ValueError, "24路口"):
                app.start({"network": "four", **option})
        self.assertEqual(app.status, "idle")

    def test_time_profiles_reject_ambiguous_selected_od(self):
        app = self.app()
        with self.assertRaisesRegex(ValueError, "時段模型"):
            app.start(
                {
                    "network": "city24",
                    "demand_profile": "commute_day",
                    "traffic_pattern": "selected",
                }
            )
        self.assertEqual(app.status, "idle")

    def test_city_rejects_legacy_four_junction_cloud_mode(self):
        app = self.app()
        with self.assertRaisesRegex(ValueError, "控制計算位置"):
            app.start({"network": "city24", "mode": "cloud"})
        self.assertEqual(app.status, "idle")

    def test_monitoring_selects_saved_or_live_actual_city_cloud(self):
        app = self.app()
        self.assertEqual(app.monitoring_cloud(), app.cluster.cloud_url)
        app.frame = {"city": {"cloud_url": "http://127.0.0.1:8300"}}
        self.assertEqual(app.monitoring_cloud(), "http://127.0.0.1:8300")
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "saved").mkdir()
            (root / "saved/config.json").write_text(
                json.dumps({"cloud_url": "http://127.0.0.1:8300"}), encoding="utf-8"
            )
            with patch("runtime.app.RESULTS", root):
                self.assertEqual(app.monitoring_cloud("saved"), "http://127.0.0.1:8300")
                with self.assertRaises(ValueError):
                    app.monitoring_cloud("../outside")


if __name__ == "__main__":
    unittest.main()
