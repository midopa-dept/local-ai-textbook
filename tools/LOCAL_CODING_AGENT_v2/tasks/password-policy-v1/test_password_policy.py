import unittest
from password_policy import is_strong_password


class PasswordPolicyTests(unittest.TestCase):
    def test_long_with_digit(self):
        self.assertTrue(is_strong_password("Secure2026Pass"))

    def test_long_without_digit(self):
        self.assertFalse(is_strong_password("LongPasswordOnly"))

    def test_short_with_digit(self):
        self.assertFalse(is_strong_password("Ab1cdef"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
