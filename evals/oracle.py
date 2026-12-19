"""Independent, out-of-workspace assertions for the frozen coding tasks."""

import sys
import unittest
from pathlib import Path


def check(case, root):
    sys.path.insert(0, str(Path(root).resolve()))
    import delivery  # pylint: disable=import-error,import-outside-toplevel

    t = unittest.TestCase()
    if case == "delay":
        for attempt, expected in ((1, 1), (2, 2), (3, 4), (6, 30)):
            t.assertEqual(delivery.retry_delay(attempt), expected)
        t.assertEqual(delivery.retry_delay(4, cap=3), 3)
        for bad in (0, -1):
            with t.assertRaises(ValueError):
                delivery.retry_delay(bad)
    elif case == "tags":
        values = [" A ", "", "a", " B", "  ", " b ", "C"]
        before = values[:]
        t.assertEqual(delivery.normalize_tags(values), ["a", "b", "c"])
        t.assertEqual(values, before)
        t.assertEqual(delivery.normalize_tags([" "]), [])
    elif case == "status":
        for status in (0, 200, 400, 428, 430, 499, 600, 700):
            t.assertFalse(delivery.is_retryable(status), status)
        for status in (429, 500, 503, 599):
            t.assertTrue(delivery.is_retryable(status), status)
    elif case == "timeout":
        t.assertEqual(delivery.resolve_timeout({"timeout": 12}, 0), 0)
        t.assertEqual(delivery.resolve_timeout({"timeout": 0}), 0)
        t.assertEqual(delivery.resolve_timeout({}, None), 10)
        t.assertEqual(delivery.resolve_timeout({"timeout": 12}, 3), 3)
    elif case == "delivery-policy":
        from settings import delivery_config

        check("timeout", root)
        check("status", root)
        for env in ({}, {"WEBHOOK_TIMEOUT": ""}, {"WEBHOOK_TIMEOUT": "  "}):
            t.assertEqual(delivery_config(env), {"timeout": 10})
        for token, expected in (("0", 0), (" 15 ", 15)):
            t.assertEqual(delivery_config({"WEBHOOK_TIMEOUT": token}), {"timeout": expected})
        for token in ("-1", "invalid", "2.5"):
            with t.assertRaises(ValueError):
                delivery_config({"WEBHOOK_TIMEOUT": token})
    else:
        raise ValueError(f"Unknown oracle: {case}")


if __name__ == "__main__":
    check(*sys.argv[1:])
    print("Independent assertions passed.")
