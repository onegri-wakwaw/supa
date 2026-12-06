#include "esp_log.h"

/*
 * Deliberately inert Lab-safe profile scaffold.
 *
 * The current implementation does not start BLE/Wi-Fi, initialize NVS,
 * accept credentials, create/persist keys, or contact a CA/MQTT broker.
 * This prevents the existing production-security POC entry point from being
 * accidentally reused with plaintext flash. It is NOT yet a provisioning
 * implementation and is not approved for physical flashing.
 */
static const char *TAG = "supa_lab_safe";

void app_main(void)
{
    ESP_LOGI(TAG, "LAB SAFE PROFILE — inert scaffold only");
    ESP_LOGW(TAG, "No provisioning, Wi-Fi, NVS, PKI, or MQTT flow is implemented");
}
