#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#include "esp_check.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_system.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "mbedtls/ctr_drbg.h"
#include "mbedtls/entropy.h"
#include "mbedtls/ecp.h"
#include "mbedtls/md.h"
#include "mbedtls/pk.h"
#include "mbedtls/platform_util.h"
#include "mbedtls/x509.h"
#include "mbedtls/x509_csr.h"
#include "network_provisioning/manager.h"
#include "network_provisioning/scheme_ble.h"
#include "nvs.h"
#include "nvs_flash.h"

#define WIFI_CONNECTED_BIT BIT0
#define NVS_NAMESPACE "device_pki"
#define NVS_KEY_PEM "device_key_pem"
#define NVS_KEY_DEVICE_ID "lab_device_id"
#define NVS_KEY_CSR "device_csr_pem"
#define NVS_BOOTSTRAP_NAMESPACE "bootstrap"
#define NVS_SEC2_SALT "sec2_salt"
#define NVS_SEC2_VERIFIER "sec2_verifier"
#define SEC2_USERNAME "supa-m521"
#define SEC2_SALT_SIZE 16
#define SEC2_VERIFIER_SIZE 384
#define SEC2_LINE_MAX_SIZE (48 + (SEC2_VERIFIER_SIZE * 2) + 1)
#define PRIVATE_KEY_PEM_SIZE 2048
#define CSR_PEM_SIZE 4096

static const char *TAG = "supa_m521_poc";
static EventGroupHandle_t app_events;
static uint8_t sec2_salt[SEC2_SALT_SIZE];
static uint8_t sec2_verifier[SEC2_VERIFIER_SIZE];
static network_prov_security2_params_t sec2_params;

static bool is_canonical_uuid(const char *value)
{
    if (value == NULL || strlen(value) != 36) {
        return false;
    }
    for (size_t i = 0; i < 36; i++) {
        if (i == 8 || i == 13 || i == 18 || i == 23) {
            if (value[i] != '-') {
                return false;
            }
        } else if (!((value[i] >= '0' && value[i] <= '9') ||
                     (value[i] >= 'a' && value[i] <= 'f') ||
                     (value[i] >= 'A' && value[i] <= 'F'))) {
            return false;
        }
    }
    return true;
}

static int hex_value(char value)
{
    if (value >= '0' && value <= '9') {
        return value - '0';
    }
    if (value >= 'a' && value <= 'f') {
        return value - 'a' + 10;
    }
    if (value >= 'A' && value <= 'F') {
        return value - 'A' + 10;
    }
    return -1;
}

static esp_err_t decode_hex(const char *source, size_t source_len, uint8_t *output,
                            size_t output_capacity, size_t *output_len)
{
    if (source_len == 0 || source_len % 2 != 0 || source_len / 2 > output_capacity) {
        return ESP_ERR_INVALID_SIZE;
    }
    for (size_t i = 0; i < source_len; i += 2) {
        int high = hex_value(source[i]);
        int low = hex_value(source[i + 1]);
        if (high < 0 || low < 0) {
            return ESP_ERR_INVALID_ARG;
        }
        output[i / 2] = (uint8_t)((high << 4) | low);
    }
    *output_len = source_len / 2;
    return ESP_OK;
}

