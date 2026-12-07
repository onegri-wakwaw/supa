import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "main" / "app_main_lab_safe.c"
TEXT = SOURCE.read_text(encoding="utf-8")


class LabSafeFirmwareSourceTests(unittest.TestCase):
    def test_session_only_security2_and_custom_endpoint_are_required(self):
        self.assertIn("NETWORK_PROV_MODE_SESSION_ONLY", TEXT)
        self.assertIn("NETWORK_PROV_SECURITY_2", TEXT)
        self.assertIn("network_prov_mgr_endpoint_create", TEXT)
        self.assertIn("network_prov_mgr_endpoint_register", TEXT)

    def test_wifi_config_is_ram_only_and_no_full_provisioning_api(self):
        self.assertIn("WIFI_STORAGE_RAM", TEXT)
        self.assertIn("wifi_init.nvs_enable = 0", TEXT)
        self.assertNotIn("WIFI_STORAGE_FLASH", TEXT)
        self.assertNotIn("network_prov_mgr_enable_provisioning", TEXT)
        self.assertNotIn("network_prov_mgr_is_wifi_provisioned", TEXT)
        self.assertNotIn("network_prov_mgr_reset_wifi_provisioning", TEXT)
        self.assertNotIn("esp_wifi_restore", TEXT)

    def test_no_nvs_or_private_material_serialization_in_lab_entrypoint(self):
        forbidden = (
            "nvs_flash", "nvs_set_", "nvs_get_", "nvs_open",
            "mbedtls_pk_write_key_pem", "device_key_pem",
            "sec2_verifier=", "password :",
        )
        for token in forbidden:
            with self.subTest(token=token):
                self.assertNotIn(token, TEXT)

    def test_ephemeral_p256_key_and_csr_stay_in_ram(self):
        self.assertIn("mbedtls_ecp_gen_key(MBEDTLS_ECP_DP_SECP256R1", TEXT)
        self.assertIn("mbedtls_x509write_csr_set_subject_alternative_name", TEXT)
        self.assertIn("MBEDTLS_MD_SHA256", TEXT)
        self.assertIn("mbedtls_pk_check_pair", TEXT)
        self.assertIn("s_device_key_ready", TEXT)
        self.assertIn("WIFI_CONNECTED", TEXT)
        self.assertIn("SUPA_CSR_BEGIN", TEXT)
        self.assertNotIn("mbedtls_pk_write_key_pem", TEXT)
        self.assertNotIn("nvs_set_", TEXT)

    def test_operator_utc_is_received_only_over_second_authenticated_endpoint(self):
        self.assertIn('TIME_ENDPOINT "lab-time"', TEXT)
        self.assertIn("network_prov_mgr_endpoint_create(TIME_ENDPOINT)", TEXT)
        self.assertIn("network_prov_mgr_endpoint_register(", TEXT)
        self.assertIn("lab_time_endpoint", TEXT)
        self.assertIn("settimeofday(&supplied, NULL)", TEXT)
        self.assertIn("session_id == s_wifi_session_id", TEXT)
        self.assertIn("s_wifi_config_submitted && session_id == s_wifi_session_id", TEXT)
        self.assertIn("(xEventGroupGetBits(s_events) & WIFI_CONNECTED) != 0U", TEXT)
        self.assertIn("!s_lab_time_set", TEXT)
        self.assertIn("LAB_TIME_MIN_UNIX", TEXT)
        self.assertIn("LAB_TIME_MAX_UNIX", TEXT)
        self.assertNotIn("esp_sntp", TEXT)
        self.assertNotIn("nvs_set_", TEXT)

    def test_wifi_payload_is_bounded_and_credentials_are_zeroized(self):
        self.assertIn("input_len > 197", TEXT)
        self.assertIn("ssid_hex_len > 64U", TEXT)
        self.assertIn("password_hex_len > 128U", TEXT)
        self.assertIn("mbedtls_platform_zeroize(&config, sizeof(config))", TEXT)
        self.assertIn("xSemaphoreTake(s_wifi_config_mutex", TEXT)
        self.assertIn("xSemaphoreGive(s_wifi_config_mutex)", TEXT)


if __name__ == "__main__":
    unittest.main()
