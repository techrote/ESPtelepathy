idf_component_register(
    SRCS "etp_touch.c" "etp_touch_idf.c"
    INCLUDE_DIRS "include"
    REQUIRES board experiment esp_driver_touch_sens esp_timer
)
