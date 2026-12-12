import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "main" / "app_main_lab_safe.c"
UART_SOURCE = SOURCE.with_name("lab_uart_frame.c")
TEXT = SOURCE.read_text(encoding="utf-8")
UART_TEXT = UART_SOURCE.read_text(encoding="utf-8")


class LabSafeFirmwareSourceTests(unittest.TestCase):
    def test_lab_profile_uses_physical_usb_uart_not_ble(self):
        self.assertIn('emit_status("READY|LAB_SERIAL_ONLY")', TEXT)
        self.assertIn("lab_uart_decode_frame", TEXT)
        self.assertIn('strncmp(line, "SUPA1|", 6U)', UART_TEXT)
        self.assertIn("crc32_ieee", UART_TEXT)
        self.assertIn("parse_wifi_frame", TEXT)
        self.assertIn("parse_time_frame", TEXT)
        self.assertNotIn("network_prov_mgr", TEXT)
        self.assertNotIn("NETWORK_PROV_SECURITY_2", TEXT)
        self.assertNotIn("scheme_ble", TEXT)

    def test_registry_device_identity_is_required_before_wifi_and_csr(self):
        self.assertIn("DEVICE_ID_WAIT_TIMEOUT_MS 120000U", TEXT)
        self.assertIn("lab_uart_parse_device_identity", TEXT)
        self.assertIn('strncmp(body, "DEVICE|", 7U)', UART_TEXT)
        self.assertIn("lab_uart_is_registry_device_id(candidate)", UART_TEXT)
        self.assertIn("device_id[0] != '\\0'", UART_TEXT)
        self.assertIn("memcpy(device_id, candidate, LAB_UART_DEVICE_ID_SIZE)", UART_TEXT)
        startup = TEXT.split('emit_status("READY|LAB_SERIAL_ONLY")', 1)[1]
        self.assertLess(startup.index('strncmp(s_body, "DEVICE|", 7U)'),
                        startup.index("parse_wifi_frame(s_body"))
        self.assertLess(startup.index("is_registry_device_id(s_device_id)"),
                        startup.index("parse_wifi_frame(s_body"))
        self.assertIn('restart_session("DEVICE_ID_TIMEOUT", ESP_ERR_TIMEOUT)', startup)
        self.assertIn("DEVICE_ID_WAIT_TIMEOUT_MS", startup)

    def test_ping_ready_and_device_status_consume_one_line_each(self):
        startup = TEXT.split('emit_status("READY|LAB_SERIAL_ONLY")', 1)[1]
        ping = startup.split('if (strcmp(s_body, "PING") == 0)', 1)[1].split(
            'if (strncmp(s_body, "DEVICE|", 7U) == 0)', 1
        )[0]
        self.assertIn("mbedtls_platform_zeroize(s_line", ping)
        self.assertIn("mbedtls_platform_zeroize(s_body", ping)
        self.assertIn('emit_status("READY|LAB_SERIAL_ONLY")', ping)
        self.assertIn("continue;", ping)

        device = startup.split(
            'if (strncmp(s_body, "DEVICE|", 7U) == 0)', 1
        )[1].split("if (!is_registry_device_id(s_device_id))", 1)[0]
        self.assertIn("parse_device_identity_frame(s_body)", device)
        self.assertIn("mbedtls_platform_zeroize(s_line", device)
        self.assertIn("mbedtls_platform_zeroize(s_body", device)
        self.assertIn('emit_status("DEVICE_ID_ACCEPTED")', device)
        self.assertIn("continue;", device)

    def test_initial_uart_rejections_emit_only_fixed_stage_labels(self):
        stage_emitter = TEXT.split(
            "static void emit_uart_rejection_stage", 1
        )[1].split("static void reject_uart_input_with_stage", 1)[0]
        for stage in (
            "UART_LINE_COLLECTION",
            "FRAME_PREFIX_OR_CRC_SYNTAX",
            "FRAME_CRC_MISMATCH",
            "DEVICE_BODY_OR_UUID",
            "DUPLICATE_IDENTITY_STATE",
            "DEVICE_ID_REQUIRED",
        ):
            with self.subTest(stage=stage):
                self.assertIn(f"REJECTION_STAGE|{stage}", stage_emitter)
        self.assertNotIn("s_line", stage_emitter)
        self.assertNotIn("s_body", stage_emitter)
        self.assertIn("reject_uart_input_with_stage(err, UART_REJECTION_LINE_COLLECTION)", TEXT)
        self.assertIn("UART_REJECTION_DUPLICATE_IDENTITY", TEXT)

    def test_wifi_config_is_ram_only_and_no_flash_storage(self):
        self.assertIn("WIFI_STORAGE_RAM", TEXT)
        self.assertIn("wifi_init.nvs_enable = 0", TEXT)
        self.assertNotIn("WIFI_STORAGE_FLASH", TEXT)
        self.assertNotIn("esp_wifi_restore", TEXT)
        self.assertIn("PHY storage is separate", TEXT)
        self.assertNotIn("No BLE, NVS credential persistence, flash writes", TEXT)

    def test_rejected_uart_frames_zeroize_owned_buffers_before_reporting(self):
        handler = TEXT.split("static void reject_uart_input", 1)[1].split(
            "static esp_err_t generate_ram_device_csr", 1
        )[0]
        status_offset = handler.index("emit_status")
        self.assertLess(handler.index("clear_application_secrets()"), status_offset)
        clear = TEXT.split("static void clear_application_secrets(void)\n{", 1)[1].split(
            "static esp_err_t cleanup_session_resources", 1
        )[0]
        self.assertIn("mbedtls_platform_zeroize(s_line", clear)
        self.assertIn("mbedtls_platform_zeroize(s_body", clear)
        self.assertIn("mbedtls_platform_zeroize(&s_wifi_config", clear)
        self.assertIn('emit_status("INPUT_REJECTED")', handler)
        self.assertIn('ESP_LOGE(TAG, "UART frame rejected', handler)
        self.assertNotIn("printf", handler)
        self.assertIn("reject_uart_input(err)", TEXT)

    def test_cleanup_is_ordered_ownership_aware_and_idempotent(self):
        cleanup = TEXT.split("static esp_err_t cleanup_session_resources(void)\n{", 1)[1].split(
            "static void shutdown_cleanup_handler", 1
        )[0]
        self.assertLess(cleanup.index("clear_application_secrets()"),
                        cleanup.index("esp_wifi_disconnect()"))
        self.assertLess(cleanup.index("esp_wifi_disconnect()"),
                        cleanup.index("esp_wifi_set_storage(WIFI_STORAGE_RAM)"))
        self.assertLess(cleanup.index("esp_wifi_set_storage(WIFI_STORAGE_RAM)"),
                        cleanup.index("esp_wifi_set_config(WIFI_IF_STA, &empty_config)"))
        self.assertLess(cleanup.index("esp_wifi_set_config(WIFI_IF_STA, &empty_config)"),
                        cleanup.index("esp_wifi_stop()"))
        self.assertLess(cleanup.index("esp_wifi_stop()"),
                        cleanup.index("esp_event_handler_instance_unregister("))
        self.assertLess(cleanup.index("esp_event_handler_instance_unregister("),
                        cleanup.index("esp_wifi_deinit()"))
        self.assertLess(cleanup.index("esp_wifi_deinit()"),
                        cleanup.index("esp_netif_destroy_default_wifi"))
        self.assertLess(cleanup.index("esp_event_loop_delete_default()"),
                        cleanup.index("vEventGroupDelete(s_events)"))
        for owned_flag in ("s_wifi_initialized", "s_wifi_started",
                           "s_wifi_event_registered", "s_ip_event_registered",
                           "s_event_loop_created"):
            self.assertIn(owned_flag, cleanup)
        self.assertIn('remember_first_error("esp_wifi_set_config(empty STA)"', cleanup)
        self.assertIn('remember_first_error("esp_wifi_set_storage(WIFI_STORAGE_RAM)"', cleanup)
        self.assertIn("if (stop_err == ESP_OK) s_wifi_started = false", cleanup)
        self.assertIn("if (deinit_err == ESP_OK) s_wifi_initialized = false", cleanup)
        self.assertIn("if (s_wifi_config_pending)", cleanup)
        self.assertIn("s_wifi_config_pending = false", cleanup)
        self.assertIn("may_stop_wifi = !s_wifi_config_pending", cleanup)
        stop_guard = cleanup.split("if (may_stop_wifi)", 1)[1].split(
            "if (!s_wifi_started && s_wifi_event_registered)", 1
        )[0]
        self.assertIn("esp_wifi_stop()", stop_guard)
        self.assertIn("!s_wifi_config_pending", cleanup)

    def test_driver_config_clear_failure_is_reported_not_hidden(self):
        cleanup = TEXT.split("static esp_err_t cleanup_session_resources(void)\n{", 1)[1].split(
            "static void shutdown_cleanup_handler", 1
        )[0]
        clear_call = cleanup.index("esp_wifi_set_config(WIFI_IF_STA, &empty_config)")
        stop_call = cleanup.index("esp_wifi_stop()")
        self.assertLess(clear_call, stop_call)
        self.assertIn('remember_first_error("esp_wifi_set_config(empty STA)",', cleanup)
        error_helper = TEXT.split("static void remember_first_error", 1)[1].split(
            "static void clear_application_secrets", 1
        )[0]
        self.assertIn('ESP_LOGE(TAG, "Teardown %s failed', error_helper)
        self.assertIn("if (*first_error == ESP_OK) *first_error = candidate", error_helper)
        self.assertIn("return first_error", cleanup)

    def test_uart_timeout_and_disconnect_are_bounded_failures(self):
        reader = TEXT.split("static esp_err_t read_uart_line", 1)[1].split(
            "static esp_err_t decode_serial_frame", 1
        )[0]
        self.assertIn("UART_FRAME_TIMEOUT_MS 120000U", TEXT)
        self.assertIn("esp_timer_get_time()", reader)
        self.assertIn("fcntl(fd, F_SETFL, fd_flags | O_NONBLOCK)", reader)
        self.assertIn("vTaskDelay(pdMS_TO_TICKS(10))", reader)
        self.assertNotIn("select(", reader)
        self.assertIn("WIFI_DISCONNECTED", reader)
        self.assertIn("ESP_ERR_TIMEOUT", reader)
        self.assertIn("reject_uart_input(err)", TEXT)

    def test_failures_and_controlled_restart_use_teardown(self):
        fail_closed = TEXT.split("static void fail_closed(esp_err_t error)\n{", 1)[1].split(
            "static void reject_uart_input", 1
        )[0]
        restart = TEXT.split("static void restart_session(const char *status, esp_err_t cause)\n{", 1)[1].split(
            "static void fail_closed", 1
        )[0]
        shutdown = TEXT.split("static void shutdown_cleanup_handler(void)\n{", 1)[1].split(
            "static void restart_session", 1
        )[0]
        self.assertIn("restart_session(\"SESSION_FAILED\", error)", fail_closed)
        self.assertIn("cleanup_session_resources()", restart)
        self.assertIn("esp_unregister_shutdown_handler", restart)
        self.assertIn("esp_restart()", restart)
        self.assertIn("cleanup_session_resources()", shutdown)
        self.assertIn("esp_register_shutdown_handler(shutdown_cleanup_handler)", TEXT)

    def test_no_nvs_erase_reset_or_driver_phy_zeroization_claims(self):
        forbidden = (
            "nvs_flash_erase", "nvs_erase_all", "nvs_erase_key",
            "esp_wifi_restore", "PHY data erased", "driver credentials erased",
        )
        for token in forbidden:
            with self.subTest(token=token):
                self.assertNotIn(token, TEXT)

    def test_oversized_wifi_frame_clears_temporary_payload(self):
        parser = TEXT.split("static esp_err_t parse_wifi_frame", 1)[1].split(
            "static esp_err_t parse_time_frame", 1
        )[0]
        overflow = parser.split("if (written < 0", 1)[1].split("}", 1)[0]
        self.assertIn("mbedtls_platform_zeroize(payload, sizeof(payload))", overflow)

    def test_no_nvs_or_private_material_serialization_in_lab_entrypoint(self):
        forbidden = (
            "nvs_flash", "nvs_set_", "nvs_get_", "nvs_open",
            "mbedtls_pk_write_key_pem", "device_key_pem",
            "password :", "esp_wifi_restore",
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

    def test_post_csr_session_is_bounded_and_requires_matching_digest(self):
        matcher = TEXT.split("static bool session_end_matches_csr", 1)[1].split(
            "static void emit_status", 1
        )[0]
        self.assertIn('strncmp(body, "END|", 4U)', matcher)
        self.assertIn("s_csr_sha256_ready", matcher)
        self.assertIn("strlen(body + 4U) != 64U", matcher)
        self.assertIn("body[4U + i] != s_csr_sha256_hex[i]", matcher)
        self.assertIn("CSR_SESSION_TIMEOUT_MS 120000U", TEXT)
        self.assertIn("remaining_us = session_deadline_us - esp_timer_get_time()", TEXT)
        self.assertIn("read_uart_line(s_line, sizeof(s_line), poll_timeout_ms)", TEXT)
        lifecycle = TEXT.split('emit_status("CSR_READY")', 1)[1]
        self.assertIn("session_end_matches_csr(s_body)", lifecycle)
        self.assertIn('restart_session("SESSION_TIMEOUT", ESP_ERR_TIMEOUT)', TEXT)
        self.assertIn('restart_session("SESSION_WIFI_DISCONNECTED", err)', TEXT)
        self.assertIn("cleanup_session_resources()", lifecycle)
        self.assertIn('emit_status("SESSION_ENDED")', lifecycle)
        self.assertLess(lifecycle.index("cleanup_session_resources()"),
                        lifecycle.index('emit_status("SESSION_ENDED")'))

    def test_transient_time_and_uart_byte_buffers_are_zeroized(self):
        time_parser = TEXT.split("static esp_err_t parse_time_frame", 1)[1].split(
            "static bool session_end_matches_csr", 1
        )[0]
        self.assertIn("mbedtls_platform_zeroize(payload, sizeof(payload))", time_parser)
        reader = TEXT.split("static esp_err_t read_uart_line", 1)[1].split(
            "static esp_err_t decode_serial_frame", 1
        )[0]
        self.assertGreaterEqual(reader.count("mbedtls_platform_zeroize(&byte, sizeof(byte))"), 4)
        self.assertIn("mbedtls_platform_zeroize(&unix_seconds, sizeof(unix_seconds))", TEXT)
        self.assertIn("mbedtls_platform_zeroize(&supplied, sizeof(supplied))", TEXT)
        csr = TEXT.split("static esp_err_t generate_ram_device_csr", 1)[1].split(
            "static void event_handler", 1
        )[0]
        self.assertIn("mbedtls_platform_zeroize(&rng, sizeof(rng))", csr)
        self.assertIn("mbedtls_platform_zeroize(&entropy, sizeof(entropy))", csr)
        self.assertIn("mbedtls_platform_zeroize(s_csr_sha256_hex", TEXT)

    def test_operator_utc_is_bounded_and_non_persistent(self):
        self.assertIn("decode_lab_time_payload", TEXT)
        self.assertIn("settimeofday(&supplied, NULL)", TEXT)
        self.assertIn("LAB_TIME_MIN_UNIX", TEXT)
        self.assertIn("LAB_TIME_MAX_UNIX", TEXT)
        self.assertNotIn("esp_sntp", TEXT)
        self.assertNotIn("nvs_set_", TEXT)

    def test_wifi_payload_is_bounded_and_credentials_are_zeroized(self):
        self.assertIn("input_len > 197", TEXT)
        self.assertIn("ssid_hex_len > 64U", TEXT)
        self.assertIn("password_hex_len > 128U", TEXT)
        self.assertIn("mbedtls_platform_zeroize(&s_wifi_config, sizeof(s_wifi_config))", TEXT)
        self.assertIn("mbedtls_platform_zeroize(&empty_config, sizeof(empty_config))", TEXT)
        self.assertIn("WIFI_STORAGE_RAM", TEXT)


if __name__ == "__main__":
    unittest.main()
