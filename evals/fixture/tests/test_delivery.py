import unittest

from delivery import is_retryable, normalize_tags, resolve_timeout, retry_delay


class DeliveryTests(unittest.TestCase):
    def test_delay_is_capped(self):
        self.assertEqual(retry_delay(8, cap=12), 12)

    def test_normalize_tags(self):
        self.assertEqual(normalize_tags([" New ", "SHIP"]), ["new", "ship"])

    def test_retry_status(self):
        self.assertTrue(is_retryable(503))
        self.assertFalse(is_retryable(400))

    def test_timeout(self):
        self.assertEqual(resolve_timeout({"timeout": 12}), 12)
        self.assertEqual(resolve_timeout({}, override=5), 5)


if __name__ == "__main__":
    unittest.main()
