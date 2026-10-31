import unittest
from arithmetic import divide


class DivideTests(unittest.TestCase):
    def test_normal_division(self):
        self.assertEqual(divide(6, 3), 2)

    def test_zero_denominator(self):
        with self.assertRaises(ValueError):
            divide(6, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
