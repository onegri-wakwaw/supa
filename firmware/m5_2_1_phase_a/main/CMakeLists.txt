if(CONFIG_SUPA_PROFILE_LAB_SAFE)
    idf_component_register(
        SRCS "app_main_lab_safe.c" "lab_a3_protocol.c" "lab_uart_frame.c"
        INCLUDE_DIRS "."
        REQUIRES esp_event esp_hw_support esp_netif esp_wifi lwip log mbedtls
    )
else()
    idf_component_register(
        SRCS "app_main.c"
        INCLUDE_DIRS "."
        REQUIRES esp_event esp_netif esp_wifi mbedtls nvs_flash nvs_sec_provider network_provisioning
    )
endif()
