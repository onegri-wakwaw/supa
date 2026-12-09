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
#include "lab_a3_protocol.h"
#include "lab_uart_frame.h"
#include "lwip/netdb.h"
#include "lwip/sockets.h"
#include "mbedtls/platform_util.h"
#include "mbedtls/ctr_drbg.h"
#include "mbedtls/entropy.h"
#include "mbedtls/ecp.h"
#include "mbedtls/md.h"
#include "mbedtls/oid.h"
#include "mbedtls/pk.h"
#include "mbedtls/ssl.h"
#include "mbedtls/x509.h"
#include "mbedtls/x509_crt.h"
#include "mbedtls/x509_csr.h"

#define UART_FRAME_TIMEOUT_MS 120000U
#define CSR_SESSION_TIMEOUT_MS 120000U
#define A3_SESSION_TIMEOUT_MS 180000U
#define A3_MAX_DER_BYTES 1024U
#define A3_MAX_MATERIAL_BYTES 6144U
#define A3_MQTT_RECV_TIMEOUT_MS 10000
#define A3_TLS_HANDSHAKE_TIMEOUT_MS 20000
#define A3_MQTT_BUFFER_SIZE 512U
#define DEVICE_ID_WAIT_TIMEOUT_MS 120000U
#define UART_LINE_SIZE LAB_UART_LINE_SIZE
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
static struct lab_a3_state s_a3_state;
static uint8_t s_a3_material[A3_MAX_MATERIAL_BYTES];
static size_t s_a3_material_len;
static bool s_a3_certificates_initialized;
static mbedtls_x509_crt s_a3_leaf;
static mbedtls_x509_crt s_a3_chain;
static mbedtls_x509_crt s_a3_root;
static mbedtls_x509_crt s_a3_broker_ca;
static mbedtls_x509_crt s_a3_own_chain;
static char s_a3_host[64];
static char s_a3_server_name[64];
static unsigned s_a3_port;
static char s_a3_tenant_id[37];
static char s_a3_peer_device_id[37];
static char s_a3_other_tenant_id[37];

typedef enum {
    UART_REJECTION_NONE,
    UART_REJECTION_LINE_COLLECTION,
    UART_REJECTION_FRAME_SYNTAX,
    UART_REJECTION_FRAME_CRC_MISMATCH,
    UART_REJECTION_DEVICE_BODY_UUID,
    UART_REJECTION_DUPLICATE_IDENTITY,
    UART_REJECTION_DEVICE_ID_REQUIRED,
} uart_rejection_stage_t;

static esp_err_t cleanup_session_resources(void);
static void a3_clear_certificates(void);

#define hex_value lab_uart_hex_value
#define is_registry_device_id lab_uart_is_registry_device_id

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
        bool line_complete = false;
        const lab_uart_frame_result_t frame_result = lab_uart_consume_byte(
            line, capacity, &length, &too_long, &invalid_byte, byte,
            &line_complete);
        mbedtls_platform_zeroize(&byte, sizeof(byte));
        if (frame_result != LAB_UART_FRAME_OK &&
            frame_result != LAB_UART_FRAME_INCOMPLETE) {
            mbedtls_platform_zeroize(line, capacity);
            return frame_result == LAB_UART_FRAME_INVALID_SIZE
                ? ESP_ERR_INVALID_SIZE : ESP_ERR_INVALID_ARG;
        }
        if (line_complete) return ESP_OK;
    }
}

static esp_err_t decode_serial_frame(char *line, char *body, size_t body_capacity,
                                     uart_rejection_stage_t *rejection_stage)
{
    const lab_uart_frame_result_t result = lab_uart_decode_frame(
        line, UART_LINE_SIZE, body, body_capacity);
    if (rejection_stage != NULL) {
        *rejection_stage = result == LAB_UART_FRAME_INVALID_CRC
            ? UART_REJECTION_FRAME_CRC_MISMATCH : UART_REJECTION_FRAME_SYNTAX;
    }
    if (result == LAB_UART_FRAME_OK) return ESP_OK;
    if (result == LAB_UART_FRAME_INVALID_CRC) return ESP_ERR_INVALID_CRC;
    if (result == LAB_UART_FRAME_INVALID_SIZE) return ESP_ERR_INVALID_SIZE;
    return ESP_ERR_INVALID_ARG;
}