static esp_err_t bootstrap_sec2_credentials(nvs_handle_t handle,
                                              size_t *salt_len_out,
                                              size_t *verifier_len_out)
{
    char line[SEC2_LINE_MAX_SIZE] = {0};
    size_t salt_len = 0;
    size_t verifier_len = 0;
    esp_err_t err = ESP_FAIL;

    printf("\nSecurity 2 bootstrap is empty (test-only UART path).\n");
    printf("Generate unique credentials with tools/generate_sec2_lab.py, then paste its line.\n");
    printf("Input is stored only in encrypted NVS; do not use this UART path in production.\n");
    printf("salt=<32 hex chars> verifier=<hex>\n> ");
    fflush(stdout);

    if (fgets(line, sizeof(line), stdin) == NULL) {
        goto cleanup;
    }
    size_t line_len = strcspn(line, "\r\n");
    if (line_len >= sizeof(line) - 1 || line_len <= 47 ||
        memcmp(line, "salt=", 5) != 0 ||
        memcmp(line + 37, " verifier=", 10) != 0 ||
        ((line_len - 47) % 2) != 0 ||
        (line_len - 47) / 2 > SEC2_VERIFIER_SIZE) {
        err = ESP_ERR_INVALID_ARG;
        goto cleanup;
    }

    err = decode_hex(line + 5, 32, sec2_salt, sizeof(sec2_salt), &salt_len);
    if (err != ESP_OK || salt_len != SEC2_SALT_SIZE) {
        err = ESP_ERR_INVALID_SIZE;
        goto cleanup;
    }
    err = decode_hex(line + 47, line_len - 47, sec2_verifier,
                     sizeof(sec2_verifier), &verifier_len);
    if (err != ESP_OK) {
        goto cleanup;
    }
    if (verifier_len != SEC2_VERIFIER_SIZE) {
        err = ESP_ERR_INVALID_SIZE;
        goto cleanup;
    }

    err = nvs_set_blob(handle, NVS_SEC2_SALT, sec2_salt, salt_len);
    if (err == ESP_OK) {
        err = nvs_set_blob(handle, NVS_SEC2_VERIFIER, sec2_verifier, verifier_len);
    }
    if (err == ESP_OK) {
        err = nvs_commit(handle);
    }
    if (err == ESP_OK) {
        *salt_len_out = salt_len;
        *verifier_len_out = verifier_len;
        ESP_LOGI(TAG, "Per-device Security 2 verifier stored in encrypted NVS");
    }

cleanup:
    mbedtls_platform_zeroize(line, sizeof(line));
    if (err != ESP_OK) {
        mbedtls_platform_zeroize(sec2_salt, sizeof(sec2_salt));
        mbedtls_platform_zeroize(sec2_verifier, sizeof(sec2_verifier));
    }
    return err;
}

static esp_err_t load_sec2_credentials(void)
{
    nvs_handle_t handle;
    esp_err_t err = nvs_open(NVS_BOOTSTRAP_NAMESPACE, NVS_READWRITE, &handle);
    if (err != ESP_OK) {
        return err;
    }

    size_t salt_len = sizeof(sec2_salt);
    size_t verifier_len = sizeof(sec2_verifier);
    esp_err_t salt_err = nvs_get_blob(handle, NVS_SEC2_SALT, sec2_salt, &salt_len);
    esp_err_t verifier_err = nvs_get_blob(handle, NVS_SEC2_VERIFIER,
                                          sec2_verifier, &verifier_len);
    if (salt_err == ESP_ERR_NVS_NOT_FOUND && verifier_err == ESP_ERR_NVS_NOT_FOUND) {
        err = bootstrap_sec2_credentials(handle, &salt_len, &verifier_len);
    } else if (salt_err != ESP_OK || verifier_err != ESP_OK) {
        err = ESP_ERR_INVALID_STATE;
    } else if (salt_len != SEC2_SALT_SIZE || verifier_len != SEC2_VERIFIER_SIZE) {
        err = ESP_ERR_INVALID_SIZE;
    }
    nvs_close(handle);

    if (err != ESP_OK) {
        mbedtls_platform_zeroize(sec2_salt, sizeof(sec2_salt));
        mbedtls_platform_zeroize(sec2_verifier, sizeof(sec2_verifier));
        return err;
    }

    sec2_params.salt = (const char *)sec2_salt;
    sec2_params.salt_len = (uint16_t)salt_len;
    sec2_params.verifier = (const char *)sec2_verifier;
    sec2_params.verifier_len = (uint16_t)verifier_len;
    return ESP_OK;
}

static esp_err_t store_generated_key(nvs_handle_t handle, mbedtls_pk_context *key,
                                     uint8_t *pem, size_t pem_size, size_t *pem_len,
                                     mbedtls_ctr_drbg_context *rng)
{
    int ret = mbedtls_pk_setup(key, mbedtls_pk_info_from_type(MBEDTLS_PK_ECKEY));
    if (ret != 0) {
        return ESP_FAIL;
    }
    ret = mbedtls_ecp_gen_key(MBEDTLS_ECP_DP_SECP256R1, mbedtls_pk_ec(*key),
                              mbedtls_ctr_drbg_random, rng);
    if (ret != 0) {
        return ESP_FAIL;
    }
    ret = mbedtls_pk_write_key_pem(key, pem, pem_size);
    if (ret != 0) {
        return ESP_FAIL;
    }

    *pem_len = strlen((const char *)pem) + 1;
    esp_err_t err = nvs_set_blob(handle, NVS_KEY_PEM, pem, *pem_len);
    if (err == ESP_OK) {
        err = nvs_commit(handle);
    }
    return err;
}

