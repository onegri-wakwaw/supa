import unittest

from send_lab_wifi import encode_wifi_payload


class LabWifiPayloadTests(unittest.TestCase):
    def test_encodes_utf8_ssid_and_password_without_plaintext(self):
        payload = encode_wifi_payload("supa-lab", "secret-pass")
        self.assertEqual(payload, "v1:737570612d6c6162:7365637265742d70617373")
        self.assertNotIn("supa-lab", payload)
        self.assertNotIn("secret-pass", payload)

    def test_supports_open_network(self):
        self.assertEqual(encode_wifi_payload("open-net", ""), "v1:6f70656e2d6e6574:")

    def test_rejects_empty_or_oversized_ssid(self):
        for ssid in ("", "x" * 33):
            with self.subTest(ssid_length=len(ssid)):
                with self.assertRaises(ValueError):
                    encode_wifi_payload(ssid, "password8")

    def test_rejects_short_password(self):
        with self.assertRaisesRegex(ValueError, "8..64"):
            encode_wifi_payload("ssid", "short")

    def test_64_byte_password_must_be_hex(self):
        with self.assertRaisesRegex(ValueError, "hexadecimal"):
            encode_wifi_payload("ssid", "z" * 64)
        self.assertTrue(encode_wifi_payload("ssid", "a" * 64).endswith(":" + "61" * 64))


if __name__ == "__main__":
    unittest.main()
