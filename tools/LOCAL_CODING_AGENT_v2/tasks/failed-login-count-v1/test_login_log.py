import unittest
from login_log import count_failed_logins

LINES = [
    "2026-10-21T09:00:01 FAILED user=alice",
    "2026-10-21T09:00:05 FAILED user=alice",
    "2026-10-21T09:00:09 OK user=alice",
    "2026-10-21T09:01:00 FAILED user=bob",
]


class FailedLoginTests(unittest.TestCase):
    def test_counts_only_target_user(self):
        self.assertEqual(count_failed_logins(LINES, "alice"), 2)

    def test_other_user(self):
        self.assertEqual(count_failed_logins(LINES, "bob"), 1)

    def test_unknown_user(self):
        self.assertEqual(count_failed_logins(LINES, "carol"), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
