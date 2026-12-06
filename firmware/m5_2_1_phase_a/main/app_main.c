#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#include "esp_check.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_netif.h"
#include "esp_system.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "mbedtls/ctr_drbg.h"
#include "mbedtls/entropy.h"
#include "mbedtls/md.h"
#include "mbedtls/pk.h"
#include "mbedtls/platform_util.h"
#include "mbedtls/x509_csr.h"
#include "network_provisioning/manager.h"
#include "network_provisioning/scheme_ble.h"
#include "nvs.h"
#include "nvs_flash.h"

#define WIFI_CONNECTED_BIT BIT0
#define NVS_NAMESPACE "device_pki"
#define NVS_KEY_PEM "device_key_pem"
#define NVS_BOOTSTRAP_NAMESPACE "bootstrap"
#define NVS_SEC2_SALT "sec2_salt"
#define NVS_SEC2_VERIFIER "sec2_verifier"
#define SEC2_USERNAME "supa-m521"
#define SEC2_SALT_SIZE 16
#define SEC2_VERIFIER_MAX_SIZE 512
#define PRIVATE_KEY_PEM_SIZE 2048
#define CSR_PEM_SIZE 4096

static const char *TAG = "supa_m521_poc";
static EventGroupHandle_t app_events;
static uint8_t sec2_salt[SEC2_SALT_SIZE];
static uint8_t sec2_verifier[SEC2_VERIFIER_MAX_SIZE];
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

static esp_err_t load_sec2_credentials(void)
{
    nvs_handle_t handle;
    esp_err_t err = nvs_open(NVS_BOOTSTRAP_NAMESPACE, NVS_READONLY, &handle);
    if (err != ESP_OK) {
        return err;
    }

    size_t salt_len = sizeof(sec2_salt);
    size_t verifier_len = sizeof(sec2_verifier);
    err = nvs_get_blob(handle, NVS_SEC2_SALT, sec2_salt, &salt_len);
    if (err == ESP_OK) {
        err = nvs_get_blob(handle, NVS_SEC2_VERIFIER, sec2_verifier, &verifier_len);
    }
    nvs_close(handle);

    if (err != ESP_OK) {
        return err;
    }
    if (salt_len != SEC2_SALT_SIZE || verifier_len == 0 ||
        verifier_len > sizeof(sec2_verifier)) {
        return ESP_ERR_INVALID_SIZE;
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

static esp_err_t generate_or_load_csr(void)
{
    if (!is_canonical_uuid(CONFIG_SUPA_POC_DEVICE_ID)) {
        return ESP_ERR_INVALID_ARG;
    }

    esp_err_t err;
    nvs_handle_t nvs;
    err = nvs_open(NVS_NAMESPACE, NVS_READWRITE, &nvs);
    if (err != ESP_OK) {
        return err;
    }

    uint8_t key_pem[PRIVATE_KEY_PEM_SIZE] = {0};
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
        return err == ESP_OK ? ESP_ERR_INVALID_SIZE : err;
    }

    mbedtls_entropy_context entropy;
    mbedtls_ctr_drbg_context rng;
    mbedtls_pk_context key;
    mbedtls_x509write_csr request;
    uint8_t csr_pem[CSR_PEM_SIZE] = {0};
    uint8_t csr_digest[32] = {0};
    char subject[48];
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

    snprintf(subject, sizeof(subject), "CN=%s", CONFIG_SUPA_POC_DEVICE_ID);
    mbedtls_x509write_csr_set_md_alg(&request, MBEDTLS_MD_SHA256);
    mbedtls_x509write_csr_set_key(&request, &key);
    ret = mbedtls_x509write_csr_set_subject_name(&request, subject);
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

    const mbedtls_md_info_t *sha256 = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    ret = mbedtls_md(sha256, csr_pem, strlen((const char *)csr_pem), csr_digest);
    if (ret != 0) {
        err = ESP_FAIL;
        goto cleanup;
    }

    char digest_hex[65];
    for (size_t i = 0; i < sizeof(csr_digest); i++) {
        snprintf(&digest_hex[i * 2], 3, "%02x", csr_digest[i]);
    }
    ESP_LOGI(TAG, "Local CSR ready; sha256=%s; subject identity is synthetic test data", digest_hex);
    err = ESP_OK;

cleanup:
    mbedtls_platform_zeroize(key_pem, sizeof(key_pem));
    mbedtls_platform_zeroize(csr_pem, sizeof(csr_pem));
    mbedtls_platform_zeroize(csr_digest, sizeof(csr_digest));
    mbedtls_platform_zeroize(subject, sizeof(subject));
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
    ESP_LOGI(TAG, "Wi-Fi connected; creating/reloading the local device key and CSR");
    err = generate_or_load_csr();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Local key/CSR step failed closed: %s", esp_err_to_name(err));
        return;
    }
    ESP_LOGI(TAG, "Phase A firmware software path reached CSR-ready state; no issuer call was made");
}