static lab_uart_frame_result_t parse_device_identity_frame(char *body)
{
    return lab_uart_parse_device_identity(body, s_device_id, sizeof(s_device_id));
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

static int base64_value(char c)
{
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return c - 'a' + 26;
    if (c >= '0' && c <= '9') return c - '0' + 52;
    if (c == '+') return 62;
    if (c == '/') return 63;
    return -1;
}

/* Canonical padded base64 only; the host helper emits exactly this form. */
static esp_err_t decode_base64_der(const char *source, size_t source_len,
                                   uint8_t *destination, size_t capacity,
                                   size_t *decoded_len)
{
    if (source == NULL || destination == NULL || decoded_len == NULL ||
        source_len < 4U || source_len > LAB_A3_MAX_CERTIFICATE_B64 ||
        (source_len % 4U) != 0U) {
        return ESP_ERR_INVALID_SIZE;
    }
    size_t padding = 0U;
    if (source[source_len - 1U] == '=') padding++;
    if (source[source_len - 2U] == '=') padding++;
    const size_t output_len = (source_len / 4U) * 3U - padding;
    if (output_len == 0U || output_len > capacity || output_len > A3_MAX_DER_BYTES) {
        return ESP_ERR_INVALID_SIZE;
    }

    size_t written = 0U;
    for (size_t i = 0U; i < source_len; i += 4U) {
        const bool last = i + 4U == source_len;
        const int a = base64_value(source[i]);
        const int b = base64_value(source[i + 1U]);
        const bool c_pad = source[i + 2U] == '=';
        const bool d_pad = source[i + 3U] == '=';
        const int c = c_pad ? 0 : base64_value(source[i + 2U]);
        const int d = d_pad ? 0 : base64_value(source[i + 3U]);
        if (a < 0 || b < 0 || c < 0 || d < 0 ||
            (!last && (c_pad || d_pad)) || (c_pad && !d_pad) ||
            (c_pad && (b & 0x0f) != 0) || (d_pad && !c_pad && (c & 0x03) != 0)) {
            mbedtls_platform_zeroize(destination, capacity);
            return ESP_ERR_INVALID_ARG;
        }
        destination[written++] = (uint8_t)((a << 2) | (b >> 4));
        if (!c_pad) destination[written++] = (uint8_t)((b << 4) | (c >> 2));
        if (!d_pad) destination[written++] = (uint8_t)((c << 6) | d);
    }
    *decoded_len = written;
    return ESP_OK;
}

static esp_err_t a3_append_material(const uint8_t *der, size_t der_len)
{
    if (der == NULL || der_len == 0U || der_len > A3_MAX_DER_BYTES ||
        s_a3_material_len > A3_MAX_MATERIAL_BYTES - der_len) {
        return ESP_ERR_INVALID_SIZE;
    }
    memcpy(s_a3_material + s_a3_material_len, der, der_len);
    s_a3_material_len += der_len;
    return ESP_OK;
}

static esp_err_t a3_parse_der(const uint8_t *der, size_t der_len,
                              mbedtls_x509_crt *certificate)
{
    if (der == NULL || certificate == NULL || der_len == 0U ||
        der_len > A3_MAX_DER_BYTES) {
        return ESP_ERR_INVALID_SIZE;
    }
    const int ret = mbedtls_x509_crt_parse_der(certificate, der, der_len);
    return ret == 0 ? ESP_OK : ESP_FAIL;
}

static void a3_initialize_certificates(void)
{
    if (s_a3_certificates_initialized) return;
    mbedtls_x509_crt_init(&s_a3_leaf);
    mbedtls_x509_crt_init(&s_a3_chain);
    mbedtls_x509_crt_init(&s_a3_root);
    mbedtls_x509_crt_init(&s_a3_broker_ca);
    mbedtls_x509_crt_init(&s_a3_own_chain);
    s_a3_certificates_initialized = true;
}

static void a3_clear_certificates(void)
{
    if (s_a3_certificates_initialized) {
        mbedtls_x509_crt_free(&s_a3_leaf);
        mbedtls_x509_crt_free(&s_a3_chain);
        mbedtls_x509_crt_free(&s_a3_root);
        mbedtls_x509_crt_free(&s_a3_broker_ca);
        mbedtls_x509_crt_free(&s_a3_own_chain);
        mbedtls_platform_zeroize(&s_a3_leaf, sizeof(s_a3_leaf));
        mbedtls_platform_zeroize(&s_a3_chain, sizeof(s_a3_chain));
        mbedtls_platform_zeroize(&s_a3_root, sizeof(s_a3_root));
        mbedtls_platform_zeroize(&s_a3_broker_ca, sizeof(s_a3_broker_ca));
        mbedtls_platform_zeroize(&s_a3_own_chain, sizeof(s_a3_own_chain));
        s_a3_certificates_initialized = false;
    }
    mbedtls_platform_zeroize(s_a3_material, sizeof(s_a3_material));
    mbedtls_platform_zeroize(s_a3_host, sizeof(s_a3_host));
    mbedtls_platform_zeroize(s_a3_server_name, sizeof(s_a3_server_name));
    mbedtls_platform_zeroize(s_a3_tenant_id, sizeof(s_a3_tenant_id));
    mbedtls_platform_zeroize(s_a3_peer_device_id, sizeof(s_a3_peer_device_id));
    mbedtls_platform_zeroize(s_a3_other_tenant_id, sizeof(s_a3_other_tenant_id));
    s_a3_material_len = 0U;
    s_a3_port = 0U;
    lab_a3_state_init(&s_a3_state);
}

static esp_err_t a3_add_leaf(const uint8_t *der, size_t der_len)
{
    esp_err_t err = a3_parse_der(der, der_len, &s_a3_leaf);
    if (err == ESP_OK) err = a3_parse_der(der, der_len, &s_a3_own_chain);
    return err;
}

static esp_err_t a3_add_chain(const uint8_t *der, size_t der_len)
{
    esp_err_t err = a3_parse_der(der, der_len, &s_a3_chain);
    if (err == ESP_OK) err = a3_parse_der(der, der_len, &s_a3_own_chain);
    return err;
}

static esp_err_t a3_parse_certificate_event(enum lab_a3_event_type type,
                                            const uint8_t *der, size_t der_len)
{
    switch (type) {
    case LAB_A3_EVENT_CERT_LEAF:
        return a3_add_leaf(der, der_len);
    case LAB_A3_EVENT_CERT_CHAIN:
        return a3_add_chain(der, der_len);
    case LAB_A3_EVENT_CERT_ROOT:
        return a3_parse_der(der, der_len, &s_a3_root);
    case LAB_A3_EVENT_CERT_BROKER_CA:
        return a3_parse_der(der, der_len, &s_a3_broker_ca);
    default:
        return ESP_ERR_INVALID_ARG;
    }
}

static bool a3_material_digest_matches(const char *expected_hex)
{
    if (expected_hex == NULL || strlen(expected_hex) != 64U ||
        s_a3_material_len == 0U) {
        return false;
    }
    const mbedtls_md_info_t *sha256 = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    uint8_t digest[32] = {0};
    char actual[65] = {0};
    if (sha256 == NULL ||
        mbedtls_md(sha256, s_a3_material, s_a3_material_len, digest) != 0) {
        return false;
    }
    for (size_t i = 0; i < sizeof(digest); i++) {
        (void)snprintf(&actual[i * 2U], 3U, "%02x", digest[i]);
    }
    const bool matches = memcmp(actual, expected_hex, 64U) == 0;
    mbedtls_platform_zeroize(digest, sizeof(digest));
    mbedtls_platform_zeroize(actual, sizeof(actual));
    return matches;
}

static bool a3_leaf_identity_matches(void)
{
    char subject[128] = {0};
    char expected_subject[64] = {0};
    char expected_san[96] = {0};
    const int subject_len = mbedtls_x509_dn_gets(subject, sizeof(subject),
                                                 &s_a3_leaf.subject);
    const int expected_len = snprintf(expected_subject, sizeof(expected_subject),
                                      "CN=%s", s_device_id);
    const int san_len = snprintf(expected_san, sizeof(expected_san),
                                 "urn:supa:device:%s", s_device_id);
    if (subject_len < 0 || expected_len < 0 ||
        (size_t)expected_len >= sizeof(expected_subject) || san_len < 0 ||
        (size_t)san_len >= sizeof(expected_san) ||
        strcmp(subject, expected_subject) != 0) {
        mbedtls_platform_zeroize(subject, sizeof(subject));
        mbedtls_platform_zeroize(expected_subject, sizeof(expected_subject));
        mbedtls_platform_zeroize(expected_san, sizeof(expected_san));
        return false;
    }

    size_t san_count = 0U;
    size_t uri_count = 0U;
    bool uri_matches = false;
    for (mbedtls_x509_sequence *entry = &s_a3_leaf.subject_alt_names;
         entry != NULL; entry = entry->next) {
        mbedtls_x509_subject_alternative_name san_entry = {0};
        if (mbedtls_x509_parse_subject_alt_name(&entry->buf, &san_entry) != 0) {
            mbedtls_x509_free_subject_alt_name(&san_entry);
            san_count = 0U;
            break;
        }
        san_count++;
        if (san_entry.type == MBEDTLS_X509_SAN_UNIFORM_RESOURCE_IDENTIFIER) {
            uri_count++;
            if (san_entry.san.unstructured_name.len == (size_t)san_len &&
                memcmp(san_entry.san.unstructured_name.p, expected_san,
                       (size_t)san_len) == 0) {
                uri_matches = true;
            }
        }
        mbedtls_x509_free_subject_alt_name(&san_entry);
    }
    mbedtls_platform_zeroize(subject, sizeof(subject));
    mbedtls_platform_zeroize(expected_subject, sizeof(expected_subject));
    mbedtls_platform_zeroize(expected_san, sizeof(expected_san));
    return san_count == 1U && uri_count == 1U && uri_matches;
}

static bool a3_leaf_key_and_profile_match(void)
{
    if (s_a3_leaf.MBEDTLS_PRIVATE(ca_istrue) != 0 ||
        s_a3_leaf.MBEDTLS_PRIVATE(key_usage) != MBEDTLS_X509_KU_DIGITAL_SIGNATURE ||
        s_a3_leaf.MBEDTLS_PRIVATE(sig_pk) != MBEDTLS_PK_ECDSA ||
        s_a3_leaf.MBEDTLS_PRIVATE(sig_md) != MBEDTLS_MD_SHA256 ||
        mbedtls_pk_get_type(&s_a3_leaf.pk) != MBEDTLS_PK_ECKEY ||
        mbedtls_pk_ec(s_a3_leaf.pk)->MBEDTLS_PRIVATE(grp).id !=
            MBEDTLS_ECP_DP_SECP256R1) {
        return false;
    }

    const mbedtls_x509_sequence *eku = &s_a3_leaf.ext_key_usage;
    if (eku->buf.p == NULL || eku->buf.tag != MBEDTLS_ASN1_OID ||
        eku->buf.len != MBEDTLS_OID_SIZE(MBEDTLS_OID_CLIENT_AUTH) ||
        memcmp(eku->buf.p, MBEDTLS_OID_CLIENT_AUTH, eku->buf.len) != 0 ||
        eku->next != NULL) {
        return false;
    }
    return true;
}

static bool a3_chain_is_client_certificate(void)
{
    for (const mbedtls_x509_crt *certificate = &s_a3_chain;
         certificate != NULL && certificate->raw.len != 0U;
         certificate = certificate->next) {
        if (certificate->MBEDTLS_PRIVATE(ca_istrue) != 1 ||
            (certificate->MBEDTLS_PRIVATE(key_usage) &
             MBEDTLS_X509_KU_KEY_CERT_SIGN) == 0) {
            return false;
        }
    }
    return s_a3_root.raw.len != 0U &&
           s_a3_root.MBEDTLS_PRIVATE(ca_istrue) == 1 &&
           (s_a3_root.MBEDTLS_PRIVATE(key_usage) &
            MBEDTLS_X509_KU_KEY_CERT_SIGN) != 0 &&
           s_a3_root.issuer_raw.len == s_a3_root.subject_raw.len &&
           memcmp(s_a3_root.issuer_raw.p, s_a3_root.subject_raw.p,
                  s_a3_root.issuer_raw.len) == 0;
}

static esp_err_t a3_validate_device_certificate(void)
{
    if (s_a3_leaf.raw.len == 0U || s_a3_root.raw.len == 0U ||
        !a3_leaf_identity_matches() || !a3_leaf_key_and_profile_match() ||
        !a3_chain_is_client_certificate()) {
        return ESP_ERR_INVALID_STATE;
    }
    if (mbedtls_x509_time_is_past(&s_a3_leaf.valid_to) != 0 ||
        mbedtls_x509_time_is_future(&s_a3_leaf.valid_from) != 0) {
        return ESP_ERR_INVALID_STATE;
    }

    uint32_t flags = 0U;
    /* mbedTLS expects every non-root certificate in one ordered chain. */
    const int verify_ret = mbedtls_x509_crt_verify(
        &s_a3_own_chain, &s_a3_root, NULL, NULL, &flags, NULL, NULL);
    if (verify_ret != 0 || flags != 0U) return ESP_ERR_INVALID_STATE;

    mbedtls_entropy_context entropy;
    mbedtls_ctr_drbg_context rng;
    mbedtls_entropy_init(&entropy);
    mbedtls_ctr_drbg_init(&rng);
    esp_err_t result = ESP_FAIL;
    if (mbedtls_ctr_drbg_seed(&rng, mbedtls_entropy_func, &entropy,
                              (const unsigned char *)"supa-m521-a3-profile",
                              22) == 0 &&
        mbedtls_pk_check_pair(&s_a3_leaf.pk, &s_device_key,
                              mbedtls_ctr_drbg_random, &rng) == 0) {
        result = ESP_OK;
    }
    mbedtls_ctr_drbg_free(&rng);
    mbedtls_platform_zeroize(&rng, sizeof(rng));
    mbedtls_entropy_free(&entropy);
    mbedtls_platform_zeroize(&entropy, sizeof(entropy));
    return result;
}

static int a3_socket_send(void *context, const unsigned char *buffer, size_t length)
{
    const int fd = *(const int *)context;
    size_t sent = 0U;
    while (sent < length) {
        const int written = send(fd, buffer + sent, length - sent, 0);
        if (written <= 0) return MBEDTLS_ERR_SSL_INTERNAL_ERROR;
        sent += (size_t)written;
    }
    return (int)length;
}

static int a3_socket_recv(void *context, unsigned char *buffer, size_t length)
{
    const int fd = *(const int *)context;
    const int received = recv(fd, buffer, length, 0);
    return received < 0 ? MBEDTLS_ERR_SSL_INTERNAL_ERROR : received;
}

static int a3_connect_mqtt_socket(void)
{
    char port[6] = {0};
    (void)snprintf(port, sizeof(port), "%u", s_a3_port);
    struct addrinfo hints = {0};
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_STREAM;
    struct addrinfo *addresses = NULL;
    if (getaddrinfo(s_a3_host, port, &hints, &addresses) != 0) return -1;

    int fd = -1;
    for (struct addrinfo *address = addresses; address != NULL;
         address = address->ai_next) {
        fd = socket(address->ai_family, address->ai_socktype, address->ai_protocol);
        if (fd < 0) continue;
        struct timeval timeout = {
            .tv_sec = A3_MQTT_RECV_TIMEOUT_MS / 1000,
            .tv_usec = (A3_MQTT_RECV_TIMEOUT_MS % 1000) * 1000,
        };
        (void)setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
        (void)setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout));
        if (connect(fd, address->ai_addr, address->ai_addrlen) == 0) break;
        close(fd);
        fd = -1;
    }
    freeaddrinfo(addresses);
    return fd;
}

