#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <unistd.h>

#include "esp_check.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "esp_wifi_default.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "mbedtls/platform_util.h"
#include "mbedtls/ctr_drbg.h"
#include "mbedtls/entropy.h"
#include "mbedtls/ecp.h"
#include "mbedtls/md.h"
#include "mbedtls/pk.h"
#include "mbedtls/x509.h"
#include "mbedtls/x509_csr.h"

#define UART_LINE_SIZE 256U
#define UART_FRAME_TIMEOUT_MS 120000U
#define CSR_SESSION_TIMEOUT_MS 120000U
#define DEVICE_ID_WAIT_TIMEOUT_MS 120000U
#define WIFI_CONNECTED BIT0
#define WIFI_DISCONNECTED BIT1
#define LAB_TIME_MIN_UNIX 1735689600ULL
#define LAB_TIME_MAX_UNIX 2051222400ULL

static const char *TAG = "supa_lab_serial";
static EventGroupHandle_t s_events;
static char s_line[UART_LINE_SIZE];
static char s_body[UART_LINE_SIZE];
static wifi_config_t s_wifi_config;
static char s_device_id[37];
static char s_csr_pem[4096];
static size_t s_csr_pem_len;
static char s_csr_sha256_hex[65];
static bool s_csr_sha256_ready;
static mbedtls_pk_context s_device_key;
static bool s_device_key_initialized;
static bool s_device_key_ready;
static bool s_event_loop_created;
static bool s_wifi_event_registered;
static bool s_ip_event_registered;
static esp_event_handler_instance_t s_wifi_event_instance;
static esp_event_handler_instance_t s_ip_event_instance;
static esp_netif_t *s_station_netif;
static bool s_wifi_initialized;
static bool s_wifi_started;
static bool s_wifi_config_pending;
static bool s_shutdown_handler_registered;
static bool s_monitor_wifi_disconnect;

static esp_err_t cleanup_session_resources(void);

