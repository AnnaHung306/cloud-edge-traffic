import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from experiments.peak_storage import atomic_json


class PeakStorageTests(unittest.TestCase):
    def test_sharing_retry_preserves_old_checkpoint_until_atomic_replace(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "checkpoint.json"
            target.write_text('{"accepted_run":"old"}', encoding="utf-8")
            replace, attempts = Path.replace, []

            def shared(path, destination):
                attempts.append(1)
                if len(attempts) <= 3:
                    self.assertEqual(json.loads(target.read_text()), {"accepted_run": "old"})
                    error = PermissionError("Windows sharing violation")
                    error.winerror = 32
                    raise error
                return replace(path, destination)

            with (
                patch.object(Path, "replace", shared),
                patch("experiments.peak_storage.time.sleep"),
            ):
                atomic_json(target, {"accepted_run": "new"})
            self.assertEqual(len(attempts), 4)
            self.assertEqual(json.loads(target.read_text()), {"accepted_run": "new"})

    def test_nonsharing_error_stays_visible_and_does_not_overwrite_checkpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "checkpoint.json"
            target.write_text('{"accepted_run":"old"}', encoding="utf-8")
            with patch.object(
                Path, "replace", side_effect=PermissionError("permanent access denial")
            ), self.assertRaises(PermissionError):
                atomic_json(target, {"accepted_run": "new"})
            self.assertEqual(json.loads(target.read_text()), {"accepted_run": "old"})


if __name__ == "__main__":
    unittest.main()