static int a3_mqtt_write(mbedtls_ssl_context *ssl, const uint8_t *data, size_t length)
{
    size_t written = 0U;
    while (written < length) {
        const int result = mbedtls_ssl_write(ssl, data + written, length - written);
        if (result <= 0) return -1;
        written += (size_t)result;
    }
    return 0;
}

static int a3_mqtt_read_exact(mbedtls_ssl_context *ssl, uint8_t *data, size_t length)
{
    size_t received = 0U;
    while (received < length) {
        const int result = mbedtls_ssl_read(ssl, data + received, length - received);
        if (result <= 0) return -1;
        received += (size_t)result;
    }
    return 0;
}

static size_t a3_mqtt_encode_length(uint8_t *destination, size_t length)
{
    size_t written = 0U;
    do {
        uint8_t encoded = (uint8_t)(length % 128U);
        length /= 128U;
        if (length > 0U) encoded |= 0x80U;
        destination[written++] = encoded;
    } while (length > 0U && written < 4U);
    return written;
}

static int a3_mqtt_decode_length(mbedtls_ssl_context *ssl, size_t *length)
{
    size_t value = 0U;
    size_t multiplier = 1U;
    for (size_t i = 0; i < 4U; i++) {
        uint8_t byte = 0U;
        if (a3_mqtt_read_exact(ssl, &byte, 1U) != 0) return -1;
        value += (size_t)(byte & 0x7fU) * multiplier;
        if ((byte & 0x80U) == 0U) {
            *length = value;
            return 0;
        }
        multiplier *= 128U;
    }
    return -1;
}

