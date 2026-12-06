#include <stdio.h>
#include <string.h>

#include "esp_check.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/semphr.h"
#include "mbedtls/platform_util.h"
#include "network_provisioning/manager.h"
#include "network_provisioning/scheme_ble.h"

#define SEC2_SALT_SIZE 16U
#define SEC2_VERIFIER_SIZE 384U
#define SEC2_LINE_SIZE 817U
#define WIFI_ENDPOINT "supa-wifi-config"
#define WIFI_ENDPOINT_READY BIT0
#define WIFI_ENDPOINT_FAILED BIT1
#define WIFI_CONNECTED BIT2
#define WIFI_DISCONNECTED BIT3

static const char *TAG = "supa_lab_safe";
static uint8_t s_sec2_salt[SEC2_SALT_SIZE];
static uint8_t s_sec2_verifier[SEC2_VERIFIER_SIZE];
static network_prov_security2_params_t s_sec2_params;
static EventGroupHandle_t s_events;
static bool s_wifi_config_submitted;
static SemaphoreHandle_t s_wifi_config_mutex;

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

    config->sta.ssid_len = (uint8_t)ssid_len;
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

static esp_err_t wifi_config_endpoint(uint32_t session_id, const uint8_t *input,
                                      ssize_t input_len, uint8_t **output,
                                      ssize_t *output_len, void *user_ctx)
{
    (void)session_id;
    (void)user_ctx;

    static const char accepted[] = "CONFIG_ACCEPTED";
    static const char rejected[] = "CONFIG_REJECTED";
    const char *response = rejected;
    wifi_config_t config = {0};
    esp_err_t err = ESP_ERR_INVALID_STATE;

    if (output == NULL || output_len == NULL) return ESP_ERR_INVALID_ARG;
    *output = NULL;
    *output_len = 0;

    if (s_wifi_config_mutex == NULL ||
        xSemaphoreTake(s_wifi_config_mutex, portMAX_DELAY) != pdTRUE) {
        err = ESP_ERR_INVALID_STATE;
    } else {
        if (!s_wifi_config_submitted) {
            err = decode_wifi_payload(input, input_len, &config);
            if (err == ESP_OK) {
                /*
                 * Reassert RAM storage immediately before every config write.
                 * Wi-Fi NVS support is also disabled in sdkconfig and init config.
                 */
                err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
                if (err == ESP_OK) {
                    err = esp_wifi_set_config(WIFI_IF_STA, &config);
                }
                if (err == ESP_OK) {
                    s_wifi_config_submitted = true;
                    response = accepted;
                    err = esp_wifi_connect();
                    if (err != ESP_OK) {
                        s_wifi_config_submitted = false;
                        response = rejected;
                    }
                }
            }
        }
        xSemaphoreGive(s_wifi_config_mutex);
    }

    mbedtls_platform_zeroize(&config, sizeof(config));
    *output = (uint8_t *)strdup(response);
    if (*output == NULL) return ESP_ERR_NO_MEM;
    *output_len = (ssize_t)strlen(response) + 1;
    return ESP_OK;
}

static void event_handler(void *arg, esp_event_base_t base,
                          int32_t event_id, void *event_data)
{
    (void)arg;
    (void)event_data;

    if (base == NETWORK_PROV_EVENT && event_id == NETWORK_PROV_START) {
        const esp_err_t err = network_prov_mgr_endpoint_register(
            WIFI_ENDPOINT, wifi_config_endpoint, NULL);
        if (err == ESP_OK) {
            xEventGroupSetBits(s_events, WIFI_ENDPOINT_READY);
            ESP_LOGI(TAG, "Secure BLE session ready; custom Wi-Fi endpoint registered");
        } else {
            xEventGroupSetBits(s_events, WIFI_ENDPOINT_FAILED);
            ESP_LOGE(TAG, "Could not register custom endpoint (0x%x)", (unsigned)err);
        }
    } else if (base == WIFI_EVENT && event_id == WIFI_EVENT_STA_DISCONNECTED) {
        xEventGroupSetBits(s_events, WIFI_DISCONNECTED);
        ESP_LOGW(TAG, "Wi-Fi disconnected; credentials remain volatile");
    } else if (base == IP_EVENT && event_id == IP_EVENT_STA_GOT_IP) {
        xEventGroupSetBits(s_events, WIFI_CONNECTED);
        ESP_LOGI(TAG, "Wi-Fi connected; credentials remain volatile until reset");
    }
}

void app_main(void)
{
    ESP_ERROR_CHECK(load_sec2_material_from_uart());

    s_events = xEventGroupCreate();
    ESP_ERROR_CHECK(s_events == NULL ? ESP_ERR_NO_MEM : ESP_OK);
    s_wifi_config_mutex = xSemaphoreCreateMutex();
    ESP_ERROR_CHECK(s_wifi_config_mutex == NULL ? ESP_ERR_NO_MEM : ESP_OK);
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    ESP_ERROR_CHECK(esp_event_handler_register(
        WIFI_EVENT, ESP_EVENT_ANY_ID, event_handler, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(
        IP_EVENT, IP_EVENT_STA_GOT_IP, event_handler, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(
        NETWORK_PROV_EVENT, ESP_EVENT_ANY_ID, event_handler, NULL));

    esp_netif_t *station_netif = esp_netif_create_default_wifi_sta();
    ESP_ERROR_CHECK(station_netif == NULL ? ESP_FAIL : ESP_OK);
    wifi_init_config_t wifi_init = WIFI_INIT_CONFIG_DEFAULT();
    wifi_init.nvs_enable = 0;
    ESP_ERROR_CHECK(esp_wifi_init(&wifi_init));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_start());

    uint8_t mac[6] = {0};
    ESP_ERROR_CHECK(esp_wifi_get_mac(WIFI_IF_STA, mac));
    char service_name[24] = {0};
    const int name_len = snprintf(service_name, sizeof(service_name),
                                  "SUPA_%02X%02X%02X", mac[3], mac[4], mac[5]);
    mbedtls_platform_zeroize(mac, sizeof(mac));
    ESP_ERROR_CHECK(name_len > 0 && (size_t)name_len < sizeof(service_name)
                        ? ESP_OK : ESP_ERR_INVALID_SIZE);

    const network_prov_mgr_config_t manager_config = {
        .scheme = network_prov_scheme_ble,
        .mode = NETWORK_PROV_MODE_SESSION_ONLY,
        .scheme_event_handler = NETWORK_PROV_SCHEME_BLE_EVENT_HANDLER_FREE_BLE,
        .app_event_handler = NETWORK_PROV_EVENT_HANDLER_NONE,
    };
    ESP_ERROR_CHECK(network_prov_mgr_init(manager_config));
    ESP_ERROR_CHECK(network_prov_mgr_endpoint_create(WIFI_ENDPOINT));
    ESP_ERROR_CHECK(network_prov_mgr_start_provisioning(
        NETWORK_PROV_SECURITY_2, &s_sec2_params, service_name, NULL));

    const EventBits_t bits = xEventGroupWaitBits(
        s_events, WIFI_ENDPOINT_READY | WIFI_ENDPOINT_FAILED,
        pdFALSE, pdFALSE, pdMS_TO_TICKS(10000));
    if ((bits & WIFI_ENDPOINT_READY) == 0U) {
        ESP_LOGE(TAG, "Lab-safe BLE endpoint did not become ready");
        ESP_ERROR_CHECK(ESP_FAIL);
    }

    ESP_LOGI(TAG, "LAB ONLY: session is volatile; reboot starts a fresh enrollment session");
    ESP_LOGI(TAG, "No NVS initialization or application credential persistence is used");

    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}
