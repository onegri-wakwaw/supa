#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>

#include "esp_check.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_wifi.h"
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
#define WIFI_CONNECTED BIT0
#define WIFI_DISCONNECTED BIT1
#define LAB_TIME_MIN_UNIX 1735689600ULL
#define LAB_TIME_MAX_UNIX 2051222400ULL

static const char *TAG = "supa_lab_serial";
static EventGroupHandle_t s_events;
static char s_device_id[37];
static char s_csr_pem[4096];
static size_t s_csr_pem_len;
static mbedtls_pk_context s_device_key;
static bool s_device_key_ready;

static int hex_value(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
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
 * Lab-only bootstrap: the host helper generates a unique SRP6a PoP, salt,
 * and verifier. The operator pastes only the salt/verifier line over the
 * physically attached UART. The PoP remains on the host and is never stored
 * or printed by firmware. This is not the production manufacturing flow.
 */
static esp_err_t load_sec2_material_from_uart(void)
{
    char line[SEC2_LINE_SIZE] = {0};
    esp_err_t err = ESP_ERR_INVALID_ARG;

    puts("LAB ONLY: paste the one-device Security 2 salt/verifier line from the host helper.");
    puts("The PoP stays in the host-side 0600 file; firmware will not echo the input.");
    fflush(stdout);

    if (fgets(line, sizeof(line), stdin) == NULL) {
        goto cleanup;
    }

    const size_t length = strcspn(line, "\r\n");
    if (length != 815U || memcmp(line, "salt=", 5U) != 0 ||
        memcmp(line + 37U, " verifier=", 10U) != 0) {
        err = ESP_ERR_INVALID_SIZE;
        goto cleanup;
    }

    err = decode_hex_exact(line + 5U, 32U, s_sec2_salt, sizeof(s_sec2_salt));
    if (err != ESP_OK) goto cleanup;
    err = decode_hex_exact(line + 47U, 768U, s_sec2_verifier,
                           sizeof(s_sec2_verifier));
    if (err != ESP_OK) goto cleanup;

    s_sec2_params.salt = (const char *)s_sec2_salt;
    s_sec2_params.salt_len = sizeof(s_sec2_salt);
    s_sec2_params.verifier = (const char *)s_sec2_verifier;
    s_sec2_params.verifier_len = sizeof(s_sec2_verifier);
    err = ESP_OK;

cleanup:
    mbedtls_platform_zeroize(line, sizeof(line));
    if (err != ESP_OK) {
        mbedtls_platform_zeroize(s_sec2_salt, sizeof(s_sec2_salt));
        mbedtls_platform_zeroize(s_sec2_verifier, sizeof(s_sec2_verifier));
        mbedtls_platform_zeroize(&s_sec2_params, sizeof(s_sec2_params));
    }
    return err;
}

/*
 * Endpoint payload is ASCII:
 *   v1:<ssid-as-hex>:<password-as-hex>
 * Hex encoding avoids delimiter ambiguity and binary transport differences.
 * The request is protected by the active Security 2 protocomm session.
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
static esp_err_t read_uart_line(char *line, size_t capacity)
{
    if (line == NULL || capacity < 2U || fgets(line, (int)capacity, stdin) == NULL) {
        return ESP_FAIL;
    }
    const size_t length = strcspn(line, "\r\n");
    if (line[length] != '\r' && line[length] != '\n') {
        int ch;
        while ((ch = getchar()) != '\n' && ch != EOF) { }
        mbedtls_platform_zeroize(line, capacity);
        return ESP_ERR_INVALID_SIZE;
    }
    if (length == 0U) {
        mbedtls_platform_zeroize(line, capacity);
        return ESP_ERR_INVALID_ARG;
    }
    line[length] = '\0';
    return ESP_OK;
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
    return decode_lab_time_payload((const uint8_t *)payload, 13, unix_seconds);
}

static void emit_status(const char *status)
{
    printf("SUPA1|%s\n", status);
    fflush(stdout);
}

static esp_err_t generate_ram_device_csr(void)
{
    esp_err_t err = ESP_FAIL;
    int ret;
    uint8_t uuid[16] = {0};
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
    mbedtls_x509write_csr_init(&request);
    mbedtls_x509_csr_init(&parsed_csr);

    esp_fill_random(uuid, sizeof(uuid));
    uuid[6] = (uint8_t)((uuid[6] & 0x0fU) | 0x40U);
    uuid[8] = (uint8_t)((uuid[8] & 0x3fU) | 0x80U);
    const int uuid_len = snprintf(
        s_device_id, sizeof(s_device_id),
        "%02x%02x%02x%02x-%02x%02x-%02x%02x-%02x%02x-%02x%02x%02x%02x%02x%02x",
        (unsigned)uuid[0], (unsigned)uuid[1], (unsigned)uuid[2], (unsigned)uuid[3],
        (unsigned)uuid[4], (unsigned)uuid[5], (unsigned)uuid[6], (unsigned)uuid[7],
        (unsigned)uuid[8], (unsigned)uuid[9], (unsigned)uuid[10], (unsigned)uuid[11],
        (unsigned)uuid[12], (unsigned)uuid[13], (unsigned)uuid[14], (unsigned)uuid[15]);
    mbedtls_platform_zeroize(uuid, sizeof(uuid));
    if (uuid_len != 36) {
        err = ESP_ERR_INVALID_SIZE;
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
    ret = mbedtls_md(sha256, parsed_csr.raw.p, parsed_csr.raw.len, csr_digest);
    if (ret != 0) goto cleanup;

    for (size_t i = 0; i < sizeof(csr_digest); i++) {
        (void)snprintf(&digest_hex[i * 2U], 3U, "%02x", csr_digest[i]);
    }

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
    if (!csr_valid) {
        s_csr_pem_len = 0;
        mbedtls_platform_zeroize(s_csr_pem, sizeof(s_csr_pem));
        mbedtls_platform_zeroize(s_device_id, sizeof(s_device_id));
        if (key_initialized) {
            mbedtls_pk_free(&s_device_key);
            mbedtls_platform_zeroize(&s_device_key, sizeof(s_device_key));
        }
        s_device_key_ready = false;
    }
    mbedtls_x509_csr_free(&parsed_csr);
    mbedtls_x509write_csr_free(&request);
    mbedtls_platform_zeroize(&request, sizeof(request));
    mbedtls_ctr_drbg_free(&rng);
    mbedtls_entropy_free(&entropy);
    mbedtls_platform_zeroize(csr_digest, sizeof(csr_digest));
    mbedtls_platform_zeroize(signature_digest, sizeof(signature_digest));
    mbedtls_platform_zeroize(subject, sizeof(subject));
    mbedtls_platform_zeroize(san_uri, sizeof(san_uri));
    mbedtls_platform_zeroize(parsed_subject, sizeof(parsed_subject));
    mbedtls_platform_zeroize(digest_hex, sizeof(digest_hex));
    return err;
}

static void event_handler(void *arg, esp_event_base_t base,
                          int32_t event_id, void *event_data)
{
    (void)arg;
    (void)event_data;
    if (base == WIFI_EVENT && event_id == WIFI_EVENT_STA_DISCONNECTED) {
        xEventGroupSetBits(s_events, WIFI_DISCONNECTED);
        emit_status("WIFI_DISCONNECTED");
        ESP_LOGW(TAG, "Wi-Fi disconnected; credentials remain volatile");
    } else if (base == IP_EVENT && event_id == IP_EVENT_STA_GOT_IP) {
        xEventGroupSetBits(s_events, WIFI_CONNECTED);
        emit_status("WIFI_CONNECTED");
        ESP_LOGI(TAG, "Wi-Fi connected; credentials remain volatile until reset");
    }
}

void app_main(void)
{
    char line[UART_LINE_SIZE] = {0};
    char body[UART_LINE_SIZE] = {0};
    wifi_config_t wifi_config = {0};
    esp_err_t err;

    s_events = xEventGroupCreate();
    ESP_ERROR_CHECK(s_events == NULL ? ESP_ERR_NO_MEM : ESP_OK);
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    ESP_ERROR_CHECK(esp_event_handler_register(
        WIFI_EVENT, ESP_EVENT_ANY_ID, event_handler, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(
        IP_EVENT, IP_EVENT_STA_GOT_IP, event_handler, NULL));

    esp_netif_t *station_netif = esp_netif_create_default_wifi_sta();
    ESP_ERROR_CHECK(station_netif == NULL ? ESP_FAIL : ESP_OK);
    wifi_init_config_t wifi_init = WIFI_INIT_CONFIG_DEFAULT();
    wifi_init.nvs_enable = 0;
    ESP_ERROR_CHECK(esp_wifi_init(&wifi_init));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_start());

    ESP_LOGW(TAG, "LAB ONLY: physical USB-UART access is the provisioning trust boundary");
    ESP_LOGW(TAG, "No BLE, NVS credential persistence, flash writes, or production secrets");
    emit_status("READY|LAB_SERIAL_ONLY");

    for (;;) {
        err = read_uart_line(line, sizeof(line));
        ESP_ERROR_CHECK(err);
        err = decode_serial_frame(line, body, sizeof(body));
        ESP_ERROR_CHECK(err);
        if (strcmp(body, "PING") == 0) {
            mbedtls_platform_zeroize(line, sizeof(line));
            mbedtls_platform_zeroize(body, sizeof(body));
            emit_status("READY|LAB_SERIAL_ONLY");
            continue;
        }
        err = parse_wifi_frame(body, &wifi_config);
        ESP_ERROR_CHECK(err);
        break;
    }
    err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (err == ESP_OK) err = esp_wifi_set_config(WIFI_IF_STA, &wifi_config);
    mbedtls_platform_zeroize(&wifi_config, sizeof(wifi_config));
    mbedtls_platform_zeroize(line, sizeof(line));
    mbedtls_platform_zeroize(body, sizeof(body));
    ESP_ERROR_CHECK(err);
    emit_status("WIFI_ACCEPTED");
    ESP_ERROR_CHECK(esp_wifi_connect());

    const EventBits_t wifi_result = xEventGroupWaitBits(
        s_events, WIFI_CONNECTED | WIFI_DISCONNECTED,
        pdTRUE, pdFALSE, pdMS_TO_TICKS(60000));
    if ((wifi_result & WIFI_CONNECTED) == 0U) {
        ESP_LOGE(TAG, "Wi-Fi did not connect within the lab timeout; refusing to continue");
        emit_status("WIFI_FAILED");
        ESP_ERROR_CHECK(ESP_FAIL);
    }

    memset(line, 0, sizeof(line));
    memset(body, 0, sizeof(body));
    emit_status("TIME_REQUIRED");
    err = read_uart_line(line, sizeof(line));
    ESP_ERROR_CHECK(err);
    err = decode_serial_frame(line, body, sizeof(body));
    ESP_ERROR_CHECK(err);
    uint64_t unix_seconds = 0U;
    err = parse_time_frame(body, &unix_seconds);
    ESP_ERROR_CHECK(err);
    const struct timeval supplied = {
        .tv_sec = (time_t)unix_seconds,
        .tv_usec = 0,
    };
    ESP_ERROR_CHECK(settimeofday(&supplied, NULL) == 0 ? ESP_OK : ESP_FAIL);
    struct timeval observed = {0};
    ESP_ERROR_CHECK(gettimeofday(&observed, NULL) == 0 &&
                    observed.tv_sec >= supplied.tv_sec &&
                    (uint64_t)(observed.tv_sec - supplied.tv_sec) <= 3U
                        ? ESP_OK : ESP_FAIL);
    mbedtls_platform_zeroize(line, sizeof(line));
    mbedtls_platform_zeroize(body, sizeof(body));
    emit_status("TIME_ACCEPTED");
    ESP_LOGI(TAG, "Operator UTC accepted for this boot only; not persisted");

    err = generate_ram_device_csr();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "RAM-only P-256 key/CSR generation failed closed (0x%x)",
                 (unsigned)err);
        ESP_ERROR_CHECK(err);
    }
    emit_status("CSR_READY");
    ESP_LOGI(TAG, "Lab-safe USB-UART POC reached RAM-only CSR-ready state");
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}