static int hex_value(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static bool is_registry_device_id(const char *value)
{
    if (value == NULL || strlen(value) != 36U || value[14] != '4' ||
        (value[19] != '8' && value[19] != '9' && value[19] != 'a' &&
         value[19] != 'b')) {
        return false;
    }
    for (size_t i = 0; i < 36U; i++) {
        if (i == 8U || i == 13U || i == 18U || i == 23U) {
            if (value[i] != '-') return false;
        } else if (!((value[i] >= '0' && value[i] <= '9') ||
                     (value[i] >= 'a' && value[i] <= 'f'))) {
            return false;
        }
    }
    return true;
}

static esp_err_t decode_hex_exact(const char *src, size_t chars,
                                  uint8_t *dst, size_t expected_bytes)
{
    if (src == NULL || dst == NULL || chars != expected_bytes * 2U) {
        return ESP_ERR_INVALID_SIZE;
    }
    for (size_t i = 0; i < chars; i += 2U) {
        const int hi = hex_value(src[i]);
        const int lo = hex_value(src[i + 1U]);
        if (hi < 0 || lo < 0) {
            mbedtls_platform_zeroize(dst, expected_bytes);
            return ESP_ERR_INVALID_ARG;
        }
        dst[i / 2U] = (uint8_t)((hi << 4) | lo);
    }
    return ESP_OK;
}

/*
 * Decoded Wi-Fi payload is ASCII:
 *   v1:<ssid-as-hex>:<password-as-hex>
 * The outer SUPA1 USB-UART frame adds a CRC32 for accidental-corruption
 * detection. It is not authenticated or encrypted; physical cable access
 * is the explicit Lab-only trust boundary.
 */
static esp_err_t decode_wifi_payload(const uint8_t *input, ssize_t input_len,
                                     wifi_config_t *config)
{
    if (input == NULL || config == NULL || input_len < 7 ||
        input_len > 197 || input[0] != 'v' || input[1] != '1' ||
        input[2] != ':') {
        return ESP_ERR_INVALID_ARG;
    }

    const char *payload = (const char *)input;
    const char *separator = memchr(payload + 3, ':', (size_t)input_len - 3U);
    if (separator == NULL) return ESP_ERR_INVALID_ARG;

    const size_t ssid_hex_len = (size_t)(separator - (payload + 3));
    const size_t password_hex_len =
        (size_t)input_len - (size_t)(separator + 1 - payload);
    if (ssid_hex_len < 2U || ssid_hex_len > 64U || (ssid_hex_len % 2U) != 0U ||
        password_hex_len > 128U || (password_hex_len % 2U) != 0U) {
        return ESP_ERR_INVALID_SIZE;
    }

    const size_t ssid_len = ssid_hex_len / 2U;
    const size_t password_len = password_hex_len / 2U;
    if (ssid_len == 0U || ssid_len > sizeof(config->sta.ssid) ||
        password_len > sizeof(config->sta.password) ||
        (password_len != 0U && password_len < 8U)) {
        return ESP_ERR_INVALID_SIZE;
    }

    esp_err_t err = decode_hex_exact(payload + 3, ssid_hex_len,
                                     config->sta.ssid, ssid_len);
    if (err != ESP_OK) return err;
    if (password_len != 0U) {
        err = decode_hex_exact(separator + 1, password_hex_len,
                               config->sta.password, password_len);
        if (err != ESP_OK) {
            mbedtls_platform_zeroize(config, sizeof(*config));
            return err;
        }
    }

    if (password_len == 64U) {
        for (size_t i = 0; i < password_len; i++) {
            if (hex_value((char)config->sta.password[i]) < 0) {
                mbedtls_platform_zeroize(config, sizeof(*config));
                return ESP_ERR_INVALID_ARG;
            }
        }
    }
    return ESP_OK;
}

static esp_err_t decode_lab_time_payload(const uint8_t *input,
                                         ssize_t input_len,
                                         uint64_t *unix_seconds)
{
    if (input == NULL || unix_seconds == NULL || input_len != 13 ||
        memcmp(input, "v1:", 3U) != 0) {
        return ESP_ERR_INVALID_ARG;
    }

    uint64_t value = 0U;
    for (size_t i = 3U; i < 13U; i++) {
        if (input[i] < '0' || input[i] > '9') {
            return ESP_ERR_INVALID_ARG;
        }
        value = (value * 10U) + (uint64_t)(input[i] - '0');
    }

    if (value < LAB_TIME_MIN_UNIX || value >= LAB_TIME_MAX_UNIX) {
        return ESP_ERR_INVALID_ARG;
    }
    *unix_seconds = value;
    return ESP_OK;
}

static uint32_t crc32_ieee(const uint8_t *data, size_t length)
{
    uint32_t crc = 0xffffffffU;
    for (size_t i = 0; i < length; i++) {
        crc ^= data[i];
        for (unsigned bit = 0; bit < 8U; bit++) {
            const uint32_t mask = (uint32_t)-(int32_t)(crc & 1U);
            crc = (crc >> 1U) ^ (0xedb88320U & mask);
        }
    }
    return ~crc;
}

/* Frame: SUPA1|<body>|<CRC32(body), eight hex chars> */
static esp_err_t read_uart_line(char *line, size_t capacity, uint32_t timeout_ms)
{
    if (line == NULL || capacity < 2U || timeout_ms == 0U) {
        return ESP_ERR_INVALID_ARG;
    }

    mbedtls_platform_zeroize(line, capacity);
    const int fd = fileno(stdin);
    if (fd < 0) return ESP_FAIL;
    const int fd_flags = fcntl(fd, F_GETFL);
    if (fd_flags < 0 || fcntl(fd, F_SETFL, fd_flags | O_NONBLOCK) < 0) {
        return ESP_FAIL;
    }
    const int64_t deadline_us = esp_timer_get_time() + ((int64_t)timeout_ms * 1000LL);
    size_t length = 0U;
    bool too_long = false;
    bool invalid_byte = false;

    for (;;) {
        if (s_monitor_wifi_disconnect && s_events != NULL &&
            (xEventGroupGetBits(s_events) & WIFI_DISCONNECTED) != 0U) {
            mbedtls_platform_zeroize(line, capacity);
            return ESP_ERR_INVALID_STATE;
        }
        if (esp_timer_get_time() >= deadline_us) {
            mbedtls_platform_zeroize(line, capacity);
            return ESP_ERR_TIMEOUT;
        }

        uint8_t byte = 0U;
        const ssize_t count = read(fd, &byte, sizeof(byte));
        if (count < 0 && errno == EINTR) {
            mbedtls_platform_zeroize(&byte, sizeof(byte));
            continue;
        }
        if (count < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            mbedtls_platform_zeroize(&byte, sizeof(byte));
            vTaskDelay(pdMS_TO_TICKS(10));
            continue;
        }
        if (count != 1) {
            mbedtls_platform_zeroize(&byte, sizeof(byte));
            mbedtls_platform_zeroize(line, capacity);
            return ESP_FAIL;
        }
        if (byte == '\n') {
            mbedtls_platform_zeroize(&byte, sizeof(byte));
            if (too_long || invalid_byte) {
                mbedtls_platform_zeroize(line, capacity);
                return too_long ? ESP_ERR_INVALID_SIZE : ESP_ERR_INVALID_ARG;
            }
            if (length > 0U && line[length - 1U] == '\r') length--;
            if (length == 0U) {
                mbedtls_platform_zeroize(line, capacity);
                return ESP_ERR_INVALID_ARG;
            }
            line[length] = '\0';
            return ESP_OK;
        }
        if (byte == '\0') {
            invalid_byte = true;
            mbedtls_platform_zeroize(&byte, sizeof(byte));
            continue;
        }
        if (length >= capacity - 1U) {
            too_long = true;
            mbedtls_platform_zeroize(&byte, sizeof(byte));
            continue;
        }
        if (!too_long && !invalid_byte) line[length++] = (char)byte;
        mbedtls_platform_zeroize(&byte, sizeof(byte));
    }
}

static esp_err_t decode_serial_frame(char *line, char *body, size_t body_capacity)
{
    if (line == NULL || body == NULL || strncmp(line, "SUPA1|", 6U) != 0) {
        return ESP_ERR_INVALID_ARG;
    }
    char *crc_separator = strrchr(line + 6U, '|');
    if (crc_separator == NULL || strlen(crc_separator + 1U) != 8U) {
        return ESP_ERR_INVALID_SIZE;
    }
    const size_t body_length = (size_t)(crc_separator - (line + 6U));
    if (body_length == 0U || body_length >= body_capacity) {
        return ESP_ERR_INVALID_SIZE;
    }
    uint32_t supplied_crc = 0U;
    for (size_t i = 0; i < 8U; i++) {
        const int digit = hex_value(crc_separator[1U + i]);
        if (digit < 0) return ESP_ERR_INVALID_ARG;
        supplied_crc = (supplied_crc << 4U) | (uint32_t)digit;
    }
    if (crc32_ieee((const uint8_t *)(line + 6U), body_length) != supplied_crc) {
        return ESP_ERR_INVALID_CRC;
    }
    memcpy(body, line + 6U, body_length);
    body[body_length] = '\0';
    return ESP_OK;
}

static esp_err_t parse_device_identity_frame(char *body)
{
    if (body == NULL || strncmp(body, "DEVICE|", 7U) != 0 ||
        s_device_id[0] != '\0') {
        return ESP_ERR_INVALID_ARG;
    }
    const char *device_id = body + 7U;
    if (!is_registry_device_id(device_id)) {
        return ESP_ERR_INVALID_ARG;
    }
    memcpy(s_device_id, device_id, sizeof(s_device_id));
    return ESP_OK;
}

static esp_err_t parse_wifi_frame(char *body, wifi_config_t *config)
{
    if (body == NULL || config == NULL || strncmp(body, "WIFI|", 5U) != 0) {
        return ESP_ERR_INVALID_ARG;
    }
    char *ssid_hex = body + 5U;
    char *separator = strchr(ssid_hex, '|');
    if (separator == NULL || strchr(separator + 1U, '|') != NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    *separator = '\0';
    char payload[198] = {0};
    const int written = snprintf(payload, sizeof(payload), "v1:%s:%s",
                                 ssid_hex, separator + 1U);
    if (written < 0 || (size_t)written >= sizeof(payload)) {
        mbedtls_platform_zeroize(payload, sizeof(payload));
        return ESP_ERR_INVALID_SIZE;
    }
    const esp_err_t err = decode_wifi_payload(
        (const uint8_t *)payload, (ssize_t)written, config);
    mbedtls_platform_zeroize(payload, sizeof(payload));
    return err;
}

static esp_err_t parse_time_frame(char *body, uint64_t *unix_seconds)
{
    if (body == NULL || unix_seconds == NULL || strncmp(body, "TIME|", 5U) != 0 ||
        strlen(body + 5U) != 10U) {
        return ESP_ERR_INVALID_ARG;
    }
    char payload[14] = "v1:";
    memcpy(payload + 3U, body + 5U, 10U);
    payload[13] = '\0';
    const esp_err_t err = decode_lab_time_payload(
        (const uint8_t *)payload, 13, unix_seconds);
    mbedtls_platform_zeroize(payload, sizeof(payload));
    return err;
}

static bool session_end_matches_csr(const char *body)
{
    if (body == NULL || !s_csr_sha256_ready || strncmp(body, "END|", 4U) != 0 ||
        strlen(body + 4U) != 64U) {
        return false;
    }
    for (size_t i = 0; i < 64U; i++) {
        if (hex_value(body[4U + i]) < 0 || body[4U + i] != s_csr_sha256_hex[i]) {
            return false;
        }
    }
    return true;
}

static void emit_status(const char *status)
{
    printf("SUPA1|%s\n", status);
    fflush(stdout);
}

static void remember_first_error(const char *operation, esp_err_t candidate,
                                 esp_err_t *first_error)
{
    if (candidate != ESP_OK) {
        ESP_LOGE(TAG, "Teardown %s failed (error 0x%x)", operation,
                 (unsigned)candidate);
        if (*first_error == ESP_OK) *first_error = candidate;
    }
}

static void clear_application_secrets(void)
{
    mbedtls_platform_zeroize(s_line, sizeof(s_line));
    mbedtls_platform_zeroize(s_body, sizeof(s_body));
    mbedtls_platform_zeroize(&s_wifi_config, sizeof(s_wifi_config));
    mbedtls_platform_zeroize(s_csr_pem, sizeof(s_csr_pem));
    mbedtls_platform_zeroize(s_csr_sha256_hex, sizeof(s_csr_sha256_hex));
    mbedtls_platform_zeroize(s_device_id, sizeof(s_device_id));
    s_csr_pem_len = 0U;
    s_csr_sha256_ready = false;
    if (s_device_key_initialized) {
        mbedtls_pk_free(&s_device_key);
        mbedtls_platform_zeroize(&s_device_key, sizeof(s_device_key));
        s_device_key_initialized = false;
    }
    s_device_key_ready = false;
}

static esp_err_t cleanup_session_resources(void)
{
    esp_err_t first_error = ESP_OK;
    clear_application_secrets();

    if (s_wifi_initialized && s_wifi_started) {
        if (s_events != NULL) {
            (void)xEventGroupClearBits(s_events, WIFI_DISCONNECTED);
        }
        const esp_err_t disconnect_err = esp_wifi_disconnect();
        bool disconnected = false;
        if (disconnect_err == ESP_OK) {
            if (s_events != NULL &&
                (xEventGroupWaitBits(s_events, WIFI_DISCONNECTED, pdFALSE, pdTRUE,
                                     pdMS_TO_TICKS(5000)) & WIFI_DISCONNECTED) != 0U) {
                disconnected = true;
            } else {
                remember_first_error("wait for Wi-Fi disconnect",
                                     ESP_ERR_TIMEOUT, &first_error);
            }
        } else if (disconnect_err == ESP_ERR_WIFI_NOT_CONNECT ||
                   disconnect_err == ESP_ERR_WIFI_NOT_STARTED) {
            disconnected = true;
        } else {
            remember_first_error("esp_wifi_disconnect", disconnect_err,
                                 &first_error);
        }

        bool may_stop_wifi = false;
        if (disconnected) {
            const esp_err_t storage_err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
            remember_first_error("esp_wifi_set_storage(WIFI_STORAGE_RAM)",
                                 storage_err, &first_error);
            if (storage_err == ESP_OK) {
                if (s_wifi_config_pending) {
                    wifi_config_t empty_config = {0};
                    const esp_err_t clear_config_err =
                        esp_wifi_set_config(WIFI_IF_STA, &empty_config);
                    remember_first_error("esp_wifi_set_config(empty STA)",
                                         clear_config_err, &first_error);
                    if (clear_config_err == ESP_OK) {
                        s_wifi_config_pending = false;
                    }
                    mbedtls_platform_zeroize(&empty_config, sizeof(empty_config));
                }
                may_stop_wifi = !s_wifi_config_pending;
            }
        }

        if (may_stop_wifi) {
            const esp_err_t stop_err = esp_wifi_stop();
            remember_first_error("esp_wifi_stop", stop_err, &first_error);
            if (stop_err == ESP_OK) s_wifi_started = false;
        }
    }

    if (!s_wifi_started && s_wifi_event_registered) {
        const esp_err_t err = esp_event_handler_instance_unregister(
            WIFI_EVENT, ESP_EVENT_ANY_ID, s_wifi_event_instance);
        remember_first_error("unregister Wi-Fi event handler", err,
                             &first_error);
        if (err == ESP_OK) s_wifi_event_registered = false;
    }
    if (!s_wifi_started && s_ip_event_registered) {
        const esp_err_t err = esp_event_handler_instance_unregister(
            IP_EVENT, IP_EVENT_STA_GOT_IP, s_ip_event_instance);
        remember_first_error("unregister IP event handler", err,
                             &first_error);
        if (err == ESP_OK) s_ip_event_registered = false;
    }

    if (s_wifi_config_pending) {
        remember_first_error("STA configuration clear remains pending",
                             ESP_ERR_INVALID_STATE, &first_error);
    }

    if (s_wifi_initialized && !s_wifi_started && !s_wifi_config_pending) {
        const esp_err_t deinit_err = esp_wifi_deinit();
        remember_first_error("esp_wifi_deinit", deinit_err, &first_error);
        if (deinit_err == ESP_OK) s_wifi_initialized = false;
    }

    if (s_station_netif != NULL && !s_wifi_initialized) {
        esp_netif_destroy_default_wifi(s_station_netif);
        s_station_netif = NULL;
    }

    if (!s_wifi_initialized && !s_wifi_started && s_station_netif == NULL &&
        !s_wifi_event_registered && !s_ip_event_registered &&
        s_event_loop_created) {
        const esp_err_t loop_err = esp_event_loop_delete_default();
        remember_first_error("esp_event_loop_delete_default", loop_err,
                             &first_error);
        if (loop_err == ESP_OK) s_event_loop_created = false;
    }

    if (!s_wifi_initialized && !s_wifi_started && s_station_netif == NULL &&
        !s_wifi_event_registered && !s_ip_event_registered &&
        !s_event_loop_created && s_events != NULL) {
        vEventGroupDelete(s_events);
        s_events = NULL;
    }

    s_monitor_wifi_disconnect = s_wifi_started;
    return first_error;
}

static void shutdown_cleanup_handler(void)
{
    const esp_err_t err = cleanup_session_resources();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Session teardown incomplete (error 0x%x)", (unsigned)err);
    }
}

static void restart_session(const char *status, esp_err_t cause)
    __attribute__((noreturn));

static void restart_session(const char *status, esp_err_t cause)
{
    emit_status(status);
    const esp_err_t cleanup_err = cleanup_session_resources();
    if (cleanup_err == ESP_OK && s_shutdown_handler_registered) {
        if (esp_unregister_shutdown_handler(shutdown_cleanup_handler) == ESP_OK) {
            s_shutdown_handler_registered = false;
        }
    }
    if (cleanup_err != ESP_OK) {
        ESP_LOGE(TAG, "Session teardown incomplete after error 0x%x (cleanup 0x%x)",
                 (unsigned)cause, (unsigned)cleanup_err);
    }
    vTaskDelay(pdMS_TO_TICKS(100));
    esp_restart();
}

static void fail_closed(esp_err_t error) __attribute__((noreturn));

static void fail_closed(esp_err_t error)
{
    ESP_LOGE(TAG, "Lab-safe session failed (error 0x%x)", (unsigned)error);
    restart_session("SESSION_FAILED", error);
}

static void reject_uart_input(esp_err_t error)
{
    clear_application_secrets();
    emit_status("INPUT_REJECTED");
    ESP_LOGE(TAG, "UART frame rejected (error 0x%x)", (unsigned)error);
    fail_closed(error);
}

static esp_err_t generate_ram_device_csr(void)
{
    esp_err_t err = ESP_FAIL;
    int ret;
    uint8_t csr_digest[32] = {0};
    uint8_t signature_digest[MBEDTLS_MD_MAX_SIZE] = {0};
    char subject[48] = {0};
    char san_uri[96] = {0};
    char parsed_subject[128] = {0};
    char digest_hex[65] = {0};
    mbedtls_entropy_context entropy;
    mbedtls_ctr_drbg_context rng;
    mbedtls_x509write_csr request;
    mbedtls_x509_csr parsed_csr;
    bool key_initialized = false;
    bool csr_valid = false;

    if (s_device_key_ready || s_csr_pem_len != 0U) {
        return ESP_ERR_INVALID_STATE;
    }

    mbedtls_entropy_init(&entropy);
    mbedtls_ctr_drbg_init(&rng);
    mbedtls_pk_init(&s_device_key);
    key_initialized = true;
    s_device_key_initialized = true;
    mbedtls_x509write_csr_init(&request);
    mbedtls_x509_csr_init(&parsed_csr);

    if (!is_registry_device_id(s_device_id)) {
        err = ESP_ERR_INVALID_STATE;
        goto cleanup;
    }

    const int subject_len = snprintf(subject, sizeof(subject), "CN=%s", s_device_id);
    const int san_len = snprintf(san_uri, sizeof(san_uri),
                                 "urn:supa:device:%s", s_device_id);
    if (subject_len < 0 || (size_t)subject_len >= sizeof(subject) ||
        san_len < 0 || (size_t)san_len >= sizeof(san_uri)) {
        err = ESP_ERR_INVALID_SIZE;
        goto cleanup;
    }

    ret = mbedtls_ctr_drbg_seed(&rng, mbedtls_entropy_func, &entropy,
                                (const unsigned char *)"supa-m521-lab-ram-key", 21);
    if (ret != 0) goto cleanup;

    ret = mbedtls_pk_setup(&s_device_key,
                           mbedtls_pk_info_from_type(MBEDTLS_PK_ECKEY));
    if (ret != 0) goto cleanup;
    ret = mbedtls_ecp_gen_key(MBEDTLS_ECP_DP_SECP256R1,
                              mbedtls_pk_ec(s_device_key),
                              mbedtls_ctr_drbg_random, &rng);
    if (ret != 0) goto cleanup;

    mbedtls_x509write_csr_set_md_alg(&request, MBEDTLS_MD_SHA256);
    mbedtls_x509write_csr_set_key(&request, &s_device_key);
    ret = mbedtls_x509write_csr_set_subject_name(&request, subject);
    if (ret != 0) goto cleanup;

    mbedtls_x509_san_list san = {0};
    san.node.type = MBEDTLS_X509_SAN_UNIFORM_RESOURCE_IDENTIFIER;
    san.node.san.unstructured_name.p = (unsigned char *)san_uri;
    san.node.san.unstructured_name.len = (size_t)san_len;
    ret = mbedtls_x509write_csr_set_subject_alternative_name(&request, &san);
    if (ret != 0) goto cleanup;

    ret = mbedtls_x509write_csr_pem(&request, (unsigned char *)s_csr_pem,
                                    sizeof(s_csr_pem),
                                    mbedtls_ctr_drbg_random, &rng);
    if (ret != 0) goto cleanup;
    s_csr_pem_len = strlen(s_csr_pem) + 1U;

    ret = mbedtls_x509_csr_parse(&parsed_csr,
                                 (const unsigned char *)s_csr_pem, s_csr_pem_len);
    if (ret != 0) goto cleanup;

    const int parsed_subject_len = mbedtls_x509_dn_gets(
        parsed_subject, sizeof(parsed_subject), &parsed_csr.subject);
    if (parsed_subject_len < 0 || strcmp(parsed_subject, subject) != 0 ||
        mbedtls_pk_get_type(&parsed_csr.pk) != MBEDTLS_PK_ECKEY ||
        mbedtls_pk_ec(parsed_csr.pk)->MBEDTLS_PRIVATE(grp).id !=
            MBEDTLS_ECP_DP_SECP256R1) {
        ret = MBEDTLS_ERR_X509_BAD_INPUT_DATA;
        goto cleanup;
    }

    ret = mbedtls_pk_check_pair(&parsed_csr.pk, &s_device_key,
                                mbedtls_ctr_drbg_random, &rng);
    if (ret != 0) goto cleanup;

    if (parsed_csr.MBEDTLS_PRIVATE(sig_pk) != MBEDTLS_PK_ECDSA ||
        parsed_csr.MBEDTLS_PRIVATE(sig_md) != MBEDTLS_MD_SHA256) {
        ret = MBEDTLS_ERR_X509_BAD_INPUT_DATA;
        goto cleanup;
    }
    const mbedtls_md_info_t *signature_md =
        mbedtls_md_info_from_type(parsed_csr.MBEDTLS_PRIVATE(sig_md));
    if (signature_md == NULL ||
        mbedtls_md_get_size(signature_md) > sizeof(signature_digest)) {
        ret = MBEDTLS_ERR_X509_BAD_INPUT_DATA;
        goto cleanup;
    }
    ret = mbedtls_md(signature_md, parsed_csr.cri.p, parsed_csr.cri.len,
                     signature_digest);
    if (ret != 0) goto cleanup;
    ret = mbedtls_pk_verify_ext(
        parsed_csr.MBEDTLS_PRIVATE(sig_pk), parsed_csr.MBEDTLS_PRIVATE(sig_opts),
        &parsed_csr.pk, parsed_csr.MBEDTLS_PRIVATE(sig_md), signature_digest,
        mbedtls_md_get_size(signature_md), parsed_csr.MBEDTLS_PRIVATE(sig).p,
        parsed_csr.MBEDTLS_PRIVATE(sig).len);
    if (ret != 0) goto cleanup;

    bool san_matches = false;
    size_t san_count = 0;
    size_t uri_san_count = 0;
    for (mbedtls_x509_sequence *entry = &parsed_csr.subject_alt_names;
         entry != NULL; entry = entry->next) {
        mbedtls_x509_subject_alternative_name san_entry = {0};
        ret = mbedtls_x509_parse_subject_alt_name(&entry->buf, &san_entry);
        if (ret != 0) {
            mbedtls_x509_free_subject_alt_name(&san_entry);
            goto cleanup;
        }
        san_count++;
        if (san_entry.type == MBEDTLS_X509_SAN_UNIFORM_RESOURCE_IDENTIFIER) {
            uri_san_count++;
            if (san_entry.san.unstructured_name.len == (size_t)san_len &&
                memcmp(san_entry.san.unstructured_name.p, san_uri,
                       (size_t)san_len) == 0) {
                san_matches = true;
            }
        }
        mbedtls_x509_free_subject_alt_name(&san_entry);
    }
    if (!san_matches || san_count != 1U || uri_san_count != 1U) {
        ret = MBEDTLS_ERR_X509_BAD_INPUT_DATA;
        goto cleanup;
    }

    const mbedtls_md_info_t *sha256 = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (sha256 == NULL) {
        ret = MBEDTLS_ERR_X509_BAD_INPUT_DATA;
        goto cleanup;
    }
    ret = mbedtls_md(sha256, parsed_csr.raw.p, parsed_csr.raw.len,
                     csr_digest);
    if (ret != 0) goto cleanup;

    for (size_t i = 0; i < sizeof(csr_digest); i++) {
        (void)snprintf(&digest_hex[i * 2U], 3U, "%02x", csr_digest[i]);
    }
    memcpy(s_csr_sha256_hex, digest_hex, sizeof(s_csr_sha256_hex));
    s_csr_sha256_ready = true;

    s_device_key_ready = true;
    csr_valid = true;
    ESP_LOGI(TAG, "RAM-only ephemeral device identity generated; CSR SHA-256=%s",
             digest_hex);
    puts("SUPA_CSR_BEGIN");
    printf("%s", s_csr_pem);
    puts("SUPA_CSR_END");
    fflush(stdout);
    err = ESP_OK;

cleanup:
    mbedtls_x509_csr_free(&parsed_csr);
    mbedtls_platform_zeroize(&parsed_csr, sizeof(parsed_csr));
    mbedtls_x509write_csr_free(&request);
    mbedtls_platform_zeroize(&request, sizeof(request));
    if (!csr_valid) {
        s_csr_pem_len = 0;
        mbedtls_platform_zeroize(s_csr_pem, sizeof(s_csr_pem));
        mbedtls_platform_zeroize(s_csr_sha256_hex, sizeof(s_csr_sha256_hex));
        s_csr_sha256_ready = false;
        mbedtls_platform_zeroize(s_device_id, sizeof(s_device_id));
        if (key_initialized) {
            mbedtls_pk_free(&s_device_key);
            mbedtls_platform_zeroize(&s_device_key, sizeof(s_device_key));
            s_device_key_initialized = false;
        }
        s_device_key_ready = false;
    }
    mbedtls_ctr_drbg_free(&rng);
    mbedtls_platform_zeroize(&rng, sizeof(rng));
    mbedtls_entropy_free(&entropy);
    mbedtls_platform_zeroize(&entropy, sizeof(entropy));
    mbedtls_platform_zeroize(csr_digest, sizeof(csr_digest));
    mbedtls_platform_zeroize(signature_digest, sizeof(signature_digest));
    mbedtls_platform_zeroize(subject, sizeof(subject));
    mbedtls_platform_zeroize(san_uri, sizeof(san_uri));
    mbedtls_platform_zeroize(parsed_subject, sizeof(parsed_subject));
    mbedtls_platform_zeroize(digest_hex, sizeof(digest_hex));
    if (err != ESP_OK) {
        mbedtls_platform_zeroize(s_line, sizeof(s_line));
        mbedtls_platform_zeroize(s_body, sizeof(s_body));
    }
    return err;
}

static void event_handler(void *arg, esp_event_base_t base,
                          int32_t event_id, void *event_data)
{
    (void)arg;
    (void)event_data;
    if (s_events == NULL) return;
    if (base == WIFI_EVENT && event_id == WIFI_EVENT_STA_DISCONNECTED) {
        xEventGroupSetBits(s_events, WIFI_DISCONNECTED);
        emit_status("WIFI_DISCONNECTED");
        ESP_LOGW(TAG, "Wi-Fi disconnected; application session will terminate");
    } else if (base == IP_EVENT && event_id == IP_EVENT_STA_GOT_IP) {
        xEventGroupSetBits(s_events, WIFI_CONNECTED);
        emit_status("WIFI_CONNECTED");
        ESP_LOGI(TAG, "Wi-Fi connected for volatile lab session");
    }
}

void app_main(void)
{
    esp_err_t err = esp_register_shutdown_handler(shutdown_cleanup_handler);
    if (err != ESP_OK) fail_closed(err);
    s_shutdown_handler_registered = true;

    s_events = xEventGroupCreate();
    if (s_events == NULL) fail_closed(ESP_ERR_NO_MEM);

    err = esp_netif_init();
    if (err != ESP_OK && err != ESP_ERR_INVALID_STATE) fail_closed(err);
    err = esp_event_loop_create_default();
    if (err != ESP_OK) fail_closed(err);
    s_event_loop_created = true;

    err = esp_event_handler_instance_register(
        WIFI_EVENT, ESP_EVENT_ANY_ID, event_handler, NULL, &s_wifi_event_instance);
    if (err != ESP_OK) fail_closed(err);
    s_wifi_event_registered = true;
    err = esp_event_handler_instance_register(
        IP_EVENT, IP_EVENT_STA_GOT_IP, event_handler, NULL, &s_ip_event_instance);
    if (err != ESP_OK) fail_closed(err);
    s_ip_event_registered = true;

    s_station_netif = esp_netif_create_default_wifi_sta();
    if (s_station_netif == NULL) fail_closed(ESP_FAIL);

    wifi_init_config_t wifi_init = WIFI_INIT_CONFIG_DEFAULT();
    wifi_init.nvs_enable = 0;
    err = esp_wifi_init(&wifi_init);
    if (err != ESP_OK) fail_closed(err);
    s_wifi_initialized = true;
    err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (err == ESP_OK) err = esp_wifi_set_mode(WIFI_MODE_STA);
    if (err == ESP_OK) err = esp_wifi_start();
    if (err != ESP_OK) fail_closed(err);
    s_wifi_started = true;
    s_monitor_wifi_disconnect = true;

    ESP_LOGW(TAG, "LAB ONLY: physical USB-UART access is the provisioning trust boundary");
    ESP_LOGW(TAG, "No BLE or application credential persistence; PHY storage is separate");
    emit_status("READY|LAB_SERIAL_ONLY");

    const int64_t device_id_deadline_us = esp_timer_get_time() +
        ((int64_t)DEVICE_ID_WAIT_TIMEOUT_MS * 1000LL);
    for (;;) {
        const int64_t remaining_us = device_id_deadline_us - esp_timer_get_time();
        if (remaining_us <= 0) {
            restart_session("DEVICE_ID_TIMEOUT", ESP_ERR_TIMEOUT);
        }
        uint32_t poll_timeout_ms = UART_FRAME_TIMEOUT_MS;
        if (remaining_us < (int64_t)poll_timeout_ms * 1000LL) {
            poll_timeout_ms = (uint32_t)((remaining_us + 999LL) / 1000LL);
        }
        err = read_uart_line(s_line, sizeof(s_line), poll_timeout_ms);
        if (err != ESP_OK) reject_uart_input(err);
        err = decode_serial_frame(s_line, s_body, sizeof(s_body));
        if (err != ESP_OK) reject_uart_input(err);
        if (strcmp(s_body, "PING") == 0) {
            mbedtls_platform_zeroize(s_line, sizeof(s_line));
            mbedtls_platform_zeroize(s_body, sizeof(s_body));
            emit_status("READY|LAB_SERIAL_ONLY");
            continue;
        }
        if (strncmp(s_body, "DEVICE|", 7U) == 0) {
            err = parse_device_identity_frame(s_body);
            if (err != ESP_OK) reject_uart_input(err);
            mbedtls_platform_zeroize(s_line, sizeof(s_line));
            mbedtls_platform_zeroize(s_body, sizeof(s_body));
            emit_status("DEVICE_ID_ACCEPTED");
            continue;
        }
        if (!is_registry_device_id(s_device_id)) {
            reject_uart_input(ESP_ERR_INVALID_STATE);
        }
        err = parse_wifi_frame(s_body, &s_wifi_config);
        if (err != ESP_OK) reject_uart_input(err);
        break;
    }

    err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (err == ESP_OK) {
        err = esp_wifi_set_config(WIFI_IF_STA, &s_wifi_config);
        if (err == ESP_OK) s_wifi_config_pending = true;
    }
    mbedtls_platform_zeroize(&s_wifi_config, sizeof(s_wifi_config));
    mbedtls_platform_zeroize(s_line, sizeof(s_line));
    mbedtls_platform_zeroize(s_body, sizeof(s_body));
    if (err != ESP_OK) fail_closed(err);
    emit_status("WIFI_ACCEPTED");
    err = esp_wifi_connect();
    if (err != ESP_OK) fail_closed(err);

    const EventBits_t wifi_result = xEventGroupWaitBits(
        s_events, WIFI_CONNECTED | WIFI_DISCONNECTED,
        pdTRUE, pdFALSE, pdMS_TO_TICKS(60000));
    if ((wifi_result & WIFI_CONNECTED) == 0U ||
        (wifi_result & WIFI_DISCONNECTED) != 0U) {
        fail_closed(ESP_ERR_TIMEOUT);
    }
    if ((xEventGroupGetBits(s_events) & WIFI_DISCONNECTED) != 0U) {
        fail_closed(ESP_ERR_INVALID_STATE);
    }

    emit_status("TIME_REQUIRED");
    err = read_uart_line(s_line, sizeof(s_line), UART_FRAME_TIMEOUT_MS);
    if (err != ESP_OK) reject_uart_input(err);
    err = decode_serial_frame(s_line, s_body, sizeof(s_body));
    if (err != ESP_OK) reject_uart_input(err);
    uint64_t unix_seconds = 0U;
    err = parse_time_frame(s_body, &unix_seconds);
    if (err != ESP_OK) {
        mbedtls_platform_zeroize(&unix_seconds, sizeof(unix_seconds));
        reject_uart_input(err);
    }

    struct timeval supplied = {
        .tv_sec = (time_t)unix_seconds,
        .tv_usec = 0,
    };
    struct timeval observed = {0};
    bool time_valid = settimeofday(&supplied, NULL) == 0;
    if (time_valid) {
        time_valid = gettimeofday(&observed, NULL) == 0 &&
                     observed.tv_sec >= supplied.tv_sec &&
                     (uint64_t)(observed.tv_sec - supplied.tv_sec) <= 3U;
    }
    mbedtls_platform_zeroize(&unix_seconds, sizeof(unix_seconds));
    mbedtls_platform_zeroize(&supplied, sizeof(supplied));
    mbedtls_platform_zeroize(&observed, sizeof(observed));
    if (!time_valid) fail_closed(ESP_FAIL);
    mbedtls_platform_zeroize(s_line, sizeof(s_line));
    mbedtls_platform_zeroize(s_body, sizeof(s_body));
    emit_status("TIME_ACCEPTED");
    ESP_LOGI(TAG, "Operator UTC accepted for this boot only; not persisted");

    err = generate_ram_device_csr();
    if (err != ESP_OK) fail_closed(err);
    s_monitor_wifi_disconnect = false;
    emit_status("CSR_READY");
    ESP_LOGI(TAG, "Lab-safe USB-UART POC reached RAM-only CSR-ready state");
    s_monitor_wifi_disconnect = true;
    const int64_t session_deadline_us = esp_timer_get_time() +
        ((int64_t)CSR_SESSION_TIMEOUT_MS * 1000LL);
    for (;;) {
        const int64_t remaining_us = session_deadline_us - esp_timer_get_time();
        if (remaining_us <= 0) {
            restart_session("SESSION_TIMEOUT", ESP_ERR_TIMEOUT);
        }
        uint32_t poll_timeout_ms = 1000U;
        if (remaining_us < (int64_t)poll_timeout_ms * 1000LL) {
            poll_timeout_ms = (uint32_t)((remaining_us + 999LL) / 1000LL);
        }
        err = read_uart_line(s_line, sizeof(s_line), poll_timeout_ms);
        if (err == ESP_ERR_TIMEOUT) continue;
        if (err == ESP_ERR_INVALID_STATE) {
            restart_session("SESSION_WIFI_DISCONNECTED", err);
        }
        if (err != ESP_OK) fail_closed(err);
        break;
    }
    err = decode_serial_frame(s_line, s_body, sizeof(s_body));
    if (err != ESP_OK || !session_end_matches_csr(s_body)) {
        reject_uart_input(err != ESP_OK ? err : ESP_ERR_INVALID_ARG);
    }
    mbedtls_platform_zeroize(s_line, sizeof(s_line));
    mbedtls_platform_zeroize(s_body, sizeof(s_body));
    err = cleanup_session_resources();
    if (err != ESP_OK) restart_session("SESSION_FAILED", err);
    if (s_shutdown_handler_registered) {
        err = esp_unregister_shutdown_handler(shutdown_cleanup_handler);
        if (err != ESP_OK) restart_session("SESSION_FAILED", err);
        s_shutdown_handler_registered = false;
    }
    emit_status("SESSION_ENDED");
    vTaskDelay(pdMS_TO_TICKS(100));
    esp_restart();
}
