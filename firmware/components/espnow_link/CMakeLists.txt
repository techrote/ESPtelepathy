idf_component_register(SRCS "etp_link.c" "etp_espnow.c" INCLUDE_DIRS "include"
                       REQUIRES esp_wifi esp_event esp_netif esp_timer nvs_flash)