static int a3_mqtt_send_packet(mbedtls_ssl_context *ssl, uint8_t header,
                               const uint8_t *payload, size_t payload_len)
{
    uint8_t length_bytes[4] = {0};
    const size_t length_len = a3_mqtt_encode_length(length_bytes, payload_len);
    if (a3_mqtt_write(ssl, &header, 1U) != 0 ||
        a3_mqtt_write(ssl, length_bytes, length_len) != 0 ||
        (payload_len != 0U && a3_mqtt_write(ssl, payload, payload_len) != 0)) {
        return -1;
    }
    return 0;
}

static int a3_mqtt_read_packet(mbedtls_ssl_context *ssl, uint8_t *header,
                               uint8_t *payload, size_t capacity,
                               size_t *payload_len)
{
    if (a3_mqtt_read_exact(ssl, header, 1U) != 0) return -1;
    size_t length = 0U;
    if (a3_mqtt_decode_length(ssl, &length) != 0 || length > capacity) return -1;
    if (length != 0U && a3_mqtt_read_exact(ssl, payload, length) != 0) return -1;
    *payload_len = length;
    return 0;
}

static int a3_mqtt_skip_varint(const uint8_t *payload, size_t payload_len,
                               size_t *offset)
{
    size_t value = 0U;
    size_t multiplier = 1U;
    for (size_t i = 0; i < 4U; i++) {
        if (*offset >= payload_len) return -1;
        const uint8_t byte = payload[(*offset)++];
        value += (size_t)(byte & 0x7fU) * multiplier;
        if ((byte & 0x80U) == 0U) {
            if (value > payload_len - *offset) return -1;
            *offset += value;
            return 0;
        }
        multiplier *= 128U;
    }
    return -1;
}