static esp_err_t get_or_create_lab_device_id(char device_id[37])
{
    nvs_handle_t nvs;
    esp_err_t err = nvs_open(NVS_NAMESPACE, NVS_READWRITE, &nvs);
    if (err != ESP_OK) {
        return err;
    }

    size_t id_len = 37;
    err = nvs_get_str(nvs, NVS_KEY_DEVICE_ID, device_id, &id_len);
    if (err == ESP_ERR_NVS_NOT_FOUND) {
        uint8_t uuid[16];
        esp_fill_random(uuid, sizeof(uuid));
        uuid[6] = (uint8_t)((uuid[6] & 0x0f) | 0x40);
        uuid[8] = (uint8_t)((uuid[8] & 0x3f) | 0x80);
        int written = snprintf(device_id, 37,
                               "%02x%02x%02x%02x-%02x%02x-%02x%02x-"
                               "%02x%02x-%02x%02x%02x%02x%02x%02x",
                               (unsigned)uuid[0], (unsigned)uuid[1],
                               (unsigned)uuid[2], (unsigned)uuid[3],
                               (unsigned)uuid[4], (unsigned)uuid[5],
                               (unsigned)uuid[6], (unsigned)uuid[7],
                               (unsigned)uuid[8], (unsigned)uuid[9],
                               (unsigned)uuid[10], (unsigned)uuid[11],
                               (unsigned)uuid[12], (unsigned)uuid[13],
                               (unsigned)uuid[14], (unsigned)uuid[15]);
        mbedtls_platform_zeroize(uuid, sizeof(uuid));
        if (written != 36) {
            err = ESP_ERR_INVALID_SIZE;
        } else {
            err = nvs_set_str(nvs, NVS_KEY_DEVICE_ID, device_id);
            if (err == ESP_OK) {
                err = nvs_commit(nvs);
            }
        }
        if (err == ESP_OK) {
            ESP_LOGI(TAG, "Generated and persisted a unique synthetic lab UUID in encrypted NVS");
        }
    } else if (err == ESP_OK && (id_len != 37 || !is_canonical_uuid(device_id))) {
        err = ESP_ERR_INVALID_STATE;
    }

    nvs_close(nvs);
    if (err != ESP_OK) {
        mbedtls_platform_zeroize(device_id, 37);
    }
    return err;
}

