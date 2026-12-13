import unittest

from shared.security import issue_emergency_token, verify_emergency_token


class SecurityTests(unittest.TestCase):
    def test_malformed_token_is_a_validation_error(self):
        for token in (None, 123, "broken", "e30.invalid"):
            with self.subTest(token=token), self.assertRaises(ValueError):
                verify_emergency_token(token, "test-secret", "v1", "I-001")

    def test_token_scope_and_expiry(self):
        token = issue_emergency_token(
            "secret", "ambulance", ["I-1"], ttl_seconds=10, now_seconds=100
        )
        payload = verify_emergency_token(token, "secret", "ambulance", "I-1", now_seconds=105)
        self.assertEqual(payload["scope"], "emergency_priority")
        with self.assertRaisesRegex(ValueError, "expired"):
            verify_emergency_token(token, "secret", "ambulance", "I-1", now_seconds=110)

    def test_token_cannot_be_used_by_another_vehicle(self):
        token = issue_emergency_token("secret", "ambulance", ["I-1"])
        with self.assertRaisesRegex(ValueError, "vehicle"):
            verify_emergency_token(token, "secret", "fake", "I-1")


if __name__ == "__main__":
    unittest.main()