static int a3_mqtt_connect(mbedtls_ssl_context *ssl)
{
    uint8_t payload[128] = {0};
    size_t offset = 0U;
    payload[offset++] = 0U;
    payload[offset++] = 4U;
    memcpy(payload + offset, "MQTT", 4U);
    offset += 4U;
    payload[offset++] = 5U;
    payload[offset++] = 0x02U;
    payload[offset++] = 0U;
    payload[offset++] = 30U;
    payload[offset++] = 0U;
    const size_t client_len = strlen(s_device_id);
    payload[offset++] = 0U;
    payload[offset++] = (uint8_t)client_len;
    memcpy(payload + offset, s_device_id, client_len);
    offset += client_len;
    if (a3_mqtt_send_packet(ssl, 0x10U, payload, offset) != 0) return -1;

    uint8_t header = 0U;
    uint8_t response[64] = {0};
    size_t response_len = 0U;
    if (a3_mqtt_read_packet(ssl, &header, response, sizeof(response),
                            &response_len) != 0 ||
        header != 0x20U || response_len < 3U || response[1] != 0U) {
        return -1;
    }
    return 0;
}

static int a3_mqtt_subscribe(mbedtls_ssl_context *ssl, uint16_t packet_id,
                             const char *topic)
{
    const size_t topic_len = strlen(topic);
    if (topic_len == 0U || topic_len > 256U) return -1;
    uint8_t payload[A3_MQTT_BUFFER_SIZE] = {0};
    size_t offset = 0U;
    payload[offset++] = (uint8_t)(packet_id >> 8);
    payload[offset++] = (uint8_t)(packet_id & 0xffU);
    payload[offset++] = 0U;
    payload[offset++] = (uint8_t)(topic_len >> 8);
    payload[offset++] = (uint8_t)(topic_len & 0xffU);
    memcpy(payload + offset, topic, topic_len);
    offset += topic_len;
    payload[offset++] = 0U;
    if (a3_mqtt_send_packet(ssl, 0x82U, payload, offset) != 0) return -1;

    uint8_t header = 0U;
    uint8_t response[A3_MQTT_BUFFER_SIZE] = {0};
    size_t response_len = 0U;
    if (a3_mqtt_read_packet(ssl, &header, response, sizeof(response),
                            &response_len) != 0 ||
        header != 0x90U || response_len < 4U) {
        return -1;
    }
    const uint16_t response_id = (uint16_t)((response[0] << 8) | response[1]);
    if (response_id != packet_id) return -1;
    size_t response_offset = 2U;
    if (a3_mqtt_skip_varint(response, response_len, &response_offset) != 0 ||
        response_offset >= response_len) {
        return -1;
    }
    return response[response_offset];
}