static esp_err_t generate_or_load_csr(const char *device_id)
{
    if (!is_canonical_uuid(device_id)) {
        return ESP_ERR_INVALID_ARG;
    }

    esp_err_t err;
    nvs_handle_t nvs;
    err = nvs_open(NVS_NAMESPACE, NVS_READWRITE, &nvs);
    if (err != ESP_OK) {
        return err;
    }

    uint8_t key_pem[PRIVATE_KEY_PEM_SIZE] = {0};
    uint8_t csr_pem[CSR_PEM_SIZE] = {0};
    size_t csr_pem_len = sizeof(csr_pem);
    bool create_csr = false;
    size_t key_pem_len = sizeof(key_pem);
    bool create_key = false;
    err = nvs_get_blob(nvs, NVS_KEY_PEM, key_pem, &key_pem_len);
    if (err == ESP_ERR_NVS_NOT_FOUND) {
        create_key = true;
        err = ESP_OK;
    }
    if (err != ESP_OK || key_pem_len == 0 || key_pem_len > sizeof(key_pem)) {
        nvs_close(nvs);
        mbedtls_platform_zeroize(key_pem, sizeof(key_pem));
        mbedtls_platform_zeroize(csr_pem, sizeof(csr_pem));
        return err == ESP_OK ? ESP_ERR_INVALID_SIZE : err;
    }

    err = nvs_get_blob(nvs, NVS_KEY_CSR, csr_pem, &csr_pem_len);
    if (err == ESP_ERR_NVS_NOT_FOUND) {
        create_csr = true;
        err = ESP_OK;
    }
    if (err != ESP_OK || csr_pem_len < 2 || csr_pem_len > sizeof(csr_pem) ||
        (!create_csr && csr_pem[csr_pem_len - 1] != '\0') ||
        (create_key && !create_csr)) {
        nvs_close(nvs);
        mbedtls_platform_zeroize(key_pem, sizeof(key_pem));
        mbedtls_platform_zeroize(csr_pem, sizeof(csr_pem));
        return err == ESP_OK ? ESP_ERR_INVALID_SIZE : err;
    }

    mbedtls_entropy_context entropy;
    mbedtls_ctr_drbg_context rng;
    mbedtls_pk_context key;
    mbedtls_x509write_csr request;
    uint8_t csr_digest[32] = {0};
    uint8_t signature_digest[MBEDTLS_MD_MAX_SIZE] = {0};
    char subject[48] = {0};
    char san_uri[96] = {0};
    char parsed_subject[128] = {0};
    int ret;

    mbedtls_entropy_init(&entropy);
    mbedtls_ctr_drbg_init(&rng);
    mbedtls_pk_init(&key);
    mbedtls_x509write_csr_init(&request);

    ret = mbedtls_ctr_drbg_seed(&rng, mbedtls_entropy_func, &entropy,
                                (const unsigned char *)"supa-m521-device-key", 20);
    if (ret != 0) {
        err = ESP_FAIL;
        goto cleanup;
    }

    if (create_key) {
        err = store_generated_key(nvs, &key, key_pem, sizeof(key_pem),
                                  &key_pem_len, &rng);
        if (err != ESP_OK) {
            goto cleanup;
        }
        ESP_LOGI(TAG, "Generated a local ECDSA P-256 device key and stored it in encrypted NVS");
    } else {
        ret = mbedtls_pk_parse_key(&key, key_pem, key_pem_len, NULL, 0,
                                   mbedtls_ctr_drbg_random, &rng);
        if (ret != 0) {
            err = ESP_FAIL;
            goto cleanup;
        }
    }

    int subject_len = snprintf(subject, sizeof(subject), "CN=%s", device_id);
    int san_len = snprintf(san_uri, sizeof(san_uri), "urn:supa:device:%s", device_id);
    if (subject_len < 0 || subject_len >= sizeof(subject) ||
        san_len < 0 || san_len >= sizeof(san_uri)) {
        err = ESP_ERR_INVALID_SIZE;
        goto cleanup;
    }

    if (create_csr) {
        mbedtls_x509_san_list san = {0};
        san.node.type = MBEDTLS_X509_SAN_UNIFORM_RESOURCE_IDENTIFIER;
        san.node.san.unstructured_name.p = (unsigned char *)san_uri;
        san.node.san.unstructured_name.len = (size_t)san_len;
        mbedtls_x509write_csr_set_md_alg(&request, MBEDTLS_MD_SHA256);
        mbedtls_x509write_csr_set_key(&request, &key);
        ret = mbedtls_x509write_csr_set_subject_name(&request, subject);
        if (ret == 0) {
            ret = mbedtls_x509write_csr_set_subject_alternative_name(&request, &san);
        }
        if (ret != 0) {
            err = ESP_FAIL;
            goto cleanup;
        }
        ret = mbedtls_x509write_csr_pem(&request, csr_pem, sizeof(csr_pem),
                                        mbedtls_ctr_drbg_random, &rng);
        if (ret != 0) {
            err = ESP_FAIL;
            goto cleanup;
        }
        csr_pem_len = strlen((const char *)csr_pem) + 1;
        err = nvs_set_blob(nvs, NVS_KEY_CSR, csr_pem, csr_pem_len);
        if (err == ESP_OK) {
            err = nvs_commit(nvs);
        }
        if (err != ESP_OK) {
            goto cleanup;
        }
    }

    mbedtls_x509_csr parsed_csr;
    mbedtls_x509_csr_init(&parsed_csr);
    ret = mbedtls_x509_csr_parse(&parsed_csr, csr_pem, csr_pem_len);
    if (ret == 0) {
        int subject_result = mbedtls_x509_dn_gets(
            parsed_subject, sizeof(parsed_subject), &parsed_csr.subject);
        if (subject_result < 0 || strcmp(parsed_subject, subject) != 0 ||
            mbedtls_pk_get_type(&parsed_csr.pk) != MBEDTLS_PK_ECKEY ||
            mbedtls_pk_ec(parsed_csr.pk)->MBEDTLS_PRIVATE(grp).id != MBEDTLS_ECP_DP_SECP256R1) {
            ret = ESP_ERR_INVALID_ARG;
        }
    }
    if (ret == 0) {
        ret = mbedtls_pk_check_pair(&parsed_csr.pk, &key,
                                    mbedtls_ctr_drbg_random, &rng);
    }
    if (ret == 0 &&
        (parsed_csr.MBEDTLS_PRIVATE(sig_pk) != MBEDTLS_PK_ECDSA ||
         parsed_csr.MBEDTLS_PRIVATE(sig_md) != MBEDTLS_MD_SHA256)) {
        ret = ESP_ERR_INVALID_ARG;
    }
    const mbedtls_md_info_t *signature_md = ret == 0
        ? mbedtls_md_info_from_type(parsed_csr.MBEDTLS_PRIVATE(sig_md))
        : NULL;
    if (ret == 0 && (signature_md == NULL ||
                     mbedtls_md_get_size(signature_md) > sizeof(signature_digest))) {
        ret = ESP_ERR_INVALID_ARG;
    }
    if (ret == 0) {
        ret = mbedtls_md(signature_md, parsed_csr.cri.p, parsed_csr.cri.len,
                         signature_digest);
    }
    if (ret == 0) {
        ret = mbedtls_pk_verify_ext(parsed_csr.MBEDTLS_PRIVATE(sig_pk),
                                    parsed_csr.MBEDTLS_PRIVATE(sig_opts),
                                    &parsed_csr.pk, parsed_csr.MBEDTLS_PRIVATE(sig_md),
                                    signature_digest, mbedtls_md_get_size(signature_md),
                                    parsed_csr.MBEDTLS_PRIVATE(sig).p,
                                    parsed_csr.MBEDTLS_PRIVATE(sig).len);
    }
    bool san_matches = false;
    size_t uri_san_count = 0;
    for (mbedtls_x509_sequence *entry = &parsed_csr.subject_alt_names;
         ret == 0 && entry != NULL; entry = entry->next) {
        mbedtls_x509_subject_alternative_name san_entry = {0};
        ret = mbedtls_x509_parse_subject_alt_name(&entry->buf, &san_entry);
        if (ret == 0 &&
            san_entry.type == MBEDTLS_X509_SAN_UNIFORM_RESOURCE_IDENTIFIER) {
            uri_san_count++;
            if (san_entry.san.unstructured_name.len == strlen(san_uri) &&
                memcmp(san_entry.san.unstructured_name.p, san_uri,
                       strlen(san_uri)) == 0) {
                san_matches = true;
            }
        }
        mbedtls_x509_free_subject_alt_name(&san_entry);
    }
    if (ret != 0 || !san_matches || uri_san_count != 1) {
        mbedtls_x509_csr_free(&parsed_csr);
        err = ESP_FAIL;
        goto cleanup;
    }
    const mbedtls_md_info_t *sha256 = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    ret = mbedtls_md(sha256, parsed_csr.raw.p, parsed_csr.raw.len, csr_digest);
    mbedtls_x509_csr_free(&parsed_csr);
    if (ret != 0) {
        err = ESP_FAIL;
        goto cleanup;
    }

    char digest_hex[65];
    for (size_t i = 0; i < sizeof(csr_digest); i++) {
        snprintf(&digest_hex[i * 2], 3, "%02x", csr_digest[i]);
    }
    ESP_LOGI(TAG, "Local CSR ready and matched to the persisted device key; sha256=%s; identity is test data", digest_hex);
    puts("SUPA_CSR_BEGIN");
    printf("%s", (const char *)csr_pem);
    puts("SUPA_CSR_END");
    fflush(stdout);
    err = ESP_OK;

cleanup:
    mbedtls_platform_zeroize(key_pem, sizeof(key_pem));
    mbedtls_platform_zeroize(csr_pem, sizeof(csr_pem));
    mbedtls_platform_zeroize(csr_digest, sizeof(csr_digest));
    mbedtls_platform_zeroize(signature_digest, sizeof(signature_digest));
    mbedtls_platform_zeroize(subject, sizeof(subject));
    mbedtls_platform_zeroize(san_uri, sizeof(san_uri));
    mbedtls_platform_zeroize(parsed_subject, sizeof(parsed_subject));
    mbedtls_x509write_csr_free(&request);
    mbedtls_platform_zeroize(&request, sizeof(request));
    mbedtls_pk_free(&key);
    mbedtls_ctr_drbg_free(&rng);
    mbedtls_entropy_free(&entropy);
    nvs_close(nvs);
    return err;
}

