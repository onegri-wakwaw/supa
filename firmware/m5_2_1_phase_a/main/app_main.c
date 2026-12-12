#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#include "esp_check.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_netif.h"
#include "esp_rom_uart.h"
#include "esp_system.h"
#include "esp_wifi.h"
#include "freertos/task.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "mbedtls/platform_util.h"
#include "network_provisioning/manager.h"
#include "network_provisioning/scheme_ble.h"
#include "nvs.h"
#include "nvs_flash.h"

#define WIFI_CONNECTED_BIT BIT0
#define NVS_BOOTSTRAP_NAMESPACE "bootstrap"
#define NVS_SEC2_SALT "sec2_salt"
#define NVS_SEC2_VERIFIER "sec2_verifier"
#define SEC2_USERNAME CONFIG_SUPA_SEC2_USERNAME
#define SEC2_SALT_SIZE 16
#define SEC2_VERIFIER_SIZE 384
#define SEC2_LINE_MAX_SIZE (48 + (SEC2_VERIFIER_SIZE * 2) + 1)

#if CONFIG_NVS_ENCRYPTION
#define SEC2_NVS_LABEL "encrypted NVS"
#define NVS_INIT_LABEL "Encrypted NVS"
#else
#define SEC2_NVS_LABEL "plaintext lab NVS"
#define NVS_INIT_LABEL "Lab NVS"
#endif

static const char *TAG = "supa_m521_poc";
static EventGroupHandle_t app_events;
static uint8_t sec2_salt[SEC2_SALT_SIZE];
static uint8_t sec2_verifier[SEC2_VERIFIER_SIZE];
static network_prov_security2_params_t sec2_params;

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

static esp_err_t read_console_line(char *line, size_t capacity)
{
    size_t length = 0;
    TickType_t deadline = xTaskGetTickCount() + pdMS_TO_TICKS(120000);

    while (length + 1 < capacity) {
        uint8_t byte = 0;
        if (esp_rom_output_rx_one_char(&byte) != 0) {
            if (xTaskGetTickCount() > deadline) {
                return ESP_ERR_TIMEOUT;
            }
            vTaskDelay(pdMS_TO_TICKS(5));
            continue;
        }
        if (byte == '\n') {
            line[length] = '\0';
            return ESP_OK;
        }
        if (byte == '\r') {
            continue;
        }
        line[length++] = (char)byte;
    }
    line[length] = '\0';
    return ESP_ERR_INVALID_SIZE;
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
    printf("Input is stored only in %s; do not use this UART path in production.\n",
           SEC2_NVS_LABEL);
    printf("salt=<32 hex chars> verifier=<hex>\n> ");
    fflush(stdout);

    if (read_console_line(line, sizeof(line)) != ESP_OK) {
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
        ESP_LOGI(TAG, "Per-device Security 2 verifier stored in %s", SEC2_NVS_LABEL);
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
        ESP_LOGE(TAG, "%s initialization failed: %s", NVS_INIT_LABEL, esp_err_to_name(err));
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

    ESP_LOGE(TAG,
             "Production-security enrollment is disabled in this POC; NVS-backed keys are not accepted for A3");
    return;
}