static int a3_mqtt_publish(mbedtls_ssl_context *ssl, uint16_t packet_id,
                           const char *topic, const char *message)
{
    const size_t topic_len = strlen(topic);
    const size_t message_len = strlen(message);
    if (topic_len == 0U || topic_len > 256U || message_len > 128U) return -1;
    uint8_t payload[A3_MQTT_BUFFER_SIZE] = {0};
    size_t offset = 0U;
    payload[offset++] = (uint8_t)(topic_len >> 8);
    payload[offset++] = (uint8_t)(topic_len & 0xffU);
    memcpy(payload + offset, topic, topic_len);
    offset += topic_len;
    payload[offset++] = (uint8_t)(packet_id >> 8);
    payload[offset++] = (uint8_t)(packet_id & 0xffU);
    payload[offset++] = 0U;
    memcpy(payload + offset, message, message_len);
    offset += message_len;
    if (a3_mqtt_send_packet(ssl, 0x32U, payload, offset) != 0) return -1;

    uint8_t header = 0U;
    uint8_t response[64] = {0};
    size_t response_len = 0U;
    if (a3_mqtt_read_packet(ssl, &header, response, sizeof(response),
                            &response_len) != 0 ||
        header != 0x40U || response_len < 2U) {
        return -1;
    }
    const uint16_t response_id = (uint16_t)((response[0] << 8) | response[1]);
    if (response_id != packet_id) return -1;
    if (response_len == 2U) return 0;
    const int reason = response[2];
    size_t response_offset = 3U;
    if (a3_mqtt_skip_varint(response, response_len, &response_offset) != 0) {
        return -1;
    }
    return reason;
}

static bool a3_reason_is_denied(int reason)
{
    return reason < 0 || reason >= 0x80;
}

