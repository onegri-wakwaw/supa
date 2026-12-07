import unittest

from send_lab_wifi import (
    LAB_TIME_MAX_UNIX,
    LAB_TIME_MIN_UNIX,
    encode_time_payload,
)


class LabTimePayloadTests(unittest.TestCase):
    def test_encodes_fixed_width_utc_epoch(self):
        self.assertEqual(encode_time_payload(1796640000), "v1:1796640000")

    def test_accepts_lower_bound(self):
        self.assertEqual(
            encode_time_payload(LAB_TIME_MIN_UNIX),
            f"v1:{LAB_TIME_MIN_UNIX:010d}",
        )

    def test_rejects_upper_bound(self):
        with self.assertRaisesRegex(ValueError, "acceptance window"):
            encode_time_payload(LAB_TIME_MAX_UNIX)

    def test_rejects_pre_2025_epoch(self):
        with self.assertRaisesRegex(ValueError, "acceptance window"):
            encode_time_payload(LAB_TIME_MIN_UNIX - 1)

    def test_rejects_non_integer_and_bool(self):
        for value in (True, False, 1796640000.0, "1796640000"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    encode_time_payload(value)


if __name__ == "__main__":
    unittest.main()