static void app_event_handler(void *arg, esp_event_base_t event_base,
                              int32_t event_id, void *event_data)
{
    (void)arg;
    (void)event_data;
    if (event_base == IP_EVENT && event_id == IP_EVENT_STA_GOT_IP) {
        xEventGroupSetBits(app_events, WIFI_CONNECTED_BIT);
    } else if (event_base == NETWORK_PROV_EVENT && event_id == NETWORK_PROV_WIFI_CRED_FAIL) {
        ESP_LOGW(TAG, "BLE Wi-Fi provisioning failed; retry with the per-device label");
    } else if (event_base == NETWORK_PROV_EVENT && event_id == NETWORK_PROV_WIFI_CRED_SUCCESS) {
        ESP_LOGI(TAG, "BLE Wi-Fi provisioning completed");
    }
}

static esp_err_t start_wifi_provisioning(void)
{
    network_prov_mgr_config_t config = {
        .scheme = network_prov_scheme_ble,
        .scheme_event_handler = NETWORK_PROV_SCHEME_BLE_EVENT_HANDLER_FREE_BTDM,
    };
    ESP_RETURN_ON_ERROR(network_prov_mgr_init(config), TAG, "Provisioning manager init failed");

    bool provisioned = false;
    ESP_RETURN_ON_ERROR(network_prov_mgr_is_wifi_provisioned(&provisioned), TAG,
                        "Could not read Wi-Fi provisioning state");
    if (provisioned) {
        ESP_RETURN_ON_ERROR(network_prov_mgr_deinit(), TAG, "Provisioning manager deinit failed");
        ESP_RETURN_ON_ERROR(esp_wifi_set_mode(WIFI_MODE_STA), TAG, "Could not set station mode");
        ESP_RETURN_ON_ERROR(esp_wifi_start(), TAG, "Could not start Wi-Fi");
        return esp_wifi_connect();
    }

    ESP_RETURN_ON_ERROR(load_sec2_credentials(), TAG,
                        "Missing device-specific Security 2 verifier; refusing BLE provisioning");

    uint8_t mac[6];
    ESP_RETURN_ON_ERROR(esp_read_mac(mac, ESP_MAC_WIFI_STA), TAG, "Could not read device MAC");
    char service_name[16];
    snprintf(service_name, sizeof(service_name), "SUPA_%02X%02X%02X", mac[3], mac[4], mac[5]);

    uint8_t service_uuid[16] = {
        0xb4, 0xdf, 0x5a, 0x1c, 0x3f, 0x6b, 0xf4, 0xbf,
        0xea, 0x4a, 0x82, 0x03, 0x04, 0x90, 0x1a, 0x02,
    };
    network_prov_scheme_ble_set_service_uuid(service_uuid);

    ESP_LOGI(TAG, "Starting BLE provisioning with Security 2 (SRP6a/AES-GCM)");
    ESP_LOGI(TAG, "Provisioning service: %s; Security 2 username: %s", service_name, SEC2_USERNAME);
    ESP_LOGI(TAG, "Enter the device-specific PoP from its controlled QR label in the trusted provisioning client");
    return network_prov_mgr_start_provisioning(NETWORK_PROV_SECURITY_2, &sec2_params,
                                                service_name, NULL);
}