static esp_err_t a3_run_mqtt_test(void)
{
    char own_telemetry[160] = {0};
    char own_command[160] = {0};
    char cross_device_telemetry[160] = {0};
    char cross_device_command[160] = {0};
    char cross_tenant_telemetry[160] = {0};
    char cross_tenant_command[160] = {0};
    const int written = snprintf(
        own_telemetry, sizeof(own_telemetry),
        "platform/%s/devices/%s/telemetry", s_a3_tenant_id, s_device_id);
    const int command_written = snprintf(
        own_command, sizeof(own_command),
        "platform/%s/devices/%s/command", s_a3_tenant_id, s_device_id);
    const int cross_device_written = snprintf(
        cross_device_telemetry, sizeof(cross_device_telemetry),
        "platform/%s/devices/%s/telemetry", s_a3_tenant_id, s_a3_peer_device_id);
    const int cross_device_command_written = snprintf(
        cross_device_command, sizeof(cross_device_command),
        "platform/%s/devices/%s/command", s_a3_tenant_id, s_a3_peer_device_id);
    const int cross_tenant_written = snprintf(
        cross_tenant_telemetry, sizeof(cross_tenant_telemetry),
        "platform/%s/devices/%s/telemetry", s_a3_other_tenant_id, s_device_id);
    const int cross_tenant_command_written = snprintf(
        cross_tenant_command, sizeof(cross_tenant_command),
        "platform/%s/devices/%s/command", s_a3_other_tenant_id, s_device_id);
    if (written < 0 || (size_t)written >= sizeof(own_telemetry) ||
        command_written < 0 || (size_t)command_written >= sizeof(own_command) ||
        cross_device_written < 0 ||
        (size_t)cross_device_written >= sizeof(cross_device_telemetry) ||
        cross_device_command_written < 0 ||
        (size_t)cross_device_command_written >= sizeof(cross_device_command) ||
        cross_tenant_written < 0 ||
        (size_t)cross_tenant_written >= sizeof(cross_tenant_telemetry) ||
        cross_tenant_command_written < 0 ||
        (size_t)cross_tenant_command_written >= sizeof(cross_tenant_command)) {
        return ESP_ERR_INVALID_SIZE;
    }

    const int fd = a3_connect_mqtt_socket();
    if (fd < 0) return ESP_FAIL;

    mbedtls_ssl_context ssl;
    mbedtls_ssl_config configuration;
    mbedtls_ctr_drbg_context rng;
    mbedtls_entropy_context entropy;
    mbedtls_ssl_init(&ssl);
    mbedtls_ssl_config_init(&configuration);
    mbedtls_ctr_drbg_init(&rng);
    mbedtls_entropy_init(&entropy);
    bool tls_ready = false;
    esp_err_t result = ESP_FAIL;

    if (mbedtls_ctr_drbg_seed(&rng, mbedtls_entropy_func, &entropy,
                              (const unsigned char *)"supa-m521-a3-mqtt", 19) != 0 ||
        mbedtls_ssl_config_defaults(&configuration, MBEDTLS_SSL_IS_CLIENT,
                                    MBEDTLS_SSL_TRANSPORT_STREAM,
                                    MBEDTLS_SSL_PRESET_DEFAULT) != 0) {
        goto cleanup;
    }
    mbedtls_ssl_conf_authmode(&configuration, MBEDTLS_SSL_VERIFY_REQUIRED);
    mbedtls_ssl_conf_ca_chain(&configuration, &s_a3_broker_ca, NULL);
    mbedtls_ssl_conf_own_cert(&configuration, &s_a3_own_chain, &s_device_key);
    mbedtls_ssl_conf_rng(&configuration, mbedtls_ctr_drbg_random, &rng);
    if (mbedtls_ssl_setup(&ssl, &configuration) != 0 ||
        mbedtls_ssl_set_hostname(&ssl, s_a3_server_name) != 0) {
        goto cleanup;
    }
    mbedtls_ssl_set_bio(&ssl, (void *)&fd, a3_socket_send, a3_socket_recv, NULL);
    if (mbedtls_ssl_handshake(&ssl) != 0 ||
        mbedtls_ssl_get_verify_result(&ssl) != 0U) {
        goto cleanup;
    }
    tls_ready = true;
    emit_status("MQTT_CONNECTED");

    if (a3_mqtt_connect(&ssl) != 0) goto cleanup;
    int reason = a3_mqtt_subscribe(&ssl, 1U, own_command);
    if (reason != 0) goto cleanup;
    emit_status("MQTT_OWN_SUB_OK");

    reason = a3_mqtt_subscribe(&ssl, 2U, cross_device_command);
    if (!a3_reason_is_denied(reason)) goto cleanup;
    emit_status("MQTT_CROSS_DEVICE_SUB_DENIED");

    reason = a3_mqtt_subscribe(&ssl, 3U, cross_tenant_command);
    if (!a3_reason_is_denied(reason)) goto cleanup;
    emit_status("MQTT_CROSS_TENANT_SUB_DENIED");

    reason = a3_mqtt_publish(&ssl, 4U, own_telemetry, "a3-own-telemetry");
    if (reason != 0) goto cleanup;
    emit_status("MQTT_OWN_PUB_OK");

    reason = a3_mqtt_publish(&ssl, 5U, cross_device_telemetry,
                             "a3-cross-device-must-fail");
    if (!a3_reason_is_denied(reason)) goto cleanup;
    emit_status("MQTT_CROSS_DEVICE_PUB_DENIED");

    reason = a3_mqtt_publish(&ssl, 6U, cross_tenant_telemetry,
                             "a3-cross-tenant-must-fail");
    if (!a3_reason_is_denied(reason)) goto cleanup;
    emit_status("MQTT_CROSS_TENANT_PUB_DENIED");

    emit_status("MQTT_TEST_OK");
    result = ESP_OK;

cleanup:
    if (tls_ready) {
        (void)mbedtls_ssl_close_notify(&ssl);
    }
    mbedtls_ssl_free(&ssl);
    mbedtls_platform_zeroize(&ssl, sizeof(ssl));
    mbedtls_ssl_config_free(&configuration);
    mbedtls_platform_zeroize(&configuration, sizeof(configuration));
    mbedtls_ctr_drbg_free(&rng);
    mbedtls_platform_zeroize(&rng, sizeof(rng));
    mbedtls_entropy_free(&entropy);
    mbedtls_platform_zeroize(&entropy, sizeof(entropy));
    close(fd);
    mbedtls_platform_zeroize(own_telemetry, sizeof(own_telemetry));
    mbedtls_platform_zeroize(own_command, sizeof(own_command));
    mbedtls_platform_zeroize(cross_device_telemetry, sizeof(cross_device_telemetry));
    mbedtls_platform_zeroize(cross_device_command, sizeof(cross_device_command));
    mbedtls_platform_zeroize(cross_tenant_telemetry, sizeof(cross_tenant_telemetry));
    mbedtls_platform_zeroize(cross_tenant_command, sizeof(cross_tenant_command));
    return result;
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
    a3_clear_certificates();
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

static void emit_uart_rejection_stage(uart_rejection_stage_t stage)
{
    switch (stage) {
    case UART_REJECTION_LINE_COLLECTION:
        emit_status("REJECTION_STAGE|UART_LINE_COLLECTION");
        break;
    case UART_REJECTION_FRAME_SYNTAX:
        emit_status("REJECTION_STAGE|FRAME_PREFIX_OR_CRC_SYNTAX");
        break;
    case UART_REJECTION_FRAME_CRC_MISMATCH:
        emit_status("REJECTION_STAGE|FRAME_CRC_MISMATCH");
        break;
    case UART_REJECTION_DEVICE_BODY_UUID:
        emit_status("REJECTION_STAGE|DEVICE_BODY_OR_UUID");
        break;
    case UART_REJECTION_DUPLICATE_IDENTITY:
        emit_status("REJECTION_STAGE|DUPLICATE_IDENTITY_STATE");
        break;
    case UART_REJECTION_DEVICE_ID_REQUIRED:
        emit_status("REJECTION_STAGE|DEVICE_ID_REQUIRED");
        break;
    case UART_REJECTION_NONE:
    default:
        break;
    }
}

static void reject_uart_input_with_stage(esp_err_t error,
                                         uart_rejection_stage_t stage)
{
    clear_application_secrets();
    emit_status("INPUT_REJECTED");
    emit_uart_rejection_stage(stage);
    ESP_LOGE(TAG, "UART frame rejected (error 0x%x)", (unsigned)error);
    fail_closed(error);
}

static void reject_uart_input(esp_err_t error)
{
    reject_uart_input_with_stage(error, UART_REJECTION_NONE);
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
        if (err != ESP_OK) {
            reject_uart_input_with_stage(err, UART_REJECTION_LINE_COLLECTION);
        }
        uart_rejection_stage_t rejection_stage = UART_REJECTION_FRAME_SYNTAX;
        err = decode_serial_frame(s_line, s_body, sizeof(s_body),
                                  &rejection_stage);
        if (err != ESP_OK) reject_uart_input_with_stage(err, rejection_stage);
        if (strcmp(s_body, "PING") == 0) {
            mbedtls_platform_zeroize(s_line, sizeof(s_line));
            mbedtls_platform_zeroize(s_body, sizeof(s_body));
            emit_status("READY|LAB_SERIAL_ONLY");
            continue;
        }
        if (strncmp(s_body, "DEVICE|", 7U) == 0) {
            const lab_uart_frame_result_t identity_result =
                parse_device_identity_frame(s_body);
            if (identity_result != LAB_UART_FRAME_OK) {
                const uart_rejection_stage_t identity_stage =
                    identity_result == LAB_UART_FRAME_DUPLICATE_IDENTITY
                    ? UART_REJECTION_DUPLICATE_IDENTITY
                    : UART_REJECTION_DEVICE_BODY_UUID;
                reject_uart_input_with_stage(ESP_ERR_INVALID_ARG, identity_stage);
            }
            mbedtls_platform_zeroize(s_line, sizeof(s_line));
            mbedtls_platform_zeroize(s_body, sizeof(s_body));
            emit_status("DEVICE_ID_ACCEPTED");
            continue;
        }
        if (!is_registry_device_id(s_device_id)) {
            reject_uart_input_with_stage(
                ESP_ERR_INVALID_STATE, UART_REJECTION_DEVICE_ID_REQUIRED);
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
    err = decode_serial_frame(s_line, s_body, sizeof(s_body), NULL);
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
    a3_initialize_certificates();
    s_a3_material_len = 0U;
    lab_a3_state_init(&s_a3_state);
    emit_status("CSR_READY");
    ESP_LOGI(TAG, "Lab-safe USB-UART POC reached RAM-only CSR-ready state");
    s_monitor_wifi_disconnect = true;
    bool a3_committed = false;
    const int64_t session_deadline_us = esp_timer_get_time() +
        ((int64_t)A3_SESSION_TIMEOUT_MS * 1000LL);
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

        err = decode_serial_frame(s_line, s_body, sizeof(s_body), NULL);
        if (err != ESP_OK) reject_uart_input(err);
        struct lab_a3_event event;
        const int protocol = lab_a3_accept(&s_a3_state, s_body,
                                           strlen(s_body), &event);
        if (protocol != LAB_A3_OK) reject_uart_input(ESP_ERR_INVALID_ARG);

        if (event.type == LAB_A3_EVENT_END) {
            if (!session_end_matches_csr(s_body)) {
                reject_uart_input(ESP_ERR_INVALID_ARG);
            }
            mbedtls_platform_zeroize(s_line, sizeof(s_line));
            mbedtls_platform_zeroize(s_body, sizeof(s_body));
            break;
        }

        if (event.type == LAB_A3_EVENT_CERT_LEAF ||
            event.type == LAB_A3_EVENT_CERT_CHAIN ||
            event.type == LAB_A3_EVENT_CERT_ROOT ||
            event.type == LAB_A3_EVENT_CERT_BROKER_CA) {
            uint8_t der[A3_MAX_DER_BYTES] = {0};
            size_t der_len = 0U;
            err = decode_base64_der(event.value, event.value_len,
                                    der, sizeof(der), &der_len);
            if (err == ESP_OK) {
                err = a3_parse_certificate_event(event.type, der, der_len);
            }
            if (err == ESP_OK) err = a3_append_material(der, der_len);
            mbedtls_platform_zeroize(der, sizeof(der));
            if (err != ESP_OK) reject_uart_input(err);
        } else if (event.type == LAB_A3_EVENT_BROKER) {
            if (event.host_len == 0U || event.host_len >= sizeof(s_a3_host) ||
                event.server_name_len == 0U ||
                event.server_name_len >= sizeof(s_a3_server_name)) {
                reject_uart_input(ESP_ERR_INVALID_SIZE);
            }
            memcpy(s_a3_host, event.host, event.host_len);
            s_a3_host[event.host_len] = '\0';
            memcpy(s_a3_server_name, event.server_name, event.server_name_len);
            s_a3_server_name[event.server_name_len] = '\0';
            s_a3_port = event.port;
        } else if (event.type == LAB_A3_EVENT_TOPICS) {
            memcpy(s_a3_tenant_id, event.tenant_id, 36U);
            s_a3_tenant_id[36] = '\0';
            memcpy(s_a3_peer_device_id, event.peer_device_id, 36U);
            s_a3_peer_device_id[36] = '\0';
            memcpy(s_a3_other_tenant_id, event.other_tenant_id, 36U);
            s_a3_other_tenant_id[36] = '\0';
        } else if (event.type == LAB_A3_EVENT_COMMIT) {
            if (!a3_material_digest_matches(event.value) ||
                a3_validate_device_certificate() != ESP_OK) {
                emit_status("CERT_REJECTED");
                fail_closed(ESP_ERR_INVALID_STATE);
            }
            emit_status("CERT_VALIDATED");
            ESP_LOGI(TAG, "Device certificate chain and RAM key pair validated");
            if (a3_run_mqtt_test() != ESP_OK) {
                emit_status("MQTT_FAILED");
                fail_closed(ESP_FAIL);
            }
            a3_committed = true;
            mbedtls_platform_zeroize(s_line, sizeof(s_line));
            mbedtls_platform_zeroize(s_body, sizeof(s_body));
            break;
        }

        mbedtls_platform_zeroize(s_line, sizeof(s_line));
        mbedtls_platform_zeroize(s_body, sizeof(s_body));
    }
    if (!a3_committed) {
        ESP_LOGI(TAG, "A1 CSR-only session ended before certificate installation");
    }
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