void app_main(void)
{
    ESP_LOGI(TAG, "ESP-IDF %s; isolated M5.2.1 Phase A firmware POC", esp_get_idf_version());
    app_events = xEventGroupCreate();
    if (app_events == NULL) {
        ESP_LOGE(TAG, "Could not allocate event group");
        return;
    }

    esp_err_t err = nvs_flash_init();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Encrypted NVS initialization failed: %s", esp_err_to_name(err));
        return;
    }
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP,
                                               app_event_handler, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(NETWORK_PROV_EVENT, ESP_EVENT_ANY_ID,
                                               app_event_handler, NULL));
    esp_netif_create_default_wifi_sta();

    wifi_init_config_t wifi_config = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&wifi_config));
    ESP_ERROR_CHECK(start_wifi_provisioning());

    xEventGroupWaitBits(app_events, WIFI_CONNECTED_BIT, pdFALSE, pdTRUE, portMAX_DELAY);
    char device_id[37] = {0};
    ESP_LOGI(TAG, "Wi-Fi connected; creating/reloading a synthetic lab UUID, local key, and CSR");
    err = get_or_create_lab_device_id(device_id);
    if (err == ESP_OK) {
        ESP_LOGI(TAG, "Synthetic lab device UUID: %s", device_id);
        err = generate_or_load_csr(device_id);
    }
    mbedtls_platform_zeroize(device_id, sizeof(device_id));
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Local key/CSR step failed closed: %s", esp_err_to_name(err));
        return;
    }
    ESP_LOGI(TAG, "Phase A firmware software path reached CSR-ready state; no issuer call was made");
}
